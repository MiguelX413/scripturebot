import logging
import re
from collections.abc import Iterable
from importlib import import_module
from typing import Any
from urllib.parse import quote

from parsing import (
    build_passage_header,
    find_requested_book,
    format_numbered_verse_text,
)
from services.common import build_passage_result
from state import (
    DEFAULT_BIBLE_VERSION,
    EMPTY,
    REQUEST_TIMEOUT_SECONDS,
    InlinePassageResult,
)
from versions import SefariaVersionConfig, get_sefaria_version_config

try:
    httpx: Any = import_module("httpx")
except (
    ImportError
):  # pragma: no cover - exercised only in dependency-missing environments
    httpx = None

SEFARIA_API_BASE_URL = "https://www.sefaria.org/api/v3/texts"
SEFARIA_V1_API_BASE_URL = "https://www.sefaria.org/api/texts"
SEFARIA_V1_HE_FIELD_VERSIONS = frozenset({"NEUHAUSEN1914"})
SEFARIA_V1_TEXT_FIELD_VERSIONS = frozenset({"FERRARA"})
SEFARIA_HEBREW_SOURCE_VERSIONS = frozenset({"ONQELOS", "RASAG"})
SEFARIA_INDEX_TEMPLATE_BY_VERSION = {
    "ONQELOS": "Onkelos {book}",
    "RASAG": "Tafsir Rasag, {book}",
}
SEFARIA_REFERENCE_PREFIX_BY_VERSION = {
    "ONQELOS": "Onkelos ",
    "RASAG": "Tafsir Rasag, ",
}
SEFARIA_INDEX_TITLE_BY_BOOK_SLUG = {
    "sirach": "Ben Sira",
    "wisdom": "The Wisdom of Solomon",
    "judith": "Book of Judith",
    "tobit": "Book of Tobit",
    "letterofaristeas": "Letter of Aristeas",
    "megillatantiochus": "Megillat Antiochus",
    "prayerofmanasseh": "Prayer of Manasseh",
    "susanna": "The Book of Susanna",
    "psalm151": "Psalm 151",
    "psalm154": "Psalm 154",
    "1maccabees": "The Book of Maccabees I",
    "2maccabees": "The Book of Maccabees II",
    "jubilees": "Book of Jubilees",
    "testamentsofthetwelvepatriarchs": "The Testaments of the Twelve Patriarchs",
}


def build_sefaria_passage_url(
    passage: str,
    version: str = DEFAULT_BIBLE_VERSION,
    version_query: str | None = None,
) -> str:
    normalized = normalize_sefaria_passage_reference(passage, version)
    if not normalized:
        return "https://sefaria.org"
    path = re.sub(r"\s+(\d)", r".\1", normalized, count=1).replace(" ", "_")
    url = f"https://sefaria.org/{quote(path, safe='._:-')}"
    if version_query:
        encoded_version = quote(version_query, safe="")
        version_parameter = (
            "vhe" if version.upper() in SEFARIA_HEBREW_SOURCE_VERSIONS else "ven"
        )
        return f"{url}?lang=bi&{version_parameter}={encoded_version}"
    return url


def _flatten_text(value) -> Iterable[str]:
    if isinstance(value, str):
        text = " ".join(value.split()).strip()
        if text:
            yield text
        return
    if isinstance(value, list):
        for item in value:
            yield from _flatten_text(item)


def _extract_start_verse(reference: str) -> int | None:
    match = re.search(r":(\d+)", reference)
    if match is None:
        return None
    return int(match.group(1))


def _format_text_parts(reference: str, value) -> list[str]:
    start_verse = _extract_start_verse(reference)
    if (
        isinstance(value, list)
        and value
        and all(isinstance(item, str) for item in value)
    ):
        first_verse = start_verse or 1
        return [
            formatted
            for index, item in enumerate(value)
            if (formatted := format_numbered_verse_text(first_verse + index, item))
        ]
    return list(_flatten_text(value))


def normalize_sefaria_passage_reference(passage: str, version: str) -> str:
    normalized = " ".join(str(passage).split()).strip()
    requested_book = find_requested_book(normalized)
    if not normalized or requested_book is None:
        return normalized
    book_slug, book_title = requested_book
    index_title = SEFARIA_INDEX_TITLE_BY_BOOK_SLUG.get(book_slug)
    index_template = SEFARIA_INDEX_TEMPLATE_BY_VERSION.get(version.upper())
    if index_title is None and index_template is not None:
        index_title = index_template.format(book=book_title)
    if index_title is None:
        return normalized
    return re.sub(r"^.+?(?=\s+\d)", index_title, normalized, count=1)


def _format_passage_result(
    reference: str,
    value,
    version: str,
    inline_details: bool,
) -> str | InlinePassageResult:
    text_parts = _format_text_parts(reference, value)
    if not text_parts:
        return EMPTY
    return build_passage_result(
        build_passage_header(reference, version),
        text_parts,
        result_id=f"{reference}/{version}",
        inline_details=inline_details,
    )


def parse_passage_payload(
    payload: dict,
    version: str = DEFAULT_BIBLE_VERSION,
    inline_details: bool = False,
) -> str | InlinePassageResult:
    versions = payload.get("versions") or []
    if not versions:
        return EMPTY

    reference = str(payload.get("ref") or "").strip() or "Requested passage"
    reference_prefix = SEFARIA_REFERENCE_PREFIX_BY_VERSION.get(version.upper())
    if reference_prefix is not None:
        reference = reference.removeprefix(reference_prefix)
    return _format_passage_result(
        reference, versions[0].get("text"), version, inline_details
    )


