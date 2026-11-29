import logging
from importlib.util import find_spec
from typing import Literal

from telegram import BotCommand, Update
from telegram.error import TelegramError
from telegram.ext import (
    AIORateLimiter,
    Application,
    ApplicationBuilder,
    CommandHandler,
    ConversationHandler,
    InlineQueryHandler,
    MessageHandler,
    PicklePersistence,
    filters,
)

from scripturebot.analytics import ANALYTICS_KEY, LocalAnalytics
from scripturebot.config import BotConfig, load_config
from scripturebot.handlers import (
    botfamily_verification_command,
    cancel_conversation,
    error_handler,
    get_command_entry,
    get_conversation_message,
    handle_inline_query,
    handle_new_members,
    help_command,
    link_embeds_command,
    linked_passage_handler,
    more_command,
    quick_lookup_handler,
    search_command_entry,
    search_conversation_message,
    setdefault_collection_message,
    setdefault_entry,
    setdefault_language_message,
    setdefault_version_message,
    settings_command,
    shutdown_command,
    start,
    start_setdefault_entry,
    stats_command,
    track_command,
    version_command,
)
from scripturebot.services.bible_com import BibleComClient
from scripturebot.services.bible_gateway import BibleGatewayClient
from scripturebot.services.http import PASSAGE_CLIENTS_KEY, PassageClientRegistry
from scripturebot.services.lds_scriptures import LdsScripturesClient
from scripturebot.services.local_bible import LocalBibleClient
from scripturebot.services.quran_client import create_quran_client
from scripturebot.services.quran_foundation import QuranFoundationClient
from scripturebot.services.sefaria import SefariaClient
from scripturebot.state import (
    GET_PASSAGE_STATE,
    PERSISTENCE_FILE,
    SEARCH_STATE,
    SETDEFAULT_COLLECTION_STATE,
    SETDEFAULT_LANGUAGE_STATE,
    SETDEFAULT_VERSION_STATE,
)
from scripturebot.versions import (
    BOOKS,
    QURAN_FOUNDATION_RUNTIME_VERSIONS,
    ScriptureSystemId,
    VersionProvider,
    register_runtime_version,
    unregister_runtime_version,
)


def configure_runtime_services(application: Application, config) -> None:
    application.bot_data["config"] = config
    if ANALYTICS_KEY not in application.bot_data:
        application.bot_data[ANALYTICS_KEY] = LocalAnalytics(
            user_id_mode=config.analytics_user_id_mode,
            hash_key=config.analytics_hash_key or config.token,
        )
    application.bot_data[PASSAGE_CLIENTS_KEY] = {
        VersionProvider.BIBLE_GATEWAY: BibleGatewayClient(),
        VersionProvider.BIBLE_COM: BibleComClient(
            backend=config.bible_com_backend,
            app_key=config.yvp_app_key,
        ),
        VersionProvider.QURAN: create_quran_client(config),
        VersionProvider.LDS: LdsScripturesClient(),
        VersionProvider.SEFARIA: SefariaClient(),
        VersionProvider.LOCAL: LocalBibleClient(),
    }


async def initialize_runtime_services(application: Application) -> None:
    config = load_config()
    configure_runtime_services(application, config)
    clients: PassageClientRegistry = application.bot_data[PASSAGE_CLIENTS_KEY]
    quran_client = clients[VersionProvider.QURAN]
    if isinstance(quran_client, QuranFoundationClient):
        if await quran_client.initialize():
            for language_code, version in QURAN_FOUNDATION_RUNTIME_VERSIONS:
                register_runtime_version(
                    ScriptureSystemId.QURAN,
                    language_code,
                    version,
                )
        else:
            for _, version in QURAN_FOUNDATION_RUNTIME_VERSIONS:
                unregister_runtime_version(ScriptureSystemId.QURAN, version.code)
    else:
        for _, version in QURAN_FOUNDATION_RUNTIME_VERSIONS:
            unregister_runtime_version(ScriptureSystemId.QURAN, version.code)

    try:
        await application.bot.set_my_commands(
            [
                BotCommand("get", "Look up a scripture passage"),
                BotCommand("search", "Search the Bible by keyword"),
                BotCommand("more", "Show more search results"),
                BotCommand("setdefault", "Choose your default versions"),
                BotCommand("settings", "View your settings"),
                BotCommand("linkembeds", "Turn link previews on or off"),
                BotCommand("cancel", "Cancel the current request"),
                BotCommand("help", "Show help and examples"),
                BotCommand("version", "Show the bot version"),
                BotCommand("start", "Get started"),
            ]
        )
    except TelegramError as exc:
        logging.warning("Could not update the command menu: %s", exc)


