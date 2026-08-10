import json
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from json_compat import loads as json_loads
from parsing import (
    build_passage_header,
    find_requested_book,
    normalize_display_reference,
    normalize_reference_lookup_key,
    register_runtime_books,
    superscript_leading_verse_numbers,
    to_sup,
)
from services.common import build_passage_result
from state import DEFAULT_BIBLE_VERSION, EMPTY, InlinePassageResult
from versions import (
    BookData,
    LanguageCode,
    ScriptureSystemId,
    Version,
    register_runtime_book_slugs,
    register_runtime_version,
)

OFFLINE_BIBLES_PATH = Path(__file__).resolve().parent.parent / "offline"

DBL_LANGUAGE_CODES = {
    "eng": LanguageCode.EN,
    "grc": LanguageCode.GRC,
    "heb": LanguageCode.HE,
}

USFM_BOOKS: dict[str, tuple[str, str]] = {
    "GEN": ("Genesis", "genesis"),
    "EXO": ("Exodus", "exodus"),
    "LEV": ("Leviticus", "leviticus"),
    "NUM": ("Numbers", "numbers"),
    "DEU": ("Deuteronomy", "deuteronomy"),
    "JOS": ("Joshua", "joshua"),
    "JDG": ("Judges", "judges"),
    "RUT": ("Ruth", "ruth"),
    "1SA": ("1 Samuel", "1samuel"),
    "2SA": ("2 Samuel", "2samuel"),
    "1KI": ("1 Kings", "1kings"),
    "2KI": ("2 Kings", "2kings"),
    "1CH": ("1 Chronicles", "1chronicles"),
    "2CH": ("2 Chronicles", "2chronicles"),
    "EZR": ("Ezra", "ezra"),
    "NEH": ("Nehemiah", "nehemiah"),
    "EST": ("Esther", "esther"),
    "ESG": ("Esther", "esther"),
    "JOB": ("Job", "job"),
    "PSA": ("Psalm", "psalm"),
    "PRO": ("Proverbs", "proverbs"),
    "ECC": ("Ecclesiastes", "ecclesiastes"),
    "SNG": ("Song of Solomon", "songofsolomon"),
    "ISA": ("Isaiah", "isaiah"),
    "JER": ("Jeremiah", "jeremiah"),
    "LAM": ("Lamentations", "lamentations"),
    "EZK": ("Ezekiel", "ezekiel"),
    "DAN": ("Daniel", "daniel"),
    "DAG": ("Daniel", "daniel"),
    "HOS": ("Hosea", "hosea"),
    "JOL": ("Joel", "joel"),
    "AMO": ("Amos", "amos"),
    "OBA": ("Obadiah", "obadiah"),
    "JON": ("Jonah", "jonah"),
    "MIC": ("Micah", "micah"),
    "NAM": ("Nahum", "nahum"),
    "HAB": ("Habakkuk", "habakkuk"),
    "ZEP": ("Zephaniah", "zephaniah"),
    "HAG": ("Haggai", "haggai"),
    "ZEC": ("Zechariah", "zechariah"),
    "MAL": ("Malachi", "malachi"),
    "MAT": ("Matthew", "matthew"),
    "MRK": ("Mark", "mark"),
    "LUK": ("Luke", "luke"),
    "JHN": ("John", "john"),
    "ACT": ("Acts", "acts"),
    "ROM": ("Romans", "romans"),
    "1CO": ("1 Corinthians", "1corinthians"),
    "2CO": ("2 Corinthians", "2corinthians"),
    "GAL": ("Galatians", "galatians"),
    "EPH": ("Ephesians", "ephesians"),
    "PHP": ("Philippians", "philippians"),
    "COL": ("Colossians", "colossians"),
    "1TH": ("1 Thessalonians", "1thessalonians"),
    "2TH": ("2 Thessalonians", "2thessalonians"),
    "1TI": ("1 Timothy", "1timothy"),
    "2TI": ("2 Timothy", "2timothy"),
    "TIT": ("Titus", "titus"),
    "PHM": ("Philemon", "philemon"),
    "HEB": ("Hebrews", "hebrews"),
    "JAS": ("James", "james"),
    "1PE": ("1 Peter", "1peter"),
    "2PE": ("2 Peter", "2peter"),
    "1JN": ("1 John", "1john"),
    "2JN": ("2 John", "2john"),
    "3JN": ("3 John", "3john"),
    "JUD": ("Jude", "jude"),
    "REV": ("Revelation", "revelation"),
    "TOB": ("Tobit", "tobit"),
    "JDT": ("Judith", "judith"),
    "WIS": ("Wisdom", "wisdom"),
    "SIR": ("Sirach", "sirach"),
    "BAR": ("Baruch", "baruch"),
    "LJE": ("Letter of Jeremiah", "letterofjeremiah"),
    "SUS": ("Susanna", "susanna"),
    "BEL": ("Bel and the Dragon", "belandthedragon"),
    "MAN": ("Prayer of Manasseh", "prayerofmanasseh"),
    "1ES": ("1 Esdras", "1esdras"),
    "2ES": ("2 Esdras", "2esdras"),
    "1MA": ("1 Maccabees", "1maccabees"),
    "2MA": ("2 Maccabees", "2maccabees"),
    "3MA": ("3 Maccabees", "3maccabees"),
    "4MA": ("4 Maccabees", "4maccabees"),
}


