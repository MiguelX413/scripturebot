import logging
from typing import Protocol

import httpx

from scripturebot.state import REQUEST_TIMEOUT_SECONDS, InlinePassageResult
from scripturebot.versions import VersionProvider

PASSAGE_CLIENTS_KEY = "passage_clients"


class PassageClient(Protocol):
    async def close(self) -> None: ...

    async def get_passage(
        self, passage: str, version: str, inline_details: bool = False
    ) -> str | InlinePassageResult | None: ...


class SearchClient(Protocol):
    async def get_search_results(self, text: str, start: int = 0) -> str | None: ...


type PassageClientRegistry = dict[VersionProvider, PassageClient]


class HttpService:
    def __init__(self, client=None):
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={"User-Agent": "scripturebot/1.0"},
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def fetch_text(self, url: str) -> str | None:
        try:
            response = await self._client.get(url)
            response.raise_for_status()
            return response.text
        except httpx.HTTPError as exc:
            logging.warning("Error fetching %s: %s", url, exc)
            return None
