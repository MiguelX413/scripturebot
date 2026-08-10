import unittest
from unittest.mock import patch

from config import load_config


class ConfigTests(unittest.TestCase):
    def load_with(self, values: dict[str, str | None]):
        return patch(
            "config.load_secret",
            side_effect=lambda name, default=None: values.get(name, default),
        )

    def test_transport_defaults_preserve_polling_and_http_1(self):
        with self.load_with({"TOKEN": "token"}):
            config = load_config()

        self.assertEqual("1.1", config.telegram_http_version)
        self.assertIsNone(config.socks_proxy_url)
        self.assertIsNone(config.socks_get_updates_proxy_url)
        self.assertIsNone(config.webhook_url)

    def test_bible_com_defaults_to_auto(self):
        with self.load_with({"TOKEN": "token"}):
            config = load_config()

        self.assertEqual("auto", config.bible_com_backend)
        self.assertIsNone(config.yvp_app_key)

    def test_bible_gateway_defaults_to_auto(self):
        with self.load_with({"TOKEN": "token"}):
            config = load_config()

        self.assertEqual("auto", config.bible_gateway_backend)
        self.assertIsNone(config.bible_gateway_username)
        self.assertIsNone(config.bible_gateway_password)

    def test_bible_gateway_api_configuration_is_loaded(self):
        with self.load_with(
            {
                "TOKEN": "token",
                "BIBLE_GATEWAY_BACKEND": "API",
                "BIBLE_GATEWAY_USERNAME": "username",
                "BIBLE_GATEWAY_PASSWORD": "password",
            }
        ):
            config = load_config()

        self.assertEqual("api", config.bible_gateway_backend)
        self.assertEqual("username", config.bible_gateway_username)
        self.assertEqual("password", config.bible_gateway_password)

    def test_invalid_bible_gateway_backend_is_rejected(self):
        with (
            self.load_with({"TOKEN": "token", "BIBLE_GATEWAY_BACKEND": "other"}),
            self.assertRaisesRegex(ValueError, "BIBLE_GATEWAY_BACKEND"),
        ):
            load_config()

    def test_bible_com_api_configuration_is_loaded(self):
        with self.load_with(
            {
                "TOKEN": "token",
                "BIBLE_COM_BACKEND": "API",
                "YVP_APP_KEY": "app-key",
            }
        ):
            config = load_config()

        self.assertEqual("api", config.bible_com_backend)
        self.assertEqual("app-key", config.yvp_app_key)

    def test_invalid_bible_com_backend_is_rejected(self):
        with (
            self.load_with({"TOKEN": "token", "BIBLE_COM_BACKEND": "other"}),
            self.assertRaisesRegex(ValueError, "BIBLE_COM_BACKEND"),
        ):
            load_config()

    def test_get_updates_proxy_defaults_to_general_proxy(self):
        with self.load_with(
            {"TOKEN": "token", "SOCKS_PROXY_URL": "socks5://localhost:1080"}
        ):
            config = load_config()

        self.assertEqual("socks5://localhost:1080", config.socks_proxy_url)
        self.assertEqual("socks5://localhost:1080", config.socks_get_updates_proxy_url)

    def test_transport_overrides_are_loaded(self):
        with self.load_with(
            {
                "TOKEN": "token",
                "TELEGRAM_HTTP_VERSION": "2",
                "SOCKS_PROXY_URL": "socks5://api:1080",
                "SOCKS_GET_UPDATES_PROXY_URL": "socks5://updates:1080",
                "WEBHOOK_URL": "https://example.com/bot",
                "WEBHOOK_LISTEN": "0.0.0.0",
                "WEBHOOK_PORT": "8443",
                "WEBHOOK_PATH": "/bot/",
                "WEBHOOK_SECRET_TOKEN": "secret",
            }
        ):
            config = load_config()

        self.assertEqual("2", config.telegram_http_version)
        self.assertEqual("socks5://api:1080", config.socks_proxy_url)
        self.assertEqual("socks5://updates:1080", config.socks_get_updates_proxy_url)
        self.assertEqual("https://example.com/bot", config.webhook_url)
        self.assertEqual("0.0.0.0", config.webhook_listen)
        self.assertEqual(8443, config.webhook_port)
        self.assertEqual("bot", config.webhook_path)
        self.assertEqual("secret", config.webhook_secret_token)

    def test_invalid_http_version_is_rejected(self):
        with (
            self.load_with({"TOKEN": "token", "TELEGRAM_HTTP_VERSION": "3"}),
            self.assertRaisesRegex(ValueError, "TELEGRAM_HTTP_VERSION"),
        ):
            load_config()


if __name__ == "__main__":
    unittest.main()
