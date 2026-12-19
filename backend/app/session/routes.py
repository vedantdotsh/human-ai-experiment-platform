from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.experiment.errors import Rejected
from app.ratelimit import Limiter, client_key
from app.session.service import LeaveRejected

router = APIRouter(prefix="/api")


# Per caller address. People in one lab share an address, so the limits are generous.
joins = Limiter(120, 60)
wrong_codes = Limiter(20, 60)


class JoinRequest(BaseModel):
    seat_token: str | None = Field(None, max_length=128)
    code: str | None = Field(None, max_length=64)


class LeaveRequest(BaseModel):
    seat_token: str = Field(max_length=128)


@router.post("/join")
async def join(body: JoinRequest, request: Request) -> dict:
    client = client_key(request.headers)
    if not joins.allow(client) or wrong_codes.full(client):
        raise HTTPException(status_code=429, detail="too_many_attempts")
    try:
        seat = await request.app.state.seats.join(body.seat_token, body.code)
    except Rejected as exc:
        if exc.reason == "room_not_found":
            wrong_codes.add(client)
        status = {"code_required": 400, "room_busy": 503}.get(exc.reason, 404)
        raise HTTPException(status_code=status, detail=exc.reason) from exc
    return {"seat_token": seat.seat_token, "phase": seat.phase}


@router.post("/leave", status_code=204)
async def leave(body: LeaveRequest, request: Request) -> Response:
    try:
        await request.app.state.seats.leave(body.seat_token)
    except LeaveRejected:
        raise HTTPException(status_code=409, detail="The run has already started")
    return Response(status_code=204)
