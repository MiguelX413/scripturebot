import re
from collections.abc import Callable, Sequence
from typing import Any

from telegram import MessageEntity
from telegram.constants import MessageEntityType, MessageLimit

from quran import QuranReference, format_quran_reference, parse_quran_reference
from state import DEFAULT_BIBLE_VERSION, DEFAULT_VERSION_BY_SYSTEM
from versions import (
    APOCRYPHA_BOOK_DATA,
    BOOKS,
    LDS_STANDARD_WORKS_BOOK_DATA,
    LDS_STANDARD_WORKS_BOOK_SLUGS,
    NONCANON_BOOK_SLUGS,
    QURAN_BOOK_DATA,
    QURAN_BOOK_SLUGS,
    SEFARIA_EXTRA_BOOK_DATA,
    VERSION_PROVIDERS,
    VERSION_SUPPORTED_BOOK_SLUGS,
    BookData,
    ScriptureSystemId,
    VersionProvider,
    format_version_label,
    get_version_system,
    resolve_version_code,
)

type VersionFallback = tuple[str, ...]
type VersionSelection = tuple[VersionFallback, ...]


def ensure_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "ignore")
    return str(value)


def normalize_display_reference(reference: str) -> str:
    return re.sub(r"(?<=\d)-(?=\d)", "–", reference)


def build_bot_handle(application: Any) -> str:
    username = application.bot.username or "scripturebot"
    return f"@{username}"


TELEGRAM_MESSAGE_LIMIT = int(MessageLimit.MAX_TEXT_LENGTH)
INLINE_CONTINUATION_NOTICE = "…continued; use /get for the full passage."
PREFERRED_NONCANON_VERSION_BY_BOOK_SLUG = {
    "jubilees": "CHARLES",
    "letterofaristeas": "ARISTEAS",
    "megillatantiochus": "OPENSID",
    "psalm154": "ESHEL",
    "testamentsofthetwelvepatriarchs": "CHARLES",
}

SUPERSCRIPT_TRANSLATION = str.maketrans(
    {
        "0": "⁰",
        "1": "¹",
        "2": "²",
        "3": "³",
        "4": "⁴",
        "5": "⁵",
        "6": "⁶",
        "7": "⁷",
        "8": "⁸",
        "9": "⁹",
        "-": "⁻",
    }
)
SUPERSCRIPT_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
SUPERSCRIPT_TO_DIGITS = str.maketrans(SUPERSCRIPT_DIGITS, "0123456789")


def to_sup(text: str) -> str:
    return text.translate(SUPERSCRIPT_TRANSLATION)


def format_numbered_verse_text(verse_number: int | str, text: str) -> str:
    verse_text = ensure_text(text).strip()
    if not verse_text:
        return ""
    return f"{to_sup(str(verse_number))} {verse_text}"


def superscript_leading_verse_numbers(text: str) -> str:
    normalized = ensure_text(text).strip()
    if not normalized:
        return ""
    return re.sub(
        r"(?m)^(\d+(?:-\d+)?)\s+",
        lambda match: f"{to_sup(match.group(1))} ",
        normalized,
    )


def _build_passage_message(
    header: str,
    body: str,
    *,
    include_header: bool = True,
    header_url: str | None = None,
) -> tuple[str, Sequence[MessageEntity]]:
    header = header.strip()
    body = body.strip()
    if include_header:
        message_text = f"{header}\n{body}" if body else header
        entities = [
            MessageEntity(type=MessageEntityType.BOLD, offset=0, length=len(header))
        ]
        if header_url:
            entities.append(
                MessageEntity(
                    type=MessageEntityType.TEXT_LINK,
                    offset=0,
                    length=len(header),
                    url=header_url,
                )
            )
    else:
        message_text = body
        entities = []

    if body:
        body_offset = len(header) + 1 if include_header else 0
        entities.append(
            MessageEntity(
                type=MessageEntityType.EXPANDABLE_BLOCKQUOTE,
                offset=body_offset,
                length=len(body),
            )
        )
    utf16_entities = MessageEntity.adjust_message_entities_to_utf_16(
        message_text, entities
    )
    return message_text, utf16_entities


def _build_multi_header_passage_message(
    overall_header: str | None,
    section_header: str,
    body: str,
    *,
    overall_header_url: str | None = None,
    section_header_url: str | None = None,
) -> tuple[str, Sequence[MessageEntity]]:
    lines: list[str] = []
    entities: list[Any] = []
    offset = 0

    if overall_header:
        lines.append(overall_header)
        entities.append(
            MessageEntity(
                type=MessageEntityType.BOLD,
                offset=offset,
                length=len(overall_header),
            )
        )
        if overall_header_url:
            entities.append(
                MessageEntity(
                    type=MessageEntityType.TEXT_LINK,
                    offset=offset,
                    length=len(overall_header),
                    url=overall_header_url,
                )
            )
        offset += len(overall_header) + 1

    lines.append(section_header)
    entities.append(
        MessageEntity(
            type=MessageEntityType.BOLD,
            offset=offset,
            length=len(section_header),
        )
    )
    if section_header_url:
        entities.append(
            MessageEntity(
                type=MessageEntityType.TEXT_LINK,
                offset=offset,
                length=len(section_header),
                url=section_header_url,
            )
        )
    offset += len(section_header)

    body = body.strip()
    if body:
        lines.append(body)
        offset += 1
        entities.append(
            MessageEntity(
                type=MessageEntityType.EXPANDABLE_BLOCKQUOTE,
                offset=offset,
                length=len(body),
            )
        )

    message_text = "\n".join(lines)
    utf16_entities = MessageEntity.adjust_message_entities_to_utf_16(
        message_text, entities
    )
    return message_text, utf16_entities


