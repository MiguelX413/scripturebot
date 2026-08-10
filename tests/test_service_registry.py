import unittest
from types import SimpleNamespace

from bot import close_http_client, initialize_runtime_services
from handlers import fetch_passage, fetch_search_results
from services.http import PASSAGE_CLIENTS_KEY
from state import EMPTY
from versions import VersionProvider


class FakeClient:
    def __init__(self, response: str = EMPTY):
        self.response = response
        self.calls: list[tuple] = []
        self.closed = False

    async def get_passage(
        self, passage: str, version: str, inline_details: bool = False
    ) -> str:
        self.calls.append((passage, version, inline_details))
        return self.response

    async def get_search_results(self, text: str, start: int = 0) -> str:
        self.calls.append((text, start))
        return self.response

    async def close(self) -> None:
        self.closed = True


class ServiceRegistryTests(unittest.IsolatedAsyncioTestCase):
    def context(self, clients, *, offline_only: bool = False):
        return SimpleNamespace(
            application=SimpleNamespace(
                bot_data={
                    PASSAGE_CLIENTS_KEY: clients,
                    "config": SimpleNamespace(offline_only=offline_only),
                }
            )
        )

    async def test_fetch_passage_uses_version_provider_after_local_miss(self):
        local = FakeClient()
        sefaria = FakeClient("passage")
        clients = {
            VersionProvider.LOCAL: local,
            VersionProvider.SEFARIA: sefaria,
        }

        result = await fetch_passage(self.context(clients), "Genesis 1:1", "JPS")

        self.assertEqual("passage", result)
        self.assertEqual([("Genesis 1:1", "JPS", False)], local.calls)
        self.assertEqual([("Genesis 1:1", "JPS", False)], sefaria.calls)

    async def test_fetch_search_results_uses_bible_gateway_client(self):
        bible_gateway = FakeClient("results")
        clients = {VersionProvider.BIBLE_GATEWAY: bible_gateway}

        result = await fetch_search_results(self.context(clients), "love", start=5)

        self.assertEqual("results", result)
        self.assertEqual([("love", 5)], bible_gateway.calls)

    async def test_close_http_client_closes_registered_clients(self):
        clients = {
            VersionProvider.BIBLE_GATEWAY: FakeClient(),
            VersionProvider.LOCAL: FakeClient(),
        }
        application = SimpleNamespace(bot_data={PASSAGE_CLIENTS_KEY: clients})

        await close_http_client(application)

        self.assertTrue(all(client.closed for client in clients.values()))

    async def test_initialize_runtime_services_reuses_registered_clients(self):
        clients = {VersionProvider.QURAN: FakeClient()}
        application = SimpleNamespace(bot_data={PASSAGE_CLIENTS_KEY: clients})

        await initialize_runtime_services(application)

        self.assertIs(clients, application.bot_data[PASSAGE_CLIENTS_KEY])


if __name__ == "__main__":
    unittest.main()
