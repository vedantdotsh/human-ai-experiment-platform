"""Regression tests for the bot review: things that made the bots easy to spot."""
import random
import re
import unittest
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from app.ai import prompts
from app.ai.scheduling import chat_offsets, typing_delay
from app.ai.scripted import (AGREE, BRUSHOFF, QUESTIONS, Persona, reply_chance, _mentions, _odd, _tone,
                             chat_moment, fallback_ballot, pick_line, word_budget)
from app.ai.validation import GREETING, clean_chat
from app.rooms.store import update_room
from app.session.config import BotSettings, ConfigError
from tests.sample_scripted import conversation

VOICES = ("reserved", "dry", "warm", "impatient")


def bot_lines(lines, seats):
    humans = {"Player A"} | ({f"Player {chr(64 + seats)}"} if seats > 3 else set())
    return [(r, at, a, t) for r, at, a, t in lines if a not in humans]


class GateTests(unittest.TestCase):
    def test_ordinary_lines_pass(self):
        for line in ["Player A I think", "maybe a i guess", "going with a i think",
                     "how are we deciding", "how is everyone voting", "so how do we pick"]:
            self.assertEqual(clean_chat(line, [])[1], "ok", line)
        for line in ["hey wait what about b", "yo what happened in vote 1"]:
            self.assertEqual(clean_chat(line, [], allow_greeting=False)[1], "ok", line)

    def test_identity_talk_and_check_ins_are_blocked(self):
        for line in ["feels artificial", "are you an npc", "sounds like a script",
                     "how are you", "hows everyone doing", "how is everybody?"]:
            self.assertIsNone(clean_chat(line, [])[0], line)

    def test_bare_greeting_may_repeat_but_not_back_to_back(self):
        self.assertEqual(clean_chat("hey", ["hey", "hi"])[1], "ok")
        self.assertEqual(clean_chat("hey", ["hi", "hey"])[1], "duplicate")
        self.assertEqual(clean_chat("hey all", ["hey all", "hi"])[1], "duplicate")
        self.assertEqual(clean_chat("fair", ["fair", "hi"])[1], "duplicate")


class LineTests(unittest.TestCase):
    def test_player_a_and_i_are_never_a_bare_letter(self):
        for tone in ("casual", "plain", "polite"):
            for letter in "AI":
                for voice in VOICES:
                    for seed in range(40):
                        line = pick_line([("Player C", "ok")], "Player B",
                                         Persona(voice, 1, "Player " + letter),
                                         BotSettings(tone=tone), "preference", 16, set(),
                                         random.Random(seed))
                        self.assertRegex(line, rf"(?i)player {letter}\b", line)

    def test_tones_are_consistent(self):
        self.assertEqual(_tone("im picking b so thats sorted", "plain"), "I'm picking b so that's sorted")
        self.assertEqual(_tone("lets pick", "polite"), "Let's pick")
        self.assertEqual(_tone("lol", "polite"), "Haha")
        self.assertEqual(_tone("b? maybe i guess", "polite"), "B? Maybe I guess")
        for tone in ("plain", "polite"):
            for voice in VOICES:
                for seed in range(60):
                    rng = random.Random(seed)
                    line = pick_line([("Player C", "ok")], "Player B", Persona(voice, 1, "Player D"),
                                     BotSettings(tone=tone, message_length="long"), "reaction",
                                     word_budget(BotSettings(message_length="long"), "reaction", rng),
                                     set(), rng)
                    self.assertNotRegex(line, r"\bi\b|\blet us\b|^[a-z]", line)

    def test_mid_length_lines_exist(self):
        sizes = [len(t.split()) for seed in range(60)
                 for _, _, _, t in bot_lines(conversation(3, BotSettings(message_length="mixed"), seed), 3)]
        self.assertGreater(sum(5 <= n <= 8 for n in sizes) / len(sizes), .1)

    def test_typos_skip_greetings_and_single_words(self):
        bot = BotSettings(typos=True, talkativeness="chatty")
        for seed in range(60):
            for _, _, _, text in bot_lines(conversation(3, bot, seed), 3):
                if len(text.split()) == 1:
                    self.assertIn(text, {t for t in [text] if clean_chat(t, [])[0]})
                    self.assertNotIn(text.lower(), ("hlelo", "dpeends", "aynway"))
                if text.lower().startswith(("hi", "he", "yo")) and len(text.split()) <= 2:
                    self.assertTrue(GREETING.fullmatch(text), text)

    def test_no_false_topic_or_player_pick_up(self):
        self.assertEqual(list(_mentions("picking a name with a coin, maybe i should")), [])
        self.assertEqual(list(_mentions("b seems fine, or player a")), ["Player B", "Player A"])
        for text in ("fair", "fair enough", "i had a plan for about three seconds there",
                     "time flew"):
            for seed in range(40):
                line = pick_line([("Player C", text)], "Player B", Persona("warm", 1, "Player C"),
                                 BotSettings(message_length="long"), "pickup", 16, set(),
                                 random.Random(seed))
                self.assertNotRegex(line, r"timer|listen", f"{text} -> {line}")


