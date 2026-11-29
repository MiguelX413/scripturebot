import json
import tempfile
import unittest
from pathlib import Path

from scripturebot.analytics import LocalAnalytics


class LocalAnalyticsTests(unittest.TestCase):
    def test_hashed_mode_records_per_user_without_storing_raw_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scripturebot.analytics.json"
            analytics = LocalAnalytics(path, user_id_mode="hashed", hash_key="key")

            analytics.record_command(123456789, "get")
            analytics.record_passage(123456789, "get", "success", ("NIV",))
            analytics.record_passage(987654321, "inline", "no_results")

            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotIn("123456789", path.read_text(encoding="utf-8"))
            self.assertNotIn("987654321", path.read_text(encoding="utf-8"))
            self.assertEqual(2, len(payload["users"]))
            identifier = analytics.user_identifier(123456789)
            self.assertEqual(64, len(identifier))
            self.assertEqual(
                1, payload["users"][identifier]["counters"]["passage_success"]
            )
            self.assertEqual(1, payload["users"][identifier]["versions"]["NIV"])

            reloaded = LocalAnalytics(path, user_id_mode="hashed", hash_key="key")
            self.assertIn("Passage requests: 2", reloaded.format_report())
            self.assertIn("Passage requests: 1", reloaded.format_user_report(123456789))

    def test_raw_mode_stores_telegram_user_ids_directly(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scripturebot.analytics.json"
            analytics = LocalAnalytics(path, user_id_mode="raw")

            analytics.record_search(123456789, "success")

            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("123456789", payload["users"])
            self.assertIn("123456789", analytics.format_report())

    def test_hashed_mode_requires_a_key(self):
        with self.assertRaisesRegex(ValueError, "hash key"):
            LocalAnalytics(user_id_mode="hashed")

    def test_unknown_user_report_is_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            analytics = LocalAnalytics(
                Path(directory) / "scripturebot.analytics.json",
                user_id_mode="hashed",
                hash_key="key",
            )

            self.assertEqual(
                "No analytics are available for that user.",
                analytics.format_user_report(123),
            )


if __name__ == "__main__":
    unittest.main()
