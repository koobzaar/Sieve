[README](../../README.pt-BR.md) · [Uso](usage.md) · [Fontes](sources.md) · [Configuração](configuration.md) · [Arquitetura](architecture.md) · [Operação](operations.md) · [Desenvolvimento](development.md) · [English](../development.md)

# Desenvolvimento

```bash
python -m venv .venv
.venv/bin/pip install -e ".[test,dev]"
.venv/bin/python -m ruff check promo_bot tests
.venv/bin/python -m pytest -m "not soak"
```

No PowerShell, use `.venv\Scripts\python`. A suíte regular nunca chama serviços reais: usa fixtures
HTML/JSON-LD salvas, transportes HTTP simulados, relógios determinísticos e bancos SQLite
temporários. Gates opcionais:

```bash
RUN_SOAK=1 .venv/bin/python -m pytest -m soak          # execuções longas de memória limitada
SIEVE_RUN_SYSTEM=1 .venv/bin/python -m pytest -m system  # caixa-preta Docker, credenciais fictícias
SIEVE_RUN_GEMINI_CONTRACT=1 GEMINI_API_KEY=... .venv/bin/python -m pytest -m contract
```

O gate Docker constrói a imagem de produção, roda só a pilha sintética `compose.system.yaml` e
remove o volume ao final. `SIEVE_GEMINI_MODEL` troca o modelo do teste de contrato.

O Docker instala as versões com hash verificado de `requirements.lock`. Ao mudar dependências,
regenere o arquivo com `uv pip compile pyproject.toml --python-version 3.12 --universal
--generate-hashes --no-annotate --no-header --output-file requirements.lock` e rode o gate Docker.
As convenções e verificações obrigatórias estão no [`AGENTS.md`](../../AGENTS.md).

## Estrutura do projeto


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
