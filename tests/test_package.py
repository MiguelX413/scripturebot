import pickle
import runpy
import tempfile
import unittest
from importlib.metadata import distribution
from pathlib import Path
from unittest.mock import patch

from telegram.ext import ExtBot, PicklePersistence

from scripturebot.analytics import ANALYTICS_FILE
from scripturebot.services.local_bible import OFFLINE_BIBLES_PATH
from scripturebot.state import PERSISTENCE_FILE, SearchState


class PackageTests(unittest.TestCase):
    def test_runtime_files_stay_in_launch_directory(self):
        self.assertEqual(Path.cwd() / "scripturebot-state.pkl", PERSISTENCE_FILE)
        self.assertEqual(Path.cwd() / "scripturebot-analytics.json", ANALYTICS_FILE)
        self.assertEqual(Path.cwd() / "offline", OFFLINE_BIBLES_PATH)

    def test_console_script_points_to_packaged_main(self):
        command = next(
            entry
            for entry in distribution("scripturebot").entry_points
            if entry.group == "console_scripts" and entry.name == "scripturebot"
        )
        from scripturebot.bot import main

        self.assertIs(main, command.load())

    def test_module_entry_point_calls_main(self):
        with (
            patch("scripturebot.bot.main", return_value=0) as main,
            self.assertRaises(SystemExit) as result,
        ):
            runpy.run_module("scripturebot", run_name="__main__")
        self.assertEqual(0, result.exception.code)
        main.assert_called_once_with()


class PersistenceCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_search_state_loads_through_ptb(self):
        data = {
            "user_data": {123: {"last_search": SearchState("hope", 5)}},
            "chat_data": {},
            "conversations": {},
        }
        legacy = pickle.dumps(data, protocol=0).replace(
            b"cscripturebot.state\nSearchState\n", b"cstate\nSearchState\n"
        )
        self.assertIn(b"cstate\nSearchState\n", legacy)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scripturebot-state.pkl"
            path.write_bytes(legacy)
            persistence = PicklePersistence(filepath=path)
            persistence.set_bot(ExtBot("123:test-token"))
            loaded = await persistence.get_user_data()

        self.assertEqual(SearchState("hope", 5), loaded[123]["last_search"])
