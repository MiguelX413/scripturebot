import json
import unittest

import httpx

from services.bible_gateway import (
    BibleGatewayClient,
    build_bible_gateway_passage_url,
    normalize_block_text,
    parse_bible_gateway_api_response,
    parse_passage_html,
    parse_search_results_html,
)
from state import EMPTY, InlinePassageResult

PASSAGE_HTML = """
<html>
  <body>
    <div class="passage-col">
      <span class="bcv">John 3:16</span>
      <div class="passage-text">
        <h3>Synthetic Section Heading</h3>
        <p>
          <span class="chapternum">3</span><span class="versenum">16</span>
          <span class="text">Synthetic passage opening</span>
          <br/><span class="text">and synthetic continuation.</span>
        </p>
        <div class="footnote">remove me</div>
      </div>
    </div>
    <!-- passage-box -->
    <div data-osis="John.3.16"></div>
  </body>
</html>
"""

POETRY_HTML = """
<html>
  <body>
    <div class="passage-col">
      <span class="bcv">Psalm 23:1-2</span>
      <div class="passage-text">
        <p>
          <span class="chapternum">23</span><span class="versenum">1</span>
          <span class="text">Synthetic poetic opening;</span>
          <br/><span class="text">synthetic poetic continuation.</span>
        </p>
        <p>
          <span class="versenum">2</span>
          <span class="text">Second synthetic poetic opening:</span>
          <br/><span class="text">second synthetic poetic continuation.</span>
        </p>
      </div>
    </div>
  </body>
</html>
"""

SEARCH_HTML = """
<html>
  <body>
    <div class="l">John 3:16 Something</div>
    <div class="s">Synthetic search snippet //biblehub.com</div>
    <div class="l">Romans 8:28 Something</div>
    <div class="s">Second synthetic search snippet //biblehub.com</div>
  </body>
</html>
"""

API_RESPONSE = json.dumps(
    [
        {
            "title": {"display": "John 3:16", "osis": "John.3.16"},
            "content": """
                <p>
                  <span class="versenum">16</span>
                  <span class="text">Synthetic API passage text.</span>
                </p>
            """,
        }
    ]
)


class BibleGatewayParsingTests(unittest.TestCase):
    def test_build_bible_gateway_passage_url_uses_public_host(self):
        self.assertEqual(
            "https://biblegateway.com/passage/?search=John%203:16&version=NIV",
            build_bible_gateway_passage_url("John 3:16", "NIV"),
        )

    def test_normalize_block_text_preserves_intentional_line_breaks(self):
        self.assertEqual(
            "Line one\nLine two",
            normalize_block_text(" Line   one \n\n  Line   two "),
        )

    def test_parse_passage_html(self):
        result = parse_passage_html(PASSAGE_HTML, version="NIV")
        self.assertIsInstance(result, str)
        assert isinstance(result, str)
        self.assertIn("John 3:16 NIV", result)
        self.assertIn("Synthetic passage opening", result)
        self.assertNotIn("remove me", result)

    def test_parse_passage_html_preserves_poetry_line_breaks(self):
        result = parse_passage_html(POETRY_HTML, version="KJV")
        self.assertIsInstance(result, str)
        assert isinstance(result, str)
        self.assertIn("Psalm 23:1–2 KJV", result)
        self.assertIn(
            "Synthetic poetic opening;\nsynthetic poetic continuation.", result
        )
        self.assertIn(
            "Second synthetic poetic opening:\nsecond synthetic poetic continuation.",
            result,
        )

    def test_parse_passage_html_inline(self):
        result = parse_passage_html(PASSAGE_HTML, version="NIV", inline_details=True)
        self.assertIsInstance(result, InlinePassageResult)
        assert isinstance(result, InlinePassageResult)
        self.assertEqual("John.3.16/NIV", result.result_id)
        self.assertIn("John 3:16 NIV", result.passage)

    def test_parse_passage_html_missing_passage(self):
        self.assertEqual(EMPTY, parse_passage_html("<html></html>", version="NIV"))

    def test_parse_bible_gateway_api_response(self):
        result = parse_bible_gateway_api_response(
            API_RESPONSE, "John 3:16", version="NIV", inline_details=True
        )

        self.assertIsInstance(result, InlinePassageResult)
        assert isinstance(result, InlinePassageResult)
        self.assertEqual("John.3.16/NIV", result.result_id)
        self.assertIn("¹⁶", result.passage)
        self.assertIn("Synthetic API passage text.", result.passage)

    def test_parse_bible_gateway_api_error_is_empty(self):
        self.assertEqual(
            EMPTY,
            parse_bible_gateway_api_response(
                '{"error":{"errcode":4,"errmsg":"Invalid access_token"}}',
                "John 3:16",
                version="NIV",
            ),
        )

    def test_parse_passage_html_without_passage_box_marker(self):
        result = parse_passage_html(POETRY_HTML, version="KJV")
        assert isinstance(result, str)
        self.assertIn("Psalm 23:1–2 KJV", result)

    def test_parse_search_results_html(self):
        result = parse_search_results_html(SEARCH_HTML)
        self.assertIn("Search results", result)
        self.assertIn("🔹John 3:16", result)
        self.assertIn("/john3V16", result)
        self.assertNotIn("//biblehub.com", result)


