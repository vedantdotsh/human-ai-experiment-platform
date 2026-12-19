import asyncio
from uuid import UUID

from fastapi import WebSocket


QUEUE_LIMIT = 512


class Connection:
    """One browser socket. Outgoing messages go through a queue drained by a
    writer task, so state changes can enqueue while holding a lock without ever
    waiting on the network, and every connection sees messages in order."""

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        # Bounded: a browser that stops reading is dropped instead of filling memory.
        self._queue: asyncio.Queue[tuple[str, object]] = asyncio.Queue(maxsize=QUEUE_LIMIT)
        self._writer = asyncio.create_task(self._drain())

    def enqueue(self, message: dict) -> None:
        self._put(("send", message))

    def close(self, code: int) -> None:
        self._put(("close", code))

    def _put(self, item: tuple[str, object]) -> None:
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull:
            self._writer.cancel()
            self._closing = asyncio.create_task(self._abort())

    async def _abort(self) -> None:
        try:
            await self.ws.close(code=1013)
        except Exception:
            pass  # already gone

    async def _drain(self) -> None:
        try:
            while True:
                kind, payload = await self._queue.get()
                if kind == "send":
                    await self.ws.send_json(payload)
                else:
                    await self.ws.close(code=payload)  # type: ignore[arg-type]
                    return
        except Exception:
            return  # socket already gone; the receive loop notices and cleans up

    def stop(self) -> None:
        self._writer.cancel()


class Hub:
    """Registry of live sockets per run and participant. Memory only."""

    def __init__(self) -> None:
        self._conns: dict[UUID, dict[UUID, set[Connection]]] = {}

    def add(self, session_id: UUID, participant_id: UUID, conn: Connection) -> None:
        self._conns.setdefault(session_id, {}).setdefault(participant_id, set()).add(conn)

    def remove(
        self, session_id: UUID, participant_id: UUID, conn: Connection
    ) -> tuple[bool, bool]:
        """Returns (was_registered, was_last_socket_for_participant)."""
        conns = self._conns.get(session_id, {}).get(participant_id)
        if not conns or conn not in conns:
            return False, False
        conns.discard(conn)
        if not conns:
            del self._conns[session_id][participant_id]
            if not self._conns[session_id]:
                del self._conns[session_id]
            return True, True
        return True, False

    def sockets(self, session_id: UUID, participant_id: UUID) -> int:
        return len(self._conns.get(session_id, {}).get(participant_id, ()))

    def total(self) -> int:
        return sum(len(c) for by_seat in self._conns.values() for c in by_seat.values())

    def connected(self, session_id: UUID) -> set[UUID]:
        return set(self._conns.get(session_id, {}))

    def send(self, session_id: UUID, participant_id: UUID, message: dict) -> None:
        for conn in self._conns.get(session_id, {}).get(participant_id, ()):
            conn.enqueue(message)

    def broadcast(self, session_id: UUID, message: dict) -> None:
        for conns in self._conns.get(session_id, {}).values():
            for conn in conns:
                conn.enqueue(message)

    def drop_participant(self, session_id: UUID, participant_id: UUID, code: int) -> None:
        """Unregister and close every socket of a participant whose seat is gone."""
        for conn in self._conns.get(session_id, {}).pop(participant_id, set()):
            conn.close(code)