async def close_http_client(application: Application) -> None:
    clients: PassageClientRegistry = application.bot_data.get(PASSAGE_CLIENTS_KEY, {})
    for client in clients.values():
        await client.close()


def build_application(config: BotConfig | None = None) -> Application:
    config = config or load_config()
    persistence = PicklePersistence(filepath=str(PERSISTENCE_FILE))
    application_builder = ApplicationBuilder().token(config.token)
    if find_spec("aiolimiter") is not None:
        application_builder.rate_limiter(AIORateLimiter(max_retries=1))
    http_version: Literal["1.1", "2"] = (
        "2"
        if config.telegram_http_version == "2" and find_spec("h2") is not None
        else "1.1"
    )
    application_builder.http_version(http_version)
    application_builder.get_updates_http_version(http_version)
    if config.socks_proxy_url and find_spec("socksio") is not None:
        application_builder.proxy(config.socks_proxy_url)
    if config.socks_get_updates_proxy_url and find_spec("socksio") is not None:
        application_builder.get_updates_proxy(config.socks_get_updates_proxy_url)
    application = (
        application_builder.persistence(persistence)
        .post_init(initialize_runtime_services)
        .post_shutdown(close_http_client)
        .build()
    )
    configure_runtime_services(application, config)

    get_conversation = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex(r"^/get(@\w+)?(\s|$)"), get_command_entry)
        ],
        states={
            GET_PASSAGE_STATE: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND, get_conversation_message
                )
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel_conversation)],
        name="get_conversation",
        persistent=True,
    )

    search_conversation = ConversationHandler(
        entry_points=[CommandHandler("search", search_command_entry)],
        states={
            SEARCH_STATE: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND, search_conversation_message
                )
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel_conversation)],
        name="search_conversation",
        persistent=True,
    )

    setdefault_conversation = ConversationHandler(
        entry_points=[
            CommandHandler("setdefault", setdefault_entry),
            MessageHandler(
                filters.Regex(r"^/start setdefault$"), start_setdefault_entry
            ),
        ],
        states={
            SETDEFAULT_COLLECTION_STATE: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND, setdefault_collection_message
                )
            ],
            SETDEFAULT_LANGUAGE_STATE: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND, setdefault_language_message
                )
            ],
            SETDEFAULT_VERSION_STATE: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND, setdefault_version_message
                )
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel_conversation)],
        name="setdefault_conversation",
        persistent=True,
    )

    application.add_handler(
        MessageHandler(filters.COMMAND, track_command, block=False), group=-1
    )
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("version", version_command))
    application.add_handler(CommandHandler("settings", settings_command))
    application.add_handler(CommandHandler("linkembeds", link_embeds_command))
    application.add_handler(CommandHandler("more", more_command))
    application.add_handler(CommandHandler("shutdown", shutdown_command))
    application.add_handler(CommandHandler("stats", stats_command))
    application.add_handler(
        CommandHandler("botfamily_verification_code", botfamily_verification_command)
    )
    application.add_handler(get_conversation)
    application.add_handler(search_conversation)
    application.add_handler(setdefault_conversation)
    application.add_handler(
        MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, handle_new_members)
    )
    application.add_handler(InlineQueryHandler(handle_inline_query))
    application.add_handler(
        MessageHandler(
            filters.Regex(r"^/(" + "|".join(BOOKS) + r")"), linked_passage_handler
        )
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, quick_lookup_handler)
    )
    application.add_error_handler(error_handler)
    return application


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )
    config = load_config()
    application = build_application(config)
    if config.webhook_url and find_spec("tornado") is not None:
        logging.info("Starting scripturebot via python-telegram-bot webhook")
        application.run_webhook(
            listen=config.webhook_listen,
            port=config.webhook_port,
            url_path=config.webhook_path,
            webhook_url=config.webhook_url,
            secret_token=config.webhook_secret_token,
            allowed_updates=Update.ALL_TYPES,
        )
    else:
        logging.info("Starting scripturebot via python-telegram-bot polling")
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    return 0
