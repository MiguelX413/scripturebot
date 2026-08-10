"""Copy this file to secrets.py and replace placeholder values."""

# Required
TOKEN = "your-telegram-bot-token"

# Optional
# Telegram user IDs allowed to run admin-only commands like /shutdown and /reload.
# In secrets.py, you may use a Python collection like {123456789, 987654321}.
# Environment variables should still use a comma-separated string.
ADMIN_IDS = {123456789, 987654321}
BOTFAMILY_HASH = ""
OFFLINE_ONLY = "false"

# BibleGateway backend selector: "auto", "scraper", or "api". Auto tries the
# authenticated API when both credentials are set, then falls back to scraping.
BIBLE_GATEWAY_BACKEND = "auto"
# BibleGateway API credentials. Request access at
# https://www.biblegateway.com/api/documentation.
BIBLE_GATEWAY_USERNAME = ""
BIBLE_GATEWAY_PASSWORD = ""

# Bible.com backend selector: "auto", "scraper", or "api". Auto tries the API
# when YVP_APP_KEY is set, falling back to the scraper when content is unavailable.
BIBLE_COM_BACKEND = "auto"
# YouVersion Platform app key from https://platform.youversion.com/.
YVP_APP_KEY = ""

# Telegram transport. HTTP/1.1 remains the more robust default; use "2" only
# after installing the project's "http2" extra.
TELEGRAM_HTTP_VERSION = "1.1"

# Optional SOCKS proxy URLs. Install the project's "socks" extra before use.
# Credentials may be included, for example: socks5://user:password@host:1080
SOCKS_PROXY_URL = ""
# Leave empty to reuse SOCKS_PROXY_URL for the long-polling connection.
SOCKS_GET_UPDATES_PROXY_URL = ""

# Set WEBHOOK_URL to switch from polling to webhook delivery. Install the
# project's "webhooks" extra first. The public URL should include WEBHOOK_PATH.
WEBHOOK_URL = ""
WEBHOOK_LISTEN = "127.0.0.1"
WEBHOOK_PORT = "8080"
WEBHOOK_PATH = "telegram"
WEBHOOK_SECRET_TOKEN = ""

# Qurʾān backend selector: "auto", "qf", or "alquran_cloud".
QURAN_BACKEND = "auto"
# Quran Foundation Content API client ID.
QF_CLIENT_ID = ""
# Quran Foundation Content API client secret. Keep server-side only.
QF_CLIENT_SECRET = ""
# Quran Foundation environment selector: use "production" or "prelive".
# This is not a full URL; code derives the correct auth/API base URLs from it.
QF_ENV = ""
