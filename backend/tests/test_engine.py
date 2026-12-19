import asyncio
import json
import time
import unittest
from contextlib import asynccontextmanager
from dataclasses import replace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from app.experiment.engine import Engine
from app.realtime.hub import Hub
from app.session.config import BotSettings, Config
from app.session.service import SeatService


CONFIG = Config(1, 2, 60, 20, 3, 8, 5, False, "test-model", 8)


class ClockEvent(asyncio.Event):
    def __init__(self):
        super().__init__()
        self.waits = asyncio.Queue()

    async def wait(self):
        self.waits.put_nowait(None)
        return await super().wait()


class EngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sid = uuid4()
        self.conn = Mock()
        self.cursor = AsyncMock()
        self.conn.execute = AsyncMock(return_value=self.cursor)
        self.committed = False

        @asynccontextmanager
        async def connection():
            yield self.conn

        @asynccontextmanager
        async def transaction():
            yield
            self.committed = True

        self.conn.transaction = transaction
        self.pool = Mock(connection=connection)
        self.seats = SeatService(self.pool, CONFIG)
        self.seats._configs[self.sid] = replace(CONFIG, humans=10, ai=10, chat_seconds=90)
        self.hub = Mock(spec=Hub)
        self.hub.connected.return_value = {uuid4(), uuid4()}
        self.engine = Engine(self.pool, self.seats, self.hub)

    async def test_restart_commits_before_broadcast_and_refreshes_every_participant(self):
        self.cursor.fetchone.return_value = {"status": "running", "phase_seq": 4}
        self.engine._snapshot = AsyncMock(return_value={"type": "session.snapshot"})

        def broadcast(sid, message):
            self.assertTrue(self.committed)
            self.assertTrue(self.seats.session_lock(sid).locked())
            self.assertEqual(message["type"], "phase.changed")
            self.assertEqual(message["phase_seq"], 3)
            self.assertTrue(message["restart"])

        self.hub.broadcast.side_effect = broadcast
        with patch("app.experiment.engine.append_event", new_callable=AsyncMock) as append:
            self.assertTrue(await self.engine.admin_restart_round(self.sid))
        payload = append.call_args.kwargs["payload"]
        self.assertTrue(payload["restart"])
        self.assertEqual(payload["by"], "admin")
        self.assertEqual(payload["round"], 2)
        self.assertEqual(self.hub.send.call_count, 2)
        target, deadline = self.engine._runtime(self.sid).pending_jump
        self.assertEqual(target, 3)
        self.assertAlmostEqual(deadline - time.time(), 90, delta=1)

    async def test_admin_controls_reject_non_running_runs(self):
        for row in [None, {"status": "waiting"}, {"status": "completed"}, {"status": "abandoned"}]:
            self.cursor.fetchone.return_value = row
            self.assertFalse(await self.engine.admin_end_phase(self.sid))
            self.assertFalse(await self.engine.admin_restart_round(self.sid))
        self.hub.broadcast.assert_not_called()

    async def test_end_phase_uses_vote_duration_and_records_admin(self):
        self.cursor.fetchone.return_value = {"status": "running", "phase_seq": 1}
        with patch("app.experiment.engine.append_event", new_callable=AsyncMock) as append:
            self.assertTrue(await self.engine.admin_end_phase(self.sid))
        self.assertEqual(append.call_args.kwargs["payload"]["ended_by"], "admin")
        target, deadline = self.engine._runtime(self.sid).pending_jump
        self.assertEqual(target, 2)
        self.assertAlmostEqual(deadline - time.time(), 20, delta=1)

    async def test_clock_honours_restart_without_skipping_discussion(self):
        runtime = self.engine._runtime(self.sid)
        runtime.early_close = ClockEvent()
        self.engine._enter_phase = AsyncMock(return_value=None)
        runner = asyncio.create_task(self.engine._run(self.sid, time.time() + 60))
        try:
            await asyncio.wait_for(runtime.early_close.waits.get(), 1)
            async with self.seats.session_lock(self.sid):
                runtime.pending_jump = (1, time.time() + 90)
                runtime.early_close.set()
            await asyncio.wait_for(runtime.early_close.waits.get(), 1)
            self.engine._enter_phase.assert_not_awaited()
            self.assertIsNone(runtime.pending_jump)
            async with self.seats.session_lock(self.sid):
                runtime.pending_jump = (5, None)
                runtime.early_close.set()
            await asyncio.wait_for(runner, 1)
            self.engine._enter_phase.assert_not_awaited()
        finally:
            runner.cancel()
            await asyncio.gather(runner, return_exceptions=True)

    async def test_all_voted_signal_survives_pending_admin_jump(self):
        runtime = self.engine._runtime(self.sid)
        runtime.pending_jump = (4, time.time() + 60)
        self.engine.early_close(self.sid)
        self.engine._enter_phase = AsyncMock(return_value=None)
        await asyncio.wait_for(self.engine._run(self.sid, time.time() + 60), 1)
        self.engine._enter_phase.assert_awaited_once_with(self.sid, 5)

    async def test_snapshot_lists_only_actual_seats_and_no_private_fields(self):
        self.seats._configs[self.sid] = replace(
            self.seats.config_for(self.sid), bot=BotSettings(custom_instruction="PRIVATE_SENTINEL")
        )
        row = {
            "phase": "discussion", "phase_seq": 1, "phase_deadline": None,
            "winner_slot": None, "config": self.seats.config_for(self.sid).snapshot(),
            "slot": 20, "claim_state": "claimed",
        }
        self.cursor.fetchone.return_value = row
        self.cursor.fetchall.return_value = []
        snapshot = await self.engine._snapshot(self.sid, uuid4())
        self.assertEqual(len(snapshot["players"]), 20)
        self.assertEqual(snapshot["players"][-1], "Player T")
        self.assertEqual(snapshot["vote_options"], snapshot["players"][:-1])
        self.assertFalse({"config", "humans", "ai", "role", "participants"} & snapshot.keys())
        self.assertNotIn("PRIVATE_SENTINEL", json.dumps(snapshot))
        self.assertNotIn("bot", snapshot)
        row.update(phase="waiting", phase_seq=0)
        snapshot = await self.engine._snapshot(self.sid, uuid4())
        for key in ["own_label", "players", "vote_options"]:
            self.assertIsNone(snapshot[key])
