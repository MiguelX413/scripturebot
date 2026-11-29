import asyncio
import json
import re
from dataclasses import dataclass
from html import unescape

import httpx
from bs4 import BeautifulSoup

from scripturebot.json_compat import loads as json_loads
from scripturebot.parsing import (
    build_passage_header,
    find_requested_book,
    format_numbered_verse_text,
    superscript_leading_verse_numbers,
)
from scripturebot.services.common import build_passage_result
from scripturebot.services.http import HttpService
from scripturebot.state import (
    DEFAULT_BIBLE_VERSION,
    EMPTY,
    InlinePassageResult,
)

_BIBLE_COM_SCRAPER_BASE_URL = "https://www.bible.com/bible"
_BIBLE_COM_PUBLIC_BASE_URL = "https://bible.com/bible"
_YOUVERSION_API_BASE_URL = "https://api.youversion.com/v1"
BIBLE_COM_VERSION_IDS: dict[str, int] = {
    "BSB": 3034,
    "CPDV": 42,
    "EASY": 2079,
    "FBV": 1932,
    "GNA2025": 67,
    "GNADC25": 1665,
    "HDEL": 2220,
    "HMOD": 2221,
    "LSV": 2660,
    "MHNT2020": 380,
    "NASB1995": 100,
    "PEV": 2530,
    "TCENT": 3427,
    "TKA": 1981,
    "TMA": 1714,
    "TMA-C": 3275,
    "TPT": 1849,
    "WMB": 1209,
    "WMBBE": 1207,
}
_VERSE_FETCH_BATCH_SIZE = 8
_USFM_VERSE_PATTERN = re.compile(r"^[1-3]?[A-Z]{3}\.\d+\.(\d+)$")
_FIRST_VERSE_CHAPTER_ROUTE_VERSION_IDS = frozenset({380})
BIBLE_COM_USFM_BY_BOOK_SLUG: dict[str, str] = {
    "genesis": "GEN",
    "exodus": "EXO",
    "leviticus": "LEV",
    "numbers": "NUM",
    "deuteronomy": "DEU",
    "joshua": "JOS",
    "judges": "JDG",
    "ruth": "RUT",
    "1samuel": "1SA",
    "2samuel": "2SA",
    "1kings": "1KI",
    "2kings": "2KI",
    "1chronicles": "1CH",
    "2chronicles": "2CH",
    "ezra": "EZR",
    "nehemiah": "NEH",
    "esther": "EST",
    "job": "JOB",
    "psalm": "PSA",
    "proverbs": "PRO",
    "ecclesiastes": "ECC",
    "songofsolomon": "SNG",
    "isaiah": "ISA",
    "jeremiah": "JER",
    "lamentations": "LAM",
    "ezekiel": "EZK",
    "daniel": "DAN",
    "hosea": "HOS",
    "joel": "JOL",
    "amos": "AMO",
    "obadiah": "OBA",
    "jonah": "JON",
    "micah": "MIC",
    "nahum": "NAM",
    "habakkuk": "HAB",
    "zephaniah": "ZEP",
    "haggai": "HAG",
    "zechariah": "ZEC",
    "malachi": "MAL",
    "matthew": "MAT",
    "mark": "MRK",
    "luke": "LUK",
    "john": "JHN",
    "acts": "ACT",
    "romans": "ROM",
    "1corinthians": "1CO",
    "2corinthians": "2CO",
    "galatians": "GAL",
    "ephesians": "EPH",
    "philippians": "PHP",
    "colossians": "COL",
    "1thessalonians": "1TH",
    "2thessalonians": "2TH",
    "1timothy": "1TI",
    "2timothy": "2TI",
    "titus": "TIT",
    "philemon": "PHM",
    "hebrews": "HEB",
    "james": "JAS",
    "1peter": "1PE",
    "2peter": "2PE",
    "1john": "1JN",
    "2john": "2JN",
    "3john": "3JN",
    "jude": "JUD",
    "revelation": "REV",
    "tobit": "TOB",
    "judith": "JDT",
    "additionstoesther": "ESG",
    "wisdom": "WIS",
    "sirach": "SIR",
    "baruch": "BAR",
    "letterofjeremiah": "LJE",
    "prayerofazariah": "S3Y",
    "susanna": "SUS",
    "belandthedragon": "BEL",
    "1maccabees": "1MA",
    "2maccabees": "2MA",
}


