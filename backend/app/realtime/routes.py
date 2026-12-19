import json
import logging
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.experiment.engine import CLOSE_SEAT_GONE
from app.experiment.errors import Rejected
from app.ratelimit import Limiter
from app.realtime.hub import Connection

log = logging.getLogger("realtime")
router = APIRouter()

MAX_FRAME_CHARS = 4096  # a 500-character chat message fits several times over
MAX_SOCKETS_PER_SEAT = 4
MAX_SOCKETS = 400
FRAMES_PER_10_SECONDS = 60
# Typed chat stays far below this. It stops one seat flooding a room.
chat_rate = Limiter(12, 20)


@router.websocket("/api/ws")
async def participant_socket(ws: WebSocket, token: str) -> None:
    state = ws.app.state
    await ws.accept()
    info = state.seats.resolve(token)
    if info is None:
        await ws.close(code=CLOSE_SEAT_GONE)
        return
    if (state.hub.sockets(info.session_id, info.participant_id) >= MAX_SOCKETS_PER_SEAT
            or state.hub.total() >= MAX_SOCKETS):
        await ws.close(code=1013)
        return
    conn = Connection(ws)
    frames = Limiter(FRAMES_PER_10_SECONDS, 10, max_keys=1)
    try:
        if not await state.engine.on_connect(info, conn):
            await ws.close(code=CLOSE_SEAT_GONE)
            return
        while True:
            raw = await ws.receive_text()
            if len(raw) > MAX_FRAME_CHARS or not frames.allow("frames"):
                await ws.close(code=1008)
                break
            await dispatch(state, info, conn, raw)
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("socket error")
    finally:
        try:
            await state.engine.on_disconnect(info, conn)
        except Exception:
            log.exception("disconnect handling failed")


async def dispatch(state, info, conn: Connection, raw: str) -> None:
    def reject(action: str, reason: str) -> None:
        conn.enqueue({"type": "action.rejected", "action": action, "reason": reason})

    try:
        msg = json.loads(raw)
        kind = msg["type"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return reject("unknown", "invalid_message")
    expected = msg.get("expected_phase_seq")
    now_ms = int(time.time() * 1000)
    if kind == "message.send":
        text = msg.get("text")
        if not isinstance(text, str) or not isinstance(expected, int) or isinstance(expected, bool):
            return reject(kind, "invalid_message")
        if not chat_rate.allow(str(info.participant_id)):
            return reject(kind, "too_fast")
        action = state.messages.submit(info.session_id, info.participant_id, text, expected, now_ms)
    elif kind == "vote.submit":
        target = msg.get("target")
        if not isinstance(target, str) or not isinstance(expected, int) or isinstance(expected, bool):
            return reject(kind, "invalid_vote")
        action = state.votes.submit(info.session_id, info.participant_id, target, expected, now_ms)
    else:
        return reject(str(kind), "unknown_action")
    try:
        await action
    except Rejected as exc:
        reject(kind, exc.reason)