def format_passage_entities(
    text: str, header_url: str | None = None
) -> tuple[str, Sequence[MessageEntity]]:
    blocks = text.split("\n\n", 1)
    if len(blocks) == 2:
        header, body = blocks
    else:
        header, body = text, ""
    return _build_passage_message(header, body, header_url=header_url)


def format_parallel_passage_entities(
    passages: Sequence[tuple[str, str | None]],
) -> tuple[str, Sequence[MessageEntity]] | None:
    """Format several passages into one message, if Telegram can accept it."""

    message_parts: list[str] = []
    entities: list[Any] = []
    offset = 0
    for index, (text, header_url) in enumerate(passages):
        blocks = text.split("\n\n", 1)
        header, body = (blocks[0], blocks[1]) if len(blocks) == 2 else (text, "")
        header = header.strip()
        body = body.strip()
        if index:
            separator = "\n"
            message_parts.append(separator)
            offset += len(separator)

        message_parts.append(header)
        entities.append(
            MessageEntity(
                type=MessageEntityType.BOLD, offset=offset, length=len(header)
            )
        )
        if header_url:
            entities.append(
                MessageEntity(
                    type=MessageEntityType.TEXT_LINK,
                    offset=offset,
                    length=len(header),
                    url=header_url,
                )
            )
        offset += len(header)

        if body:
            message_parts.append("\n")
            offset += 1
            message_parts.append(body)
            entities.append(
                MessageEntity(
                    type=MessageEntityType.EXPANDABLE_BLOCKQUOTE,
                    offset=offset,
                    length=len(body),
                )
            )
            offset += len(body)

    message_text = "".join(message_parts)
    if len(message_text) > TELEGRAM_MESSAGE_LIMIT:
        return None
    utf16_entities = MessageEntity.adjust_message_entities_to_utf_16(
        message_text, entities
    )
    return message_text, utf16_entities


def batch_parallel_passage_entities(
    passages: Sequence[tuple[str, str | None]],
) -> list[tuple[str, Sequence[MessageEntity]]]:
    """Greedily pack whole passages into as few Telegram messages as possible."""

    if not passages:
        return []

    batched_messages: list[tuple[str, Sequence[MessageEntity]]] = []
    current_batch: list[tuple[str, str | None]] = []

    for passage in passages:
        candidate_batch = current_batch + [passage]
        combined = format_parallel_passage_entities(candidate_batch)
        if combined is not None:
            current_batch = candidate_batch
            continue

        if current_batch:
            current_message = format_parallel_passage_entities(current_batch)
            assert current_message is not None
            batched_messages.append(current_message)
            current_batch = [passage]
            continue

        single_message = format_parallel_passage_entities([passage])
        if single_message is not None:
            batched_messages.append(single_message)
        else:
            text, header_url = passage
            batched_messages.extend(format_passage_chunks(text, header_url=header_url))

    if current_batch:
        current_message = format_parallel_passage_entities(current_batch)
        assert current_message is not None
        batched_messages.append(current_message)

    return batched_messages


def _chunk_quran_header_info(
    header: str, body: str
) -> tuple[str, QuranReference | None, None]:
    parsed_header = _parse_quran_display_header(header)
    if parsed_header is None:
        return header, None, None

    original_reference, translation = parsed_header
    current_surah: int | None = None
    first_surah: int | None = None
    first_ayah: int | None = None
    last_surah: int | None = None
    last_ayah: int | None = None
    surah_marker_pattern = re.compile(r"^.+ \((\d{1,3})\)$")
    verse_pattern = re.compile(f"^([{SUPERSCRIPT_DIGITS}]+)")

    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        surah_match = surah_marker_pattern.fullmatch(line)
        if surah_match is not None and not line.startswith(tuple(SUPERSCRIPT_DIGITS)):
            current_surah = int(surah_match.group(1))
            continue

        verse_match = verse_pattern.match(line)
        if verse_match is None:
            continue

        ayah = int(verse_match.group(1).translate(SUPERSCRIPT_TO_DIGITS))
        if first_ayah is None:
            first_surah = current_surah or original_reference.start_surah
            first_ayah = ayah
        last_surah = current_surah or original_reference.end_surah
        last_ayah = ayah

    if (
        first_surah is None
        or first_ayah is None
        or last_surah is None
        or last_ayah is None
    ):
        return header, None, None

    chunk_reference = QuranReference(first_surah, first_ayah, last_surah, last_ayah)
    if translation is None:
        return format_quran_reference(chunk_reference), chunk_reference, None
    return (
        f"{format_quran_reference(chunk_reference)} ({translation})",
        chunk_reference,
        None,
    )