@dataclass(frozen=True)
class BibleComReference:
    book_slug: str
    book_title: str
    book_usfm: str
    start_chapter: int
    start_verse: int | None
    end_chapter: int
    end_verse: int | None


def normalize_block_text(text: str) -> str:
    return " ".join(unescape(text).split()).strip()


def _semantic_classes(tag) -> set[str]:
    classes = set(tag.get("class") or [])
    return classes | {
        css_class.rsplit("__", 1)[-1] for css_class in classes if "__" in css_class
    }


def parse_bible_com_reference(passage: str) -> BibleComReference | None:
    normalized = " ".join(str(passage).split()).strip()
    if not normalized:
        return None

    requested_book = find_requested_book(normalized)
    if requested_book is None:
        return None

    book_slug, book_title = requested_book
    book_usfm = BIBLE_COM_USFM_BY_BOOK_SLUG.get(book_slug)
    if book_usfm is None:
        return None

    match = re.fullmatch(
        r"(?i)(.+?)\s+(\d+)(?::(\d+))?(?:-(?:(\d+):)?(\d+))?$",
        normalized,
    )
    if match is None:
        chapter_match = re.fullmatch(r"(?i)(.+?)\s+(\d+)(?:-(\d+))?$", normalized)
        if chapter_match is None:
            return None
        return BibleComReference(
            book_slug=book_slug,
            book_title=book_title,
            book_usfm=book_usfm,
            start_chapter=int(chapter_match.group(2)),
            start_verse=None,
            end_chapter=int(chapter_match.group(3) or chapter_match.group(2)),
            end_verse=None,
        )

    start_chapter = int(match.group(2))
    start_verse = int(match.group(3)) if match.group(3) else None
    if start_verse is None and match.group(4) is None and match.group(5) is not None:
        end_chapter = int(match.group(5))
        end_verse = None
    else:
        end_chapter = int(match.group(4) or start_chapter)
        end_verse = int(match.group(5)) if match.group(5) else start_verse

    if end_chapter < start_chapter:
        return None
    if (
        end_chapter == start_chapter
        and start_verse
        and end_verse
        and end_verse < start_verse
    ):
        return None

    return BibleComReference(
        book_slug=book_slug,
        book_title=book_title,
        book_usfm=book_usfm,
        start_chapter=start_chapter,
        start_verse=start_verse,
        end_chapter=end_chapter,
        end_verse=end_verse,
    )


def _build_usfm_reference(reference: BibleComReference) -> str:
    base = f"{reference.book_usfm}.{reference.start_chapter}"
    if (
        reference.start_verse is None
        and reference.end_chapter == reference.start_chapter
    ):
        return base
    if (
        reference.start_verse is None
        and reference.end_verse is None
        and reference.end_chapter != reference.start_chapter
    ):
        return base
    if reference.end_chapter == reference.start_chapter:
        if reference.start_verse is None:
            return base
        if reference.end_verse is None or reference.end_verse == reference.start_verse:
            return f"{base}.{reference.start_verse}"
        return f"{base}.{reference.start_verse}-{reference.end_verse}"
    if reference.start_verse is None:
        return base
    if reference.end_verse is None:
        return f"{base}.{reference.start_verse}"
    return (
        f"{base}.{reference.start_verse}-{reference.end_chapter}.{reference.end_verse}"
    )


def _build_scraper_chapter_reference(
    version_id: int, book_usfm: str, chapter_number: int
) -> str:
    reference = f"{book_usfm}.{chapter_number}"
    if version_id in _FIRST_VERSE_CHAPTER_ROUTE_VERSION_IDS:
        return f"{reference}_1"
    return reference


