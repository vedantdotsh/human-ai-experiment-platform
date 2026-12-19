import csv
import io
import unittest
from codecs import BOM_UTF8
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from psycopg import AsyncConnection, AsyncServerCursor

from app.admin.auth import AdminAuth
from app.admin.export import router

CREATED = datetime.fromisoformat("2026-12-03T19:00:00.123456+01:00")
STARTED = datetime.fromisoformat("2026-12-03T18:00:01.123456Z")
COMPLETED = datetime.fromisoformat("2026-12-03T18:00:10.123456Z")
ROOM_ID = UUID(int=1)
RUN_ID = UUID(int=2)


class ExportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(router)
        app.state.admin_auth = AdminAuth("password")
        token = app.state.admin_auth.login("password")["token"]
        self.client = AsyncClient(
            transport=ASGITransport(app), base_url="http://test",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.addAsyncCleanup(self.client.aclose)

        app.state.pool = self.pool = MagicMock()
        self.conn = MagicMock(spec=AsyncConnection)
        self.pool.connection.return_value.__aenter__.return_value = self.conn
        self.conn.execute.return_value.fetchone = AsyncMock(return_value=None)
        self.cursor = MagicMock(spec=AsyncServerCursor)
        self.conn.cursor.return_value.__aenter__.return_value = self.cursor
        self.cursor.fetchmany.return_value = []

    async def test_default_events_csv(self):
        base = {
            "room_name": "=room", "room_code": "ABC123", "room_id": ROOM_ID,
            "run_id": RUN_ID, "status": "completed", "created_at": CREATED,
            "completed_at": COMPLETED, "humans": 1, "ai": 2, "chat_seconds": 5,
            "vote_seconds": 5, "winner_slot": 1, "decided_by": "vote1", "ts": STARTED,
            "actor_slot": None, "actor_role": None, "target_role": None,
        }
        self.cursor.fetchmany.side_effect = [
            [base | {
                "seq": 1, "event_type": "phase_change", "phase_seq": 1,
                "payload": {"phase": "discussion", "round": 1, "restart": True, "by": "admin"},
            }],
            [base | {
                "seq": 2, "event_type": "vote", "phase_seq": 2,
                "actor_slot": 1, "actor_role": "human", "target_role": "ai",
                "payload": {"voided_round": 1, "target_slot": 2},
            }],
            [base | {
                "seq": 3, "event_type": "phase_change", "phase_seq": 2,
                "payload": {"phase": "abandoned", "reason": "backend_restart"},
            }],
            [base | {
                "seq": 4 + index, "event_type": "message", "phase_seq": 1,
                "actor_slot": 2, "actor_role": "ai",
                "payload": {"round": 1, "text": text, "source": "scripted"},
            } for index, text in enumerate(['=ä,"hi"\r\nnext', '+1', '-1', '@1', '\t1', '\r1'])],
            [],
        ]
        response = await self.client.get("/api/admin/export.csv")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "text/csv; charset=utf-8")
        self.assertEqual(
            response.headers["content-disposition"], 'attachment; filename="all-rooms-events.csv"'
        )
        self.assertNotIn("content-length", response.headers)
        self.assertTrue(response.content.startswith(BOM_UTF8 + b"room_name,"))
        self.assertIn(b'"\'=\xc3\xa4,""hi""\r\nnext"', response.content)
        self.assertTrue(response.content.endswith(b"\r\n"))
        with io.StringIO(response.content.decode("utf-8-sig"), newline="") as body:
            header, *rows = csv.reader(body)
        self.assertEqual(header, (
            "room_name,room_code,room_id,run_id,run_status,run_created_at,run_completed_at,"
            "run_duration_seconds,humans,ai,chat_seconds,vote_seconds,winner,decided_by,seq,"
            "timestamp,seconds_since_run_created,event_type,phase,round,player,role,text,"
            "vote_target,vote_target_role,voided,source,details"
        ).split(","))
        self.assertEqual(rows[0], [
            "'=room", "ABC123", str(ROOM_ID), str(RUN_ID), "completed",
            "2026-12-03T18:00:00.123Z", "2026-12-03T18:00:10.123Z", "10.0", "1", "2", "5",
            "5", "Player A", "vote1", "1", "2026-12-03T18:00:01.123Z", "1.0", "phase_change",
            "discussion", "1", "", "", "", "", "", "", "", '{"restart":true,"by":"admin"}',
        ])
        self.assertEqual(rows[1][18:], [
            "voting", "1", "Player A", "human", "", "Player B", "ai", "true", "human", "{}",
        ])
        self.assertEqual(rows[2][18:], [
            "abandoned", "", "", "", "", "", "", "", "", '{"reason":"backend_restart"}',
        ])
        self.assertEqual([row[22] for row in rows[3:]], [
            '\'=ä,"hi"\r\nnext', "'+1", "'-1", "'@1", "'\t1", "'\r1",
        ])
        self.assertEqual(rows[3][25:], ["", "scripted", "{}"])
        self.assertEqual(self.cursor.fetchmany.await_count, 5)
        self.conn.cursor.return_value.__aexit__.assert_awaited_once()
        self.pool.connection.return_value.__aexit__.assert_awaited_once()

    async def test_room_runs_csv(self):
        self.conn.execute.return_value.fetchone.return_value = {"id": ROOM_ID}
        self.cursor.fetchmany.side_effect = [[{
            "room_name": "CON /\r\n手", "room_code": "ABC123", "room_id": ROOM_ID,
            "run_id": RUN_ID, "status": "completed", "created_at": CREATED,
            "started_at": STARTED, "completed_at": COMPLETED, "humans": 1, "ai": 2,
            "chat_seconds": 5, "vote_seconds": 5, "humans_joined": 1, "message_count": 5,
            "human_message_count": 2, "ai_message_count": 3, "round1_ballots": 2,
            "round2_ballots": 3, "voided_ballots": 1, "restarts": 2, "winner_slot": 3,
            "winner_role": "ai", "decided_by": "vote2", "round1_totals": {"3": 0, "1": 2},
            "round2_totals": {"3": 3},
        }], []]
        response = await self.client.get(f"/api/admin/rooms/{ROOM_ID}/export.csv?view=runs")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers["content-disposition"], f'attachment; filename="room-{ROOM_ID}-runs.csv"'
        )
        with io.StringIO(response.content.decode("utf-8-sig"), newline="") as body:
            header, row = csv.reader(body)
        self.assertEqual(header, (
            "room_name,room_code,room_id,run_id,status,created_at,started_at,completed_at,"
            "duration_seconds,humans,ai,chat_seconds,vote_seconds,humans_joined,message_count,"
            "human_message_count,ai_message_count,round1_ballots,round2_ballots,voided_ballots,"
            "restarts,winner,winner_role,decided_by,round1_totals,round2_totals"
        ).split(","))
        self.assertEqual(row, [
            "CON /\r\n手", "ABC123", str(ROOM_ID), str(RUN_ID), "completed", "2026-12-03T18:00:00.123Z",
            "2026-12-03T18:00:01.123Z", "2026-12-03T18:00:10.123Z", "9.0", "1", "2", "5", "5", "1",
            "5", "2", "3", "2", "3", "1", "2", "Player C", "ai", "vote2", '{"Player A":2,"Player C":0}',
            '{"Player C":3}',
        ])

    async def test_auth_validation_and_room_lookup(self):
        unauthorized = await self.client.get("/api/admin/export.csv", headers={"Authorization": ""})
        self.assertEqual(unauthorized.status_code, 401)
        invalid_view = await self.client.get("/api/admin/export.csv?view=wrong")
        self.assertEqual(invalid_view.status_code, 422)
        self.pool.connection.assert_not_called()

        path = f"/api/admin/rooms/{ROOM_ID}/export.csv"
        response = await self.client.get(path)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "room_not_found"})
        self.assertNotIn("content-disposition", response.headers)
        self.conn.cursor.assert_not_called()

        self.conn.execute.return_value.fetchone.return_value = {"id": ROOM_ID}
        response = await self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(BOM_UTF8))
        self.assertEqual(response.content.count(b"\r\n"), 1)
