# scripturebot

A Telegram bot for passages from the Bible, LDS scriptures, and the Qurʾān.
Sources include BibleGateway, Bible.com, Sefaria, official LDS pages,
AlQuran Cloud, Quran Foundation, and local files.

## Run locally

Requires Python 3.14 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
```

Set `TOKEN` in the environment, or copy `secrets.example.py` to `secrets.py`
and enter your Telegram bot token. Environment variables take precedence.
Then start the bot:

```sh
uv run scripturebot
```

You can also run `uv run python -m scripturebot`. Start it from the repository
root so it uses the existing `secrets.py`, `offline/`, and runtime data files.
Installed copies use the directory you launch them from for these files.

The bot uses long polling by default. For webhooks, install the `webhooks`
extra and set `WEBHOOK_URL`; see `secrets.example.py` for the listen address,
port, path, and optional secret token.

## Look up passages

```text
/get John 3:16 NLT
/get Genesis 1
/get Quran 2:255 ṢI
/get 1 Nephi 3:7 LDSENG
```

Put the version after the reference. Chapter and verse ranges are supported;
whole-book requests are not. In inline mode, use the same reference and version
without `/get`. You can also send a reference directly; in groups, mention the
bot or reply to it.

Use `/setdefault` to browse loaded versions and choose defaults for each
scripture collection. The initial Bible selection is `NIV,NRSVue`.

Commas select fallback versions; `&` returns separate versions:

```text
/get 1 Maccabees 1 NIV,NRSVue&GNADC
```

This tries NIV, then NRSVue, and also returns GNADC. The same syntax works with
`/setdefault`, provided all selected versions belong to the same collection.
An explicit unavailable version or passage produces an error.

Other commands:

- `/search`: search the Bible by keyword; `/more` shows the next results.
- `/settings`: view defaults and link-preview settings.
- `/linkembeds on` or `/linkembeds off`: control link previews in the current
  chat. Private-chat settings also apply to inline results.
- `/cancel`: leave the current conversation.
- `/help`: show usage examples.
- `/version`: show the running revision.

## Configuration

`secrets.example.py` lists the supported settings. Common options:

- `ADMIN_IDS`: IDs allowed to use `/stats` and `/shutdown`. Use a comma-separated
  string in the environment, or a Python collection in `secrets.py`.
- `OFFLINE_ONLY=1`: use local texts only.
- `BIBLE_COM_BACKEND`: `auto` (default), `scraper`, or `api`. Auto uses the
  YouVersion Platform API when `YVP_APP_KEY` is supplied and falls back to
  scraping when content is unavailable.
- `QURAN_BACKEND`: `auto`, `qf`, or `alquran_cloud`. Quran Foundation requires
  `QF_CLIENT_ID` and `QF_CLIENT_SECRET`; `QF_ENV` selects `prelive` or `production`.
- `BOTFAMILY_HASH`: verification text for `/botfamily_verification_code`.

Install optional features with `uv sync --extra <name>`:

| Extra | Use |
| --- | --- |
| `rate-limiter` | Enable PTB's Telegram rate limiter |
| `http2` | Allow `TELEGRAM_HTTP_VERSION=2` |
| `socks` | Allow `SOCKS_PROXY_URL` and `SOCKS_GET_UPDATES_PROXY_URL` |
| `webhooks` | Allow webhook delivery through `WEBHOOK_URL` |
| `orjson`, `ujson`, `speed` | Faster JSON handling; `speed` installs both |

JSON handling prefers orjson, then ujson, then the standard library. HTTP/2,
SOCKS, and webhooks require both the extra and the corresponding setting.

## Local data

Local texts are discovered under `offline/` at startup and checked before
remote sources. See [Offline Texts](docs/offline.md) for supported formats,
import commands, and Samaritan script options.

Conversation and preference state is stored in `scripturebot-state.pkl`.
Usage counts are stored in `scripturebot-analytics.json`. Analytics do not
record passage text, search terms, names, usernames, or chat IDs.

User IDs are hashed by default. Set `ANALYTICS_USER_ID_MODE=raw` to store IDs
directly. `ANALYTICS_HASH_KEY` defaults to the bot token; set a separate key to
keep hashes stable when rotating the token. Changing the key or ID mode resets
the per-user counts while preserving global totals.

Admins can use `/stats` for totals or `/stats <Telegram user ID>` for one user.

## Development

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run python -m unittest discover -s tests
```

Commit `uv.lock` when updating dependencies so installations stay reproducible.

Application code lives in `src/scripturebot/`. Within the package, `bot.py`
wires up Telegram handlers, `handlers.py` handles requests and replies,
`parsing.py` parses references and formats messages, and `versions.py` defines
the catalog. Provider clients live in `services/` and import tools in `tools/`.
Tests live in the top-level `tests/` directory.
