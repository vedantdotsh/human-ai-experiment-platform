import unittest

from app.session.config import BotSettings, ConfigError, check_room_settings


class RoomSettingsTests(unittest.TestCase):
    def test_bot_defaults_and_partial_settings(self):
        self.assertEqual(BotSettings.from_dict({}), BotSettings())
        self.assertEqual(BotSettings.from_dict({"tone": "polite"}).tone, "polite")
        self.assertEqual(BotSettings.from_dict({"tone": "polite"}).talkativeness, "normal")

    def test_bot_settings_reject_invalid_values(self):
        for raw in [None, [], {"tone": "friendly"}, {"typos": 1}, {"extra": True},
                    {"custom_instruction": "x" * 301}, {"custom_instruction": "\u0000"},
                    {"reply_speed": None}, {"stance": []}]:
            with self.subTest(raw=raw), self.assertRaises(ConfigError):
                BotSettings.from_dict(raw)
        with self.assertRaises(ConfigError):
            BotSettings(tone="wrong")

    def test_allowed_bounds_and_mixes(self):
        for values in [(1, 2, 5, 5), (3, 0, 600, 300), (10, 10, 60, 20), (10, 0, 60, 20)]:
            with self.subTest(values=values):
                check_room_settings(*values)

    def test_rejects_out_of_range_settings(self):
        for values in [
            (0, 3, 60, 20), (11, 0, 60, 20), (3, -1, 60, 20), (1, 11, 60, 20),
            (1, 1, 60, 20), (2, 0, 60, 20), (1, 2, 4, 20), (1, 2, 601, 20),
            (1, 2, 60, 4), (1, 2, 60, 301),
        ]:
            with self.subTest(values=values), self.assertRaises(ConfigError):
                check_room_settings(*values)

    def test_rejects_boolean_and_non_integer_values(self):
        for index in range(4):
            for value in [True, False, 3.0, "3", None]:
                values = [3, 0, 60, 20]
                values[index] = value
                with self.subTest(index=index, value=value), self.assertRaises(ConfigError):
                    check_room_settings(*values)
