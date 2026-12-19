from psycopg_pool import AsyncConnectionPool

from app.event_log.store import append_event

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    id UUID PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    humans SMALLINT NOT NULL,
    ai SMALLINT NOT NULL,
    chat_seconds INTEGER NOT NULL,
    vote_seconds INTEGER NOT NULL,
    is_open BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

ALTER TABLE rooms ADD COLUMN IF NOT EXISTS bot_settings JSONB NOT NULL DEFAULT '{}'::jsonb;

-- Settings saved from the admin area, such as model keys. One JSON value per name.
CREATE TABLE IF NOT EXISTS app_settings (
    name TEXT PRIMARY KEY,
    value JSONB NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id UUID PRIMARY KEY,
    config JSONB NOT NULL,
    phase TEXT NOT NULL,
    phase_seq INTEGER NOT NULL DEFAULT 0,
    phase_started_at TIMESTAMPTZ NOT NULL,
    phase_deadline TIMESTAMPTZ,
    status TEXT NOT NULL CHECK (status IN ('waiting', 'running', 'completed', 'abandoned')),
    created_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ,
    winner_slot SMALLINT
);

ALTER TABLE sessions ADD COLUMN IF NOT EXISTS room_id UUID REFERENCES rooms (id);
ALTER TABLE sessions DROP CONSTRAINT IF EXISTS sessions_winner_slot_check;

CREATE TABLE IF NOT EXISTS participants (
    id UUID PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES sessions (id),
    slot SMALLINT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('human', 'ai')),
    claim_state TEXT NOT NULL CHECK (claim_state IN ('open', 'claimed')),
    UNIQUE (session_id, slot)
);

ALTER TABLE participants DROP CONSTRAINT IF EXISTS participants_slot_check;

CREATE TABLE IF NOT EXISTS experiment_events (
    session_id UUID NOT NULL REFERENCES sessions (id),
    seq INTEGER NOT NULL,
    ts TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    phase_seq INTEGER NOT NULL,
    event_type TEXT NOT NULL CHECK (
        event_type IN ('message', 'vote', 'phase_change', 'join', 'disconnect')
    ),
    actor_id UUID REFERENCES participants (id),
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (session_id, seq)
);

-- A ballot is final: at most one vote per participant per round, enforced here
-- as well as in the vote service.
CREATE UNIQUE INDEX IF NOT EXISTS one_vote_per_participant_round
    ON experiment_events (session_id, actor_id, (payload->>'round'))
    WHERE event_type = 'vote';
"""


async def init_schema(pool: AsyncConnectionPool) -> None:
    async with pool.connection() as conn:
        await conn.execute(SCHEMA)


async def load_setting(pool: AsyncConnectionPool, name: str):
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "SELECT value FROM app_settings WHERE name = %s", (name,))).fetchone()
    return row["value"] if row else None


async def save_setting(pool: AsyncConnectionPool, name: str, value) -> None:
    from psycopg.types.json import Jsonb

    async with pool.connection() as conn:
        await conn.execute(
            "INSERT INTO app_settings (name, value) VALUES (%s, %s) "
            "ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value", (name, Jsonb(value)))


async def abandon_unfinished_runs(pool: AsyncConnectionPool) -> int:
    """Mark runs left over from a previous backend process as abandoned."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            """
            UPDATE sessions
               SET status = 'abandoned', phase = 'abandoned',
                   phase_seq = phase_seq + 1, phase_started_at = clock_timestamp(),
                   phase_deadline = NULL
             WHERE status IN ('waiting', 'running')
         RETURNING id
            """
        )
        rows = await cur.fetchall()
        for row in rows:
            await append_event(
                conn,
                row["id"],
                "phase_change",
                payload={"phase": "abandoned", "reason": "backend_restart"},
            )
        return len(rows)