def build_bible_com_passage_url(
    passage: str, version: str = DEFAULT_BIBLE_VERSION
) -> str | None:
    reference = parse_bible_com_reference(passage)
    version_id = BIBLE_COM_VERSION_IDS.get(version.upper())
    if reference is None or version_id is None:
        return None
    usfm_reference = _build_usfm_reference(reference)
    if (
        reference.start_verse is None
        and reference.start_chapter == reference.end_chapter
    ):
        usfm_reference = _build_scraper_chapter_reference(
            version_id, reference.book_usfm, reference.start_chapter
        )
    return f"{_BIBLE_COM_PUBLIC_BASE_URL}/{version_id}/{usfm_reference}"


def _extract_page_props(html: str) -> dict | None:
    soup = BeautifulSoup(html, "lxml")
    next_data = soup.find("script", id="__NEXT_DATA__")
    if next_data is None or not next_data.string:
        return None
    try:
        payload = json_loads(next_data.string)
    except json.JSONDecodeError:
        return None
    return payload.get("props", {}).get("pageProps")


def extract_chapter_content(html: str) -> str | None:
    page_props = _extract_page_props(html)
    if page_props is None:
        return None
    chapter_info = page_props.get("chapterInfo") or {}
    content = chapter_info.get("content")
    if not isinstance(content, str) or not content.strip():
        return None
    return content


def extract_verse_entries(html: str) -> list[tuple[list[str], str]]:
    page_props = _extract_page_props(html)
    if page_props is None:
        return []

    raw_entries = page_props.get("verses")
    if not isinstance(raw_entries, list):
        return []

    entries: list[tuple[list[str], str]] = []
    for raw_entry in raw_entries:
        if not isinstance(raw_entry, dict):
            continue
        raw_content = raw_entry.get("content")
        raw_reference = raw_entry.get("reference")
        if not isinstance(raw_content, str) or not isinstance(raw_reference, dict):
            continue
        raw_usfm = raw_reference.get("usfm")
        if not isinstance(raw_usfm, list):
            continue
        usfm = [value for value in raw_usfm if isinstance(value, str)]
        content = normalize_block_text(BeautifulSoup(raw_content, "lxml").get_text(""))
        if usfm and content:
            entries.append((usfm, content))
    return entries


def parse_chapter_content(
    content_html: str,
    *,
    start_verse: int | None = None,
    end_verse: int | None = None,
) -> list[str]:
    soup = BeautifulSoup(content_html, "lxml")
    chapter = soup.select_one(".chapter")
    if chapter is None:
        chapter = next(
            (
                candidate
                for candidate in soup.find_all("div")
                if "chapter" in _semantic_classes(candidate)
            ),
            None,
        )
    if chapter is None:
        return []

    blocks: list[str] = []
    pending_headings: list[str] = []
    current_content_index: int | None = None
    include_continuations: bool | None = None
    last_verse_number: int | None = None
    for child in chapter.find_all("div", recursive=False):
        classes = _semantic_classes(child)
        if "label" in classes:
            continue
        if "note" in classes:
            continue
        if "cl" in classes or any(
            css_class.startswith(("ms", "s")) for css_class in classes
        ):
            heading = normalize_block_text(child.get_text(" ", strip=True))
            if heading:
                pending_headings.append(heading)
            continue
        if not classes.intersection({"p", "q", "m", "pi", "li", "pc", "pm", "mi"}):
            continue

        verse_parts: list[str] = []
        continues_previous_verse = False
        verse_nodes = child.select("span[data-usfm]")
        for verse in verse_nodes:
            data_usfm = verse.get("data-usfm", "")
            if not isinstance(data_usfm, str):
                continue
            try:
                verse_number = int(data_usfm.rsplit(".", 1)[-1])
            except ValueError:
                continue
            if start_verse is not None and verse_number < start_verse:
                continue
            if end_verse is not None and verse_number > end_verse:
                continue

            content_nodes = [
                candidate
                for candidate in verse.find_all("span", recursive=False)
                if "content" in _semantic_classes(candidate)
            ]
            if not content_nodes:
                continue
            text = normalize_block_text(
                " ".join(content.get_text(" ", strip=True) for content in content_nodes)
            )
            if not text:
                continue
            if verse_number == last_verse_number:
                continues_previous_verse = not verse_parts
                verse_parts.append(text)
            else:
                verse_parts.append(format_numbered_verse_text(verse_number, text))
                last_verse_number = verse_number

        if verse_parts:
            if continues_previous_verse and current_content_index is not None:
                blocks[current_content_index] = (
                    f"{blocks[current_content_index]}\n{' '.join(verse_parts).strip()}"
                )
            else:
                if pending_headings:
                    blocks.extend(pending_headings)
                    pending_headings = []
                blocks.append(" ".join(verse_parts).strip())
                current_content_index = len(blocks) - 1
            include_continuations = True
            continue
        if verse_nodes:
            current_content_index = None
            include_continuations = False
            continue

        for note in child.select(".note"):
            note.decompose()

        text = normalize_block_text(child.get_text(" ", strip=True))
        if not text:
            continue

        verse_match = re.match(r"^(\d+)\b", text)
        if verse_match:
            verse_number = int(verse_match.group(1))
            if start_verse is not None and verse_number < start_verse:
                include_continuations = False
                continue
            if end_verse is not None and verse_number > end_verse:
                include_continuations = False
                continue
            if pending_headings:
                blocks.extend(pending_headings)
                pending_headings = []
            blocks.append(superscript_leading_verse_numbers(text))
            current_content_index = len(blocks) - 1
            include_continuations = True
            last_verse_number = verse_number
            continue

        if include_continuations is False:
            continue
        if current_content_index is not None:
            blocks[current_content_index] = f"{blocks[current_content_index]}\n{text}"
        else:
            if pending_headings:
                blocks.extend(pending_headings)
                pending_headings = []
            blocks.append(text)
            current_content_index = len(blocks) - 1

    return blocks