@dataclass(frozen=True)
class LocalSourceLinks:
    work_url: str | None
    chapter_urls: tuple[str | None, ...]


LOCAL_SOURCE_URLS: dict[str, dict[str, LocalSourceLinks]] = {}


@dataclass(frozen=True)
class LocalVersionMetadata:
    code: str
    name: str
    language: LanguageCode
    scripture_system: ScriptureSystemId
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class LocalBookMetadata:
    version_code: str
    book: BookData
    path: Path
    source_links: LocalSourceLinks
    content_format: str = "json"


@dataclass(frozen=True)
class LocalPassageBlock:
    text: str
    is_verse: bool


def _normalize_local_text(value) -> list[LocalPassageBlock]:
    if isinstance(value, str):
        text = superscript_leading_verse_numbers(value)
        return [LocalPassageBlock(text, is_verse=True)] if text else []
    if isinstance(value, list):
        result: list[LocalPassageBlock] = []
        for item in value:
            if isinstance(item, str):
                text = superscript_leading_verse_numbers(item)
                if text:
                    result.append(LocalPassageBlock(text, is_verse=True))
        return result
    return []


def _normalize_local_headers(value: object) -> list[str]:
    if isinstance(value, Sequence) and not isinstance(value, str):
        result: list[str] = []
        for item in value:
            if isinstance(item, str):
                header = item.strip()
                if header:
                    result.append(header)
        return result
    return []


def _strip_leading_verse_number(text: str, verse: int) -> str:
    normalized = text.strip()
    if not normalized:
        return ""
    return re.sub(
        rf"^{verse}(?:-\d+)?\s+",
        "",
        normalized,
        count=1,
    ).strip()


def _format_structured_local_verse(chapter: int, verse: int, text: str) -> str:
    verse_text = _strip_leading_verse_number(text, verse)
    if not verse_text:
        return ""
    marker = str(chapter) if verse == 1 else to_sup(str(verse))
    return f"{marker} {verse_text}"


def _normalize_local_passage_part(entry: object) -> list[LocalPassageBlock]:
    if isinstance(entry, LocalPassageBlock):
        return [entry]
    if isinstance(entry, dict):
        parts: list[LocalPassageBlock] = []
        chapter = entry.get("chapter")
        verse = entry.get("verse")
        text = entry.get("text")
        if (
            isinstance(chapter, int)
            and isinstance(verse, int)
            and isinstance(text, str)
        ):
            formatted = _format_structured_local_verse(chapter, verse, text)
            if formatted:
                parts.append(LocalPassageBlock(formatted, is_verse=True))
        return parts
    if isinstance(entry, Sequence) and not isinstance(entry, str):
        parts = []
        for item in entry:
            parts.extend(_normalize_local_passage_part(item))
        return parts
    return _normalize_local_text(entry)


def _join_local_passage_blocks(blocks: Sequence[LocalPassageBlock]) -> str:
    paragraphs: list[str] = []
    verse_run: list[str] = []

    for block in blocks:
        if block.is_verse:
            verse_run.append(block.text)
            continue
        if verse_run:
            paragraphs.append("\n".join(verse_run))
            verse_run.clear()
        paragraphs.append(block.text)

    if verse_run:
        paragraphs.append("\n".join(verse_run))
    return "\n\n".join(paragraphs)