class BibleGatewayBackendTests(unittest.IsolatedAsyncioTestCase):
    def test_scraper_is_the_default_backend(self):
        client = BibleGatewayClient()
        self.addAsyncCleanup(client.close)

        self.assertEqual("scraper", client.backend)

    def test_auto_uses_scraper_without_credentials(self):
        client = BibleGatewayClient(backend="auto")
        self.addAsyncCleanup(client.close)

        self.assertEqual("scraper", client.backend)

    def test_auto_uses_api_with_credentials(self):
        client = BibleGatewayClient(
            backend="auto", username="username", password="password"
        )
        self.addAsyncCleanup(client.close)

        self.assertEqual("api", client.backend)

    def test_explicit_scraper_ignores_api_credentials(self):
        client = BibleGatewayClient(
            backend="scraper", username="username", password="password"
        )
        self.addAsyncCleanup(client.close)

        self.assertEqual("scraper", client.backend)

    def test_explicit_api_requires_both_credentials(self):
        with self.assertRaisesRegex(ValueError, "BIBLE_GATEWAY_USERNAME"):
            BibleGatewayClient(backend="api", username="username")

    async def test_api_backend_authenticates_and_reuses_the_token(self):
        token_requests = 0
        passage_requests = 0

        def handle_request(request: httpx.Request) -> httpx.Response:
            nonlocal token_requests, passage_requests
            if request.url.path.endswith("/request_access_token"):
                token_requests += 1
                self.assertEqual("username", request.url.params["username"])
                self.assertEqual("password", request.url.params["password"])
                return httpx.Response(
                    200,
                    json={"access_token": "token", "expiration": 4_102_444_800},
                )
            passage_requests += 1
            self.assertEqual("token", request.url.params["access_token"])
            self.assertTrue(request.url.path.endswith("/bible/John 3:16/niv"))
            return httpx.Response(200, text=API_RESPONSE)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handle_request)
        ) as http_client:
            client = BibleGatewayClient(
                http_client,
                backend="api",
                username="username",
                password="password",
            )
            first = await client.get_passage("John 3:16", "NIV")
            second = await client.get_passage("John 3:16", "NIV")

        self.assertIsInstance(first, str)
        self.assertEqual(first, second)
        self.assertEqual(1, token_requests)
        self.assertEqual(2, passage_requests)

    async def test_auto_falls_back_when_api_content_is_unavailable(self):
        requested_hosts: list[str] = []

        def handle_request(request: httpx.Request) -> httpx.Response:
            requested_hosts.append(request.url.host)
            if request.url.path.endswith("/request_access_token"):
                return httpx.Response(
                    200,
                    json={"access_token": "token", "expiration": 4_102_444_800},
                )
            if request.url.host == "api.biblegateway.com":
                return httpx.Response(
                    200, json={"error": {"errcode": 5, "errmsg": "Unavailable"}}
                )
            return httpx.Response(200, text=PASSAGE_HTML)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handle_request)
        ) as http_client:
            client = BibleGatewayClient(
                http_client,
                backend="auto",
                username="username",
                password="password",
            )
            result = await client.get_passage("John 3:16", "NIV")

        self.assertIsInstance(result, str)
        assert isinstance(result, str)
        self.assertIn("Synthetic passage opening", result)
        self.assertEqual(
            [
                "api.biblegateway.com",
                "api.biblegateway.com",
                "www.biblegateway.com",
            ],
            requested_hosts,
        )

    async def test_api_refreshes_a_rejected_access_token(self):
        issued_tokens = iter(("expired-token", "fresh-token"))
        token_requests = 0

        def handle_request(request: httpx.Request) -> httpx.Response:
            nonlocal token_requests
            if request.url.path.endswith("/request_access_token"):
                token_requests += 1
                return httpx.Response(
                    200,
                    json={
                        "access_token": next(issued_tokens),
                        "expiration": 4_102_444_800,
                    },
                )
            if request.url.params["access_token"] == "expired-token":
                return httpx.Response(
                    200,
                    json={"error": {"errcode": 4, "errmsg": "Invalid access_token"}},
                )
            return httpx.Response(200, text=API_RESPONSE)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handle_request)
        ) as http_client:
            client = BibleGatewayClient(
                http_client,
                backend="api",
                username="username",
                password="password",
            )
            result = await client.get_passage("John 3:16", "NIV")

        self.assertIsInstance(result, str)
        self.assertEqual(2, token_requests)


if __name__ == "__main__":
    unittest.main()