def _chunk_header_info(
    header: str,
    body: str,
    *,
    initial_display_context: tuple[int, int] | None = None,
) -> tuple[str, str | QuranReference | None, tuple[int, int] | None]:
    if header.startswith("Qurʾān, "):
        return _chunk_quran_header_info(header, body)

    parsed_header = _parse_display_scripture_header(header)
    if parsed_header is None:
        return header, None, None

    book_prefix, version, start_chapter, start_verse = parsed_header
    if initial_display_context is not None:
        start_chapter, start_verse = initial_display_context
    chunk_range = _scan_display_chunk_range(
        body,
        initial_chapter=start_chapter,
        initial_verse=start_verse,
    )
    if chunk_range is None:
        return header, None, None

    first_chapter, first_verse, last_chapter, last_verse = chunk_range
    end_context = (last_chapter, last_verse)
    if first_chapter == last_chapter:
        verse_range = (
            str(first_verse)
            if first_verse == last_verse
            else f"{first_verse}-{last_verse}"
        )
        display_reference = normalize_display_reference(
            f"{book_prefix}{first_chapter}:{verse_range}"
        )
        return f"{display_reference} {version}", display_reference, end_context

    display_reference = normalize_display_reference(
        f"{book_prefix}{first_chapter}:{first_verse}-{last_chapter}:{last_verse}"
    )
    return f"{display_reference} {version}", display_reference, end_context


def _chunk_header(header: str, body: str) -> str:
    """Build a reference header for the verses that occur in one message chunk."""
    chunk_header, _, _ = _chunk_header_info(header, body)
    return chunk_header


def _parse_display_scripture_header(
    header: str,
) -> tuple[str, str, int, int] | None:
    reference, separator, version = header.rpartition(" ")
    if not separator:
        return None

    match = re.fullmatch(
        r"^(.*?)(\d+):(\d+)(?:[–-](?:(\d+):)?(\d+))?$",
        reference.strip(),
    )
    if match is None:
        return None

    start_chapter = int(match.group(2))
    start_verse = int(match.group(3))
    return match.group(1), version, start_chapter, start_verse


def _scan_display_chunk_range(
    body: str, *, initial_chapter: int, initial_verse: int
) -> tuple[int, int, int, int] | None:
    current_chapter = initial_chapter
    first_chapter: int | None = None
    first_verse: int | None = None
    last_chapter: int | None = None
    last_verse: int | None = None

    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        chapter_line_match = re.match(r"^(\d+)\s+", line)
        verse_numbers = [
            int(match.group().translate(SUPERSCRIPT_TO_DIGITS))
            for match in re.finditer(f"[{SUPERSCRIPT_DIGITS}]+", line)
        ]

        if chapter_line_match is not None:
            current_chapter = int(chapter_line_match.group(1))
            if first_chapter is None:
                first_chapter = current_chapter
                first_verse = 1
            last_chapter = current_chapter
            last_verse = 1

        if not verse_numbers:
            continue

        if first_chapter is None:
            first_chapter = current_chapter
            first_verse = verse_numbers[0]

        last_chapter = current_chapter
        last_verse = verse_numbers[-1]

    if first_chapter is None or first_verse is None:
        return None
    if last_chapter is None or last_verse is None:
        return (first_chapter, first_verse, first_chapter, first_verse)
    return (first_chapter, first_verse, last_chapter, last_verse)


def _parse_quran_display_header(
    header: str,
) -> tuple[QuranReference, str | None] | None:
    match = re.fullmatch(r"^(.*?)(?: \(([^()]*)\))?$", header.strip())
    if match is None:
        return None

    reference_text = match.group(1)
    suffix = match.group(2)
    translation = (
        None if suffix and any(character.isdigit() for character in suffix) else suffix
    )
    if translation is None and suffix is not None:
        reference_text = header.strip()

    if translation is not None:
        reference_text = reference_text.strip()

    whole_surah_match = re.fullmatch(r"Qurʾān, .+ \((\d{1,3})\)", reference_text)
    if whole_surah_match is not None:
        surah = int(whole_surah_match.group(1))
        return QuranReference(surah, None, surah, None), translation

    single_ayah_match = re.fullmatch(
        r"Qurʾān, .+ \((\d{1,3})\):(\d{1,3})", reference_text
    )
    if single_ayah_match is not None:
        surah = int(single_ayah_match.group(1))
        ayah = int(single_ayah_match.group(2))
        return QuranReference(surah, ayah, surah, ayah), translation

    same_surah_range_match = re.fullmatch(
        r"Qurʾān, .+ \((\d{1,3})\):(\d{1,3})–(\d{1,3})", reference_text
    )
    if same_surah_range_match is not None:
        surah = int(same_surah_range_match.group(1))
        start_ayah = int(same_surah_range_match.group(2))
        end_ayah = int(same_surah_range_match.group(3))
        return QuranReference(surah, start_ayah, surah, end_ayah), translation

    whole_surah_cross_match = re.fullmatch(
        r"Qurʾān, .+ \((\d{1,3})\)–.+ \((\d{1,3})\)", reference_text
    )
    if whole_surah_cross_match is not None:
        start_surah = int(whole_surah_cross_match.group(1))
        end_surah = int(whole_surah_cross_match.group(2))
        return QuranReference(start_surah, None, end_surah, None), translation

    cross_surah_ayah_match = re.fullmatch(
        r"Qurʾān, .+ \((\d{1,3})\):(\d{1,3})–.+ \((\d{1,3})\):(\d{1,3})",
        reference_text,
    )
    if cross_surah_ayah_match is not None:
        start_surah = int(cross_surah_ayah_match.group(1))
        start_ayah = int(cross_surah_ayah_match.group(2))
        end_surah = int(cross_surah_ayah_match.group(3))
        end_ayah = int(cross_surah_ayah_match.group(4))
        return (
            QuranReference(start_surah, start_ayah, end_surah, end_ayah),
            translation,
        )
    return None


