import random
import unittest

from app.ai.scripted import fallback_ballot
from app.ai.validation import clean_chat, parse_vote
from app.experiment.phases import LABELS


class VariableSeatAiTests(unittest.TestCase):
    def test_vote_parser_accepts_last_seat_and_rejects_multiple_targets(self):
        self.assertEqual(parse_vote("Player T", list(LABELS.values())), "Player T")
        self.assertIsNone(parse_vote("Player T", ["Player A", "Player B"]))
        self.assertIsNone(parse_vote("Player A or Player T", list(LABELS.values())))

    def test_chat_strips_last_players_prefix(self):
        self.assertEqual(clean_chat("Player T: sounds good to me", []), ("sounds good to me", "ok"))

    def test_fallback_uses_only_actual_seats_and_respects_self_vote(self):
        players = ["Player D", "Player T"]
        rng = random.Random(42)
        self.assertEqual(fallback_ballot("Player D", [], False, rng, players), "Player T")
        choices = {fallback_ballot("Player D", [], True, rng, players) for _ in range(50)}
        self.assertEqual(choices, set(players))
