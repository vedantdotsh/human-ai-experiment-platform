import asyncio
import csv
import io
import json
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from psycopg import AsyncServerCursor

from app.admin.auth import require_admin
from app.experiment.phases import LABELS, phase_at

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])
View = Literal["events", "runs"]

EVENT_COLUMNS = (
    "room_name room_code room_id run_id run_status run_created_at run_completed_at "
    "run_duration_seconds humans ai chat_seconds vote_seconds winner decided_by seq timestamp "
    "seconds_since_run_created event_type phase round player role text vote_target vote_target_role "
    "voided source details"
).split()
RUN_COLUMNS = (
    "room_name room_code room_id run_id status created_at started_at completed_at duration_seconds "
    "humans ai chat_seconds vote_seconds humans_joined message_count human_message_count "
    "ai_message_count round1_ballots round2_ballots voided_ballots restarts winner winner_role "
    "decided_by round1_totals round2_totals"
).split()

RUN_BASE = """
WITH export_runs AS (
    SELECT r.name AS room_name, r.code AS room_code, s.room_id, s.id AS run_id,
           s.status, s.phase_seq AS run_phase_seq, s.created_at, s.completed_at, s.winner_slot,
           s.config->>'humans' AS humans, s.config->>'ai' AS ai,
           s.config->>'chat_seconds' AS chat_seconds, s.config->>'vote_seconds' AS vote_seconds,
           result.payload->>'decided_by' AS decided_by,
           result.payload->'vote_totals' AS vote_totals
      FROM sessions s LEFT JOIN rooms r ON r.id = s.room_id
      LEFT JOIN LATERAL (
          SELECT e.payload FROM experiment_events e
           WHERE e.session_id = s.id AND e.event_type = 'phase_change'
             AND e.payload->>'phase' = 'results'
           ORDER BY e.seq DESC LIMIT 1
      ) result ON true
     WHERE %(room_id)s::uuid IS NULL OR s.room_id = %(room_id)s
)
"""

EVENTS_SQL = RUN_BASE + """
SELECT s.*, e.seq, e.ts, e.phase_seq, e.event_type, e.payload,
       actor.slot AS actor_slot, actor.role AS actor_role, target.role AS target_role
  FROM export_runs s JOIN experiment_events e ON e.session_id = s.run_id
  LEFT JOIN participants actor ON actor.id = e.actor_id AND actor.session_id = s.run_id
  LEFT JOIN participants target ON target.session_id = s.run_id AND target.slot =
      CASE WHEN e.event_type = 'vote' THEN (e.payload->>'target_slot')::int END
 ORDER BY s.room_name, s.room_id, s.created_at, s.run_id, e.seq
"""

RUNS_SQL = RUN_BASE + """
SELECT s.*, winner.role AS winner_role, stats.*,
       (SELECT e.ts FROM experiment_events e
         WHERE e.session_id = s.run_id AND e.event_type = 'phase_change'
           AND e.payload->>'phase' = 'discussion'
         ORDER BY e.seq LIMIT 1) AS started_at,
       (SELECT count(*) FROM participants p
         WHERE p.session_id = s.run_id AND p.role = 'human' AND p.claim_state = 'claimed')
           AS humans_joined,
       COALESCE(s.vote_totals->'round1', CASE
           -- Abandonment advances phase_seq without advancing play.
           WHEN s.run_phase_seq >= CASE WHEN s.status = 'abandoned' THEN 4 ELSE 3 END THEN (
               SELECT jsonb_object_agg(t.slot, t.n) FROM (
                   SELECT p.slot, count(e.seq) AS n
                     FROM participants p LEFT JOIN experiment_events e
                       ON e.session_id = p.session_id AND e.event_type = 'vote'
                      AND e.payload->>'round' = '1' AND (e.payload->>'target_slot')::int = p.slot
                    WHERE p.session_id = s.run_id GROUP BY p.slot
               ) t
           ) END) AS round1_totals,
       s.vote_totals->'round2' AS round2_totals
  FROM export_runs s
  LEFT JOIN participants winner ON winner.session_id = s.run_id AND winner.slot = s.winner_slot
  CROSS JOIN LATERAL (
      SELECT count(*) FILTER (WHERE e.event_type = 'message') AS message_count,
             count(*) FILTER (WHERE e.event_type = 'message' AND p.role = 'human') AS human_message_count,
             count(*) FILTER (WHERE e.event_type = 'message' AND p.role = 'ai') AS ai_message_count,
             count(*) FILTER (WHERE e.event_type = 'vote' AND e.payload->>'round' = '1') AS round1_ballots,
             count(*) FILTER (WHERE e.event_type = 'vote' AND e.payload->>'round' = '2') AS round2_ballots,
             count(*) FILTER (WHERE e.event_type = 'vote' AND e.payload ? 'voided_round') AS voided_ballots,
             count(*) FILTER (WHERE e.event_type = 'phase_change' AND e.payload->'restart' = 'true'::jsonb)
                 AS restarts
        FROM experiment_events e LEFT JOIN participants p ON p.id = e.actor_id AND p.session_id = s.run_id
       WHERE e.session_id = s.run_id
  ) stats
 ORDER BY s.room_name, s.room_id, s.created_at, s.run_id
"""

