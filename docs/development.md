[README](../README.md) · [Usage](usage.md) · [Sources](sources.md) · [Configuration](configuration.md) · [Architecture](architecture.md) · [Operations](operations.md) · [Development](development.md) · [Português](pt-BR/development.md)

# Development

```bash
python -m venv .venv
.venv/bin/pip install -e ".[test,dev]"
.venv/bin/python -m ruff check promo_bot tests
.venv/bin/python -m pytest -m "not soak"
```

The regular suite never calls live services: it uses saved HTML/JSON-LD fixtures, mocked HTTP
transports, deterministic clocks and temporary SQLite files. Opt-in gates:

```bash
RUN_SOAK=1 .venv/bin/python -m pytest -m soak          # long bounded-memory runs
SIEVE_RUN_SYSTEM=1 .venv/bin/python -m pytest -m system  # Docker black-box, dummy credentials
SIEVE_RUN_GEMINI_CONTRACT=1 GEMINI_API_KEY=... .venv/bin/python -m pytest -m contract
```

The Docker gate builds the production image and runs only the synthetic `compose.system.yaml`
stack, then removes its volume. `SIEVE_GEMINI_MODEL` overrides the contract test's model.

Docker installs the hash-verified versions in `requirements.lock`. After changing dependencies,
regenerate it with `uv pip compile pyproject.toml --python-version 3.12 --universal
--generate-hashes --no-annotate --no-header --output-file requirements.lock` and run the Docker
gate. Conventions and required checks are in [`AGENTS.md`](../AGENTS.md).

## Project layout

```
promo_bot/
├── cli.py, __main__.py      # argparse entrypoint and subcommands
├── config.py                # YAML loading, env interpolation, validation, factory loading
├── protocols.py             # Source / Stage / Evaluator / Sink / Store interfaces
├── models.py                # Promotion, Decision, cards and other shared dataclasses
├── runtime.py               # service wiring, workers, alerts, memory tripwire
├── pipeline.py              # snapshot → filters → constraints → exceptional → BM25 → LLM
├── filters.py               # spam checks and prioritized hard rules
├── exceptional.py           # price error, historical low, discount, temperature bypasses
├── bm25.py, normalization.py # scoring, tokenization, aliases, content hashing
├── evaluator.py             # Gemini structured decision
├── gemini.py                # persisted request broker and REST client
├── presentation.py          # fact extraction, verification, translation, media, cards
├── research.py              # grounded product research
├── delivery.py              # per-user outbox worker
├── cooling.py               # follow-up edits for deals that cool down
├── sink.py                  # Telegram Bot API send, edit, delete and alerts
├── telegram_formatter.py    # interface and fallback card formatting
├── translation.py, locales/ # validated English and Brazilian Portuguese catalogs
├── preferences.py           # preference domain, validation, constraints, weights
├── preference_store.py      # entries, revisions, confirmations, rate state, reply outbox
├── preference_interpreter.py # Gemini natural-language operation parser
├── preference_bot.py        # Telegram long polling, menus and commands
├── tenancy.py               # members and invitations
├── store.py                 # SQLite WAL: corpus, dedup, retries, deliveries, health
├── replay.py                # offline calibration metrics
├── telegram_auth.py, telegram_smoke.py # QR login and the live preference gate
├── logging.py               # JSON stdout logging
└── sources/
    ├── telegram.py          # Telethon user-session ingestion
    └── pelando.py           # /recentes polling, JSON-LD parsing, temperature watch
```
