import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from scripturebot.json_compat import dumps as json_dumps
from scripturebot.json_compat import loads as json_loads

ANALYTICS_KEY = "local_analytics"
ANALYTICS_FILE = Path.cwd() / "scripturebot-analytics.json"
_SCHEMA_VERSION = 1


def _new_analytics_data() -> dict[str, Any]:
    return {
        "schema_version": _SCHEMA_VERSION,
        "since": datetime.now(UTC).isoformat(timespec="seconds"),
        "counters": {},
        "surfaces": {},
        "versions": {},
        "commands": {},
        "users": {},
    }


class LocalAnalytics:
    def __init__(
        self,
        path: Path = ANALYTICS_FILE,
        *,
        user_id_mode: Literal["hashed", "raw"] = "hashed",
        hash_key: str | None = None,
    ):
        if user_id_mode not in {"hashed", "raw"}:
            raise ValueError('Analytics user ID mode must be "hashed" or "raw".')
        if user_id_mode == "hashed" and not hash_key:
            raise ValueError("Hashed analytics user IDs require a hash key.")
        self.path = path
        self.user_id_mode = user_id_mode
        self._hash_key = hash_key
        self.data = self._load()
        identity_config = {
            "mode": user_id_mode,
            "key_fingerprint": (
                hashlib.sha256(hash_key.encode()).hexdigest()[:16]
                if user_id_mode == "hashed" and hash_key is not None
                else None
            ),
        }
        stored_identity_config = self.data.get("user_identity")
        if (
            isinstance(stored_identity_config, dict)
            and stored_identity_config != identity_config
        ):
            logging.warning(
                "Analytics user identity configuration changed; resetting "
                "per-user aggregates"
            )
            self.data["users"] = {}
        self.data["user_identity"] = identity_config

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return _new_analytics_data()
        try:
            payload = json_loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            logging.warning("Unable to load local analytics: %s", exc)
            return _new_analytics_data()
        if not isinstance(payload, dict) or payload.get("schema_version") != 1:
            logging.warning("Ignoring unsupported local analytics data")
            return _new_analytics_data()
        for key in ("counters", "surfaces", "versions", "commands", "users"):
            if not isinstance(payload.get(key), dict):
                payload[key] = {}
        if not isinstance(payload.get("since"), str):
            payload["since"] = datetime.now(UTC).isoformat(timespec="seconds")
        return payload

    def _save(self) -> None:
        temporary_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        try:
            temporary_path.write_text(
                json_dumps(self.data, ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
            temporary_path.replace(self.path)
        except OSError as exc:
            logging.warning("Unable to save local analytics: %s", exc)

    @staticmethod
    def _increment(scope: dict[str, Any], category: str, key: str) -> None:
        values = scope[category]
        assert isinstance(values, dict)
        current = values.get(key, 0)
        values[key] = current + 1 if isinstance(current, int) else 1

    def user_identifier(self, user_id: int) -> str:
        if self.user_id_mode == "raw":
            return str(user_id)
        assert self._hash_key is not None
        return hmac.new(
            self._hash_key.encode("utf-8"),
            f"scripturebot-analytics:user:{user_id}".encode(),
            hashlib.sha256,
        ).hexdigest()

    def _scopes(self, user_id: int | None) -> tuple[dict[str, Any], ...]:
        if user_id is None:
            return (self.data,)
        users = self.data["users"]
        assert isinstance(users, dict)
        identifier = self.user_identifier(user_id)
        profile = users.setdefault(
            identifier,
            {"counters": {}, "surfaces": {}, "versions": {}, "commands": {}},
        )
        if not isinstance(profile, dict):
            profile = {"counters": {}, "surfaces": {}, "versions": {}, "commands": {}}
            users[identifier] = profile
        for key in ("counters", "surfaces", "versions", "commands"):
            if not isinstance(profile.get(key), dict):
                profile[key] = {}
        return self.data, profile

    def record_command(self, user_id: int | None, command: str) -> None:
        for scope in self._scopes(user_id):
            self._increment(scope, "commands", command)
            self._increment(scope, "counters", "events")
        self._save()

    def record_passage(
        self,
        user_id: int | None,
        surface: str,
        outcome: str,
        versions: tuple[str, ...] = (),
    ) -> None:
        for scope in self._scopes(user_id):
            self._increment(scope, "counters", "events")
            self._increment(scope, "counters", "passage_requests")
            self._increment(scope, "counters", f"passage_{outcome}")
            self._increment(scope, "surfaces", surface)
            for version in versions:
                self._increment(scope, "versions", version)
        self._save()

    def record_search(self, user_id: int | None, outcome: str) -> None:
        for scope in self._scopes(user_id):
            self._increment(scope, "counters", "events")
            self._increment(scope, "counters", "search_requests")
            self._increment(scope, "counters", f"search_{outcome}")
        self._save()

    def record_throttled(self, user_id: int | None) -> None:
        for scope in self._scopes(user_id):
            self._increment(scope, "counters", "events")
            self._increment(scope, "counters", "throttled_requests")
        self._save()

    def record_error(self, user_id: int | None) -> None:
        for scope in self._scopes(user_id):
            self._increment(scope, "counters", "events")
            self._increment(scope, "counters", "unhandled_errors")
        self._save()

    def _counter(self, key: str) -> int:
        return self._scope_counter(self.data, key)

    @staticmethod
    def _scope_counter(scope: dict[str, Any], key: str) -> int:
        counters = scope["counters"]
        assert isinstance(counters, dict)
        value = counters.get(key, 0)
        return value if isinstance(value, int) else 0

    @staticmethod
    def _ranked_lines(values: object, *, limit: int | None = None) -> list[str]:
        if not isinstance(values, dict):
            return ["None yet"]
        ranked = sorted(
            (
                (str(key), value)
                for key, value in values.items()
                if isinstance(value, int) and value > 0
            ),
            key=lambda item: (-item[1], item[0]),
        )
        if limit is not None:
            ranked = ranked[:limit]
        return [f"{key}: {value}" for key, value in ranked] or ["None yet"]

    def _top_user_lines(self) -> list[str]:
        users = self.data["users"]
        if not isinstance(users, dict):
            return ["None yet"]
        ranked: list[tuple[str, int]] = []
        for identifier, profile in users.items():
            if not isinstance(profile, dict):
                continue
            ranked.append((str(identifier), self._scope_counter(profile, "events")))
        ranked.sort(key=lambda item: (-item[1], item[0]))
        lines = []
        for identifier, events in ranked[:10]:
            display_identifier = (
                identifier if self.user_id_mode == "raw" else identifier[:16] + "..."
            )
            lines.append(f"{display_identifier}: {events}")
        return lines or ["None yet"]

    def format_user_report(self, user_id: int) -> str:
        identifier = self.user_identifier(user_id)
        users = self.data["users"]
        assert isinstance(users, dict)
        profile = users.get(identifier)
        if not isinstance(profile, dict):
            return "No analytics are available for that user."
        display_identifier = (
            identifier if self.user_id_mode == "raw" else identifier[:16] + "..."
        )
        return (
            f"User analytics: {display_identifier}\n"
            f"Passage requests: {self._scope_counter(profile, 'passage_requests')}\n"
            f"Successful: {self._scope_counter(profile, 'passage_success')}\n"
            f"No results: {self._scope_counter(profile, 'passage_no_results')}\n"
            f"Search requests: {self._scope_counter(profile, 'search_requests')}\n"
            f"Throttled: {self._scope_counter(profile, 'throttled_requests')}\n"
            f"Unhandled errors: {self._scope_counter(profile, 'unhandled_errors')}\n\n"
            "Request surfaces:\n"
            + "\n".join(self._ranked_lines(profile["surfaces"]))
            + "\n\nVersions:\n"
            + "\n".join(self._ranked_lines(profile["versions"], limit=10))
            + "\n\nCommands:\n"
            + "\n".join(self._ranked_lines(profile["commands"]))
        )

    def format_report(self) -> str:
        passage_requests = self._counter("passage_requests")
        search_requests = self._counter("search_requests")
        return (
            "Local aggregate analytics\n"
            f"Since: {self.data['since']}\n\n"
            f"Passage requests: {passage_requests}\n"
            f"Successful: {self._counter('passage_success')}\n"
            f"No results: {self._counter('passage_no_results')}\n"
            f"Too large: {self._counter('passage_oversized')}\n"
            f"Throttled: {self._counter('throttled_requests')}\n"
            f"Unhandled errors: {self._counter('unhandled_errors')}\n\n"
            f"Tracked users: {len(self.data['users'])}\n"
            f"User ID mode: {self.user_id_mode}\n"
            "Top users by recorded events:\n"
            + "\n".join(self._top_user_lines())
            + "\n\n"
            "Request surfaces:\n"
            + "\n".join(self._ranked_lines(self.data["surfaces"]))
            + f"\n\nSearch requests: {search_requests}\n"
            f"Successful: {self._counter('search_success')}\n"
            f"No results: {self._counter('search_no_results')}\n"
            f"Unavailable: {self._counter('search_unavailable')}\n\n"
            "Top versions:\n"
            + "\n".join(self._ranked_lines(self.data["versions"], limit=10))
            + "\n\nCommands:\n"
            + "\n".join(self._ranked_lines(self.data["commands"]))
        )
