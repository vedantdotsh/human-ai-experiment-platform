"""Limits that matter once strangers can reach the app."""
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.admin.auth import AdminAuth
from app.ai import prompts
from app.ratelimit import Limiter, client_key
from app.rooms.store import valid_code


class LimiterTests(unittest.TestCase):
    def test_window_and_key_bound(self):
        now = [0.0]
        with patch("app.ratelimit.time.monotonic", side_effect=lambda: now[0]):
            limiter = Limiter(2, 10, max_keys=3)
            self.assertTrue(limiter.allow("a"))
            self.assertTrue(limiter.allow("a"))
            self.assertFalse(limiter.allow("a"))
            self.assertTrue(limiter.allow("b"))
            now[0] = 11
            self.assertTrue(limiter.allow("a"))
            for key in "cdefgh":
                limiter.allow(key)
            self.assertLessEqual(len(limiter._events), 3)

    def test_client_key_uses_only_the_cloudflare_header(self):
        self.assertEqual(client_key({"cf-connecting-ip": "1.2.3.4", "x-forwarded-for": "9.9.9.9"}), "1.2.3.4")
        self.assertEqual(client_key({"x-forwarded-for": "9.9.9.9"}), "local")


class LoginTests(unittest.TestCase):
    def test_a_strangers_wrong_guesses_do_not_lock_out_the_owner(self):
        auth = AdminAuth("right")
        for _ in range(5):
            with self.assertRaises(HTTPException) as caught:
                auth.login("wrong", "stranger")
            self.assertEqual(caught.exception.status_code, 401)
        with self.assertRaises(HTTPException) as caught:
            auth.login("right", "stranger")
        self.assertEqual(caught.exception.status_code, 429)
        self.assertIn("token", auth.login("right", "owner"))

    def test_guessing_from_many_addresses_is_still_capped(self):
        auth = AdminAuth("right")
        for n in range(300):
            with self.assertRaises(HTTPException):
                auth.login("wrong", f"host-{n}")
        with self.assertRaises(HTTPException) as caught:
            auth.login("right", "owner")
        self.assertEqual(caught.exception.status_code, 429)


class InputTests(unittest.TestCase):
    def test_code_format_and_transcript_cap(self):
        self.assertTrue(valid_code(" abcd23 "))
        for bad in ("", "x", "ABCD2", "ABCD10", "ABCDEFG", "ABC DE"):
            self.assertFalse(valid_code(bad), bad)
        lines = prompts.transcript([("Player A", f"m{n}") for n in range(100)], "Player B")
        self.assertEqual(len(lines.splitlines()), prompts.TRANSCRIPT_LINES)
        self.assertTrue(lines.endswith("m99"))


if __name__ == "__main__":
    unittest.main()