class MomentTests(unittest.TestCase):
    def moments(self, messages, own="Player B", rnd=1, progress=.4, n=300, **kw):
        return [chat_moment(messages, own, rnd, progress, random.Random(seed), **kw) for seed in range(n)]

    def test_no_greeting_roll_call(self):
        for seats in (8, 12):
            longest = []
            for seed in range(60):
                run = best = 0
                for r, _, _, text in conversation(seats, BotSettings(), seed):
                    run = run + 1 if r == 1 and GREETING.fullmatch(text) else 0
                    best = max(best, run)
                longest.append(best)
            self.assertLessEqual(max(longest), 6)
            self.assertLess(sum(n >= 5 for n in longest) / len(longest), .35)

    def test_who_is_real_gets_a_brush_off_never_an_answer(self):
        for probe in ("are you guys bots?", "ok you are definitely bots", "Player B are you a bot?"):
            messages = [("Player A", "hey"), ("Player C", "so"), ("Player A", probe)]
            found = set(self.moments(messages))
            self.assertNotIn("question", found)
            self.assertNotIn("addressed", found)
            self.assertIn("brushoff", found)
            for seed in range(80):
                rng = random.Random(seed)
                moment = chat_moment(messages, "Player B", 1, .4, rng)
                line = pick_line(messages, "Player B", Persona("warm", 1, "Player C"), BotSettings(),
                                 moment, 6, set(), rng)
                if line:
                    self.assertNotIn(line, AGREE, line)
                    self.assertNotIn(line, QUESTIONS, line)
        self.assertTrue(all(clean_chat(line, [])[0] for line in BRUSHOFF))

    def test_questions_are_real_current_and_for_the_right_player(self):
        said = [("Player A", "hey"), ("Player C", "sure why not")]
        self.assertNotIn("question", self.moments(said))
        said = [("Player A", "i would pick someone and see what happens next")]
        self.assertNotIn("question", self.moments(said))
        old = [("Player A", "who?")]
        self.assertNotIn("question", self.moments(old + [], rnd=2, round_start=1))
        self.assertIn("question", self.moments(old))
        to_c = [("Player A", "Player C, why should we vote for you?")]
        self.assertNotIn("question", self.moments(to_c))
        self.assertNotIn("addressed", self.moments(to_c))
        to_b = [("Player A", "Player B are you still there?")]
        self.assertEqual(set(self.moments(to_b)), {"smalltalk"})
        to_b = [("Player A", "Player B what do you make of all this?")]
        self.assertEqual(set(self.moments(to_b)), {"addressed"})
        line = pick_line(to_b, "Player B", Persona("dry", 1, "Player C"), BotSettings(),
                         "addressed", 6, set(), random.Random(1))
        self.assertNotIn(line, QUESTIONS)

    def test_small_talk_gets_a_real_answer(self):
        persona = Persona("dry", 1, "Player C", "leipzig")
        asked = [("Player A", "hey"), ("Player C", "where r u from player b")]
        self.assertEqual(set(self.moments(asked)), {"smalltalk"})
        for seed in range(30):
            used = set()
            line = pick_line(asked, "Player B", persona, BotSettings(), "smalltalk", 6, used,
                             random.Random(seed))
            self.assertIn("leipzig", line.lower(), line)
            self.assertEqual(clean_chat(line, [t for _, t in asked])[1], "ok", line)
            # answered once, the same line is not small talk for this bot again
            self.assertNotIn("smalltalk", self.moments(asked, used=used, n=40))
        ping = [("Player C", "hello player b?")]
        self.assertEqual(set(self.moments(ping)), {"smalltalk"})
        line = pick_line(ping, "Player B", persona, BotSettings(), "smalltalk", 6, set(),
                         random.Random(3))
        self.assertTrue(line and clean_chat(line, ["hello player b?"])[0], line)
        # asked to somebody else: not this bot's question
        self.assertNotIn("smalltalk", self.moments([("Player A", "where are you from player c")]))
        self.assertEqual(reply_chance("where r u from player b", "Player B", 3), 1.0)
        self.assertEqual(reply_chance("where r u from player c", "Player B", 3), 0.0)
        self.assertEqual(reply_chance("ok fair", "Player B", 1), 0.0)
        self.assertGreater(reply_chance("how are you all", "Player B", 1), .9)

    def test_gibberish_and_other_languages_get_no_smooth_agreement(self):
        for text in ("hallo zusammen, wer soll entscheiden?", "asdfghjkl zxcvbnm 12345",
                     "quoi?? personne ne repond"):
            self.assertTrue(_odd(text), text)
            for seed in range(60):
                line = pick_line([("Player A", text)], "Player B", Persona("warm", 1, "Player C"),
                                 BotSettings(), "reaction", 5, set(), random.Random(seed))
                self.assertNotIn(line, AGREE)
        for text in ("totally agree with that", "b seems fine to me", "so how do we pick",
                     "sounds reasonable", "im sticking with b"):
            self.assertFalse(_odd(text), text)

    def test_one_preference_per_round_and_vote_matches_chat(self):
        for seed in range(40):
            bot = BotSettings(talkativeness="chatty")
            for seats in (3, 8):
                lines = bot_lines(conversation(seats, bot, seed, chat=180), seats)
                named = [(r, a) for r, _, a, t in lines
                         if re.search(r"(?:picking|gets my vote|go with|going with|settled on|sticking with) (?:player )?[a-t]", t)]
                self.assertEqual(len(named), len(set(named)), [t for *_, t in lines])
        used, rng = set(), random.Random(3)
        persona = Persona("impatient", 1, "Player C")
        self.assertIsNotNone(pick_line([("Player A", "ok")], "Player B", persona, BotSettings(),
                                       "preference", 5, used, rng))
        self.assertNotIn("preference", self.moments([("Player A", "ok")], progress=.9, used=used))
        self.assertIn("preference", self.moments([("Player A", "ok")], rnd=2, progress=.9, used=used))
        line = pick_line([("Player A", "ok")], "Player B", persona, BotSettings(), "preference", 5,
                         used, rng, round_number=2)
        self.assertRegex(line, r"still|sticking|again|same as before")
        players = ["Player A", "Player B", "Player C"]
        for seed in range(30):
            self.assertEqual(fallback_ballot("Player B", ["Player A"] * 9, True, random.Random(seed),
                                             players, "neutral", "Player C", True), "Player C")