def format_passage_chunks(
    text: str,
    header_url: str | None = None,
    chunk_header_url_resolver: (
        Callable[[str | QuranReference | None], str | None] | None
    ) = None,
) -> list[tuple[str, Sequence[MessageEntity]]]:
    blocks = text.split("\n\n", 1)
    if len(blocks) == 2:
        header, body = blocks
    else:
        header, body = text, ""

    full_message, full_entities = _build_passage_message(
        header, body, header_url=header_url
    )
    if len(full_message) <= TELEGRAM_MESSAGE_LIMIT:
        return [(full_message, full_entities)]

    if not body:
        return [(full_message[:TELEGRAM_MESSAGE_LIMIT], full_entities)]

    chunks: list[tuple[str, Sequence[MessageEntity]]] = []
    initial_display_context = None
    parsed_display_header = _parse_display_scripture_header(header)
    if parsed_display_header is not None:
        initial_display_context = (parsed_display_header[2], parsed_display_header[3])
    next_chunk_display_context = initial_display_context

    def make_chunk(
        chunk_body: str, *, include_overall_header: bool
    ) -> tuple[str, Sequence[MessageEntity], tuple[int, int] | None]:
        chunk_header, chunk_reference, end_context = _chunk_header_info(
            header,
            chunk_body,
            initial_display_context=next_chunk_display_context,
        )
        if include_overall_header and chunk_header != header:
            return _build_multi_header_passage_message(
                header,
                chunk_header,
                chunk_body,
                overall_header_url=header_url,
                section_header_url=(
                    chunk_header_url_resolver(chunk_reference)
                    if chunk_header_url_resolver is not None
                    else None
                ),
            ) + (end_context,)
        chunk_header_url = (
            chunk_header_url_resolver(chunk_reference)
            if chunk_header_url_resolver is not None
            else header_url
        )
        return _build_passage_message(
            chunk_header, chunk_body, header_url=chunk_header_url
        ) + (end_context,)

    paragraphs = [
        paragraph.strip() for paragraph in body.split("\n\n") if paragraph.strip()
    ]
    if not paragraphs:
        paragraphs = [body.strip()]

    current_parts: list[str] = []
    for paragraph in paragraphs:
        candidate_parts = current_parts + [paragraph]
        candidate_body = "\n\n".join(candidate_parts)
        candidate_text, candidate_entities, candidate_end_context = make_chunk(
            candidate_body, include_overall_header=not chunks
        )
        if len(candidate_text) <= TELEGRAM_MESSAGE_LIMIT:
            current_parts = candidate_parts
            current_chunk = (candidate_text, candidate_entities, candidate_end_context)
            continue

        if current_parts:
            chunks.append((current_chunk[0], current_chunk[1]))
            if current_chunk[2] is not None:
                next_chunk_display_context = current_chunk[2]
            current_parts = []

        if len(paragraph) <= TELEGRAM_MESSAGE_LIMIT:
            current_parts = [paragraph]
            current_chunk = make_chunk(paragraph, include_overall_header=not chunks)
            continue

        lines = paragraph.splitlines() or [paragraph]
        line_buffer: list[str] = []
        for line in lines:
            line_candidate = "\n".join(line_buffer + [line]).strip()
            line_text, line_entities, line_end_context = make_chunk(
                line_candidate, include_overall_header=not chunks and not line_buffer
            )
            if len(line_text) <= TELEGRAM_MESSAGE_LIMIT:
                line_buffer.append(line)
                current_chunk = (line_text, line_entities, line_end_context)
                continue

            if line_buffer:
                chunks.append((current_chunk[0], current_chunk[1]))
                if current_chunk[2] is not None:
                    next_chunk_display_context = current_chunk[2]
                line_buffer = []

                line_text, line_entities, line_end_context = make_chunk(
                    line.strip(), include_overall_header=False
                )
                if len(line_text) <= TELEGRAM_MESSAGE_LIMIT:
                    line_buffer.append(line)
                    current_chunk = (line_text, line_entities, line_end_context)
                    continue

            remaining = line.strip()
            available = TELEGRAM_MESSAGE_LIMIT - len(header) - 1
            while remaining:
                piece = remaining[:available].rstrip()
                chunk_text, chunk_entities, piece_end_context = make_chunk(
                    piece, include_overall_header=not chunks
                )
                chunks.append((chunk_text, chunk_entities))
                if piece_end_context is not None:
                    next_chunk_display_context = piece_end_context
                remaining = remaining[len(piece) :].lstrip()

        current_parts = ["\n".join(line_buffer).strip()] if line_buffer else []

    if current_parts:
        final_body = "\n\n".join(current_parts)
        final_chunk = make_chunk(final_body, include_overall_header=not chunks)
        chunks.append((final_chunk[0], final_chunk[1]))
    return chunks


