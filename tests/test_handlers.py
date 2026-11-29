import unittest
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, patch

from telegram import InputTextMessageContent

from scripturebot.analytics import ANALYTICS_KEY, LocalAnalytics
from scripturebot.handlers import (
    MAX_PASSAGE_RESPONSE_MESSAGES,
    REQUEST_THROTTLE_MIN_INTERVAL_SECONDS,
    REQUEST_THROTTLE_WINDOW_SECONDS,
    build_inline_result_id,
    build_inline_unavailable_result,
    build_input_message_content,
    count_passage_result_messages,
    enforce_request_throttle,
    fetch_passage,
    fetch_version_group,
    get_request_throttle_retry_after,
    record_request_timestamp,
    reply_with_passage_result,
    stats_command,
    tracked_command_name,
)
from scripturebot.services.http import PASSAGE_CLIENTS_KEY
from scripturebot.state import EMPTY
from scripturebot.versions import VersionProvider


class HandlerGuardrailTests(unittest.TestCase):
    def test_inline_unknown_version_explains_which_version_is_unavailable(self):
        result = build_inline_unavailable_result("Matthew", "Matthew 1", ("TR",))

        self.assertEqual("Unavailable version: TR", result.title)
        self.assertEqual("TR isn't an available version.", result.description)
        self.assertEqual(result.description, result.input_message_content.message_text)

    def test_inline_unavailable_result_inserts_an_error(self):
        result = build_inline_unavailable_result(
            "Genesis 51:1", "Genesis 51:1", ("NIV",)
        )

        self.assertEqual("Genesis 51:1 unavailable in NIV", result.title)
        self.assertEqual("Genesis 51:1 is not available in NIV.", result.description)
        assert isinstance(result.input_message_content, InputTextMessageContent)
        self.assertEqual(
            "Genesis 51:1 is not available in NIV.",
            result.input_message_content.message_text,
        )

    def test_analytics_tracks_only_known_command_names_without_arguments(self):
        self.assertEqual("get", tracked_command_name("/get John 3:16 NIV"))
        self.assertEqual("stats", tracked_command_name("/stats@scripturebot 123"))
        self.assertIsNone(tracked_command_name("/unknown private text"))
        self.assertIsNone(tracked_command_name("John 3:16"))

    def test_inline_result_id_is_valid_for_multiple_translations(self):
        source_ids = [
            "Genesis 1:1-10/SP",
            "Genesis 1:1-10/SPSQ",
            "Genesis.1.1-Genesis.1.10/WLC",
        ]
        self.assertGreater(len("&".join(source_ids).encode("utf-8")), 64)

        result_id = build_inline_result_id(source_ids)

        self.assertEqual(64, len(result_id.encode("utf-8")))
        self.assertEqual(result_id, build_inline_result_id(source_ids))
        self.assertNotEqual(result_id, build_inline_result_id(source_ids[::-1]))

    def test_inline_result_id_handles_unicode_source_ids(self):
        result_id = build_inline_result_id(["quran/1:1-3/ṢI", "בראשית א/WLC"])

        self.assertEqual(64, len(result_id.encode("utf-8")))

    def test_inline_input_embeds_multiple_translations_separately(self):
        content = build_input_message_content(
            [
                ("John 3:16 NIV\n\nFirst translation.", "https://niv"),
                ("John 3:16 NRSVue\n\nSecond translation.", "https://nrsvue"),
            ]
        )

        self.assertEqual(
            "John 3:16 NIV\nFirst translation.\nJohn 3:16 NRSVue\nSecond translation.",
            content.message_text,
        )
        assert content.entities is not None
        self.assertEqual("https://niv", content.entities[1].url)
        self.assertEqual("https://nrsvue", content.entities[4].url)

    def test_count_passage_result_messages_counts_split_messages(self):
        paragraph = "x" * 3000
        count = count_passage_result_messages(
            [("John 3:16 NIV\n\n" + paragraph + "\n\n" + paragraph, None)]
        )
        self.assertEqual(2, count)

    def test_count_passage_result_messages_counts_parallel_chunks(self):
        paragraph = "x" * 3000
        count = count_passage_result_messages(
            [
                ("John 3:16 NIV\n\n" + paragraph + "\n\n" + paragraph, None),
                ("John 3:16 NRSVue\n\n" + paragraph + "\n\n" + paragraph, None),
                ("John 3:16 WLC\n\n" + paragraph + "\n\n" + paragraph, None),
            ]
        )
        self.assertGreater(count, MAX_PASSAGE_RESPONSE_MESSAGES)

    def test_count_passage_result_messages_collapses_small_parallel_responses(self):
        count = count_passage_result_messages(
            [
                ("John 3:16 NIV\n\nSynthetic passage text.", "https://niv"),
                ("John 3:16 NRSVue\n\nSynthetic passage text.", "https://nrsvue"),
            ]
        )
        self.assertEqual(1, count)

    def test_request_throttle_enforces_min_interval(self):
        user_data: dict[str, object] = {}
        chat_data: dict[str, object] = {}
        record_request_timestamp(user_data, chat_data, now=100.0)
        retry_after = get_request_throttle_retry_after(user_data, chat_data, now=100.5)
        assert retry_after is not None
        self.assertGreaterEqual(retry_after, 0.4)
        self.assertLessEqual(retry_after, REQUEST_THROTTLE_MIN_INTERVAL_SECONDS)

    def test_request_throttle_enforces_window_limit(self):
        user_data: dict[str, object] = {}
        chat_data: dict[str, object] = {}
        for timestamp in (100.0, 102.0, 104.0, 106.0):
            record_request_timestamp(user_data, chat_data, now=timestamp)
        retry_after = get_request_throttle_retry_after(user_data, chat_data, now=107.0)
        assert retry_after is not None
        self.assertGreater(retry_after, 0.0)
        self.assertLessEqual(retry_after, REQUEST_THROTTLE_WINDOW_SECONDS)

    def test_admin_user_is_exempt_from_throttle(self):
        update = cast(Any, SimpleNamespace(effective_user=SimpleNamespace(id=123)))
        context = cast(
            Any,
            SimpleNamespace(
                application=SimpleNamespace(
                    bot_data={"config": SimpleNamespace(admin_ids=frozenset({123}))}
                ),
                user_data={},
                chat_data={},
            ),
        )
        result = __import__("asyncio").run(
            enforce_request_throttle(update, context, silent=True)
        )
        self.assertTrue(result)
        self.assertEqual({}, context.user_data)
        self.assertEqual({}, context.chat_data)