def parse_v1_he_passage_payload(
    payload: dict,
    version: str = DEFAULT_BIBLE_VERSION,
    inline_details: bool = False,
) -> str | InlinePassageResult:
    reference = str(payload.get("ref") or "").strip() or "Requested passage"
    return _format_passage_result(reference, payload.get("he"), version, inline_details)


def parse_v1_text_passage_payload(
    payload: dict,
    version: str = DEFAULT_BIBLE_VERSION,
    inline_details: bool = False,
) -> str | InlinePassageResult:
    reference = str(payload.get("ref") or "").strip() or "Requested passage"
    return _format_passage_result(
        reference, payload.get("text"), version, inline_details
    )


class SefariaClient:
    def __init__(self, client=None):
        if httpx is None:
            raise RuntimeError("httpx is required to use SefariaClient.")
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={"User-Agent": "scripturebot/1.0"},
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def get_passage(
        self,
        passage: str,
        version: str = DEFAULT_BIBLE_VERSION,
        inline_details: bool = False,
    ) -> str | InlinePassageResult | None:
        version_query = resolve_sefaria_version_query(
            passage,
            get_sefaria_version_config(version),
        )
        if not version_query:
            logging.warning("No Sefaria version configured for %s", version)
            return None

        normalized_passage = normalize_sefaria_passage_reference(passage, version)
        if version.upper() in SEFARIA_V1_HE_FIELD_VERSIONS:
            return await self._get_v1_he_passage(
                normalized_passage,
                version,
                version_query,
                inline_details=inline_details,
            )
        if version.upper() in SEFARIA_V1_TEXT_FIELD_VERSIONS:
            return await self._get_v1_text_passage(
                normalized_passage,
                version,
                version_query,
                inline_details=inline_details,
            )

        url = f"{SEFARIA_API_BASE_URL}/{quote(normalized_passage, safe='')}"
        params = {
            "version": version_query,
            "return_format": "text_only",
        }
        try:
            response = await self._client.get(url, params=params)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logging.warning(
                "Error fetching %s from Sefaria with %s: %s",
                normalized_passage,
                version_query,
                exc,
            )
            return None

        payload = response.json()

        if payload.get("warnings"):
            logging.info(
                "Sefaria warnings for %s/%s via %s: %s",
                normalized_passage,
                version,
                version_query,
                payload["warnings"],
            )
        return parse_passage_payload(
            payload, version=version, inline_details=inline_details
        )

    async def _get_v1_he_passage(
        self,
        normalized_passage: str,
        version: str,
        version_query: str,
        *,
        inline_details: bool,
    ) -> str | InlinePassageResult | None:
        _, version_title = version_query.split("|", 1)
        url = f"{SEFARIA_V1_API_BASE_URL}/{quote(normalized_passage, safe='')}"
        params = {
            "vhe": version_title,
            "context": 0,
            "commentary": 0,
            "pad": 1,
            "fallbackOnDefaultVersion": 0,
        }
        try:
            response = await self._client.get(url, params=params)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logging.warning(
                "Error fetching %s from Sefaria v1 with %s: %s",
                normalized_passage,
                version_title,
                exc,
            )
            return None

        payload = response.json()
        if payload.get("error"):
            logging.warning(
                "Sefaria v1 error for %s/%s via %s: %s",
                normalized_passage,
                version,
                version_title,
                payload["error"],
            )
            return None
        return parse_v1_he_passage_payload(
            payload, version=version, inline_details=inline_details
        )

    async def _get_v1_text_passage(
        self,
        normalized_passage: str,
        version: str,
        version_query: str,
        *,
        inline_details: bool,
    ) -> str | InlinePassageResult | None:
        _, version_title = version_query.split("|", 1)
        url = f"{SEFARIA_V1_API_BASE_URL}/{quote(normalized_passage, safe='')}"
        params = {
            "ven": version_title,
            "context": 0,
            "commentary": 0,
            "pad": 1,
            "fallbackOnDefaultVersion": 0,
        }
        try:
            response = await self._client.get(url, params=params)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logging.warning(
                "Error fetching %s from Sefaria v1 with %s: %s",
                normalized_passage,
                version_title,
                exc,
            )
            return None

        payload = response.json()
        if payload.get("error"):
            logging.warning(
                "Sefaria v1 error for %s/%s via %s: %s",
                normalized_passage,
                version,
                version_title,
                payload["error"],
            )
            return None
        return parse_v1_text_passage_payload(
            payload, version=version, inline_details=inline_details
        )


def _to_version_query(configured_value: str) -> str:
    if "|" in configured_value:
        return configured_value
    return f"english|{configured_value}"


def resolve_sefaria_version_query(
    passage: str,
    version_config: SefariaVersionConfig | None,
) -> str | None:
    if version_config is None:
        return None
    if isinstance(version_config, str):
        return _to_version_query(version_config)

    requested_book = find_requested_book(passage)
    if requested_book is None:
        return None
    book_slug, _ = requested_book
    resolved = version_config.get(book_slug)
    if resolved is None:
        return None
    return _to_version_query(resolved)
