import logging
from typing import Any

from scripturebot.quran import (
    QuranReference,
    parse_quran_reference,
)
from scripturebot.quran import (
    format_quran_reference as _format_quran_reference,
)
from scripturebot.services.http import HttpService, httpx
from scripturebot.services.quran_common import (
    build_inline_result,
    build_quran_passage_result,
    build_quran_passage_text,
    extract_formatted_ayahs,
)
from scripturebot.state import (
    DEFAULT_QURAN_VERSION,
    EMPTY,
    InlinePassageResult,
)
from scripturebot.versions import (
    ALL_VERSIONS,
    get_alquran_cloud_edition_id,
    get_qf_translation_id,
)

ALQURAN_CLOUD_API_BASE_URL = "https://api.alquran.cloud/v1"
QURAN_PUBLIC_BASE_URL = "https://quran.com"
ALQURAN_CLOUD_EDITION_IDS: dict[str, str] = {
    version.code.upper(): version.alquran_cloud_edition_id
    for version in ALL_VERSIONS
    if version.alquran_cloud_edition_id is not None
}


def build_quran_passage_url(
    passage: str | QuranReference, version: str = DEFAULT_QURAN_VERSION
) -> str | None:
    reference = (
        passage
        if isinstance(passage, QuranReference)
        else parse_quran_reference(passage)
    )
    if reference is None:
        return None
    translation_id = get_qf_translation_id(version)
    query_suffix = f"?translations={translation_id}" if translation_id else ""
    if reference.start_ayah is None:
        return f"{QURAN_PUBLIC_BASE_URL}/{reference.start_surah}{query_suffix}"
    if reference.start_surah == reference.end_surah:
        if reference.end_ayah is None or reference.start_ayah == reference.end_ayah:
            return (
                f"{QURAN_PUBLIC_BASE_URL}/{reference.start_surah}/"
                f"{reference.start_ayah}{query_suffix}"
            )
        return (
            f"{QURAN_PUBLIC_BASE_URL}/{reference.start_surah}/"
            f"{reference.start_ayah}-{reference.end_ayah}{query_suffix}"
        )
    return (
        f"{QURAN_PUBLIC_BASE_URL}/{reference.start_surah}/{reference.start_ayah}"
        f"{query_suffix}"
    )


def format_quran_reference(
    reference: str | QuranReference, version: str = DEFAULT_QURAN_VERSION
) -> str:
    parsed_reference = (
        reference
        if isinstance(reference, QuranReference)
        else parse_quran_reference(reference)
    )
    if parsed_reference is None:
        return str(reference)
    return _format_quran_reference(parsed_reference, version)


def _extract_ayahs(payload: dict[str, Any]) -> list[dict[str, object]]:
    data = payload.get("data")
    if not isinstance(data, dict):
        return []

    ayahs = data.get("ayahs")
    if not isinstance(ayahs, list) or not ayahs:
        return []
    return [ayah for ayah in ayahs if isinstance(ayah, dict)]


def parse_surah_payload(
    payload: dict[str, Any],
    version: str = DEFAULT_QURAN_VERSION,
    *,
    reference: QuranReference,
    inline_details: bool = False,
) -> str | InlinePassageResult:
    formatted_ayahs = extract_formatted_ayahs(
        _extract_ayahs(payload),
        start_ayah=reference.start_ayah,
        end_ayah=reference.end_ayah,
        text_getter=lambda ayah: str(ayah.get("text") or "").strip(),
    )
    if not formatted_ayahs:
        return EMPTY

    final_text = build_quran_passage_text(
        reference,
        version,
        [(reference.start_surah, formatted_ayahs)],
    )
    if final_text == EMPTY:
        return EMPTY
    if not inline_details:
        return final_text
    return build_inline_result(
        final_text,
        reference=reference,
        version=version,
        header_url=build_quran_passage_url(reference, version),
    )


class AlQuranCloudClient(HttpService):
    async def _fetch_surah_payload(
        self, surah: int, edition_id: str
    ) -> dict[str, Any] | None:
        url = f"{ALQURAN_CLOUD_API_BASE_URL}/surah/{surah}/{edition_id}"
        try:
            response = await self._client.get(url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logging.warning(
                "Error fetching surah %s from AlQuran Cloud with %s: %s",
                surah,
                edition_id,
                exc,
            )
            return None

        payload = response.json()
        if payload.get("status") != "OK":
            logging.warning(
                "AlQuran Cloud error for surah %s/%s: %s",
                surah,
                edition_id,
                payload,
            )
            return None
        return payload

    async def get_passage(
        self,
        passage: str,
        version: str = DEFAULT_QURAN_VERSION,
        inline_details: bool = False,
    ) -> str | InlinePassageResult | None:
        reference = parse_quran_reference(passage)
        if reference is None:
            return EMPTY

        edition_id = get_alquran_cloud_edition_id(version)
        if edition_id is None:
            logging.warning("No AlQuran Cloud edition configured for %s", version)
            return None

        async def fetch_surah(
            surah: int, start_ayah: int | None, end_ayah: int | None
        ) -> list[dict[str, object]] | None:
            payload = await self._fetch_surah_payload(surah, edition_id)
            return None if payload is None else _extract_ayahs(payload)

        return await build_quran_passage_result(
            reference,
            version,
            inline_details,
            fetch_surah=fetch_surah,
            text_getter=lambda ayah: str(ayah.get("text") or "").strip(),
            header_url=build_quran_passage_url(reference, version),
        )
