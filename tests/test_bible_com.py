import json
import unittest

import httpx

from scripturebot.services.bible_com import (
    BIBLE_COM_VERSION_IDS,
    BibleComClient,
    build_bible_com_passage_url,
    extract_chapter_content,
    extract_verse_entries,
    parse_bible_com_reference,
    parse_chapter_content,
)


def build_page_html(content_html: str) -> str:
    payload = {
        "props": {
            "pageProps": {
                "chapterInfo": {"content": content_html},
                "versionData": {"id": BIBLE_COM_VERSION_IDS["TMA"]},
            }
        }
    }
    return (
        "<html><body>"
        '<script id="__NEXT_DATA__" type="application/json">'
        f"{json.dumps(payload)}"
        "</script>"
        "</body></html>"
    )


def build_verse_page_html(entries: list[dict]) -> str:
    payload = {"props": {"pageProps": {"verses": entries}}}
    return (
        "<html><body>"
        '<script id="__NEXT_DATA__" type="application/json">'
        f"{json.dumps(payload)}"
        "</script>"
        "</body></html>"
    )


CHAPTER_CONTENT_HTML = """
<div class="version vid1714 iso6393arb rtl" data-vid="1714" data-iso6393="arb">
  <div class="book bkMAT">
    <div class="chapter ch3" data-usfm="MAT.3">
      <div class="label">3</div>
      <div class="cl"><span class="heading">الفصل الثّالث</span></div>
      <div class="s"><span class="heading">دعوة النّبيّ يحيى</span></div>
      <div class="p">
        <span class="verse v1" data-usfm="MAT.3.1">
          <span class="label">1</span>
          <span class="content">النص الأول.</span>
          <span class="note f">
            <span class="label">#</span>
            <span class="body">حاشية يجب حذفها.</span>
          </span>
        </span>
        <span class="verse v2" data-usfm="MAT.3.2">
          <span class="label">2</span>
          <span class="content">النص الثاني.</span>
        </span>
      </div>
      <div class="s"><span class="heading">عنوان ثانٍ</span></div>
      <div class="p">
        <span class="verse v3" data-usfm="MAT.3.3">
          <span class="label">3</span>
          <span class="content">النص الثالث.</span>
        </span>
      </div>
    </div>
  </div>
</div>
"""

POETIC_CHAPTER_CONTENT_HTML = """
<div class="version vid1981 iso6393arb rtl" data-vid="1981" data-iso6393="arb">
  <div class="book bkGEN">
    <div class="chapter ch1" data-usfm="GEN.1">
      <div class="label">1</div>
      <div class="ms2">١. نشأة العالم والبشريّة</div>
      <div class="ms3">أ - خَلْق العالَم</div>
      <div class="s1">الرواية الأولى</div>
      <div class="q">1 في البدء خلق الله السماوات والأرض،</div>
      <div class="q">وكانت الأرض خاوِية.</div>
      <div class="q">2 وقال الله كلامًا آخر.</div>
    </div>
  </div>
</div>
"""

CURRENT_CHAPTER_HTML = """
<div class="ChapterContent-module__hash__chapter">
  <div class="ChapterContent-module__hash__label">3</div>
  <div class="ChapterContent-module__hash__s">
    <span class="ChapterContent-module__hash__heading">دعوة النّبيّ يحيى</span>
  </div>
  <div class="ChapterContent-module__hash__p">
    <span class="ChapterContent-module__hash__verse" data-usfm="MAT.3.1">
      <span class="ChapterContent-module__hash__label">1</span>
      <span class="ChapterContent-module__hash__content">النص الأول.</span>
      <span class="ChapterContent-module__hash__note">
        <span class="ChapterContent-module__hash__body">حاشية يجب حذفها.</span>
      </span>
      <span class="ChapterContent-module__hash__content">تكملة النص الأول.</span>
    </span>
    <span class="ChapterContent-module__hash__verse" data-usfm="MAT.3.2">
      <span class="ChapterContent-module__hash__label">2</span>
      <span class="ChapterContent-module__hash__content">النص الثاني.</span>
    </span>
  </div>
  <div class="ChapterContent-module__hash__q">
    <span class="ChapterContent-module__hash__verse" data-usfm="MAT.3.2">
      <span class="ChapterContent-module__hash__content">استمرار النص الثاني.</span>
    </span>
  </div>
  <div class="ChapterContent-module__hash__q">
    <span class="ChapterContent-module__hash__verse" data-usfm="MAT.3.3">
      <span class="ChapterContent-module__hash__label">3</span>
      <span class="ChapterContent-module__hash__content">النص الثالث.</span>
    </span>
  </div>
  <div class="ChapterContent-module__hash__q">استمرار النص الثالث.</div>
</div>
"""


