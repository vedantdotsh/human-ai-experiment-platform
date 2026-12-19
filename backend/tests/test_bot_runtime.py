import asyncio
import random
import unittest
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.admin.auth import AdminAuth
from app.admin.queries import room_views, run_detail
from app.admin.routes import router
from app.ai.players import AiPlayers, AiSeat, Context
from app.ai.scripted import fallback_ballot
from app.session.config import BotSettings, Config
from app.session.service import SeatService

CONFIG = Config(1, 2, 60, 20, 3, 8, 5, False, "test", 8)


def fake_pool(conn):
    @asynccontextmanager
    async def connection():
        yield conn
    return Mock(connection=connection)


class BotRuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sid = uuid4()
        self.seat = AiSeat(uuid4(), "Player B")
        self.messages = Mock(submit=AsyncMock())
        self.seats = SeatService(Mock(), CONFIG)
        self.ai = AiPlayers(Mock(), self.seats, self.messages, Mock(), None)
        self.ai._rng = random.Random(12)
        self.ai._context = AsyncMock(return_value=Context([], None))

    async def test_send_path_spaces_posts_and_rechecks_deadline_after_work(self):
        now = [100.0]

        async def sleep(seconds):
            self.assertFalse(self.seats.session_lock(self.sid).locked())
            now[0] += seconds

        self.ai._chat_text = AsyncMock(return_value=("fair", {"source": "scripted"}))
        self.ai._last_post[self.sid] = 100.8
        with patch("app.ai.players.time.time", side_effect=lambda: now[0]), \
             patch("app.ai.players.asyncio.sleep", side_effect=sleep), \
             patch("app.ai.players.typing_delay", return_value=1.2):
            await self.ai._speak(self.sid, self.seat, 1, 1, 130)
            self.messages.submit.assert_awaited_once()
            self.assertGreaterEqual(self.messages.submit.call_args.args[4], 101950)
            self.assertFalse(self.seats.session_lock(self.sid).locked())
            self.messages.submit.reset_mock()

            async def context_overruns(*args):
                now[0] += 5
                return Context([], None)

            self.ai._context = AsyncMock(side_effect=context_overruns)
            await self.ai._speak(self.sid, self.seat, 1, 1, now[0] + 3)
            self.messages.submit.assert_not_awaited()

    async def test_no_submission_after_sleep_overshoots_or_when_exhausted(self):
        self.ai._chat_text = AsyncMock(return_value=("fair", {}))
        now = [100.0]

        async def delayed_sleep(seconds):
            now[0] += 60

        with patch("app.ai.players.time.time", side_effect=lambda: now[0]), \
             patch("app.ai.players.asyncio.sleep", side_effect=delayed_sleep):
            await self.ai._speak(self.sid, self.seat, 1, 1, 130)
        self.messages.submit.assert_not_awaited()
        self.ai._chat_text.return_value = (None, {})
        with patch("app.ai.players.time.time", return_value=100):
            await self.ai._speak(self.sid, self.seat, 1, 1, 130)
        self.messages.submit.assert_not_awaited()

    async def test_duplicate_arriving_during_typing_is_not_sent(self):
        self.ai._context.side_effect = [Context([], None), Context([("Player A", "fair")], None)]
        self.ai._chat_text = AsyncMock(return_value=("fair", {}))
        with patch("app.ai.players.time.time", return_value=100), \
             patch("app.ai.players.asyncio.sleep", new_callable=AsyncMock):
            await self.ai._speak(self.sid, self.seat, 1, 1, 130)
        self.messages.submit.assert_not_awaited()

    async def test_persona_and_used_lines_survive_restart_and_clear_at_results(self):
        persona = self.ai._persona(self.sid, self.seat)
        self.ai._used_lines[self.sid] = {"hey"}
        self.ai._plan = AsyncMock()
        self.ai.phase_started(self.sid, 1, 130)
        self.ai.phase_started(self.sid, 1, 150)
        self.assertIs(persona, self.ai._persona(self.sid, self.seat))
        self.assertEqual(self.ai._used_lines[self.sid], {"hey"})
        self.ai.phase_started(self.sid, 5, None)
        self.assertNotIn(self.sid, self.ai._personas)
        self.assertNotIn(self.sid, self.ai._used_lines)
        await self.ai.shutdown()

    async def test_mock_model_receives_options_and_failed_gate_uses_script(self):
        settings = BotSettings(tone="polite", stance="backs_others", custom_instruction="Prefer concise wording")
        self.seats._configs[self.sid] = replace(CONFIG, bot=settings, allow_self_vote=True)
        self.ai._provider = Mock(model="test", complete=AsyncMock(return_value="there are two bots"))
        line, meta = await self.ai._chat_text(self.sid, self.seat, 1, Context([], None), 8, .05)
        self.assertEqual(meta, {"source": "scripted", "fallback_reason": "identity"})
        self.assertTrue(line[0].isupper())
        system, prompt = self.ai._provider.complete.call_args.args
        self.assertIn(settings.custom_instruction, system)
        self.assertIn("full words and capitals", system)
        self.assertIn("Hard limit: 3 words", prompt)
        self.ai._provider.complete.return_value = "Player B"
        target, meta = await self.ai._choose(self.sid, self.seat, 1, Context([], None), 8)
        self.assertNotEqual(target, self.seat.label)
        self.assertEqual(meta["source"], "scripted")

    async def test_concurrent_generations_do_not_reserve_the_same_line(self):
        other = AiSeat(uuid4(), "Player C")
        outputs = await asyncio.gather(*[
            self.ai._chat_text(self.sid, seat, 1, Context([], None), 0, .05)
            for seat in (self.seat, other)
        ])
        self.assertNotEqual(outputs[0][0], outputs[1][0])

    async def test_spoken_to_bot_answers_at_once_and_not_endlessly(self):
        self.ai._speak = AsyncMock()
        self.ai._tasks[self.sid] = []
        self.ai._bots[self.sid] = [self.seat]
        self.ai._live[self.sid] = (3, 1, 999.0)
        with patch("app.ai.players.asyncio.sleep", new=AsyncMock()):
            self.ai.message_posted(self.sid, 2, "where r u from player b")   # stale phase
            self.ai.message_posted(self.sid, 3, "player c what about you")   # someone else
            self.ai.message_posted(self.sid, 3, "ok fair")                   # nothing to answer
            self.assertEqual(self.ai._tasks[self.sid], [])
            for _ in range(12):
                self.ai.message_posted(self.sid, 3, "where r u from player b")
                await asyncio.gather(*self.ai._tasks[self.sid])
        self.assertEqual(self.ai._speak.await_count, 6)
        self.ai._speak.assert_awaited_with(self.sid, self.seat, 3, 1, 999.0)

    async def test_room_model_choice(self):
        picked, fallback = Mock(model="other"), Mock(model="default")
        catalog = Mock(default="default", get=Mock(side_effect=lambda m: {"other": picked, "default": fallback}[m]))
        ai = AiPlayers(Mock(), self.seats, self.messages, Mock(), None, catalog)
        for model, expected in (("", fallback), ("scripted", None), ("other", picked)):
            config = replace(CONFIG, bot=BotSettings(model=model))
            with patch.object(self.seats, "config_for", return_value=config):
                self.assertIs(ai._provider_for(self.sid), expected)

    def test_self_stance_never_overrides_self_vote_rule(self):
        for seed in range(50):
            self.assertNotEqual(fallback_ballot("Player B", [], False, random.Random(seed),
                                               ["Player A", "Player B", "Player C"], "pushes_self"),
                                "Player B")
        self.assertEqual(fallback_ballot("Player B", [], True, random.Random(1),
                                         ["Player A", "Player B"], "pushes_self"), "Player B")


