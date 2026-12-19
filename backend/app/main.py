import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.admin.auth import AdminAuth
from app.admin.export import router as export_router
from app.admin.routes import router as admin_router
from app.db import abandon_unfinished_runs, init_schema, load_setting
from app.ai.players import AiPlayers
from app.ai.provider import ModelCatalog
from app.event_log.routes import router as event_log_router
from app.experiment.engine import Engine
from app.messaging.service import MessageService
from app.realtime.hub import Hub
from app.realtime.routes import router as realtime_router
from app.session.config import load_config
from app.session.routes import router as session_router
from app.session.service import SeatService
from app.voting.service import VoteService

DATABASE_URL = os.environ["DATABASE_URL"]
CONFIG_PATH = os.environ.get("CONFIG_PATH", "/srv/config.yml")
DB_TIMEOUT_SECONDS = 2


@asynccontextmanager
async def lifespan(app: FastAPI):
    config = load_config(CONFIG_PATH)
    pool = AsyncConnectionPool(
        DATABASE_URL,
        min_size=1,
        max_size=8,
        open=False,
        kwargs={"autocommit": True, "row_factory": dict_row},
    )
    await pool.open(wait=True, timeout=10)
    await init_schema(pool)
    await abandon_unfinished_runs(pool)
    app.state.pool = pool
    app.state.config = config
    app.state.admin_auth = AdminAuth(os.environ.get("ADMIN_PASSWORD", ""))
    hub = Hub()
    app.state.hub = hub
    seats = SeatService(pool, config)
    app.state.seats = seats
    engine = Engine(pool, seats, hub)
    app.state.engine = engine
    app.state.messages = MessageService(pool, seats, hub)
    app.state.votes = VoteService(
        pool, seats, hub, engine.early_close
    )
    catalog = ModelCatalog(config.ai_models, config.ai_model)
    catalog.load(await load_setting(pool, "ai"))
    engine.ai = AiPlayers(
        pool, seats, app.state.messages, app.state.votes, None, catalog
    )
    app.state.messages.listener = engine.ai.message_posted
    app.state.models = catalog
    yield
    await app.state.engine.shutdown()
    await pool.close()


# No generated API pages, and no redirects: behind a proxy they would point at the wrong address.
app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
              redirect_slashes=False)
app.include_router(admin_router)
app.include_router(export_router)
app.include_router(session_router)
app.include_router(event_log_router)
app.include_router(realtime_router)


HEALTH_CACHE_SECONDS = 3
_health = {"at": 0.0, "ok": False}


@app.get("/api/health")
async def health(request: Request) -> JSONResponse:
    # Anyone can call this, so it reuses the pool and asks the database at most
    # once every few seconds.
    now = time.monotonic()
    if now - _health["at"] >= HEALTH_CACHE_SECONDS:
        _health["at"] = now
        try:
            async with request.app.state.pool.connection(timeout=DB_TIMEOUT_SECONDS) as conn:
                await conn.execute("SELECT 1")
            _health["ok"] = True
        except Exception:
            _health["ok"] = False
    if not _health["ok"]:
        return JSONResponse(
            {"status": "error", "database": "unavailable"}, status_code=503
        )
    return JSONResponse({"status": "ok", "database": "ok"})