def _parse_reference_components(
    reference: str,
) -> tuple[str, int, int | None, int, int | None] | None:
    requested_book = find_requested_book(reference)
    if requested_book is None:
        return None

    _, book_title = requested_book
    normalized = " ".join(reference.split()).strip()
    chapter_match = re.fullmatch(
        rf"{re.escape(book_title)}\s+(\d+)(?:-(\d+))?$", normalized
    )
    if chapter_match is not None:
        start_chapter = int(chapter_match.group(1))
        end_chapter = int(chapter_match.group(2) or start_chapter)
        return book_title, start_chapter, None, end_chapter, None

    match = re.fullmatch(
        rf"{re.escape(book_title)}\s+(\d+)(?::(\d+))?(?:-(?:(\d+):)?(\d+))?$",
        normalized,
    )
    if match is None:
        return None

    start_chapter = int(match.group(1))
    start_verse = int(match.group(2)) if match.group(2) else None
    end_verse: int | None
    if match.group(4) is not None:
        end_chapter = int(match.group(3) or start_chapter)
        end_verse = int(match.group(4))
    else:
        end_chapter = start_chapter
        end_verse = start_verse

    return book_title, start_chapter, start_verse, end_chapter, end_verse


def _verse_sort_key(reference: str) -> tuple[int, int]:
    match = re.search(r"(\d+):(\d+)$", reference)
    if match is None:
        return 0, 0
    return int(match.group(1)), int(match.group(2))


def _format_composed_reference(
    book_title: str,
    start_chapter: int,
    start_verse: int | None,
    end_chapter: int,
    end_verse: int | None,
) -> str:
    if start_verse is None and end_verse is None:
        if start_chapter == end_chapter:
            return f"{book_title} {start_chapter}"
        return normalize_display_reference(
            f"{book_title} {start_chapter}-{end_chapter}"
        )

    start = f"{book_title} {start_chapter}"
    if start_verse is not None:
        start = f"{start}:{start_verse}"

    if start_chapter == end_chapter and start_verse == end_verse:
        return start
    if (
        start_chapter == end_chapter
        and start_verse is not None
        and end_verse is not None
    ):
        return normalize_display_reference(f"{start}-{end_verse}")

    end = str(end_chapter)
    if end_verse is not None:
        end = f"{end}:{end_verse}"
    return normalize_display_reference(f"{start}-{end}")


def _compose_local_passage(
    passage: str, entries: dict[str, tuple[str, object]]
) -> tuple[str, list[object]] | None:
    components = _parse_reference_components(passage)
    if components is None:
        return None

    book_title, start_chapter, start_verse, end_chapter, end_verse = components
    verse_entries: list[tuple[str, object]] = []
    for original_reference, entry in entries.values():
        parsed = _parse_reference_components(original_reference)
        if parsed is None:
            continue
        (
            entry_book_title,
            entry_start_chapter,
            entry_start_verse,
            entry_end_chapter,
            entry_end_verse,
        ) = parsed
        if (
            entry_book_title != book_title
            or entry_start_verse is None
            or entry_end_verse is None
            or entry_start_chapter != entry_end_chapter
            or entry_start_verse != entry_end_verse
        ):
            continue
        if entry_start_chapter < start_chapter or entry_start_chapter > end_chapter:
            continue
        if (
            start_verse is not None
            and entry_start_chapter == start_chapter
            and entry_start_verse < start_verse
        ):
            continue
        if (
            end_verse is not None
            and entry_start_chapter == end_chapter
            and entry_start_verse > end_verse
        ):
            continue
        verse_entries.append((original_reference, entry))

    if not verse_entries:
        return None

    verse_entries.sort(key=lambda item: _verse_sort_key(item[0]))
    text_entries = [entry for _, entry in verse_entries]
    if not any(_normalize_local_passage_part(entry) for entry in text_entries):
        return None

    reference_title = _format_composed_reference(
        book_title, start_chapter, start_verse, end_chapter, end_verse
    )
    return reference_title, text_entries


