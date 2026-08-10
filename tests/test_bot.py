import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from telegram import Update

from bot import main


class BotStartupTests(unittest.TestCase):
    @patch("bot.build_application")
    @patch("bot.load_config")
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

    @patch("bot.build_application")
    @patch("bot.load_config")
    @patch("bot.find_spec", return_value=object())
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

    @patch("bot.build_application")
    @patch("bot.load_config")
    @patch("bot.find_spec", return_value=None)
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
