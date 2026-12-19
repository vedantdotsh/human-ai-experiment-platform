import time
from datetime import datetime
from uuid import UUID

from psycopg import AsyncConnection

from app.experiment.phases import LABELS, phase_at
from app.realtime.hub import Hub
from app.session.config import BotSettings
from app.voting.service import ballot_totals


def _ms(moment: datetime | None) -> int | None:
    return None if moment is None else int(moment.timestamp() * 1000)


def _round(row: dict) -> int | None:
    if row["phase"] in ("discussion", "voting"):
        return phase_at(row["phase_seq"])[1]
    return None


async def room_views(conn: AsyncConnection, rooms: list[dict]) -> list[dict]:
    if not rooms:
        return []
    cur = await conn.execute(
        """
        WITH room_runs AS (
            SELECT room_id,
                   count(*) FILTER (
                       WHERE status IN ('running', 'completed')
                          -- Abandoning a waiting run advances its phase_seq from 0 to 1.
                          OR (status = 'abandoned' AND phase_seq > 1)
                   ) AS started,
                   (array_agg(id ORDER BY created_at DESC, id DESC)
                       FILTER (WHERE status = 'running'))[1] AS live_run_id,
                   (array_agg(id ORDER BY created_at DESC, id DESC)
                       FILTER (WHERE status = 'waiting'))[1] AS waiting_run_id
              FROM sessions
             WHERE room_id = ANY(%s::uuid[])
             GROUP BY room_id
        )
        SELECT room_id, started, live_run_id,
               (SELECT count(*) FROM participants
                 WHERE session_id = room_runs.waiting_run_id
                   AND role = 'human' AND claim_state = 'claimed') AS waiting_humans
          FROM room_runs
        """,
        ([room["id"] for room in rooms],),
    )
    stats_by_room = {row["room_id"]: row for row in await cur.fetchall()}
    views = []
    for room in rooms:
        stats = stats_by_room.get(room["id"], {})
        waiting_humans = stats.get("waiting_humans", 0)
        live_run_id = stats.get("live_run_id")
        views.append(
            {key: value for key, value in room.items() if key != "bot_settings"} | {
                "bot": BotSettings.from_dict(room.get("bot_settings") or {}).snapshot(),
                "id": str(room["id"]),
                "created_at": _ms(room["created_at"]),
                "run_count": stats.get("started", 0) + int(waiting_humans > 0),
                "live_run_id": str(live_run_id) if live_run_id is not None else None,
                "waiting_humans": waiting_humans,
            }
        )
    return views


async def room_runs(conn: AsyncConnection, room_id: UUID) -> list[dict]:
    cur = await conn.execute(
        """
        SELECT s.id, s.status, s.phase, s.phase_seq, s.created_at, s.completed_at,
               s.config, s.winner_slot,
               (SELECT count(*) FROM participants p
                 WHERE p.session_id = s.id
                   AND p.role = 'human' AND p.claim_state = 'claimed') AS humans_joined
          FROM sessions s
         WHERE s.room_id = %s
         ORDER BY s.created_at DESC, s.id DESC
        """,
        (room_id,),
    )
    return [
        {
            "id": str(row["id"]),
            "status": row["status"],
            "phase": row["phase"],
            "round": _round(row),
            "created_at": _ms(row["created_at"]),
            "completed_at": _ms(row["completed_at"]),
            "humans": row["config"]["humans"],
            "ai": row["config"]["ai"],
            "humans_joined": row["humans_joined"],
            "winner": LABELS[row["winner_slot"]] if row["winner_slot"] is not None else None,
        }
        for row in await cur.fetchall()
    ]


def _label_totals(totals: dict | None) -> dict[str, int] | None:
    if totals is None:
        return None
    return {LABELS[int(slot)]: count for slot, count in totals.items()}