def _entries_from_chapters(
    book_title: str, chapters: object
) -> dict[str, tuple[str, object]] | None:
    if not isinstance(chapters, list):
        return None

    entries: dict[str, tuple[str, object]] = {}
    work_zero: tuple[object, ...] = ()
    for chapter_index, chapter in enumerate(chapters):
        if chapter is None:
            continue
        if not isinstance(chapter, dict):
            return None

        verses = chapter.get("verses")
        headers = chapter.get("headers", {})
        if not isinstance(verses, list):
            return None
        if not isinstance(headers, Mapping):
            return None

        normalized_headers: dict[int, list[str]] = {}
        for raw_verse, raw_headers in headers.items():
            try:
                verse_number = int(raw_verse)
            except TypeError, ValueError:
                return None
            if verse_number < 0:
                return None
            if not isinstance(raw_headers, list):
                return None
            header_values = _normalize_local_headers(raw_headers)
            if not header_values:
                continue
            normalized_headers[verse_number] = header_values

        for verse in verses:
            if verse is not None and not isinstance(verse, str):
                return None

        chapter_number = chapter_index
        zero_text = verses[0].strip() if verses and verses[0] else ""
        zero_content: list[object] = [
            *(
                LocalPassageBlock(header, is_verse=False)
                for header in normalized_headers.get(0, ())
            ),
            *([LocalPassageBlock(zero_text, is_verse=False)] if zero_text else []),
        ]

        if chapter_number == 0:
            if any(verse is not None for verse in verses[1:]):
                return None
            work_zero = tuple(zero_content)
            continue

        for verse_index, verse in enumerate(verses):
            if verse_index == 0:
                continue
            if verse is None:
                continue
            if not isinstance(verse, str):
                return None
            reference = f"{book_title} {chapter_number}:{verse_index}"
            entry: list[object] = []
            if chapter_number == 1 and verse_index == 1:
                entry.extend(work_zero)
            if verse_index == 1:
                entry.extend(zero_content)
            entry.extend(
                LocalPassageBlock(header, is_verse=False)
                for header in normalized_headers.get(verse_index, ())
            )
            entry.append(
                {
                    "chapter": chapter_number,
                    "verse": verse_index,
                    "text": verse,
                }
            )
            entries[normalize_reference_lookup_key(reference)] = (
                reference,
                tuple(entry),
            )
    return entries


def _xml_text(element: ET.Element | None) -> str | None:
    if element is None or element.text is None:
        return None
    value = element.text.strip()
    return value or None


def _parse_usx_entries(path: Path, book_title: str) -> dict[str, tuple[str, object]]:
    root = ET.parse(path).getroot()
    entries: dict[str, tuple[str, object]] = {}
    current_reference: str | None = None
    current_chapter: int | None = None
    current_verse: int | None = None
    text_parts: list[str] = []

    def flush() -> None:
        nonlocal current_reference, current_chapter, current_verse, text_parts
        if current_reference is not None and current_chapter is not None:
            assert current_verse is not None
            text = re.sub(r"\s+", " ", "".join(text_parts)).strip()
            if text:
                key = normalize_reference_lookup_key(current_reference)
                existing = entries.get(key)
                if existing is not None and isinstance(existing[1], dict):
                    existing_text = existing[1].get("text")
                    if isinstance(existing_text, str):
                        text = f"{existing_text} {text}"
                entries[key] = (
                    current_reference,
                    {
                        "chapter": current_chapter,
                        "verse": current_verse,
                        "text": text,
                    },
                )
        current_reference = None
        current_chapter = None
        current_verse = None
        text_parts = []

    def walk(element: ET.Element) -> None:
        nonlocal current_reference, current_chapter, current_verse
        for child in element:
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "verse":
                sid = child.get("sid")
                if sid:
                    flush()
                    match = re.fullmatch(r"\S+\s+(\d+):(\d+)[a-z]?", sid)
                    if match is not None:
                        current_chapter = int(match.group(1))
                        current_verse = int(match.group(2))
                        current_reference = (
                            f"{book_title} {current_chapter}:{current_verse}"
                        )
                elif child.get("eid"):
                    flush()
            elif tag not in {"figure", "note", "ref", "sidebar"}:
                if current_reference is not None and child.text:
                    text_parts.append(child.text)
                walk(child)
            if current_reference is not None and child.tail:
                text_parts.append(child.tail)

    walk(root)
    flush()
    return entries