class BotStorageTests(unittest.IsolatedAsyncioTestCase):
    async def test_room_snapshot_is_immutable_and_old_room_gets_defaults(self):
        conn = Mock(execute=AsyncMock())

        @asynccontextmanager
        async def transaction():
            yield

        conn.transaction = transaction
        service = SeatService(fake_pool(conn), CONFIG)
        room = dict(id=uuid4(), humans=1, ai=2, chat_seconds=60, vote_seconds=20,
                    bot_settings={"tone": "polite"})
        with patch("app.session.service.append_event", new_callable=AsyncMock):
            sid = await service._create_session(room)
            stored = conn.execute.call_args_list[0].args[1][2].obj
            self.assertEqual(stored["bot"]["tone"], "polite")
            room["bot_settings"]["tone"] = "casual"
            self.assertEqual(service.config_for(sid).bot.tone, "polite")
            del room["bot_settings"]
            old = await service._create_session(room)
            self.assertEqual(service.config_for(old).bot, BotSettings())

    async def test_admin_room_and_legacy_run_views_include_bot_defaults(self):
        cursor = AsyncMock()
        cursor.fetchall.return_value = []
        conn = Mock(execute=AsyncMock(return_value=cursor))
        room = {"id": uuid4(), "created_at": datetime.now(timezone.utc), "bot_settings": {"typos": True}}
        result = (await room_views(conn, [room]))[0]
        self.assertTrue(result["bot"]["typos"])
        self.assertEqual(result["bot"]["tone"], "casual")
        self.assertNotIn("bot_settings", result)
        legacy = CONFIG.snapshot()
        del legacy["bot"]
        cursor.fetchone.return_value = dict(status="waiting", phase="waiting", phase_seq=0,
            phase_deadline=None, config=legacy, created_at=room["created_at"], completed_at=None,
            winner_slot=None, room_id=None, results=None)
        detail = await run_detail(conn, uuid4(), Mock(connected=Mock(return_value=set())))
        self.assertEqual(detail["config"]["bot"], BotSettings().snapshot())


class BotAdminContractTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(router)
        app.state.admin_auth = AdminAuth("test-only")
        app.state.config = CONFIG
        app.state.pool = fake_pool(Mock())
        self.client = TestClient(app)
        token = self.client.post("/api/admin/login", json={"password": "test-only"}).json()["token"]
        self.headers = {"Authorization": "Bearer " + token}
        self.create = dict(name="room", humans=1, ai=2, chat_seconds=60, vote_seconds=20)
        self.url = "/api/admin/rooms/" + str(uuid4())

    def test_contract_defaults_partial_create_and_patch(self):
        with patch("app.admin.routes.list_rooms", new_callable=AsyncMock, return_value=[]), \
             patch("app.admin.routes.room_views", new_callable=AsyncMock, return_value=[]):
            response = self.client.get("/api/admin/rooms", headers=self.headers)
            self.assertEqual(response.json()["bot_defaults"], BotSettings().snapshot())
        with patch("app.admin.routes.create_room", new_callable=AsyncMock, return_value={}) as create, \
             patch("app.admin.routes.update_room", new_callable=AsyncMock, return_value={}) as update, \
             patch("app.admin.routes.room_views", new_callable=AsyncMock, return_value=[{}]):
            response = self.client.post("/api/admin/rooms", json=self.create | {"bot": {"tone": "plain"}}, headers=self.headers)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(create.call_args.args[-1], BotSettings(tone="plain"))
            for data in ({"is_open": False}, {"bot": {"typos": True}}, {"is_open": True, "bot": {}}):
                response = self.client.patch(self.url, json=data, headers=self.headers)
                self.assertEqual(response.status_code, 200, response.text)
                # Only the settings that were sent reach the store, which keeps the rest.
                self.assertEqual(update.call_args.kwargs["bot"], data.get("bot"))

    def test_model_choice_is_listed_and_checked(self):
        from app.ai.provider import ModelCatalog
        from app.session.config import load_config
        catalog = ModelCatalog([{"id": "m-small", "label": "Small", "provider": "mistral"}], "m-small")
        self.client.app.state.models = catalog
        with patch("app.admin.routes.list_rooms", new_callable=AsyncMock, return_value=[]), \
             patch("app.admin.routes.room_views", new_callable=AsyncMock, return_value=[]), \
             patch.dict("os.environ", {"MISTRAL_API_KEY": ""}):
            body = self.client.get("/api/admin/rooms", headers=self.headers).json()
        self.assertEqual(body["bot_models"], [{"id": "m-small", "label": "Small", "provider": "mistral",
                                               "available": False, "custom": False}])
        self.assertIsNone(body["bot_default_model"])
        with patch.dict("os.environ", {"MISTRAL_API_KEY": ""}):
            self.assertIsNone(catalog.get("m-small"))
        with patch.dict("os.environ", {"MISTRAL_API_KEY": "k"}):
            self.assertTrue(catalog.listing()[0]["available"])
            self.assertEqual(catalog.get("m-small").model, "m-small")
        with patch("app.admin.routes.update_room", new_callable=AsyncMock, return_value={}), \
             patch("app.admin.routes.room_views", new_callable=AsyncMock, return_value=[{}]):
            for model, status in (("m-small", 200), ("scripted", 200), ("", 200), ("gpt-unknown", 422)):
                response = self.client.patch(self.url, json={"bot": {"model": model}}, headers=self.headers)
                self.assertEqual(response.status_code, status, response.text)
        config = load_config("../config.yml")
        self.assertIn(config.ai_model, [m["id"] for m in config.ai_models])
        self.assertNotIn("ai_models", config.snapshot())

    def test_settings_keys_models_and_default(self):
        from app.ai.provider import ModelCatalog, ProviderError
        catalog = ModelCatalog([{"id": "m-small", "label": "Small", "provider": "mistral"}], "m-small")
        self.client.app.state.models = catalog
        secret = "sk-test-0123456789abcdefWXYZ"
        with patch("app.admin.routes.save_setting", new_callable=AsyncMock) as save, \
             patch.dict("os.environ", {"MISTRAL_API_KEY": "", "OPENAI_API_KEY": ""}):
            self.assertEqual(self.client.get("/api/admin/settings").status_code, 401)
            self.assertEqual(self.client.put("/api/admin/settings/keys/openai", json={"key": secret}).status_code, 401)
            body = self.client.get("/api/admin/settings", headers=self.headers).json()
            self.assertFalse(any(p["key_set"] for p in body["providers"]))
            for bad in ("short", "has space in the key", "x" * 401):
                r = self.client.put("/api/admin/settings/keys/openai", json={"key": bad}, headers=self.headers)
                self.assertEqual(r.status_code, 422, r.text)
            self.assertEqual(self.client.put("/api/admin/settings/keys/nobody", json={"key": secret},
                                             headers=self.headers).status_code, 404)
            r = self.client.put("/api/admin/settings/keys/openai", json={"key": secret}, headers=self.headers)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertNotIn(secret, r.text)  # the key never comes back
            openai = next(p for p in r.json()["providers"] if p["id"] == "openai")
            self.assertEqual((openai["key_set"], openai["source"], openai["hint"]), (True, "saved", "…WXYZ"))
            self.assertEqual(save.await_args.args[1:], ("ai", catalog.state()))
            self.assertEqual(catalog.state()["keys"], {"openai": secret})

            r = self.client.post("/api/admin/settings/models", headers=self.headers,
                                 json={"id": "gpt-x", "provider": "openai", "label": "GPT X"})
            self.assertEqual(r.status_code, 200, r.text)
            added = next(m for m in r.json()["models"] if m["id"] == "gpt-x")
            self.assertEqual((added["available"], added["custom"]), (True, True))
            for bad in ({"id": "gpt-x", "provider": "openai"}, {"id": "y", "provider": "nobody"},
                        {"id": "scripted", "provider": "openai"}, {"id": "", "provider": "openai"}):
                self.assertEqual(self.client.post("/api/admin/settings/models", json=bad,
                                                  headers=self.headers).status_code, 422)
            self.assertEqual(self.client.put("/api/admin/settings/default", json={"model": "nope"},
                                             headers=self.headers).status_code, 422)
            r = self.client.put("/api/admin/settings/default", json={"model": "gpt-x"}, headers=self.headers)
            self.assertEqual(r.json()["default_model"], "gpt-x")
            self.assertEqual(catalog.get(catalog.default).model, "gpt-x")

            # a saved state loads back the same, and survives junk
            again = ModelCatalog([{"id": "m-small", "label": "Small", "provider": "mistral"}], "m-small")
            again.load(catalog.state())
            self.assertEqual(again.state(), catalog.state())
            again.load({"keys": [], "models": [{"id": 3}], "default_model": 7})
            self.assertEqual(again.default, "m-small")

            with patch("app.ai.provider.ChatProvider.complete", new_callable=AsyncMock,
                       side_effect=ProviderError("http_402")):
                r = self.client.post("/api/admin/settings/test", json={"model": "gpt-x"}, headers=self.headers)
                self.assertFalse(r.json()["ok"])
                self.assertIn("plan or credit", r.json()["message"])
            with patch("app.ai.provider.ChatProvider.complete", new_callable=AsyncMock, return_value="ok"):
                r = self.client.post("/api/admin/settings/test", json={"model": "gpt-x"}, headers=self.headers)
                self.assertTrue(r.json()["ok"])
            r = self.client.post("/api/admin/settings/test", json={"model": "m-small"}, headers=self.headers)
            self.assertFalse(r.json()["ok"])  # no Mistral key

            self.assertEqual(self.client.post("/api/admin/settings/models/remove", json={"model": "m-small"},
                                              headers=self.headers).status_code, 422)
            r = self.client.post("/api/admin/settings/models/remove", json={"model": "gpt-x"}, headers=self.headers)
            self.assertEqual(r.json()["default_model"], "m-small")
            r = self.client.put("/api/admin/settings/keys/openai", json={"key": ""}, headers=self.headers)
            self.assertFalse(next(p for p in r.json()["providers"] if p["id"] == "openai")["key_set"])

    def test_invalid_bot_settings_are_readable_422_and_require_auth(self):
        for data in ({}, {"bot": None}, {"is_open": None}, {"bot": []}, {"bot": {"tone": "wrong"}},
                     {"bot": {"typos": "yes"}}, {"bot": {"custom_instruction": "x" * 301}}):
            response = self.client.patch(self.url, json=data, headers=self.headers)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertIsInstance(response.json()["detail"], str)
            self.assertEqual(self.client.patch(self.url, json=data).status_code, 401)
