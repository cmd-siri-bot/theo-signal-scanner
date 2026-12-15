import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from scanner import config


def mentions_ai(text):
    return any(p.search(text) for p in config.AI_PATTERNS)


class ConfigTest(unittest.TestCase):
    def test_weights_add_up_to_100(self):
        self.assertEqual(sum(config.ACCOUNT_WEIGHTS.values()), 100)
        self.assertEqual(sum(config.PERSON_WEIGHTS.values()), 100)

    def test_point_tables_fit_their_weights(self):
        self.assertEqual(max(config.LOCATION_POINTS.values()), config.ACCOUNT_WEIGHTS["location"])
        self.assertEqual(max(config.CATEGORY_POINTS.values()), config.PERSON_WEIGHTS["subfield"])
        self.assertEqual(max(config.ROLE_POINTS.values()), config.PERSON_WEIGHTS["decision_role"])

    def test_windows(self):
        w = config.Windows(date(2026, 12, 15))
        self.assertEqual(w.market_start, date(2025, 12, 15))
        self.assertEqual(w.grants_start, date(2025, 6, 15))
        self.assertEqual(w.active_start, date(2026, 6, 15))
        self.assertEqual(w.why_now_start, date(2026, 10, 16))

    def test_months_before_clamps_to_short_months(self):
        self.assertEqual(config.months_before(date(2026, 8, 31), 6), date(2026, 2, 28))
        self.assertEqual(config.months_before(date(2026, 1, 31), 1), date(2025, 12, 31))

    def test_pilot_names_are_in_targets(self):
        text = (config.DATA_DIR / "targets.csv").read_text(encoding="utf-8")
        for name in config.PILOT_INSTITUTIONS:
            self.assertIn(f"\n{name},", text)

    def test_ai_terms(self):
        for text in ["We use AI tools", "formalized in Lean 4", "a Machine-Learning approach", "in mathlib", "verified in Lean.", "found with GPT-6",
                     "neural quantum states", "an LLM-based prover"]:
            self.assertTrue(mentions_ai(text), text)
        for text in ["a lean argument", "Boolean lattices", "ai = bi", "Lin-Lunin-Maldacena (LLM) geometry", "we lean on duality",
                     "a bound due to OpenAI"]:
            self.assertFalse(mentions_ai(text), text)

    def test_settings_load_and_hide_secrets(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {}, clear=True):
            path = Path(folder) / ".env"
            path.write_text("OPENALEX_API_KEY=secret-one\nCLAUDE_MODEL=some-model\n", encoding="utf-8")
            settings = config.load_settings(path)
        self.assertEqual(settings.openalex_api_key, "secret-one")
        self.assertEqual(settings.claude_model, "some-model")
        self.assertNotIn("secret-one", repr(settings))


if __name__ == "__main__":
    unittest.main()