class BibleComClient(HttpService):
    def __init__(
        self,
        client=None,
        *,
        backend: str = "scraper",
        app_key: str | None = None,
    ):
        if backend not in {"auto", "scraper", "api"}:
            raise ValueError('Bible.com backend must be "auto", "scraper", or "api".')
        self._scraper_fallback = backend == "auto"
        if backend == "auto":
            backend = "api" if app_key else "scraper"
        if backend == "api" and not app_key:
            raise ValueError("YouVersion API access requires YVP_APP_KEY.")
        super().__init__(client)
        self.backend = backend
        self.app_key = app_key

    async def _fetch_api_content(
        self,
        version_id: int,
        passage_id: str,
    ) -> str | None:
        if self.app_key is None:
            return None
        try:
            response = await self._client.get(
                f"{_YOUVERSION_API_BASE_URL}/bibles/{version_id}/passages/{passage_id}",
                headers={"X-YVP-App-Key": self.app_key},
                params={
                    "format": "text",
                    "include_headings": "true",
                    "include_notes": "false",
                },
            )
            response.raise_for_status()
            payload = json_loads(response.text)
        except httpx.HTTPError, json.JSONDecodeError, TypeError:
            return None
        if not isinstance(payload, dict):
            return None
        content = payload.get("content")
        if not isinstance(content, str) or not content.strip():
            return None
        return content

    async def _get_api_passage(
        self,
        passage: str,
        version: str,
        version_id: int,
        reference: BibleComReference,
        inline_details: bool,
    ) -> str | InlinePassageResult:
        if (
            reference.start_chapter != reference.end_chapter
            and reference.start_verse is not None
        ):
            passage_ids = [_build_usfm_reference(reference)]
        else:
            passage_ids = [
                (
                    _build_usfm_reference(reference)
                    if reference.start_chapter == reference.end_chapter
                    else f"{reference.book_usfm}.{chapter_number}"
                )
                for chapter_number in range(
                    reference.start_chapter, reference.end_chapter + 1
                )
            ]

        contents = await asyncio.gather(
            *(
                self._fetch_api_content(version_id, passage_id)
                for passage_id in passage_ids
            )
        )
        if any(content is None for content in contents):
            return EMPTY
        blocks = [
            superscript_leading_verse_numbers(line)
            for content in contents
            if content
            for raw_line in content.splitlines()
            if (line := normalize_block_text(raw_line))
        ]
        if not blocks:
            return EMPTY
        return build_passage_result(
            build_passage_header(passage, version),
            blocks,
            result_id=f"{passage}/{version}",
            inline_details=inline_details,
        )

    async def _fetch_numbered_verses(
        self,
        version_id: int,
        verse_references: list[str],
        entries: list[tuple[list[str], str]],
    ) -> list[str]:
        content_by_reference = {
            references[0]: content
            for references, content in entries
            if len(references) == 1
        }
        missing_references = [
            reference
            for reference in verse_references
            if reference not in content_by_reference
        ]

        for offset in range(0, len(missing_references), _VERSE_FETCH_BATCH_SIZE):
            batch = missing_references[offset : offset + _VERSE_FETCH_BATCH_SIZE]
            pages = await asyncio.gather(
                *(
                    self.fetch_text(
                        f"{_BIBLE_COM_SCRAPER_BASE_URL}/{version_id}/{reference}"
                    )
                    for reference in batch
                )
            )
            for reference, html in zip(batch, pages, strict=True):
                if html is None:
                    return []
                verse_entries = extract_verse_entries(html)
                content = next(
                    (
                        entry_content
                        for references, entry_content in verse_entries
                        if references == [reference]
                    ),
                    None,
                )
                if content is None:
                    return []
                content_by_reference[reference] = content

        numbered_verses: list[str] = []
        for reference in verse_references:
            match = _USFM_VERSE_PATTERN.fullmatch(reference)
            content = content_by_reference.get(reference)
            if match is None or content is None:
                return []
            numbered_verses.append(
                format_numbered_verse_text(int(match.group(1)), content)
            )
        return numbered_verses

    async def get_passage(
        self,
        passage: str,
        version: str = DEFAULT_BIBLE_VERSION,
        inline_details: bool = False,
    ) -> str | InlinePassageResult | None:
        reference = parse_bible_com_reference(passage)
        version_id = BIBLE_COM_VERSION_IDS.get(version.upper())
        if reference is None or version_id is None:
            return None

        if self.backend == "api":
            api_result = await self._get_api_passage(
                passage,
                version,
                version_id,
                reference,
                inline_details,
            )
            if not self._scraper_fallback or api_result not in (None, EMPTY):
                return api_result

        blocks: list[str] = []
        for chapter_number in range(reference.start_chapter, reference.end_chapter + 1):
            chapter_reference = _build_scraper_chapter_reference(
                version_id, reference.book_usfm, chapter_number
            )
            url = f"{_BIBLE_COM_SCRAPER_BASE_URL}/{version_id}/{chapter_reference}"
            html = await self.fetch_text(url)
            if html is None:
                return None
            content_html = extract_chapter_content(html)
            chapter_start_verse = (
                reference.start_verse
                if chapter_number == reference.start_chapter
                else None
            )
            chapter_end_verse = (
                reference.end_verse if chapter_number == reference.end_chapter else None
            )
            chapter_blocks = parse_chapter_content(
                content_html or html,
                start_verse=chapter_start_verse,
                end_verse=chapter_end_verse,
            )
            if chapter_blocks:
                blocks.extend(chapter_blocks)
                continue

            entries = extract_verse_entries(html)
            verse_prefix = f"{reference.book_usfm}.{chapter_number}."
            verse_references = list(
                dict.fromkeys(
                    usfm
                    for references, _ in entries
                    for usfm in references
                    if usfm.startswith(verse_prefix)
                    and (match := _USFM_VERSE_PATTERN.fullmatch(usfm)) is not None
                    and (
                        chapter_start_verse is None
                        or int(match.group(1)) >= chapter_start_verse
                    )
                    and (
                        chapter_end_verse is None
                        or int(match.group(1)) <= chapter_end_verse
                    )
                )
            )
            if (
                not verse_references
                and chapter_start_verse is not None
                and chapter_end_verse is not None
            ):
                verse_references = [
                    f"{verse_prefix}{verse_number}"
                    for verse_number in range(
                        chapter_start_verse, chapter_end_verse + 1
                    )
                ]
            numbered_verses = await self._fetch_numbered_verses(
                version_id, verse_references, entries
            )
            chapter_blocks = [" ".join(numbered_verses)] if numbered_verses else []
            blocks.extend(chapter_blocks)

        if not blocks:
            return EMPTY

        header = build_passage_header(passage, version)
        return build_passage_result(
            header,
            blocks,
            result_id=f"{passage}/{version}",
            inline_details=inline_details,
        )