class ShortRoundTests(unittest.TestCase):
    def test_short_rounds_are_not_silent(self):
        for chat in (5, 8, 10):
            silent = 0
            for seed in range(100):
                lines = conversation(3, BotSettings(), seed, chat=chat, human=[[(1.0, "hey")], []])
                silent += not any(r == 1 for r, *_ in bot_lines(lines, 3))
            self.assertLess(silent, 15, f"{chat}s rounds: {silent} silent")
        for seed in range(50):
            offsets = chat_offsets(5, 3, BotSettings(), 1, random.Random(seed))
            self.assertTrue(offsets and offsets[0] < 4.3)
        self.assertLess(typing_delay("hey", "normal", random.Random(1), .4), 1.3)


class SettingsTests(unittest.IsolatedAsyncioTestCase):
    async def test_patch_merges_into_stored_settings(self):
        cursor = Mock(fetchone=AsyncMock(return_value={}))
        conn = Mock(execute=AsyncMock(return_value=cursor))
        await update_room(conn, uuid4(), bot={"typos": True})
        sql, params = conn.execute.call_args.args
        self.assertIn("||", sql)
        self.assertEqual(params[1].obj, {"typos": True})

    def test_instruction_line_ends_and_prompt(self):
        self.assertEqual(BotSettings.from_dict({"custom_instruction": "a\r\nb"}).custom_instruction, "a\nb")
        with self.assertRaises(ConfigError):
            BotSettings(custom_instruction="a\x7fb")
        self.assertEqual(prompts.room_instruction(" \n "), "")
        self.assertNotIn("Room instruction", prompts.SYSTEM)
        self.assertIn("<room_note>be brief now</room_note>", prompts.room_instruction("be brief\nnow"))


if __name__ == "__main__":
    unittest.main()