PROJECTED_PAYLOAD_KEYS = {
    "phase_change": {"phase", "round", "winner_slot", "decided_by"},
    "message": {"round", "text", "source"},
    "vote": {"round", "voided_round", "target_slot", "source"},
    "join": {"slot", "role"},
}


def _seconds(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds()


def _event_cells(row: dict) -> dict:
    event_type, payload, phase_seq = row["event_type"], row["payload"], row["phase_seq"]
    if event_type == "phase_change" and payload.get("phase") == "abandoned":
        phase, round_number = "abandoned", None
    elif phase_seq == 0:
        phase, round_number = "waiting", None
    else:
        phase, round_number = phase_at(phase_seq)

    is_vote = event_type == "vote"
    voided = is_vote and "voided_round" in payload
    projected = PROJECTED_PAYLOAD_KEYS.get(event_type, ())
    return row | {
        "run_status": row["status"],
        "run_created_at": row["created_at"],
        "run_completed_at": row["completed_at"],
        "run_duration_seconds": _seconds(row["created_at"], row["completed_at"]),
        "winner": LABELS.get(row["winner_slot"]),
        "timestamp": row["ts"],
        "seconds_since_run_created": _seconds(row["created_at"], row["ts"]),
        "phase": phase,
        "round": payload["voided_round"] if voided else round_number,
        "player": LABELS.get(row["actor_slot"]),
        "role": row["actor_role"],
        "text": payload.get("text") if event_type == "message" else None,
        "vote_target": LABELS.get(payload.get("target_slot")) if is_vote else None,
        "vote_target_role": row["target_role"],
        "voided": voided if is_vote else None,
        "source": payload.get("source", "human") if event_type in ("message", "vote") else None,
        "details": {key: value for key, value in payload.items() if key not in projected},
    }


def _label_totals(totals: dict | None) -> dict | None:
    if totals is None:
        return None
    return {LABELS[int(slot)]: totals[slot] for slot in sorted(totals, key=int)}


def _run_cells(row: dict) -> dict:
    return row | {
        "duration_seconds": _seconds(row["started_at"], row["completed_at"]),
        "winner": LABELS.get(row["winner_slot"]),
        "round1_totals": _label_totals(row["round1_totals"]),
        "round2_totals": _label_totals(row["round2_totals"]),
    }


def _csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if not isinstance(value, str):
        return str(value)  # numbers stay numbers, including negative ones
    # Typed text is opened in a spreadsheet, so it must not start a formula.
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


async def _csv_chunks(cursor: AsyncServerCursor, view: View) -> AsyncIterator[str]:
    columns, format_row = (
        (EVENT_COLUMNS, _event_cells) if view == "events" else (RUN_COLUMNS, _run_cells)
    )
    with io.StringIO(newline="") as buffer:
        writer = csv.writer(buffer)
        writer.writerow(columns)
        yield "\ufeff" + buffer.getvalue()
        while rows := await cursor.fetchmany(256):
            buffer.seek(0)
            buffer.truncate()
            for row in rows:
                cells = format_row(row)
                writer.writerow(_csv_cell(cells[column]) for column in columns)
            yield buffer.getvalue()


async def _export_scope() -> AsyncIterator[AsyncExitStack]:
    # FastAPI keeps request-scoped dependencies open until the streaming response exits.
    async with AsyncExitStack() as stack:
        yield stack


ExportScope = Annotated[AsyncExitStack, Depends(_export_scope, scope="request")]


# A download holds a database connection until the client has read the whole file.
# The pool is shared with the running experiments, so only a few may run at once.
_EXPORT_SLOTS = asyncio.Semaphore(2)


async def _download(
    request: Request, scope: AsyncExitStack, view: View, room_id: UUID | None = None
) -> StreamingResponse:
    await _EXPORT_SLOTS.acquire()
    scope.callback(_EXPORT_SLOTS.release)
    conn = await scope.enter_async_context(request.app.state.pool.connection())
    await scope.enter_async_context(conn.transaction())
    await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    if room_id is not None:
        room = await conn.execute("SELECT id FROM rooms WHERE id = %s", (room_id,))
        if await room.fetchone() is None:
            raise HTTPException(status_code=404, detail="room_not_found")

    cursor = await scope.enter_async_context(conn.cursor("admin_export"))
    await cursor.execute(EVENTS_SQL if view == "events" else RUNS_SQL, {"room_id": room_id})
    filename = f"room-{room_id}-{view}.csv" if room_id is not None else f"all-rooms-{view}.csv"
    return StreamingResponse(
        _csv_chunks(cursor, view),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/export.csv")
async def export_all(
    request: Request, scope: ExportScope, view: View = "events"
) -> StreamingResponse:
    return await _download(request, scope, view)


@router.get("/rooms/{room_id}/export.csv")
async def export_room(
    room_id: UUID, request: Request, scope: ExportScope, view: View = "events"
) -> StreamingResponse:
    return await _download(request, scope, view, room_id)
