from collections.abc import Sequence

from scripturebot.state import InlinePassageResult


def build_inline_passage_result(
    passage: str,
    *,
    result_id: str,
    title: str,
    description: str | None = None,
    header_url: str | None = None,
) -> InlinePassageResult:
    summary = description or " ".join(passage.split())
    if len(summary) > 153:
        summary = f"{summary[:150]}..."
    return InlinePassageResult(
        passage=passage,
        result_id=result_id,
        title=title,
        description=summary,
        header_url=header_url,
    )


def build_passage_result(
    header: str,
    body_parts: Sequence[str],
    *,
    result_id: str,
    inline_details: bool,
    description: str | None = None,
    header_url: str | None = None,
) -> str | InlinePassageResult:
    passage = "\n\n".join((header, *body_parts)).strip()
    if not inline_details:
        return passage
    return build_inline_passage_result(
        passage,
        result_id=result_id,
        title=header,
        description=description,
        header_url=header_url,
    )
