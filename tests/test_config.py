import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripturebot.config import _local_secrets, load_config, load_secret


class ConfigTests(unittest.TestCase):
    def test_local_settings_load_from_launch_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "secrets.py").write_text('TOKEN = "test-token"\n')
            _local_secrets.cache_clear()
            self.addCleanup(_local_secrets.cache_clear)
            with (
                patch("scripturebot.config.Path.cwd", return_value=path),
                patch.dict("os.environ", {}, clear=True),
                patch.dict("sys.modules", {"secrets": object()}),
            ):
                self.assertEqual("test-token", load_secret("TOKEN"))
                self.assertEqual("default", load_secret("MISSING", "default"))

    def test_environment_setting_does_not_load_local_secrets(self):
        with (
            patch.dict("os.environ", {"TOKEN": "environment-token"}),
            patch("scripturebot.config._local_secrets") as local_secrets,
        ):
            self.assertEqual("environment-token", load_secret("TOKEN"))
        local_secrets.assert_not_called()

    def load_with(self, values: dict[str, str | None]):
        return patch(
            "scripturebot.config.load_secret",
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

    def test_analytics_defaults_to_hashed_user_ids(self):
        with self.load_with({"TOKEN": "token"}):
            config = load_config()

        self.assertEqual("hashed", config.analytics_user_id_mode)
        self.assertIsNone(config.analytics_hash_key)

    def test_raw_analytics_user_ids_can_be_configured(self):
        with self.load_with(
            {
                "TOKEN": "token",
                "ANALYTICS_USER_ID_MODE": "RAW",
                "ANALYTICS_HASH_KEY": "dedicated-key",
            }
        ):
            config = load_config()

        self.assertEqual("raw", config.analytics_user_id_mode)
        self.assertEqual("dedicated-key", config.analytics_hash_key)

    def test_invalid_analytics_user_id_mode_is_rejected(self):
        with (
            self.load_with({"TOKEN": "token", "ANALYTICS_USER_ID_MODE": "plain"}),
            self.assertRaisesRegex(ValueError, "ANALYTICS_USER_ID_MODE"),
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