class PassageBackendTests(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_fallback_candidate_does_not_block_available_version(self):
        with patch(
            "scripturebot.handlers.fetch_passage",
            new=AsyncMock(return_value="Matthew 1 NIV"),
        ) as fetch:
            result = await fetch_version_group(
                cast(Any, SimpleNamespace()), "Matthew 1", ("TR", "NIV")
            )

        self.assertEqual(("NIV", "Matthew 1 NIV"), result)
        fetch.assert_awaited_once_with(
            cast(Any, SimpleNamespace()), "Matthew 1", "NIV", inline_details=False
        )

    async def test_unknown_version_reports_error_without_fetching(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        with (
            patch("scripturebot.handlers.require_message", return_value=message),
            patch("scripturebot.handlers.send_typing", new=AsyncMock()),
            patch(
                "scripturebot.handlers.fetch_version_group", new=AsyncMock()
            ) as fetch,
        ):
            await reply_with_passage_result(
                cast(Any, SimpleNamespace()),
                cast(Any, SimpleNamespace()),
                "Matthew 1",
                (("TR",),),
                "Miguel",
                analytics_surface="get",
                explicit_version=True,
            )

        fetch.assert_not_awaited()
        message.reply_text.assert_awaited_once_with(
            "TR isn't an available version.", reply_markup=None
        )

    async def test_explicit_version_reports_missing_book_during_silent_lookup(self):
        message = SimpleNamespace(reply_text=AsyncMock())

        with (
            patch("scripturebot.handlers.require_message", return_value=message),
            patch("scripturebot.handlers.send_typing", new=AsyncMock()),
            patch(
                "scripturebot.handlers.version_supports_passage",
                return_value=(False, "Genesis"),
            ),
        ):
            await reply_with_passage_result(
                cast(Any, SimpleNamespace()),
                cast(Any, SimpleNamespace()),
                "Genesis 1",
                (("TR1894",),),
                "Miguel",
                analytics_surface="quick_lookup",
                explicit_version=True,
                silent_failures=True,
            )

        message.reply_text.assert_awaited_once_with(
            "Sorry Miguel, Genesis is not available in TR1894.", reply_markup=None
        )

    async def test_explicit_version_reports_missing_chapter_or_verse(self):
        message = SimpleNamespace(reply_text=AsyncMock())

        with (
            patch("scripturebot.handlers.require_message", return_value=message),
            patch("scripturebot.handlers.send_typing", new=AsyncMock()),
            patch(
                "scripturebot.handlers.version_supports_passage",
                return_value=(True, "John"),
            ),
            patch(
                "scripturebot.handlers.fetch_version_group",
                new=AsyncMock(return_value=None),
            ),
        ):
            await reply_with_passage_result(
                cast(Any, SimpleNamespace()),
                cast(Any, SimpleNamespace()),
                "John 999:1",
                (("NIV",),),
                "Miguel",
                analytics_surface="get",
                explicit_version=True,
            )

        message.reply_text.assert_awaited_once_with(
            "Sorry Miguel, John 999:1 is not available in NIV.", reply_markup=None
        )

    async def test_local_version_does_not_fall_back_to_bible_gateway(self):
        local_client = SimpleNamespace(get_passage=AsyncMock(return_value=EMPTY))
        gateway_client = SimpleNamespace(get_passage=AsyncMock())
        context = cast(
            Any,
            SimpleNamespace(
                application=SimpleNamespace(
                    bot_data={
                        PASSAGE_CLIENTS_KEY: {
                            VersionProvider.LOCAL: local_client,
                            VersionProvider.BIBLE_GATEWAY: gateway_client,
                        },
                        "config": SimpleNamespace(offline_only=False),
                    }
                )
            ),
        )

        with patch(
            "scripturebot.handlers.get_version_provider",
            return_value=VersionProvider.LOCAL,
        ):
            result = await fetch_passage(context, "John 999:1", "GRCTR")

        self.assertEqual(EMPTY, result)
        local_client.get_passage.assert_awaited_once()
        gateway_client.get_passage.assert_not_awaited()


class StatsCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_admin_can_request_one_users_hashed_analytics(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            analytics = LocalAnalytics(
                Path(directory) / "scripturebot.analytics.json",
                user_id_mode="hashed",
                hash_key="key",
            )
            analytics.record_passage(456, "get", "success", ("NIV",))
            message = SimpleNamespace(reply_text=AsyncMock())
            update = cast(
                Any,
                SimpleNamespace(
                    effective_message=message,
                    effective_user=SimpleNamespace(id=123),
                ),
            )
            context = cast(
                Any,
                SimpleNamespace(
                    args=["456"],
                    application=SimpleNamespace(
                        bot_data={
                            "config": SimpleNamespace(admin_ids=frozenset({123})),
                            ANALYTICS_KEY: analytics,
                        }
                    ),
                ),
            )

            await stats_command(update, context)

            report = message.reply_text.await_args.args[0]
            self.assertIn("Passage requests: 1", report)
            self.assertNotIn("456", report)

    async def test_non_admin_cannot_view_analytics(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        update = cast(
            Any,
            SimpleNamespace(
                effective_message=message,
                effective_user=SimpleNamespace(id=456),
            ),
        )
        context = cast(
            Any,
            SimpleNamespace(
                args=[],
                application=SimpleNamespace(
                    bot_data={"config": SimpleNamespace(admin_ids=frozenset({123}))}
                ),
            ),
        )

        await stats_command(update, context)

        message.reply_text.assert_awaited_once_with(
            "Sorry, only an admin may view analytics."
        )


if __name__ == "__main__":
    unittest.main()