class BibleComParsingTests(unittest.TestCase):
    def test_version_ids_include_api_accessible_english_editions(self):
        self.assertEqual(
            {
                "BSB": 3034,
                "CPDV": 42,
                "EASY": 2079,
                "FBV": 1932,
                "LSV": 2660,
                "NASB1995": 100,
                "PEV": 2530,
                "TCENT": 3427,
                "TPT": 1849,
                "WMB": 1209,
                "WMBBE": 1207,
            },
            {
                code: BIBLE_COM_VERSION_IDS[code]
                for code in (
                    "BSB",
                    "CPDV",
                    "EASY",
                    "FBV",
                    "LSV",
                    "NASB1995",
                    "PEV",
                    "TCENT",
                    "TPT",
                    "WMB",
                    "WMBBE",
                )
            },
        )

    def test_version_ids_include_hebrew_editions(self):
        self.assertEqual(380, BIBLE_COM_VERSION_IDS["MHNT2020"])
        self.assertEqual(2220, BIBLE_COM_VERSION_IDS["HDEL"])
        self.assertEqual(2221, BIBLE_COM_VERSION_IDS["HMOD"])

    def test_parse_bible_com_reference(self):
        reference = parse_bible_com_reference("Matthew 3:1-2")
        assert reference is not None
        self.assertEqual("matthew", reference.book_slug)
        self.assertEqual("MAT", reference.book_usfm)
        self.assertEqual(3, reference.start_chapter)
        self.assertEqual(1, reference.start_verse)
        self.assertEqual(3, reference.end_chapter)
        self.assertEqual(2, reference.end_verse)

    def test_build_bible_com_passage_url(self):
        self.assertEqual(
            "https://bible.com/bible/1714/MAT.3.1-2",
            build_bible_com_passage_url("Matthew 3:1-2", "TMA"),
        )

    def test_build_mhnt2020_chapter_url_uses_available_chapter_route(self):
        self.assertEqual(
            "https://bible.com/bible/380/MAT.1_1",
            build_bible_com_passage_url("Matthew 1", "MHNT2020"),
        )

    def test_extract_chapter_content(self):
        page_html = build_page_html(CHAPTER_CONTENT_HTML)
        self.assertEqual(CHAPTER_CONTENT_HTML, extract_chapter_content(page_html))

    def test_extract_verse_entries_from_current_page_props(self):
        page_html = build_verse_page_html(
            [
                {
                    "content": "النص <b>الأول</b>.",
                    "reference": {"usfm": ["MAT.3.1"]},
                },
                {
                    "content": "النص الثاني.",
                    "reference": {"usfm": ["MAT.3.2", "MAT.3.3"]},
                },
            ]
        )
        self.assertEqual(
            [
                (["MAT.3.1"], "النص الأول."),
                (["MAT.3.2", "MAT.3.3"], "النص الثاني."),
            ],
            extract_verse_entries(page_html),
        )

    def test_parse_chapter_content_chapter(self):
        blocks = parse_chapter_content(CHAPTER_CONTENT_HTML)
        self.assertEqual("الفصل الثّالث", blocks[0])
        self.assertEqual("دعوة النّبيّ يحيى", blocks[1])
        self.assertIn("¹ النص الأول.", blocks[2])
        self.assertIn("² النص الثاني.", blocks[2])
        self.assertEqual("عنوان ثانٍ", blocks[3])
        self.assertEqual("³ النص الثالث.", blocks[4])
        self.assertNotIn("حاشية", " ".join(blocks))

    def test_parse_chapter_content_filters_verses(self):
        blocks = parse_chapter_content(CHAPTER_CONTENT_HTML, start_verse=2, end_verse=3)
        self.assertEqual("الفصل الثّالث", blocks[0])
        self.assertEqual("دعوة النّبيّ يحيى", blocks[1])
        self.assertEqual("² النص الثاني.", blocks[2])
        self.assertEqual("عنوان ثانٍ", blocks[3])
        self.assertEqual("³ النص الثالث.", blocks[4])

    def test_parse_chapter_content_supports_embedded_verse_numbers(self):
        blocks = parse_chapter_content(POETIC_CHAPTER_CONTENT_HTML)
        self.assertEqual("١. نشأة العالم والبشريّة", blocks[0])
        self.assertEqual("أ - خَلْق العالَم", blocks[1])
        self.assertEqual("الرواية الأولى", blocks[2])
        self.assertEqual(
            "¹ في البدء خلق الله السماوات والأرض،\nوكانت الأرض خاوِية.",
            blocks[3],
        )
        self.assertEqual("² وقال الله كلامًا آخر.", blocks[4])

    def test_parse_chapter_content_supports_current_css_module_markup(self):
        blocks = parse_chapter_content(CURRENT_CHAPTER_HTML, start_verse=1, end_verse=2)
        self.assertEqual("دعوة النّبيّ يحيى", blocks[0])
        self.assertEqual(
            "¹ النص الأول. تكملة النص الأول. ² النص الثاني.\nاستمرار النص الثاني.",
            blocks[1],
        )
        self.assertNotIn("حاشية", " ".join(blocks))
        self.assertNotIn("الثالث", " ".join(blocks))


