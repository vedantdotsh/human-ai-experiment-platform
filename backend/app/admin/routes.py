from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

from app.admin.auth import require_admin
from app.admin.queries import room_runs, room_views, run_detail
from app.ai.provider import PROVIDERS, ProviderError
from app.db import save_setting
from app.ratelimit import client_key
from app.rooms.store import create_room, get_room, list_rooms, update_room
from app.session.config import MAX_AI, MAX_HUMANS, MIN_SEATS, BotSettings, ConfigError, check_room_settings

router = APIRouter(prefix="/api/admin")


class LoginRequest(BaseModel):
    password: StrictStr


class RoomCreateRequest(BaseModel):
    name: StrictStr
    humans: StrictInt
    ai: StrictInt
    chat_seconds: StrictInt
    vote_seconds: StrictInt
    bot: dict = {}


class RoomPatchRequest(BaseModel):
    is_open: StrictBool | None = None
    bot: dict | None = None


class KeyRequest(BaseModel):
    key: StrictStr


class ModelRequest(BaseModel):
    id: StrictStr
    provider: StrictStr
    label: StrictStr = ""


class ModelName(BaseModel):
    model: StrictStr


class ProtectedRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await handle(request)
            except RequestValidationError as exc:
                # FastAPI can reject malformed JSON before it runs dependencies.
                await require_admin(request)
                error = exc.errors()[0]
                field = ".".join(str(part) for part in error["loc"][1:])
                detail = f"{error['msg']} ({field})" if field else error["msg"]
                raise HTTPException(status_code=422, detail=detail) from exc

        return handler


protected = APIRouter(dependencies=[Depends(require_admin)], route_class=ProtectedRoute)


@router.post("/login")
async def login(body: LoginRequest, request: Request) -> dict:
    return request.app.state.admin_auth.login(body.password, client_key(request.headers))


def _model_info(request: Request) -> dict:
    catalog = getattr(request.app.state, "models", None)
    models = catalog.listing() if catalog else []
    default = catalog.default if catalog else request.app.state.config.ai_model
    usable = any(m["id"] == default and m["available"] for m in models)
    return {"bot_models": models, "bot_default_model": default if usable else None}


def _check_model(request: Request, bot: dict) -> None:
    model = bot.get("model", "")
    catalog = getattr(request.app.state, "models", None)
    if model not in ("", "scripted") and not (catalog and catalog.known(model)):
        raise ConfigError("bot.model is not one of the models set up on this server")


@protected.get("/rooms")
async def rooms(request: Request) -> dict:
    state = request.app.state
    config = state.config
    async with state.pool.connection() as conn:
        views = await room_views(conn, await list_rooms(conn))
    return {
        "defaults": {
            "humans": config.humans,
            "ai": config.ai,
            "chat_seconds": config.chat_seconds,
            "vote_seconds": config.vote_seconds,
        },
        "limits": {"max_humans": MAX_HUMANS, "max_ai": MAX_AI, "min_seats": MIN_SEATS},
        "bot_defaults": config.bot.snapshot(),
        **_model_info(request),
        "rooms": views,
    }


@protected.post("/rooms", status_code=201)
async def add_room(body: RoomCreateRequest, request: Request) -> dict:
    name = body.name.strip()
    if not 1 <= len(name) <= 60:
        raise HTTPException(status_code=422, detail="Room name must be 1 to 60 characters")
    if "\x00" in name:
        raise HTTPException(status_code=422, detail="Room name cannot contain a null character")
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        raise HTTPException(
            status_code=422, detail="Room name must contain valid Unicode characters"
        ) from None

    try:
        check_room_settings(body.humans, body.ai, body.chat_seconds, body.vote_seconds)
        bot = BotSettings.from_dict(request.app.state.config.bot.snapshot() | body.bot)
        _check_model(request, body.bot)
    except ConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    async with request.app.state.pool.connection() as conn:
        room = await create_room(
            conn, name, body.humans, body.ai, body.chat_seconds, body.vote_seconds, bot
        )
        return (await room_views(conn, [room]))[0]