def format_local_passage_entry(
    reference: str,
    entry,
    version: str = DEFAULT_BIBLE_VERSION,
    inline_details: bool = False,
) -> str | InlinePassageResult:
    title = reference.strip()
    description = None
    text_parts: list[LocalPassageBlock]

    if isinstance(entry, Sequence) and not isinstance(entry, str):
        text_parts = []
        for item in entry:
            text_parts.extend(_normalize_local_passage_part(item))
    elif isinstance(entry, dict):
        title = str(entry.get("title") or title).strip()
        description = entry.get("description")
        text_value = entry.get("text")
        if isinstance(text_value, Sequence) and not isinstance(text_value, str):
            text_parts = []
            for item in text_value:
                text_parts.extend(_normalize_local_passage_part(item))
        else:
            text_parts = _normalize_local_passage_part(entry)
    else:
        text_parts = _normalize_local_passage_part(entry)

    if not text_parts:
        return EMPTY

    header = build_passage_header(title, version)
    passage_body = _join_local_passage_blocks(text_parts)
    inline_description = (
        str(description).strip()
        if isinstance(description, str) and description.strip()
        else " ".join(f"{header} {passage_body}".split())[:150]
    )
    return build_passage_result(
        header,
        [passage_body],
        result_id=f"{title}/{version}",
        inline_details=inline_details,
        description=inline_description,
    )


def get_local_passage_url(passage: str, version: str) -> str | None:
    requested_book = find_requested_book(passage)
    if requested_book is None:
        return None
    book_slug, _ = requested_book
    source_links = LOCAL_SOURCE_URLS.get(version.upper(), {}).get(book_slug)
    if source_links is None:
        return None

    components = _parse_reference_components(passage)
    if components is None:
        return source_links.work_url

    _, start_chapter, _, _, _ = components
    if 0 <= start_chapter < len(source_links.chapter_urls):
        chapter_url = source_links.chapter_urls[start_chapter]
        if chapter_url:
            return chapter_url
    return source_links.work_url


