import secrets
from uuid import UUID, uuid4

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.session.config import BotSettings

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


async def create_room(
    conn: AsyncConnection, name: str, humans: int, ai: int, chat_seconds: int, vote_seconds: int,
    bot: BotSettings = BotSettings(),
) -> dict:
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        cur = await conn.execute(
            """
            INSERT INTO rooms (id, code, name, humans, ai, chat_seconds, vote_seconds, bot_settings)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (code) DO NOTHING RETURNING *
            """,
            (uuid4(), code, name, humans, ai, chat_seconds, vote_seconds, Jsonb(bot.snapshot())),
        )
        row = await cur.fetchone()
        if row is not None:
            return row


async def get_room(conn: AsyncConnection, room_id: UUID) -> dict | None:
    cur = await conn.execute("SELECT * FROM rooms WHERE id = %s", (room_id,))
    return await cur.fetchone()


def valid_code(code: str) -> bool:
    code = code.strip().upper()
    return len(code) == 6 and all(ch in CODE_ALPHABET for ch in code)


async def get_open_room_by_code(conn: AsyncConnection, code: str) -> dict | None:
    if not valid_code(code):
        return None  # cannot be a code we issued; also keeps odd input away from the driver
    code = code.strip().upper()
    cur = await conn.execute("SELECT * FROM rooms WHERE code = %s AND is_open", (code,))
    return await cur.fetchone()


async def set_room_open(conn: AsyncConnection, room_id: UUID, is_open: bool) -> dict | None:
    return await update_room(conn, room_id, is_open=is_open)


async def update_room(
    conn: AsyncConnection, room_id: UUID, *, is_open: bool | None = None,
    bot: dict | None = None,
) -> dict | None:
    """`bot` holds only the settings to change. The room's other settings are kept."""
    cur = await conn.execute(
        """UPDATE rooms SET is_open = COALESCE(%s, is_open),
                  bot_settings = COALESCE(bot_settings, '{}'::jsonb) || COALESCE(%s::jsonb, '{}'::jsonb)
             WHERE id = %s RETURNING *""",
        (is_open, Jsonb(bot) if bot is not None else None, room_id),
    )
    return await cur.fetchone()


async def list_rooms(conn: AsyncConnection) -> list[dict]:
    cur = await conn.execute("SELECT * FROM rooms ORDER BY created_at DESC")
    return await cur.fetchall()