@protected.patch("/rooms/{room_id}")
async def patch_room(room_id: UUID, body: RoomPatchRequest, request: Request) -> dict:
    fields = body.model_fields_set
    if not fields or any(getattr(body, field) is None for field in fields):
        raise HTTPException(status_code=422, detail="Provide is_open and/or bot, without null values")
    try:
        # Checks the values sent. Settings left out keep what the room already has.
        if body.bot is not None and isinstance(body.bot, dict):
            _check_model(request, body.bot)
        bot = None if body.bot is None else {
            key: value for key, value in BotSettings.from_dict(body.bot).snapshot().items()
            if key in body.bot
        }
    except ConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    async with request.app.state.pool.connection() as conn:
        room = await update_room(conn, room_id, is_open=body.is_open, bot=bot)
        if room is None:
            raise HTTPException(status_code=404, detail="room_not_found")
        return (await room_views(conn, [room]))[0]


@protected.get("/rooms/{room_id}")
async def room_history(room_id: UUID, request: Request) -> dict:
    async with request.app.state.pool.connection() as conn, conn.transaction():
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        room = await get_room(conn, room_id)
        if room is None:
            raise HTTPException(status_code=404, detail="room_not_found")
        return {"room": (await room_views(conn, [room]))[0], "runs": await room_runs(conn, room_id),
                **_model_info(request)}


@protected.get("/sessions/{session_id}")
async def session_detail(session_id: UUID, request: Request) -> dict:
    state = request.app.state
    async with state.pool.connection() as conn, conn.transaction():
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        detail = await run_detail(conn, session_id, state.hub)
    if detail is None:
        raise HTTPException(status_code=404, detail="session_not_found")
    return detail


@protected.post("/sessions/{session_id}/end-phase", status_code=204)
async def end_phase(session_id: UUID, request: Request) -> Response:
    if not await request.app.state.engine.admin_end_phase(session_id):
        raise HTTPException(status_code=409, detail="not_running")
    return Response(status_code=204)


@protected.post("/sessions/{session_id}/restart-round", status_code=204)
async def restart_round(session_id: UUID, request: Request) -> Response:
    if not await request.app.state.engine.admin_restart_round(session_id):
        raise HTTPException(status_code=409, detail="not_running")
    return Response(status_code=204)


TEST_FAILURES = {
    "http_401": "The provider rejected this key.",
    "http_402": "The provider says this account has no active plan or credit. "
                "Turn on billing or a free plan in the provider's console.",
    "http_403": "This key is not allowed to use that model.",
    "http_404": "The provider does not know that model name.",
    "http_400": "The provider did not accept the request for that model.",
    "http_429": "The provider's rate limit or quota is used up for now.",
    "timeout": "The provider did not answer in time.",
}


def _settings(request: Request) -> dict:
    catalog = request.app.state.models
    return {"providers": catalog.providers(), "models": catalog.listing(),
            "default_model": catalog.default}


async def _change(request: Request, change) -> dict:
    catalog = request.app.state.models
    try:
        change(catalog)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    await save_setting(request.app.state.pool, "ai", catalog.state())
    return _settings(request)


@protected.get("/settings")
async def settings(request: Request) -> dict:
    return _settings(request)


@protected.put("/settings/keys/{provider}")
async def set_key(provider: str, body: KeyRequest, request: Request) -> dict:
    """Save a provider key, or remove the saved one with an empty key. Never returned."""
    if provider not in PROVIDERS:
        raise HTTPException(status_code=404, detail="Unknown provider.")
    return await _change(request, lambda catalog: catalog.set_key(provider, body.key))


@protected.post("/settings/models")
async def add_model(body: ModelRequest, request: Request) -> dict:
    return await _change(request, lambda catalog: catalog.add_model(body.model_dump()))


@protected.post("/settings/models/remove")
async def remove_model(body: ModelName, request: Request) -> dict:
    return await _change(request, lambda catalog: catalog.remove_model(body.model))


@protected.put("/settings/default")
async def set_default(body: ModelName, request: Request) -> dict:
    return await _change(request, lambda catalog: catalog.set_default(body.model))


@protected.post("/settings/test")
async def test_model(body: ModelName, request: Request) -> dict:
    """One tiny real call, so a wrong key or an unpaid account shows up here, not mid-run."""
    catalog = request.app.state.models
    if not catalog.known(body.model):
        raise HTTPException(status_code=422, detail="That model is not in the list.")
    provider = catalog.get(body.model)
    if provider is None:
        return {"ok": False, "message": "No key is saved for this model's provider."}
    try:
        await provider.complete("Reply with the single word ok.", "ok?", max_tokens=5,
                                temperature=0.2, timeout=12)
    except ProviderError as exc:
        return {"ok": False, "message": TEST_FAILURES.get(
            exc.reason, f"The call failed ({exc.reason}).")}
    return {"ok": True, "message": "Working."}


router.include_router(protected)