class StubBibleComClient(BibleComClient):
    def __init__(self, pages: dict[str, str]):
        self.backend = "scraper"
        self._scraper_fallback = False
        self.pages = pages
        self.requested_urls: list[str] = []

    async def fetch_text(self, url: str) -> str | None:
        self.requested_urls.append(url)
        return self.pages.get(url)


class StubBibleComApiClient(BibleComClient):
    def __init__(
        self,
        contents: dict[str, str | None],
        *,
        scraper_pages: dict[str, str] | None = None,
    ):
        self.backend = "api"
        self._scraper_fallback = scraper_pages is not None
        self.app_key = "app-key"
        self.contents = contents
        self.scraper_pages = scraper_pages or {}
        self.requested_passages: list[tuple[int, str]] = []
        self.requested_urls: list[str] = []

    async def _fetch_api_content(self, version_id: int, passage_id: str) -> str | None:
        self.requested_passages.append((version_id, passage_id))
        return self.contents.get(passage_id)

    async def fetch_text(self, url: str) -> str | None:
        self.requested_urls.append(url)
        return self.scraper_pages.get(url)


class BibleComClientTests(unittest.IsolatedAsyncioTestCase):
    def test_scraper_is_the_default_backend(self):
        client = BibleComClient()
        self.addAsyncCleanup(client.close)

        self.assertEqual("scraper", client.backend)

    def test_auto_backend_uses_scraper_without_an_app_key(self):
        client = BibleComClient(backend="auto")
        self.addAsyncCleanup(client.close)

        self.assertEqual("scraper", client.backend)

    def test_auto_backend_uses_api_with_an_app_key(self):
        client = BibleComClient(backend="auto", app_key="app-key")
        self.addAsyncCleanup(client.close)

        self.assertEqual("api", client.backend)

    def test_explicit_scraper_ignores_an_available_app_key(self):
        client = BibleComClient(backend="scraper", app_key="app-key")
        self.addAsyncCleanup(client.close)

        self.assertEqual("scraper", client.backend)

    def test_explicit_api_backend_requires_an_app_key(self):
        with self.assertRaisesRegex(ValueError, "YVP_APP_KEY"):
            BibleComClient(backend="api")

    async def test_api_backend_uses_the_youversion_platform_api(self):
        def handle_request(request: httpx.Request) -> httpx.Response:
            self.assertEqual(
                "https://api.youversion.com/v1/bibles/1714/passages/MAT.3.1-2",
                str(request.url.copy_with(query=None)),
            )
            self.assertEqual("app-key", request.headers["X-YVP-App-Key"])
            self.assertEqual("text", request.url.params["format"])
            self.assertEqual("true", request.url.params["include_headings"])
            self.assertEqual("false", request.url.params["include_notes"])
            return httpx.Response(
                200,
                json={"id": "MAT.3.1-2", "content": "1 first\n2 second"},
            )

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handle_request)
        ) as http_client:
            client = BibleComClient(
                http_client,
                backend="api",
                app_key="app-key",
            )
            content = await client._fetch_api_content(1714, "MAT.3.1-2")

        self.assertEqual("1 first\n2 second", content)

    async def test_api_backend_fetches_an_authenticated_passage(self):
        client = StubBibleComApiClient({"MAT.3.1-2": "1 النص الأول.\n2 النص الثاني."})

        result = await client.get_passage("Matthew 3:1-2", "TMA")

        self.assertIsInstance(result, str)
        assert isinstance(result, str)
        self.assertIn("¹ النص الأول.", result)
        self.assertIn("² النص الثاني.", result)
        self.assertEqual([(1714, "MAT.3.1-2")], client.requested_passages)

    async def test_api_backend_fetches_each_chapter_in_a_chapter_range(self):
        client = StubBibleComApiClient(
            {"MAT.3": "chapter three", "MAT.4": "chapter four"}
        )

        result = await client.get_passage("Matthew 3-4", "TMA")

        self.assertIsInstance(result, str)
        assert isinstance(result, str)
        self.assertIn("chapter three", result)
        self.assertIn("chapter four", result)
        self.assertEqual([(1714, "MAT.3"), (1714, "MAT.4")], client.requested_passages)

    async def test_api_backend_does_not_return_a_partial_chapter_range(self):
        client = StubBibleComApiClient({"MAT.3": "chapter three", "MAT.4": None})

        result = await client.get_passage("Matthew 3-4", "TMA")

        from scripturebot.state import EMPTY

        self.assertEqual(EMPTY, result)

    async def test_auto_backend_falls_back_when_api_content_is_unavailable(self):
        chapter_url = "https://www.bible.com/bible/1714/MAT.3"
        client = StubBibleComApiClient(
            {"MAT.3.1-2": None},
            scraper_pages={chapter_url: CURRENT_CHAPTER_HTML},
        )

        result = await client.get_passage("Matthew 3:1-2", "TMA")

        self.assertIsInstance(result, str)
        assert isinstance(result, str)
        self.assertIn("¹ النص الأول.", result)
        self.assertEqual([(1714, "MAT.3.1-2")], client.requested_passages)
        self.assertEqual([chapter_url], client.requested_urls)

    async def test_auto_backend_does_not_scrape_after_api_success(self):
        client = StubBibleComApiClient(
            {"MAT.3.1-2": "1 first\n2 second"},
            scraper_pages={"unused": CURRENT_CHAPTER_HTML},
        )

        result = await client.get_passage("Matthew 3:1-2", "TMA")

        self.assertIsInstance(result, str)
        self.assertEqual([], client.requested_urls)

    async def test_get_passage_parses_current_server_rendered_chapter(self):
        chapter_url = "https://www.bible.com/bible/1714/MAT.3"
        client = StubBibleComClient({chapter_url: CURRENT_CHAPTER_HTML})

        result = await client.get_passage("Matthew 3:1-2", "TMA")

        self.assertIsInstance(result, str)
        assert isinstance(result, str)
        self.assertIn("دعوة النّبيّ يحيى", result)
        self.assertIn("¹ النص الأول. تكملة النص الأول. ² النص الثاني.", result)
        self.assertNotIn("الثالث", result)
        self.assertEqual([chapter_url], client.requested_urls)

    async def test_get_passage_uses_available_mhnt2020_chapter_route(self):
        chapter_url = "https://www.bible.com/bible/380/MAT.1_1"
        client = StubBibleComClient({chapter_url: CURRENT_CHAPTER_HTML})

        result = await client.get_passage("Matthew 1:1-2", "MHNT2020")

        self.assertIsInstance(result, str)
        assert isinstance(result, str)
        self.assertIn("¹ النص الأول.", result)
        self.assertEqual([chapter_url], client.requested_urls)

    async def test_get_passage_reconstructs_collapsed_current_verse_payload(self):
        chapter_url = "https://www.bible.com/bible/1714/MAT.3"
        verse_one_url = "https://www.bible.com/bible/1714/MAT.3.1"
        verse_two_url = "https://www.bible.com/bible/1714/MAT.3.2"
        pages = {
            chapter_url: build_verse_page_html(
                [
                    {
                        "content": "النص الأول. النص الثاني.",
                        "reference": {"usfm": ["MAT.3.1", "MAT.3.2"]},
                    }
                ]
            ),
            verse_one_url: build_verse_page_html(
                [
                    {
                        "content": "النص الأول.",
                        "reference": {"usfm": ["MAT.3.1"]},
                    }
                ]
            ),
            verse_two_url: build_verse_page_html(
                [
                    {
                        "content": "النص الثاني.",
                        "reference": {"usfm": ["MAT.3.2"]},
                    }
                ]
            ),
        }
        client = StubBibleComClient(pages)

        result = await client.get_passage("Matthew 3:1-2", "TMA")

        self.assertIsInstance(result, str)
        assert isinstance(result, str)
        self.assertIn("¹ النص الأول.", result)
        self.assertIn("² النص الثاني.", result)
        self.assertEqual(
            [chapter_url, verse_one_url, verse_two_url], client.requested_urls
        )

    async def test_get_passage_does_not_return_partial_current_payload(self):
        chapter_url = "https://www.bible.com/bible/1714/MAT.3"
        verse_one_url = "https://www.bible.com/bible/1714/MAT.3.1"
        pages = {
            chapter_url: build_verse_page_html(
                [
                    {
                        "content": "النص الأول. النص الثاني.",
                        "reference": {"usfm": ["MAT.3.1", "MAT.3.2"]},
                    }
                ]
            ),
            verse_one_url: build_verse_page_html(
                [
                    {
                        "content": "النص الأول.",
                        "reference": {"usfm": ["MAT.3.1"]},
                    }
                ]
            ),
        }
        client = StubBibleComClient(pages)

        result = await client.get_passage("Matthew 3:1-2", "TMA")

        from scripturebot.state import EMPTY

        self.assertEqual(EMPTY, result)


if __name__ == "__main__":
    unittest.main()
