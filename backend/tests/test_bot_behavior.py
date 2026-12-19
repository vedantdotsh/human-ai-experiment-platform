import random
import unittest

from app.ai.scripted import Persona, chat_moment, pick_line, word_budget
from app.ai.scheduling import chat_offsets, typing_delay, next_post_time
from app.ai.validation import clean_chat, normal
from app.session.config import BotSettings
from tests.sample_scripted import conversation


class BotBehaviorTests(unittest.TestCase):
    def test_length_distribution_over_complete_seeded_conversations(self):
        averages = []
        for length in ("short", "mixed", "long"):
            words = []
            for seed in range(60):
                lines = conversation(3, BotSettings(message_length=length), seed)
                words.extend(len(t.split()) for _, _, a, t in lines
                             if a != "Player A" and not t.lower().startswith(("hi", "hey", "hello")))
            averages.append(sum(words) / len(words))
            if length == "short":
                self.assertGreater(sum(n <= 5 for n in words) / len(words), .8)
            if length == "long":
                self.assertGreater(sum(n >= 7 for n in words) / len(words), .6)
        self.assertLess(averages[0], averages[1])
        self.assertLess(averages[1], averages[2])

    def test_two_round_samples_keep_spacing_uniqueness_and_deadlines(self):
        for seats in (3, 12, 20):
            for seed in range(30):
                bot = BotSettings(talkativeness="chatty", typos=True)
                lines = conversation(seats, bot, seed)
                generated = [(r, t, a, line) for r, t, a, line in lines
                             if a != "Player A" and (seats == 3 or a != f"Player {chr(64 + seats)}")]
                seen = set()
                last = -10
                for rnd, at, author, line in generated:
                    self.assertLess(at, 59.7)
                    self.assertGreaterEqual((rnd - 1) * 80 + at - last, 1.15 - 1e-8)
                    last = (rnd - 1) * 80 + at
                    if normal(line) not in ("hi", "hey", "hello"):
                        self.assertNotIn(normal(line), seen)
                    seen.add(normal(line))
                    self.assertEqual(clean_chat(line, [])[1], "ok")

    def test_seeded_runs_are_unique_short_and_start_with_greetings(self):
        lengths = []
        for seed in range(100):
            rng = random.Random(seed)
            messages, used = [], set()
            for turn in range(30):
                own = ["Player A", "Player B"][turn % 2]
                persona = Persona("dry" if turn % 2 else "reserved", 1, "Player C")
                moment = chat_moment(messages, own, 1, turn / 30, rng)
                budget = word_budget(BotSettings(), moment, rng)
                line = pick_line(messages, own, persona, BotSettings(), moment, budget, used, rng)
                if line is None:
                    continue
                if turn < 2:
                    self.assertRegex(line, r"^(hi|hey|hello|hiya|heya|yo)")
                self.assertEqual(clean_chat(line, [m[1] for m in messages], budget)[1], "ok")
                if turn >= 2:
                    self.assertNotIn(normal(line), {normal(t) for _, t in messages})
                lengths.append(len(line.split()))
                messages.append((own, line))
        self.assertGreater(sum(n <= 5 for n in lengths) / len(lengths), .8)

    def test_long_setting_and_personas_have_effect(self):
        samples = {}
        for voice in ("reserved", "dry", "warm", "impatient"):
            lines = []
            rng = random.Random(17)
            for _ in range(100):
                bot = BotSettings(message_length="long", tone="polite")
                line = pick_line([("Player C", "not sure yet")], "Player A",
                                 Persona(voice, 1, "Player C"), bot, "reaction", 18, set(), rng)
                self.assertTrue(line[0].isupper())
                lines.append(line)
            self.assertGreater(sum(len(t.split()) >= 7 for t in lines) / len(lines), .7)
            samples[voice] = set(lines)
        self.assertEqual(len({frozenset(lines) for lines in samples.values()}), 4)

    def test_gate_blocks_assistant_language_identity_and_late_greetings(self):
        for line in ["Great point, thank you", "As a human I agree", "there are two bots",
                     "I am not a robot", "my programming says yes", "How is everyone doing?",
                     "On the one hand I agree", "fair; maybe", "sure\u2014why not"]:
            self.assertIsNone(clean_chat(line, [])[0], line)
        self.assertIsNone(clean_chat("hello", [], allow_greeting=False)[0])
        self.assertIsNone(clean_chat("i think that sounds fine", [], 4)[0])
        self.assertEqual(clean_chat("fair enough", [], 4), ("fair enough", "ok"))

    def test_schedule_scales_and_respects_spacing_and_deadlines(self):
        counts = {}
        for talk in ("quiet", "normal", "chatty"):
            for seats in (3, 12):
                total = 0
                for seed in range(100):
                    bot = BotSettings(talkativeness=talk)
                    offsets = chat_offsets(60, seats, bot, 1, random.Random(seed))
                    self.assertTrue(all(1.2 <= n < 58 for n in offsets))
                    self.assertEqual(offsets, sorted(offsets))
                    total += len(offsets)
                counts[talk, seats] = total
        self.assertLess(counts["quiet", 3], counts["normal", 3])
        self.assertLess(counts["normal", 3], counts["chatty", 3])
        self.assertLess(counts["normal", 12], counts["normal", 3])
        self.assertGreaterEqual(next_post_time(10, 9.9) - 9.9, 1.1)
        self.assertGreater(typing_delay("a longer line that takes time", "slow", random.Random(1)),
                           typing_delay("ok", "fast", random.Random(1)))
        self.assertEqual(chat_offsets(1, 3, BotSettings(), 1, random.Random(1)), [])
