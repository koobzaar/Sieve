<p align="right">
  <a href="README.pt-BR.md"><img src="https://img.shields.io/badge/PT--BR-Português-6C757D?style=flat-square" alt="Português (Brasil)" /></a>
  <a href="README.md"><img src="https://img.shields.io/badge/EN-English-1F6FEB?style=flat-square" alt="English" /></a>
</p>

<div align="center">

# Sieve

**A bounded, source-pluggable promotion tracker with natural-language preferences, BM25 filtering, and poisoning-resistant Gemini presentation.**

<p>
  <a href="#quick-start">Quick start</a> •
  <a href="docs/usage.md">Usage</a> •
  <a href="docs/sources.md">Sources</a> •
  <a href="docs/configuration.md">Configuration</a> •
  <a href="docs/architecture.md">How it works</a> •
  <a href="docs/operations.md">Operations</a>
</p>

<p>
  <img src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+"/>
  <img src="https://img.shields.io/badge/runtime-asyncio-1f6feb" alt="asyncio"/>
  <img src="https://img.shields.io/badge/deploy-Docker%20Compose-2496ED?logo=docker&logoColor=white" alt="Docker Compose"/>
  <img src="https://img.shields.io/badge/target-Raspberry%20Pi%204B%202GB-C51A4A?logo=raspberrypi&logoColor=white" alt="Raspberry Pi 4B"/>
  <img src="https://img.shields.io/github/stars/koobzaar/Sieve?style=flat" alt="Stars"/>
</p>

<img src="assets/sieve_telegram.gif" alt="Sieve Telegram bot demonstration" width="100%" />

</div>

---

> [!WARNING]
> **Sieve is beta software and releases may break existing deployments.** Pin a known-working
> release, and do not update a healthy bot without reviewing [CHANGELOG.md](CHANGELOG.md). Back up
> SQLite state before every update. Downgrades require restoring the pre-migration backup. Sieve
> never requires or stores phone numbers.

## Overview

Sieve watches promotion sources, checks each promotion against every member's private preferences,
and sends the matches to that member's private Telegram chat. To track something, send the bot a
message; no preference syntax or configuration-file edit is needed:

```text
Track Sony WH-1000XM5 headphones under $300
I want OLED monitors with at least 144 Hz
Treat "graphics card" and "GPU" as the same thing
Stop showing me perfume deals
```

The point is cost and noise control. Most promotions never reach Gemini: spam checks and
prioritized hard rules reject unwanted categories, deduplication drops reposts, a rolling Okapi
BM25 score drops weak matches, and an alias-aware interest gate drops broad candidates. Only
concrete interest matches go to the evaluator.

Sieve is built to run indefinitely on a Raspberry Pi 4B (2 GB): one process, bounded queues, a
256 MB container cap, a 220 MB in-app tripwire that restarts before the OOM killer does, and a
SQLite WAL database that prunes itself.

---

## Quick start

### Requirements

- Docker and Docker Compose (or Python 3.12+ for local runs).
- A Telegram **bot** (from BotFather) with an open private conversation with your account. It
  delivers promotions and receives preference commands.
- A Gemini API key. Product research with Google Search needs a **paid** key.
- Only for reading Telegram groups: a Telegram **user account** with
  [API credentials](https://my.telegram.org). Sieve logs it in with a QR code.

### 1. Configure secrets

```bash
git clone https://github.com/koobzaar/Sieve.git
cd Sieve
cp .env.example .env
```

Fill in `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ADMIN_USER_ID` in `.env`. The example
enables Pelando and the preference bot. Telegram group reading is optional and also needs
`TELEGRAM_API_ID`, `TELEGRAM_API_HASH` and the one-time login below. Other common settings are
listed under [Environment variables](docs/configuration.md#environment-variables).

> [!WARNING]
> Keep `.env`, Telegram session files and SQLite state private. The tracked
> `config/config.yaml` contains no secrets; it only names the environment variables that hold them.

### 2. Log in the Telegram user account (optional)

Skip this for Pelando-only setups. Otherwise build the image and run the login once; Telethon
writes the session into the persistent `/state` volume.

```bash
docker compose build sieve
docker compose run --rm sieve \
  --config /app/config/config.yaml auth-telegram --source telegram-principal
```

Scan the QR code from Telegram's **Settings → Devices → Link Desktop Device**. Only your 2FA
password may be requested. Then set `SIEVE_TELEGRAM_ENABLED=true` in `.env`.

### 3. Validate and run

```bash
docker compose config --quiet
docker compose build sieve
docker compose run --rm sieve validate-config --runtime
docker compose up -d --wait
docker compose logs -f sieve
```

Send `/start` to the bot, then describe the products you want to track. After changing `.env` or
YAML, run `docker compose up -d --force-recreate --wait`; settings do not need an image rebuild.

<details>
<summary><b>Running without Docker</b></summary>

```bash
python -m venv .venv
.venv/bin/pip install -e .
.venv/bin/sieve --config config/config.yaml run
```

Export the variables from `.env` into your shell first: Python does not load dotenv files. Point
`state.path`, `state.media_path` and `session_path` at writable local directories instead of
`/state`. On Windows use `.venv\Scripts\`. `SIEVE_CONFIG` and `SIEVE_LOG_LEVEL` set CLI defaults;
explicit `--config` and `--log-level` flags override them.

</details>

## What you get

- **Natural-language preferences** in a private Telegram chat, per member, with revisions, undo
  and confirmation for risky changes. English and Brazilian Portuguese.
- **Cheap filtering.** Spam checks, hard rules, deduplication, BM25 and an interest gate run before
  any Gemini call; a deal already sent to you is not announced again unless it got cheaper.
- **Clean cards.** Gemini extracts and verifies the offer facts and code renders them; the raw post
  is never copied. Optional grounded research says whether the product is worth it, in the same
  message.
- **Exceptional offers** (price errors, historical lows, big discounts, hot community deals), off
  by default and enabled per user.
- **Cooling.** A delivered Pelando deal whose temperature turns negative within 10 minutes is
  deleted; one that cools down is marked as such.
- **Pluggable sources.** Telegram groups and Pelando are included; another site is a module with a
  factory, see [Adding a source](docs/sources.md#adding-a-source).

## Documentation

| Guide | Contents |
| --- | --- |
| [Usage](docs/usage.md) | Members, preferences, commands, exceptional offers, cards, research, cooling |
| [Sources](docs/sources.md) | Telegram and Pelando behaviour, and how to add a source |
| [Configuration](docs/configuration.md) | Environment variables, YAML sections, Gemini budget, deterministic mode |
| [Architecture](docs/architecture.md) | Pipeline diagram, stage notes, design properties, BM25 math |
| [Operations](docs/operations.md) | CLI, health and debugging, deployment, rollout, replay |
| [Development](docs/development.md) | Tests, dependencies, project layout |

Changes are listed in [CHANGELOG.md](CHANGELOG.md); contributor rules are in [AGENTS.md](AGENTS.md).

---

## Credits

Telethon lifecycle handling follows the [stable Telethon documentation](https://docs.telethon.dev/en/stable/).
Pelando structured-feed parsing follows the precedent set by [ffirenn/pelando_bot](https://github.com/ffirenn/pelando_bot).

## License

Sieve is available under the [MIT License](LICENSE).
