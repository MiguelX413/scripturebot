import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from telegram import Update
from telegram.error import BadRequest, TimedOut

from scripturebot.bot import initialize_runtime_services, main
from scripturebot.services.http import PASSAGE_CLIENTS_KEY
from scripturebot.versions import VersionProvider


class BotCommandMenuTests(unittest.IsolatedAsyncioTestCase):
    async def test_startup_continues_when_command_menu_registration_fails(self):
        for error in (TimedOut(), BadRequest("Menu update failed")):
            with self.subTest(error=type(error).__name__):
                application = SimpleNamespace(
                    bot=SimpleNamespace(set_my_commands=AsyncMock(side_effect=error)),
                    bot_data={PASSAGE_CLIENTS_KEY: {VersionProvider.QURAN: Mock()}},
                )
                with (
                    patch("scripturebot.bot.load_config"),
                    patch("scripturebot.bot.configure_runtime_services"),
                    patch("scripturebot.bot.unregister_runtime_version"),
                    self.assertLogs(level="WARNING") as logs,
                ):
                    await initialize_runtime_services(application)

                application.bot.set_my_commands.assert_awaited_once()
                self.assertIn("Could not update the command menu", logs.output[0])

    async def test_startup_registers_public_command_menu(self):
        application = SimpleNamespace(
            bot=SimpleNamespace(set_my_commands=AsyncMock()),
            bot_data={PASSAGE_CLIENTS_KEY: {VersionProvider.QURAN: Mock()}},
        )
        with (
            patch("scripturebot.bot.load_config"),
            patch("scripturebot.bot.configure_runtime_services"),
            patch("scripturebot.bot.unregister_runtime_version"),
        ):
            await initialize_runtime_services(application)

        application.bot.set_my_commands.assert_awaited_once()
        commands = application.bot.set_my_commands.call_args.args[0]
        names = {command.command for command in commands}
        self.assertIn("get", names)
        self.assertIn("setdefault", names)
        self.assertNotIn("shutdown", names)
        self.assertNotIn("stats", names)
        self.assertNotIn("botfamily_verification_code", names)
        self.assertEqual(len(commands), len(names))


class BotStartupTests(unittest.TestCase):
    @patch("scripturebot.bot.build_application")
    @patch("scripturebot.bot.load_config")
    def test_main_uses_polling_without_webhook_url(
        self, load_config, build_application
    ):
        config = SimpleNamespace(webhook_url=None)
        application = Mock()
        load_config.return_value = config
        build_application.return_value = application

        self.assertEqual(0, main())

        build_application.assert_called_once_with(config)
        application.run_polling.assert_called_once_with(
            allowed_updates=Update.ALL_TYPES
        )
        application.run_webhook.assert_not_called()

    @patch("scripturebot.bot.build_application")
    @patch("scripturebot.bot.load_config")
    @patch("scripturebot.bot.find_spec", return_value=object())
    def test_main_uses_configured_webhook(
        self, _find_spec, load_config, build_application
    ):
        config = SimpleNamespace(
            webhook_url="https://example.com/telegram",
            webhook_listen="0.0.0.0",
            webhook_port=8443,
            webhook_path="telegram",
            webhook_secret_token="secret",
        )
        application = Mock()
        load_config.return_value = config
        build_application.return_value = application

        self.assertEqual(0, main())

        application.run_webhook.assert_called_once_with(
            listen="0.0.0.0",
            port=8443,
            url_path="telegram",
            webhook_url="https://example.com/telegram",
            secret_token="secret",
            allowed_updates=Update.ALL_TYPES,
        )
        application.run_polling.assert_not_called()

    @patch("scripturebot.bot.build_application")
    @patch("scripturebot.bot.load_config")
    @patch("scripturebot.bot.find_spec", return_value=None)
    def test_main_uses_polling_when_webhook_dependency_is_absent(
        self, _find_spec, load_config, build_application
    ):
        config = SimpleNamespace(webhook_url="https://example.com/telegram")
        application = Mock()
        load_config.return_value = config
        build_application.return_value = application

        self.assertEqual(0, main())

        application.run_polling.assert_called_once_with(
            allowed_updates=Update.ALL_TYPES
        )
        application.run_webhook.assert_not_called()


if __name__ == "__main__":
    unittest.main()