def format_inline_passage_entities(
    text: str, header_url: str | None = None
) -> tuple[str, Sequence[MessageEntity]]:
    chunks = format_passage_chunks(text, header_url=header_url)
    if len(chunks) == 1:
        return chunks[0]

    blocks = text.split("\n\n", 1)
    if len(blocks) == 2:
        header, body = blocks
    else:
        header, body = text, ""

    header = header.strip()
    body = body.strip()
    reserved = len(header) + 2 + len(INLINE_CONTINUATION_NOTICE)
    available = max(0, TELEGRAM_MESSAGE_LIMIT - reserved)
    preview_body = body[:available].rstrip()
    if preview_body and not preview_body.endswith((" ", "\n")):
        preview_body = preview_body.rstrip(" ,;:")

    if preview_body:
        preview_body = f"{preview_body}\n{INLINE_CONTINUATION_NOTICE}"
    else:
        preview_body = INLINE_CONTINUATION_NOTICE

    return _build_passage_message(header, preview_body, header_url=header_url)


def format_inline_parallel_passage_entities(
    passages: Sequence[tuple[str, str | None]],
) -> tuple[str, Sequence[MessageEntity]]:
    combined = format_parallel_passage_entities(passages)
    if combined is not None:
        return combined
    if not passages:
        return "", ()

    parsed_passages: list[tuple[str, str, str | None]] = []
    for text, header_url in passages:
        blocks = text.split("\n\n", 1)
        header, body = (blocks[0], blocks[1]) if len(blocks) == 2 else (text, "")
        parsed_passages.append((header.strip(), body.strip(), header_url))

    body_indexes = [index for index, (_, body, _) in enumerate(parsed_passages) if body]
    fixed_length = sum(len(header) for header, _, _ in parsed_passages)
    fixed_length += max(0, len(parsed_passages) - 1)
    fixed_length += len(body_indexes)
    fixed_length += len(INLINE_CONTINUATION_NOTICE) + 1
    available = TELEGRAM_MESSAGE_LIMIT - fixed_length
    if available <= 0 or not body_indexes:
        text, header_url = passages[0]
        return format_inline_passage_entities(text, header_url=header_url)

    allocations = [0] * len(parsed_passages)
    remaining = available
    active = set(body_indexes)
    while active and remaining:
        share = max(1, remaining // len(active))
        for index in tuple(active):
            body = parsed_passages[index][1]
            consumed = allocations[index]
            amount = min(share, len(body) - consumed, remaining)
            allocations[index] += amount
            remaining -= amount
            if allocations[index] == len(body):
                active.remove(index)
            if not remaining:
                break

    preview_passages: list[tuple[str, str | None]] = []
    last_body_index = body_indexes[-1]
    for index, (header, body, header_url) in enumerate(parsed_passages):
        allocation = allocations[index]
        preview_body = body[:allocation].rstrip()
        if preview_body and allocation < len(body):
            preview_body = f"{preview_body[:-1].rstrip()}…"
        if index == last_body_index:
            preview_body = "\n".join(
                part for part in (preview_body, INLINE_CONTINUATION_NOTICE) if part
            )
        preview_passages.append((f"{header}\n\n{preview_body}", header_url))

    preview = format_parallel_passage_entities(preview_passages)
    assert preview is not None
    return preview


def build_passage_header(reference: str, version: str) -> str:
    display_reference = normalize_display_reference(reference)
    display_version = format_version_label(version)
    return f"{display_reference} {display_version}".strip()


def command_list(application: Any, *, include_admin_commands: bool = False) -> str:
    bot_handle = build_bot_handle(application)
    admin_commands = "/stats [user ID]\n/shutdown\n\n" if include_admin_commands else ""
    return (
        "/get <reference>\n"
        "/get <reference> <version>\n"
        "/get <reference> <fallbacks>&<parallel versions>\n"
        "/search <keyword>\n"
        "/setdefault <version selection>\n\n"
        "/linkembeds off|on\n\n"
        "/version\n"
        f"{admin_commands}"
        "Examples:\n"
        "/get John 3:16\n"
        "/get 1 cor 13:4-7 NLT\n"
        "/get 1 Maccabees 1 NIV&GNADC\n"
        "/search the greatest commandment\n"
        "/setdefault NASB\n"
        "/setdefault NIV,NRSVue&GNADC\n\n"
        f"Inline mode:\n{bot_handle} john 3:16\n"
        f"{bot_handle} 1co13 nasb"
    )


def build_passage_from_ref(ref) -> str:
    book = ref[0]
    if book == "Revelation of Jesus Christ":
        book = "Revelation"
    return f"{book} {ref[1]}:{ref[2]}-{ref[3]}:{ref[4]}"


def single_version_selection(version: str) -> VersionSelection:
    return ((version,),)


def coerce_version_selection(value: str | VersionSelection) -> VersionSelection:
    if isinstance(value, str):
        return single_version_selection(value)
    return value


def parse_version_selection(token: str) -> VersionSelection | None:
    """Parse ordered fallback groups joined by ``&``.

    Within a group, comma-separated versions are tried left-to-right. Groups are
    fetched in parallel-display order.
    """

    groups = token.split("&")
    if not groups or any(not group for group in groups):
        return None

    selection: list[VersionFallback] = []
    for group in groups:
        candidates = group.split(",")
        if not candidates or any(not candidate for candidate in candidates):
            return None
        resolved = tuple(resolve_version_code(candidate) for candidate in candidates)
        if any(version is None for version in resolved):
            return None
        selection.append(tuple(version for version in resolved if version is not None))
    return tuple(selection)


def _parse_unavailable_version_selection(token: str) -> VersionSelection | None:
    groups = token.split("&")
    if not groups or any(not group for group in groups):
        return None

    selection: list[VersionFallback] = []
    for group in groups:
        candidates = group.split(",")
        if not candidates or any(not candidate for candidate in candidates):
            return None
        selection.append(
            tuple(
                resolve_version_code(candidate) or candidate.upper()
                for candidate in candidates
            )
        )
    return tuple(selection)


def _is_complete_passage_reference(text: str) -> bool:
    if parse_quran_reference(text) is not None:
        return True

    normalized = canonicalize_reference(text)
    book_name = extract_leading_book_name(normalized.lower())
    if book_name is None or find_requested_book(normalized) is None:
        return False

    reference = normalized[len(book_name) :].strip()
    return (
        re.fullmatch(
            r"(?:\d+(?::\d+)?|:\d+)(?:[–-](?:(?:\d+):)?\d+)?",
            reference,
        )
        is not None
    )


def format_version_selection(selection: VersionSelection) -> str:
    return " & ".join(" → ".join(group) for group in selection)


def parse_reference_version_query(
    text: str, default_version: str | VersionSelection = DEFAULT_BIBLE_VERSION
) -> tuple[VersionSelection, str, bool]:
    normalized = ensure_text(text).strip()
    if not normalized:
        return coerce_version_selection(default_version), "", False

    words = normalized.split()
    selection = parse_version_selection(words[-1]) if len(words) > 1 else None
    if selection is not None:
        return selection, " ".join(words[:-1]).strip(), True

    passage = " ".join(words[:-1]).strip()
    if len(words) > 1 and _is_complete_passage_reference(passage):
        unavailable_selection = _parse_unavailable_version_selection(words[-1])
        if unavailable_selection is not None:
            return unavailable_selection, passage, True

    return coerce_version_selection(default_version), normalized, False


APOCRYPHA_SLUG_TO_TITLE: dict[str, str] = {
    book["slug"]: book["title"] for book in APOCRYPHA_BOOK_DATA
}
BOOK_SLUG_SPECIAL_CASES = {
    "revelationofjesuschrist": ("revelation", "Revelation"),
    "songofsongs": ("songofsolomon", "Song of Solomon"),
    "psalms": ("psalm", "Psalm"),
}
BOOK_NAME_ALIASES: dict[str, tuple[str, str]] = {
    "gen": ("genesis", "Genesis"),
    "ge": ("genesis", "Genesis"),
    "ex": ("exodus", "Exodus"),
    "exo": ("exodus", "Exodus"),
    "exod": ("exodus", "Exodus"),
    "lev": ("leviticus", "Leviticus"),
    "num": ("numbers", "Numbers"),
    "deut": ("deuteronomy", "Deuteronomy"),
    "jos": ("joshua", "Joshua"),
    "josh": ("joshua", "Joshua"),
    "judg": ("judges", "Judges"),
    "jdg": ("judges", "Judges"),
    "ps": ("psalm", "Psalm"),
    "psa": ("psalm", "Psalm"),
    "prov": ("proverbs", "Proverbs"),
    "prv": ("proverbs", "Proverbs"),
    "eccl": ("ecclesiastes", "Ecclesiastes"),
    "ecc": ("ecclesiastes", "Ecclesiastes"),
    "sos": ("songofsolomon", "Song of Solomon"),
    "song": ("songofsolomon", "Song of Solomon"),
    "isa": ("isaiah", "Isaiah"),
    "jer": ("jeremiah", "Jeremiah"),
    "ezek": ("ezekiel", "Ezekiel"),
    "dan": ("daniel", "Daniel"),
    "hos": ("hosea", "Hosea"),
    "obad": ("obadiah", "Obadiah"),
    "mic": ("micah", "Micah"),
    "hab": ("habakkuk", "Habakkuk"),
    "zep": ("zephaniah", "Zephaniah"),
    "hag": ("haggai", "Haggai"),
    "zech": ("zechariah", "Zechariah"),
    "mal": ("malachi", "Malachi"),
    "mt": ("matthew", "Matthew"),
    "matt": ("matthew", "Matthew"),
    "mk": ("mark", "Mark"),
    "mrk": ("mark", "Mark"),
    "lk": ("luke", "Luke"),
    "jn": ("john", "John"),
    "jhn": ("john", "John"),
    "acts": ("acts", "Acts"),
    "ac": ("acts", "Acts"),
    "rom": ("romans", "Romans"),
    "ro": ("romans", "Romans"),
    "1co": ("1corinthians", "1 Corinthians"),
    "2co": ("2corinthians", "2 Corinthians"),
    "gal": ("galatians", "Galatians"),
    "eph": ("ephesians", "Ephesians"),
    "php": ("philippians", "Philippians"),
    "phil": ("philippians", "Philippians"),
    "col": ("colossians", "Colossians"),
    "1th": ("1thessalonians", "1 Thessalonians"),
    "2th": ("2thessalonians", "2 Thessalonians"),
    "1ti": ("1timothy", "1 Timothy"),
    "2ti": ("2timothy", "2 Timothy"),
    "phm": ("philemon", "Philemon"),
    "heb": ("hebrews", "Hebrews"),
    "jas": ("james", "James"),
    "1pe": ("1peter", "1 Peter"),
    "2pe": ("2peter", "2 Peter"),
    "1jn": ("1john", "1 John"),
    "2jn": ("2john", "2 John"),
    "3jn": ("3john", "3 John"),
    "jud": ("jude", "Jude"),
    "rev": ("revelation", "Revelation"),
    "re": ("revelation", "Revelation"),
}
RUNTIME_BOOK_SYSTEMS: dict[str, ScriptureSystemId] = {}
for book in APOCRYPHA_BOOK_DATA:
    for alias in book["aliases"]:
        BOOK_NAME_ALIASES[re.sub(r"[^a-z0-9]+", "", alias.lower())] = (
            book["slug"],
            book["title"],
        )
for book in SEFARIA_EXTRA_BOOK_DATA:
    for alias in book["aliases"]:
        BOOK_NAME_ALIASES[re.sub(r"[^a-z0-9]+", "", alias.lower())] = (
            book["slug"],
            book["title"],
        )
for book in LDS_STANDARD_WORKS_BOOK_DATA:
    for alias in book["aliases"]:
        BOOK_NAME_ALIASES[re.sub(r"[^a-z0-9]+", "", alias.lower())] = (
            book["slug"],
            book["title"],
        )
for book in QURAN_BOOK_DATA:
    for alias in book["aliases"]:
        BOOK_NAME_ALIASES[re.sub(r"[^a-z0-9]+", "", alias.lower())] = (
            book["slug"],
            book["title"],
        )


def register_runtime_books(
    book_data: tuple[BookData, ...], scripture_system: ScriptureSystemId
) -> None:
    for book in book_data:
        RUNTIME_BOOK_SYSTEMS[book["slug"]] = scripture_system
        for alias in book["aliases"]:
            BOOK_NAME_ALIASES[re.sub(r"[^a-z0-9]+", "", alias.lower())] = (
                book["slug"],
                book["title"],
            )


def get_version_provider(version: str) -> VersionProvider | None:
    resolved = resolve_version_code(version)
    if resolved is None:
        return VERSION_PROVIDERS.get(version.upper())
    return VERSION_PROVIDERS.get(resolved)


def get_book_scripture_system(book_slug: str) -> ScriptureSystemId:
    runtime_system = RUNTIME_BOOK_SYSTEMS.get(book_slug)
    if runtime_system is not None:
        return runtime_system
    if book_slug in LDS_STANDARD_WORKS_BOOK_SLUGS:
        return ScriptureSystemId.LDS
    if book_slug in QURAN_BOOK_SLUGS:
        return ScriptureSystemId.QURAN
    return ScriptureSystemId.BIBLE


def get_passage_scripture_system(passage: str) -> ScriptureSystemId | None:
    if parse_quran_reference(passage) is not None:
        return ScriptureSystemId.QURAN
    requested_book = find_requested_book(passage)
    if requested_book is None:
        return None
    book_slug, _ = requested_book
    return get_book_scripture_system(book_slug)


def supported_book_slugs(version: str) -> frozenset[str]:
    resolved = resolve_version_code(version)
    if resolved is None:
        return VERSION_SUPPORTED_BOOK_SLUGS.get(version.upper(), frozenset())
    return VERSION_SUPPORTED_BOOK_SLUGS.get(resolved, frozenset())


def version_supports_book_slug(version: str, book_slug: str) -> bool:
    return book_slug in supported_book_slugs(version)


def supported_versions_for_book_slug(
    book_slug: str, *, scripture_system: ScriptureSystemId | None = None
) -> frozenset[str]:
    return frozenset(
        version
        for version, book_slugs in VERSION_SUPPORTED_BOOK_SLUGS.items()
        if book_slug in book_slugs
        and (
            scripture_system is None or get_version_system(version) == scripture_system
        )
    )


def normalize_book_name(book_name: str) -> tuple[str | None, str]:
    collapsed = re.sub(r"[^a-z0-9]+", "", book_name.lower())
    if collapsed in BOOK_NAME_ALIASES:
        return BOOK_NAME_ALIASES[collapsed]
    if collapsed in BOOK_SLUG_SPECIAL_CASES:
        return BOOK_SLUG_SPECIAL_CASES[collapsed]

    normalized_title = " ".join(part for part in book_name.split()).strip()
    if not collapsed:
        return None, normalized_title
    return collapsed, normalized_title


def extract_leading_book_name(text: str) -> str | None:
    for special_case in ("psalm 151", "psalm 154"):
        if re.search(rf"(?i)^\s*{re.escape(special_case)}(?=\s+\d)", text):
            return special_case.title()

    match = re.search(
        r"(?i)^\s*((?:[1-4]\s+)?[a-z][a-z'&\-\u02bc\u2014\u2019\s]+?)\s+\d",
        text,
    )
    if match:
        return " ".join(match.group(1).split()).strip()

    compact_match = re.search(r"(?i)^\s*([1-4]?[a-z]{2,})(?=\d)", text)
    if compact_match:
        return compact_match.group(1).strip()

    return None


def find_requested_book(text: str) -> tuple[str, str] | None:
    book_name = extract_leading_book_name(
        text.lower().replace("revelations", "revelation")
    )
    if book_name is None:
        return None

    slug, title = normalize_book_name(book_name.title())
    if slug is None:
        return None
    return slug, title


def is_book_only_request(text: str) -> bool:
    normalized = canonicalize_reference(text)
    if not normalized:
        return False

    collapsed = re.sub(r"[^a-z0-9]+", "", normalized.lower())
    if collapsed in BOOK_NAME_ALIASES:
        return True
    return collapsed in BOOK_SLUG_SPECIAL_CASES or collapsed in BOOKS


def version_supports_passage(version: str, passage: str) -> tuple[bool, str | None]:
    if parse_quran_reference(passage) is not None:
        return version_supports_book_slug(version, "quran"), "Qurʾān"

    requested_book = find_requested_book(passage)
    if requested_book is None:
        return True, None

    book_slug, book_title = requested_book
    return version_supports_book_slug(version, book_slug), book_title


def resolve_auto_version(
    version: str, passage: str, *, explicit_version: bool = False
) -> str:
    if explicit_version:
        return version

    if parse_quran_reference(passage) is not None:
        return version

    requested_book = find_requested_book(passage)
    if requested_book is None:
        return version

    book_slug, _ = requested_book
    requested_system = get_book_scripture_system(book_slug)
    current_system = get_version_system(version)
    if requested_system is not None and current_system is not requested_system:
        system_default = DEFAULT_VERSION_BY_SYSTEM[requested_system]
        if isinstance(system_default, str):
            return system_default
        return system_default[0][0]

    supported_versions = supported_versions_for_book_slug(
        book_slug, scripture_system=requested_system
    )
    if len(supported_versions) == 1:
        return next(iter(supported_versions))

    if book_slug in NONCANON_BOOK_SLUGS and not version_supports_book_slug(
        version, book_slug
    ):
        if version_supports_book_slug("NRSVUE", book_slug):
            return "NRSVUE"
        preferred_version = PREFERRED_NONCANON_VERSION_BY_BOOK_SLUG.get(book_slug)
        if preferred_version and preferred_version in supported_versions:
            return preferred_version
    return version


def canonicalize_reference(text: str) -> str:
    normalized = ensure_text(text).strip()
    if not normalized:
        return ""

    book_name = extract_leading_book_name(
        normalized.lower().replace("revelations", "revelation")
    )
    if book_name:
        _, canonical_title = normalize_book_name(book_name.title())
        normalized = re.sub(
            rf"(?i)^\s*{re.escape(book_name)}",
            canonical_title,
            normalized,
            count=1,
        )

    normalized = re.sub(r"^((?:[1-4]\s+)?[A-Za-z ]+?)(\d)", r"\1 \2", normalized)
    normalized = re.sub(r"\s*:\s*", ":", normalized)
    normalized = re.sub(r"\s*-\s*", "-", normalized)
    normalized = " ".join(normalized.split())
    return normalized


def normalize_reference_lookup_key(text: str) -> str:
    normalized = canonicalize_reference(text)
    if not normalized:
        return ""
    return normalized.lower()


def decode_linked_reference(reference: str) -> str:
    for slug, title in sorted(
        APOCRYPHA_SLUG_TO_TITLE.items(), key=lambda item: len(item[0]), reverse=True
    ):
        if reference.lower().startswith(slug):
            remainder = reference[len(slug) :].replace("V", ":")
            if remainder:
                return f"{title} {remainder}"
            return title
    return reference.replace("V", ":")


def parse_get_request(
    text: str, default_version: str | VersionSelection = DEFAULT_BIBLE_VERSION
) -> tuple[VersionSelection | None, str | None, bool]:
    words = text.split()
    if not words:
        return None, None, False

    first_word = words[0]
    normalized = first_word.split("@", 1)[0].lower()
    if normalized != "/get":
        return None, None, False

    arguments = words[1:]
    if not arguments:
        return coerce_version_selection(default_version), None, False

    selection = parse_version_selection(arguments[0]) if len(arguments) == 1 else None
    if selection is not None:
        return selection, None, True

    selection = coerce_version_selection(default_version)
    explicit_version = False
    parsed_selection = parse_version_selection(arguments[-1])
    if parsed_selection is not None:
        selection = parsed_selection
        arguments = arguments[:-1]
        explicit_version = True
    elif len(arguments) > 1:
        candidate_passage = " ".join(arguments[:-1]).strip()
        if _is_complete_passage_reference(candidate_passage):
            unavailable_selection = _parse_unavailable_version_selection(arguments[-1])
            if unavailable_selection is not None:
                selection = unavailable_selection
                arguments = arguments[:-1]
                explicit_version = True

    passage = " ".join(arguments).strip()
    if not passage:
        return selection, None, explicit_version

    return selection, passage, explicit_version


def other_version(current_version: str) -> str:
    return "NIV" if current_version == "NASB" else "NASB"