async def run_detail(conn: AsyncConnection, session_id: UUID, hub: Hub) -> dict | None:
    cur = await conn.execute(
        """
        SELECT s.status, s.phase, s.phase_seq, s.phase_deadline, s.config,
               s.created_at, s.completed_at, s.winner_slot,
               r.id AS room_id, r.name AS room_name, r.code AS room_code,
               (SELECT e.payload FROM experiment_events e
                 WHERE e.session_id = s.id AND e.event_type = 'phase_change'
                   AND e.payload->>'phase' = 'results'
                 ORDER BY e.seq DESC LIMIT 1) AS results
          FROM sessions s LEFT JOIN rooms r ON r.id = s.room_id
         WHERE s.id = %s
        """,
        (session_id,),
    )
    row = await cur.fetchone()
    if row is None:
        return None

    cur = await conn.execute(
        """
        SELECT id, slot, role, claim_state
          FROM participants WHERE session_id = %s ORDER BY slot
        """,
        (session_id,),
    )
    seats = await cur.fetchall()
    cur = await conn.execute(
        """
        SELECT e.event_type, e.ts, p.slot, p.role,
               COALESCE(e.payload->>'round', e.payload->>'voided_round')::int AS round,
               e.payload->>'text' AS text,
               COALESCE(e.payload->>'source', 'human') AS source,
               (e.payload->>'target_slot')::int AS target_slot,
               e.payload ? 'voided_round' AS voided
          FROM experiment_events e JOIN participants p
            ON p.id = e.actor_id AND p.session_id = e.session_id
         WHERE e.session_id = %s AND e.event_type IN ('message', 'vote')
         ORDER BY e.seq
        """,
        (session_id,),
    )
    messages, votes = [], []
    for event in await cur.fetchall():
        if event["event_type"] == "message":
            messages.append(
                {
                    "number": len(messages) + 1,
                    "author": LABELS[event["slot"]],
                    "role": event["role"],
                    "round": event["round"],
                    "text": event["text"],
                    "ts": _ms(event["ts"]),
                    "source": event["source"],
                }
            )
        else:
            votes.append(
                {
                    "round": event["round"],
                    "voter": LABELS[event["slot"]],
                    "target": LABELS[event["target_slot"]],
                    "ts": _ms(event["ts"]),
                    "voided": event["voided"],
                }
            )

    results = row["results"] or {}
    stored_totals = results.get("vote_totals", {})
    round1 = stored_totals.get("round1")
    last_phase_seq = row["phase_seq"]
    if row["status"] == "abandoned":
        # The abandonment event increments the sequence without advancing play.
        last_phase_seq -= 1
    if round1 is None and last_phase_seq >= 3:
        round1 = await ballot_totals(conn, session_id, 1)

    room = None
    if row["room_id"] is not None:
        room = {
            "id": str(row["room_id"]),
            "name": row["room_name"],
            "code": row["room_code"],
        }
    connected = hub.connected(session_id)
    return {
        "id": str(session_id),
        "room": room,
        "status": row["status"],
        "phase": row["phase"],
        "round": _round(row),
        "phase_seq": row["phase_seq"],
        "server_time": time.time_ns() // 1_000_000,
        "deadline": _ms(row["phase_deadline"]),
        "config": {
            key: row["config"][key]
            for key in ("humans", "ai", "chat_seconds", "vote_seconds", "allow_self_vote")
        } | {"bot": BotSettings.from_dict(row["config"].get("bot") or {}).snapshot()},
        "created_at": _ms(row["created_at"]),
        "completed_at": _ms(row["completed_at"]),
        "winner": LABELS[row["winner_slot"]] if row["winner_slot"] is not None else None,
        "decided_by": results.get("decided_by"),
        "can_control": row["status"] == "running",
        "participants": [
            {
                "label": LABELS[seat["slot"]],
                "role": seat["role"],
                "claimed": seat["claim_state"] == "claimed",
                "connected": seat["id"] in connected,
            }
            for seat in seats
        ],
        "messages": messages,
        "votes": votes,
        "totals": {
            "round1": _label_totals(round1),
            "round2": _label_totals(stored_totals.get("round2")),
        },
    }