class LocalBibleClient:
    def __init__(self, base_path: Path | None = None):
        self._base_path = (
            Path(base_path) if base_path is not None else OFFLINE_BIBLES_PATH
        )
        self._cache: dict[str, dict[str, tuple[str, object]]] = {}
        self._version_metadata_by_code: dict[str, LocalVersionMetadata] = {}
        self._books_by_version: dict[str, list[LocalBookMetadata]] = {}
        self._scan_offline_versions()

    async def close(self) -> None:
        return None

    def _parse_version_metadata(self, raw_data: object) -> LocalVersionMetadata | None:
        if not isinstance(raw_data, dict):
            return None

        code = raw_data.get("code")
        name = raw_data.get("name")
        language = raw_data.get("language")
        scripture_system = raw_data.get("system")
        aliases = raw_data.get("aliases", [])
        if (
            not isinstance(code, str)
            or not code.strip()
            or not isinstance(name, str)
            or not name.strip()
            or not isinstance(language, str)
            or not isinstance(scripture_system, str)
            or not isinstance(aliases, list)
        ):
            return None

        try:
            language_code = LanguageCode(language.upper())
            system_id = ScriptureSystemId(scripture_system.lower())
        except ValueError:
            return None

        return LocalVersionMetadata(
            code=code.strip().upper(),
            name=name.strip(),
            language=language_code,
            scripture_system=system_id,
            aliases=tuple(
                alias.strip()
                for alias in aliases
                if isinstance(alias, str) and alias.strip()
            ),
        )

    def _parse_book_metadata(
        self, path: Path, raw_data: object, version_code: str
    ) -> LocalBookMetadata | None:
        if not isinstance(raw_data, dict):
            return None

        title = raw_data.get("title")
        slug = raw_data.get("slug")
        aliases = raw_data.get("aliases")
        display_title = raw_data.get("display_title")
        source_url = raw_data.get("source_url")
        chapters = raw_data.get("chapters")
        passages = raw_data.get("passages")
        if (
            not isinstance(title, str)
            or not title.strip()
            or not isinstance(slug, str)
            or not slug.strip()
            or not isinstance(aliases, list)
            or not all(isinstance(alias, str) and alias.strip() for alias in aliases)
            or (
                display_title is not None
                and (not isinstance(display_title, str) or not display_title.strip())
            )
            or (
                source_url is not None
                and (not isinstance(source_url, str) or not source_url.strip())
            )
            or (not isinstance(chapters, list) and not isinstance(passages, dict))
        ):
            return None

        chapter_urls: list[str | None] = []
        if isinstance(chapters, list):
            for chapter in chapters:
                if chapter is None:
                    chapter_urls.append(None)
                    continue
                if not isinstance(chapter, dict):
                    return None
                chapter_source_url = chapter.get("source_url")
                if chapter_source_url is None:
                    chapter_urls.append(None)
                    continue
                if (
                    not isinstance(chapter_source_url, str)
                    or not chapter_source_url.strip()
                ):
                    return None
                chapter_urls.append(chapter_source_url.strip())

        book: BookData = {
            "title": title.strip(),
            "slug": slug.strip().lower(),
            "aliases": tuple(alias.strip() for alias in aliases),
        }
        if isinstance(display_title, str) and display_title.strip():
            book["display_title"] = display_title.strip()
        if isinstance(source_url, str) and source_url.strip():
            book["source_url"] = source_url.strip()

        return LocalBookMetadata(
            version_code=version_code,
            book=book,
            path=path,
            source_links=LocalSourceLinks(
                work_url=source_url.strip() if isinstance(source_url, str) else None,
                chapter_urls=tuple(chapter_urls),
            ),
        )

    def _parse_dbl_bundle(
        self, version_dir: Path
    ) -> tuple[LocalVersionMetadata, list[LocalBookMetadata]] | None:
        metadata_path = version_dir / "metadata.xml"
        try:
            root = ET.parse(metadata_path).getroot()
        except (OSError, ET.ParseError) as exc:
            logging.warning(
                "Error loading DBL metadata file %s: %s", metadata_path, exc
            )
            return None

        identification = root.find("identification")
        language = root.find("language")
        if identification is None or language is None:
            logging.warning("Invalid DBL metadata file %s", metadata_path)
            return None

        local_code = _xml_text(identification.find("abbreviationLocal"))
        standard_code = _xml_text(identification.find("abbreviation"))
        local_name = _xml_text(identification.find("nameLocal"))
        standard_name = _xml_text(identification.find("name"))
        language_iso = _xml_text(language.find("iso"))
        if not local_code or not (local_name or standard_name) or not language_iso:
            logging.warning("Incomplete DBL metadata file %s", metadata_path)
            return None

        language_code = DBL_LANGUAGE_CODES.get(language_iso.lower())
        if language_code is None:
            try:
                language_code = LanguageCode(language_iso.upper())
            except ValueError:
                logging.warning(
                    "Unsupported DBL language %s in %s", language_iso, metadata_path
                )
                return None

        code = local_code.upper()
        version_aliases: tuple[str, ...] = (
            (standard_code,) if standard_code and standard_code.upper() != code else ()
        )
        metadata = LocalVersionMetadata(
            code=code,
            name=local_name or standard_name or code,
            language=language_code,
            scripture_system=ScriptureSystemId.BIBLE,
            aliases=version_aliases,
        )

        local_book_names: dict[str, tuple[str, ...]] = {}
        for name_element in root.findall("./names/name"):
            name_id = name_element.get("id", "")
            if not name_id.startswith("book-"):
                continue
            values = tuple(
                value
                for tag in ("abbr", "short", "long")
                if (value := _xml_text(name_element.find(tag))) is not None
            )
            local_book_names[name_id[5:].upper()] = values

        books: list[LocalBookMetadata] = []
        for resource in root.findall("./manifest/resource"):
            uri = resource.get("uri", "")
            if not uri.lower().endswith(".usx"):
                continue
            path = version_dir / uri
            if not path.is_file():
                logging.warning("Missing DBL USX resource %s", path)
                continue
            usfm_code = path.stem.split("_", 1)[0].upper()
            canonical = USFM_BOOKS.get(usfm_code)
            if canonical is None:
                logging.warning("Unsupported USFM book code %s in %s", usfm_code, path)
                continue
            title, slug = canonical
            local_names = local_book_names.get(usfm_code, ())
            book_aliases: tuple[str, ...] = tuple(
                dict.fromkeys((title.lower(), usfm_code.lower(), *local_names))
            )
            book: BookData = {
                "title": title,
                "slug": slug,
                "aliases": book_aliases,
            }
            display_title = local_names[-1] if local_names else None
            if display_title and display_title.casefold() != title.casefold():
                book["display_title"] = display_title
            books.append(
                LocalBookMetadata(
                    version_code=code,
                    book=book,
                    path=path,
                    source_links=LocalSourceLinks(None, ()),
                    content_format="usx",
                )
            )

        if not books:
            logging.warning(
                "DBL bundle %s contains no supported USX books", version_dir
            )
            return None
        return metadata, books

    def _merge_books(
        self, metadata_entries: list[LocalBookMetadata]
    ) -> tuple[BookData, ...]:
        books_by_slug: dict[str, BookData] = {}
        for metadata in metadata_entries:
            book = metadata.book
            existing = books_by_slug.get(book["slug"])
            if existing is None:
                books_by_slug[book["slug"]] = book
                continue
            if existing["title"] != book["title"]:
                raise ValueError(
                    "Conflicting offline book metadata for "
                    f"{metadata.version_code}/{book['slug']}"
                )
            if existing.get("display_title") != book.get("display_title"):
                raise ValueError(
                    "Conflicting offline book display titles for "
                    f"{metadata.version_code}/{book['slug']}"
                )
            if existing.get("source_url") != book.get("source_url"):
                raise ValueError(
                    "Conflicting offline book URLs for "
                    f"{metadata.version_code}/{book['slug']}"
                )
            merged: BookData = {
                "title": book["title"],
                "slug": book["slug"],
                "aliases": tuple(dict.fromkeys(existing["aliases"] + book["aliases"])),
            }
            if "display_title" in book:
                merged["display_title"] = book["display_title"]
            if "source_url" in book:
                merged["source_url"] = book["source_url"]
            books_by_slug[book["slug"]] = merged
        return tuple(books_by_slug.values())

    def _scan_offline_versions(self) -> None:
        LOCAL_SOURCE_URLS.clear()

        if not self._base_path.exists():
            return

        for version_dir in sorted(
            path for path in self._base_path.iterdir() if path.is_dir()
        ):
            version_path = version_dir / "version.json"
            if not version_path.exists():
                metadata_path = version_dir / "metadata.xml"
                if (
                    not version_dir.name.startswith("text-")
                    or not metadata_path.exists()
                ):
                    continue
                bundle = self._parse_dbl_bundle(version_dir)
                if bundle is None:
                    continue
                dbl_metadata, dbl_books = bundle
                if dbl_metadata.code in self._version_metadata_by_code:
                    logging.warning(
                        "Duplicate offline version code %s", dbl_metadata.code
                    )
                    continue
                self._version_metadata_by_code[dbl_metadata.code] = dbl_metadata
                self._books_by_version[dbl_metadata.code] = dbl_books
                continue
            try:
                raw_version_data = json_loads(version_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                logging.warning(
                    "Error loading offline version file %s: %s", version_path, exc
                )
                continue

            json_metadata = self._parse_version_metadata(raw_version_data)
            if json_metadata is None:
                logging.warning(
                    "Invalid offline version metadata file %s", version_path
                )
                continue
            if version_dir.name.upper() != json_metadata.code:
                logging.warning(
                    "Offline version directory %s does not match code %s",
                    version_dir,
                    json_metadata.code,
                )
                continue

            self._version_metadata_by_code[json_metadata.code] = json_metadata
            books_dir = version_dir / "books"
            if not books_dir.exists():
                continue
            for path in sorted(books_dir.glob("*.json")):
                try:
                    raw_book_data = json_loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    logging.warning("Error loading offline book file %s: %s", path, exc)
                    continue

                book = self._parse_book_metadata(
                    path, raw_book_data, json_metadata.code
                )
                if book is None:
                    logging.warning("Invalid offline book metadata file %s", path)
                    continue
                self._books_by_version.setdefault(book.version_code, []).append(book)
        for version_code, version_metadata in self._version_metadata_by_code.items():
            book_metadata = self._books_by_version.get(version_code, [])
            if not book_metadata:
                continue
            try:
                registered_books = self._merge_books(book_metadata)
            except ValueError as exc:
                logging.warning("%s", exc)
                continue

            LOCAL_SOURCE_URLS[version_code] = {
                book.book["slug"]: book.source_links for book in book_metadata
            }
            register_runtime_books(registered_books, version_metadata.scripture_system)
            register_runtime_book_slugs(
                tuple(book["slug"] for book in registered_books)
            )
            register_runtime_version(
                version_metadata.scripture_system,
                version_metadata.language,
                Version.local(
                    version_metadata.name,
                    version_metadata.code,
                    frozenset(book["slug"] for book in registered_books),
                    aliases=version_metadata.aliases,
                ),
            )

    def _load_structured_book_entries(
        self, version_code: str
    ) -> dict[str, tuple[str, object]] | None:
        books = self._books_by_version.get(version_code, [])
        if not books:
            return {}

        normalized_entries: dict[str, tuple[str, object]] = {}
        for book in books:
            if book.content_format == "usx":
                try:
                    normalized_entries.update(
                        _parse_usx_entries(book.path, book.book["title"])
                    )
                except (OSError, ET.ParseError) as exc:
                    logging.warning(
                        "Error loading offline USX file %s: %s", book.path, exc
                    )
                    return None
                continue
            try:
                raw_data = json_loads(book.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                logging.warning(
                    "Error loading offline book file %s: %s", book.path, exc
                )
                return None

            chapters = raw_data.get("chapters")
            if chapters is not None:
                chapter_entries = _entries_from_chapters(book.book["title"], chapters)
                if chapter_entries is None:
                    logging.warning(
                        "Offline book file %s must contain valid chapter arrays",
                        book.path,
                    )
                    return None
                normalized_entries.update(chapter_entries)
                continue

            passages = raw_data.get("passages")
            if not isinstance(passages, dict):
                logging.warning(
                    "Offline book file %s must contain either chapters or passages",
                    book.path,
                )
                return None

            normalized_entries.update(
                {
                    normalize_reference_lookup_key(reference): (reference, entry)
                    for reference, entry in passages.items()
                    if isinstance(reference, str)
                }
            )
        return normalized_entries

    def _load_version_entries(
        self, version: str
    ) -> dict[str, tuple[str, object]] | None:
        version_code = version.upper()
        if version_code in self._cache:
            return self._cache[version_code]

        structured_entries = self._load_structured_book_entries(version_code)
        if structured_entries is None:
            return None
        self._cache[version_code] = structured_entries
        return structured_entries

    def _display_reference(self, passage: str, version: str, reference: str) -> str:
        requested_book = find_requested_book(passage)
        if requested_book is None:
            return reference
        requested_slug, _ = requested_book
        for metadata in self._books_by_version.get(version.upper(), ()):
            book = metadata.book
            if book["slug"] != requested_slug:
                continue
            display_title = book.get("display_title")
            canonical_title = book["title"]
            if not display_title:
                return reference
            if reference == canonical_title:
                return display_title
            if reference.startswith(f"{canonical_title} "):
                return f"{display_title}{reference[len(canonical_title) :]}"
            return reference
        return reference

    async def get_passage(
        self,
        passage: str,
        version: str = DEFAULT_BIBLE_VERSION,
        inline_details: bool = False,
    ) -> str | InlinePassageResult | None:
        entries = self._load_version_entries(version)
        if entries is None:
            return None

        lookup_key = normalize_reference_lookup_key(passage)
        if not lookup_key:
            return EMPTY

        entry = entries.get(lookup_key)
        if entry is None:
            composed = _compose_local_passage(passage, entries)
            if composed is None:
                return EMPTY
            reference, text_parts = composed
            reference = self._display_reference(passage, version, reference)
            return format_local_passage_entry(
                reference, text_parts, version=version, inline_details=inline_details
            )

        reference, value = entry
        reference = self._display_reference(passage, version, reference)
        return format_local_passage_entry(
            reference, value, version=version, inline_details=inline_details
        )
