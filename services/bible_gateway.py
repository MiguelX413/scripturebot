import asyncio
import json
import logging
import re
import time
from html import escape
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from json_compat import loads as json_loads
from parsing import build_passage_header, ensure_text, to_sup
from services.common import build_passage_result
from services.http import HttpService
from state import (
    DEFAULT_BIBLE_VERSION,
    EMPTY,
    MAX_SEARCH_RESULTS,
    InlinePassageResult,
)

_BIBLE_GATEWAY_API_BASE_URL = "https://api.biblegateway.com/2"
_BIBLE_GATEWAY_SCRAPER_BASE_URL = "https://www.biblegateway.com"
_BIBLE_GATEWAY_PUBLIC_BASE_URL = "https://biblegateway.com"
_AUTH_QUERY_PATTERN = re.compile(r"(?i)(access_token|password|username)=([^&\s]+)")


class _RedactBibleGatewayAuth(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = _AUTH_QUERY_PATTERN.sub(r"\1=<redacted>", message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


logging.getLogger("httpx").addFilter(_RedactBibleGatewayAuth())


def build_bible_gateway_passage_url(passage: str, version: str) -> str:
    search = quote(ensure_text(passage).strip(), safe=":")
    return (
        f"{_BIBLE_GATEWAY_PUBLIC_BASE_URL}/passage/?search={search}"
        f"&version={version.upper()}"
    )


def normalize_block_text(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines).strip()


def parse_passage_html(
    html: str, version: str = DEFAULT_BIBLE_VERSION, inline_details: bool = False
) -> str | InlinePassageResult:
    start = html.find('<div class="passage-col')
    if start == -1:
        return EMPTY

    end = html.find("<!-- passage-box -->", start)
    if end == -1:
        end = len(html)
    passage_html = html[start:end]
    soup = BeautifulSoup(passage_html, "lxml")

    title_node = soup.select_one(".bcv")
    passage_soup = soup.select_one(".passage-text")
    if title_node is None or passage_soup is None:
        return EMPTY

    title = title_node.text.strip()
    header = build_passage_header(title, version)

    for tag in passage_soup.select(
        ".passage-other-trans, .footnote, .footnotes, .crossreference, .crossrefs"
    ):
        tag.decompose()

    for tag in passage_soup.select("h1, h2, h3, h4, h5, h6"):
        tag["class"] = "bg-bot-passage-text"
        tag.string = tag.text.strip()

    for tag in passage_soup.select("p, li"):
        tag["class"] = "bg-bot-passage-text"

    for tag in passage_soup.select("br"):
        tag.replace_with("\n")

    for tag in passage_soup.select(".chapternum"):
        tag.string = f"{tag.text.strip()} "

    for tag in passage_soup.select(".versenum"):
        tag.string = to_sup(tag.text.strip())

    for tag in passage_soup.select(".text"):
        tag.string = tag.text.rstrip()

    blocks = [header]
    for tag in passage_soup(class_="bg-bot-passage-text"):
        text = normalize_block_text(tag.text)
        if text:
            blocks.append(text)

    osis_start = html.find('data-osis="')
    result_id = f"{title}/{version}"
    if osis_start != -1:
        osis_start += len('data-osis="')
        osis_end = html.find('"', osis_start)
        if osis_end != -1:
            result_id = f"{html[osis_start:osis_end]}/{version}"

    return build_passage_result(
        header,
        blocks[1:],
        result_id=result_id,
        inline_details=inline_details,
    )


def _api_data_object(payload: object) -> dict | None:
    if isinstance(payload, list):
        if not payload:
            return None
        payload = payload[0]
    if not isinstance(payload, dict) or "error" in payload:
        return None
    data = payload.get("data", payload)
    return data if isinstance(data, dict) else None


def _api_title(title: object, fallback: str) -> tuple[str, str | None]:
    if isinstance(title, str) and title.strip():
        return title.strip(), None
    if not isinstance(title, dict):
        return fallback, None

    display = next(
        (
            title[key].strip()
            for key in ("display", "plain", "title", "text")
            if isinstance(title.get(key), str) and title[key].strip()
        ),
        fallback,
    )
    osis = title.get("osis")
    return display, osis.strip() if isinstance(osis, str) and osis.strip() else None


def parse_bible_gateway_api_response(
    text: str,
    passage: str,
    version: str = DEFAULT_BIBLE_VERSION,
    inline_details: bool = False,
) -> str | InlinePassageResult:
    try:
        payload = json_loads(text)
    except json.JSONDecodeError, TypeError:
        return EMPTY
    data = _api_data_object(payload)
    if data is None:
        return EMPTY
    content = data.get("content")
    if not isinstance(content, str) or not content.strip():
        return EMPTY

    title, osis = _api_title(data.get("title"), ensure_text(passage).strip())
    osis_attribute = f' data-osis="{escape(osis, quote=True)}"' if osis else ""
    html = (
        '<div class="passage-col">'
        f'<span class="bcv">{escape(title)}</span>'
        f'<div class="passage-text">{content}</div>'
        "</div><!-- passage-box -->"
        f"<div{osis_attribute}></div>"
    )
    return parse_passage_html(html, version, inline_details)


def parse_search_results_html(text: str, start: int = 0) -> str:
    soup = BeautifulSoup(text, "lxml")
    headers = soup.select(".l")
    bodies = soup.select(".s")
    num_results = min(len(headers), len(bodies))

    if num_results == 0 or start >= num_results:
        return EMPTY

    lines = []
    end = min(num_results, start + MAX_SEARCH_RESULTS)
    for i in range(start, end):
        header = headers[i].text
        idx = header.find(":")
        idx += header[idx:].find(" ")
        title = header[:idx].strip()

        body_text = " ".join(bodies[i].text.split())
        cutoff = body_text.rfind("//biblehub.com")
        if cutoff != -1:
            body_text = body_text[:cutoff].strip()

        link = "/" + "".join(title.split()).lower().replace(":", "V")
        lines.append(f"🔹{title}\n{body_text}\n{link}")

    header_text = "Search results"
    if num_results > MAX_SEARCH_RESULTS:
        header_text += f" ({start + 1}-{end} of {num_results})"

    result = f"{header_text}\n\n" + "\n\n".join(lines)
    if start + MAX_SEARCH_RESULTS < num_results:
        result += "\n\nGet /more results"
    return result


class BibleGatewayClient(HttpService):
    def __init__(
        self,
        client=None,
        *,
        backend: str = "scraper",
        username: str | None = None,
        password: str | None = None,
    ):
        if backend not in {"auto", "scraper", "api"}:
            raise ValueError(
                'BibleGateway backend must be "auto", "scraper", or "api".'
            )
        self._scraper_fallback = backend == "auto"
        has_credentials = bool(username and password)
        if backend == "auto":
            backend = "api" if has_credentials else "scraper"
        if backend == "api" and not has_credentials:
            raise ValueError(
                "BibleGateway API access requires BIBLE_GATEWAY_USERNAME and "
                "BIBLE_GATEWAY_PASSWORD."
            )
        super().__init__(client)
        self.backend = backend
        self.username = username
        self.password = password
        self._access_token: str | None = None
        self._access_token_expiration = 0.0
        self._token_lock = asyncio.Lock()

    async def _get_access_token(self, *, force_refresh: bool = False) -> str | None:
        if (
            not force_refresh
            and self._access_token
            and self._access_token_expiration > time.time() + 30
        ):
            return self._access_token
        async with self._token_lock:
            if (
                not force_refresh
                and self._access_token
                and self._access_token_expiration > time.time() + 30
            ):
                return self._access_token
            try:
                response = await self._client.get(
                    f"{_BIBLE_GATEWAY_API_BASE_URL}/request_access_token",
                    params={"username": self.username, "password": self.password},
                )
                response.raise_for_status()
                payload = json_loads(response.text)
            except httpx.HTTPError, json.JSONDecodeError, TypeError:
                return None
            if not isinstance(payload, dict):
                return None
            token = payload.get("access_token")
            if not isinstance(token, str) or not token:
                return None
            expiration = payload.get("expiration", payload.get("expires", 0))
            try:
                self._access_token_expiration = (
                    float(expiration)
                    if isinstance(expiration, int | float | str)
                    else time.time() + 300
                )
            except TypeError, ValueError:
                self._access_token_expiration = time.time() + 300
            self._access_token = token
            return token

    async def _fetch_api_passage(self, passage: str, version: str) -> str | None:
        path_passage = quote(ensure_text(passage).strip(), safe=":,-")
        path_version = quote(version.lower(), safe=",")
        for force_refresh in (False, True):
            token = await self._get_access_token(force_refresh=force_refresh)
            if token is None:
                return None
            try:
                response = await self._client.get(
                    f"{_BIBLE_GATEWAY_API_BASE_URL}/bible/"
                    f"{path_passage}/{path_version}",
                    params={"access_token": token},
                )
                payload = json_loads(response.text)
                if (
                    isinstance(payload, dict)
                    and isinstance(payload.get("error"), dict)
                    and payload["error"].get("errcode") == 4
                ):
                    self._access_token = None
                    self._access_token_expiration = 0.0
                    continue
                response.raise_for_status()
                return response.text
            except httpx.HTTPError, json.JSONDecodeError, TypeError:
                return None
        return None

    async def _get_scraped_passage(
        self,
        passage: str,
        version: str,
        inline_details: bool,
    ) -> str | InlinePassageResult | None:
        search = quote(ensure_text(passage).lower().strip())
        url = (
            f"{_BIBLE_GATEWAY_SCRAPER_BASE_URL}/passage/?search={search}"
            f"&version={version}&interface=print"
        )
        html = await self.fetch_text(url)
        if html is None:
            return None
        return parse_passage_html(html, version=version, inline_details=inline_details)

    async def get_passage(
        self,
        passage: str,
        version: str = DEFAULT_BIBLE_VERSION,
        inline_details: bool = False,
    ) -> str | InlinePassageResult | None:
        if self.backend == "api":
            api_text = await self._fetch_api_passage(passage, version)
            api_result = (
                parse_bible_gateway_api_response(
                    api_text,
                    passage,
                    version=version,
                    inline_details=inline_details,
                )
                if api_text is not None
                else None
            )
            if not self._scraper_fallback or api_result not in (None, EMPTY):
                return api_result
        return await self._get_scraped_passage(passage, version, inline_details)

    async def get_search_results(self, text: str, start: int = 0) -> str | None:
        query = quote(ensure_text(text).lower().strip())
        url = f"https://biblehub.com/search.php?q={query}"
        html = await self.fetch_text(url)
        if html is None:
            return None
        return parse_search_results_html(html, start=start)
