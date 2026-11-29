import os
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType
from typing import Literal, cast


@dataclass(frozen=True)
class BotConfig:
    token: str
    admin_ids: frozenset[int]
    botfamily_hash: str | None
    offline_only: bool
    quran_backend: str | None
    qf_client_id: str | None
    qf_client_secret: str | None
    qf_env: str | None
    analytics_user_id_mode: Literal["hashed", "raw"] = "hashed"
    analytics_hash_key: str | None = None
    bible_com_backend: Literal["auto", "scraper", "api"] = "auto"
    yvp_app_key: str | None = None
    telegram_http_version: Literal["1.1", "2"] = "1.1"
    socks_proxy_url: str | None = None
    socks_get_updates_proxy_url: str | None = None
    webhook_url: str | None = None
    webhook_listen: str = "127.0.0.1"
    webhook_port: int = 8080
    webhook_path: str = "telegram"
    webhook_secret_token: str | None = None


@lru_cache(maxsize=1)
def _local_secrets() -> ModuleType | None:
    path = Path.cwd() / "secrets.py"
    if not path.is_file():
        return None
    spec = spec_from_file_location("_scripturebot_secrets", path)
    if spec is None or spec.loader is None:
        return None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_secret(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value:
        return value
    return getattr(_local_secrets(), name, default)


def _parse_admin_ids(raw_value: object) -> frozenset[int]:
    if raw_value is None:
        return frozenset()
    if isinstance(raw_value, str):
        return frozenset(
            int(value.strip()) for value in raw_value.split(",") if value.strip()
        )
    if isinstance(raw_value, Iterable):
        normalized: set[int] = set()
        for value in raw_value:
            if isinstance(value, str):
                stripped = value.strip()
                if not stripped:
                    continue
                normalized.add(int(stripped))
                continue
            normalized.add(int(value))
        return frozenset(normalized)
    raise TypeError("ADMIN_IDS must be a comma-separated string or an iterable of IDs.")


def _telegram_http_version() -> Literal["1.1", "2"]:
    value = load_secret("TELEGRAM_HTTP_VERSION", "1.1") or "1.1"
    if value not in {"1.1", "2"}:
        raise ValueError('TELEGRAM_HTTP_VERSION must be "1.1" or "2".')
    return cast(Literal["1.1", "2"], value)


def _bible_com_backend() -> Literal["auto", "scraper", "api"]:
    value = (load_secret("BIBLE_COM_BACKEND", "auto") or "auto").lower()
    if value not in {"auto", "scraper", "api"}:
        raise ValueError('BIBLE_COM_BACKEND must be "auto", "scraper", or "api".')
    return cast(Literal["auto", "scraper", "api"], value)


def _analytics_user_id_mode() -> Literal["hashed", "raw"]:
    value = (load_secret("ANALYTICS_USER_ID_MODE", "hashed") or "hashed").lower()
    if value not in {"hashed", "raw"}:
        raise ValueError('ANALYTICS_USER_ID_MODE must be "hashed" or "raw".')
    return cast(Literal["hashed", "raw"], value)


def load_config() -> BotConfig:
    token = load_secret("TOKEN")
    if not token:
        raise RuntimeError(
            "Missing TOKEN. Set it in the environment or provide secrets.py."
        )

    admin_ids = _parse_admin_ids(load_secret("ADMIN_IDS"))
    offline_only = (load_secret("OFFLINE_ONLY", "") or "").lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    socks_proxy_url = load_secret("SOCKS_PROXY_URL")
    return BotConfig(
        token=token,
        admin_ids=admin_ids,
        botfamily_hash=load_secret("BOTFAMILY_HASH"),
        offline_only=offline_only,
        quran_backend=load_secret("QURAN_BACKEND"),
        qf_client_id=load_secret("QF_CLIENT_ID"),
        qf_client_secret=load_secret("QF_CLIENT_SECRET"),
        qf_env=load_secret("QF_ENV"),
        analytics_user_id_mode=_analytics_user_id_mode(),
        analytics_hash_key=load_secret("ANALYTICS_HASH_KEY"),
        bible_com_backend=_bible_com_backend(),
        yvp_app_key=load_secret("YVP_APP_KEY"),
        telegram_http_version=_telegram_http_version(),
        socks_proxy_url=socks_proxy_url,
        socks_get_updates_proxy_url=(
            load_secret("SOCKS_GET_UPDATES_PROXY_URL") or socks_proxy_url
        ),
        webhook_url=load_secret("WEBHOOK_URL"),
        webhook_listen=load_secret("WEBHOOK_LISTEN", "127.0.0.1") or "127.0.0.1",
        webhook_port=int(load_secret("WEBHOOK_PORT", "8080") or "8080"),
        webhook_path=(load_secret("WEBHOOK_PATH", "telegram") or "telegram").strip("/"),
        webhook_secret_token=load_secret("WEBHOOK_SECRET_TOKEN"),
    )
