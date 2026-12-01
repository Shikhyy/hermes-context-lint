"""Credential detection: real-looking tokens are found, documentation placeholders are not, and no text leaks."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from context_lint import secrets
from context_lint.secrets import is_placeholder, secret_lines


# Fake credentials are assembled at run time so that no token-shaped string sits in the source files.
def fake_openai():
    return "sk-" + "proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"


def fake_github():
    return "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


def fake_aws():
    return "AK" + "IA" + "Z7Q2WXHDV3K4JT6P"


def fake_slack():
    return "xo" + "xb-" + "123456789012-" + "AbCdEfGhIjKlMnOpQrStUv"


class TestDetection(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(secrets, "_core_redact", None)  # the built-in patterns (outside Hermes)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_real_looking_credentials_are_found(self):
        lines = {
            "openai": f"OPENAI_API_KEY={fake_openai()}",
            "github": f"token: {fake_github()}",
            "aws": f"AWS_ACCESS_KEY_ID={fake_aws()}",
            "slack": f"SLACK_BOT_TOKEN={fake_slack()}",
            "password": "DB_PASSWORD=Sup3rS3cretValue!",
            "private key": "-----BEGIN RSA PRIVATE KEY-----",
        }
        for label, line in lines.items():
            with self.subTest(label=label):
                self.assertEqual(secret_lines(line), [1])

    def test_documentation_placeholders_are_ignored(self):
        benign = [
            "Set `OPENAI_API_KEY` in `~/.hermes/.env` before running.",
            "export OPENAI_API_KEY=sk-... # your key",
            "password: <your-password>",
            "API_KEY=your_api_key_here",
            "GITHUB_TOKEN=${GITHUB_TOKEN}",
            "The token budget is 20,000 characters.",
            "Run `scripts/run_tests.sh tests/gateway/ -q` to test.",
            "AWS_ACCESS_KEY_ID=" + "AKIA" + "IOSFODNN7EXAMPLE",
        ]
        for line in benign:
            with self.subTest(line=line):
                self.assertEqual(secret_lines(line), [])

    def test_a_placeholder_word_does_not_hide_a_real_token_on_the_same_line(self):
        self.assertEqual(secret_lines(f"Example: OPENAI_API_KEY={fake_openai()}"), [1])
        self.assertFalse(is_placeholder(f"your key: {fake_github()}"))
        self.assertTrue(is_placeholder("API_KEY=your-api-key-for-the-service-12345678"))

    def test_returns_only_line_numbers(self):
        text = "# Project\n\nUse tests.\n\nOPENAI_API_KEY=" + fake_openai() + "\nmore text\nDB_PASSWORD=Sup3rS3cretValue!\n"
        found = secret_lines(text)
        self.assertEqual(found, [5, 7])
        self.assertTrue(all(isinstance(n, int) for n in found))

    def test_very_long_lines_are_capped(self):
        self.assertEqual(secret_lines("x" * 100_000 + " " + fake_openai()), [])  # the secret is past the cap


class TestCoreRedactor(unittest.TestCase):
    def test_uses_the_core_redactor_with_force_so_it_works_when_redaction_is_off(self):
        seen = []

        def fake_core(text, **kwargs):
            seen.append(kwargs)
            return "***" if "HIDDEN" in text else text

        with mock.patch.object(secrets, "_core_redact", fake_core):
            self.assertEqual(secret_lines("fine\nthis has HIDDEN stuff\nfine"), [2])
        self.assertTrue(seen and all(kwargs.get("force") is True for kwargs in seen))

    def test_a_failing_core_redactor_falls_back_to_the_built_in_patterns(self):
        def broken(text, **kwargs):
            raise RuntimeError("boom")

        with mock.patch.object(secrets, "_core_redact", broken):
            self.assertEqual(secret_lines(f"OPENAI_API_KEY={fake_openai()}"), [1])


if __name__ == "__main__":
    unittest.main()
