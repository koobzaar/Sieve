[README](../README.md) · [Usage](usage.md) · [Sources](sources.md) · [Configuration](configuration.md) · [Architecture](architecture.md) · [Operations](operations.md) · [Development](development.md) · [Português](pt-BR/operations.md)

# Operations

## CLI

The `sieve` entrypoint takes a global `--config` and `--log-level`, then a subcommand.

| Command | Purpose |
| --- | --- |
| `run` | Start the service. |
| `auth-telegram [--source NAME]` | Create or refresh a Telethon source session with QR login. |
| `smoke-telegram-preferences [--source NAME] [--session-path PATH] [--timeout SECONDS]` | Non-mutating live preference-bot check with a dedicated user session. |
| `replay FIXTURE [--no-fail]` | Score pre-LLM filtering against a labeled JSONL file. |
| `health` | Print JSON health; exit 1 if unhealthy. Used by the Docker healthcheck. |
| `validate-config [--runtime]` | Validate settings; `--runtime` also checks required variables and factories without API calls. |

## Health and debugging

Docker runs `health` every 60 seconds: it checks `PRAGMA quick_check` and a runtime heartbeat newer
than 180 seconds. Use `docker compose ps`, `docker compose exec sieve health` and
`docker compose logs --since 10m sieve`; set `SIEVE_LOG_LEVEL=DEBUG` and recreate the container for
more detail. JSON logs include component, exception type, provider status, consecutive failures,
retry timing and alert decisions, never message bodies, contacts, tokens, usernames or display
names.

Shutdown allows 30 seconds to drain promotions (Docker waits 60); a `shutdown_queue_timeout` log
marks an incomplete drain. Outbox and retry entries survive restarts.

## Deployment

`auto-deploy.sh` uses its own repository directory and the current Docker context; a scheduler can
override them with `SIEVE_REPO_DIR` and `SIEVE_DOCKER_CONTEXT`, and `SIEVE_OTHER_DOCKER_CONTEXT`
checks another context for a duplicate bot. These are scheduler variables, not container settings.
The script validates configuration before recreating the service and refuses tracked working-tree
changes. Telegram polling refuses to start while the bot has a webhook, and never removes it.

## Rollout checklist

Promotion delivery is always live and audible; only BM25 auto-forward has an
`off`/`shadow`/`live` mode, and `shadow` records candidates without delivering them.

- [ ] Run the full suite, including the Docker gate: `SIEVE_RUN_SYSTEM=1 python -m pytest -m system`
- [ ] Keep BM25 auto-forward in `shadow` until its candidate evidence is acceptable
- [ ] Review replay metrics; tune profile, aliases, rules and the BM25 threshold
- [ ] With the bot running, run the live gate:
      `docker compose run --rm sieve --config /app/config/config.yaml smoke-telegram-preferences --source telegram-principal`
- [ ] Switch only BM25 auto-forward to `live`

Do not advance without: no duplicate deliveries, no sustained memory growth, clean recovery across
restarts, and the 90% rejection / 95% retention replay targets.

The live gate resolves the bot from its token, verifies that the dedicated Telethon user is the
preference owner, sends `/preferences`, performs a nonce-bearing `/preview`, and proves the stored
state did not change. Its default session is `/state/telegram-smoke-user`; never point
`--session-path` at a source session. It prints a short JSON report and fails on timeouts,
identity or webhook conflicts, ambiguous previews or changed state. `--timeout` defaults to 90
seconds (10–300).

## Replay calibration

Replay measures the pre-LLM stages against labeled data: you should not pay Gemini for obvious junk
or silently drop deals you wanted. Each JSONL line is a `Promotion.to_dict()` payload plus a
`relevant` boolean, flat or under a `promotion` key; see
[`fixtures/labeled.example.jsonl`](../fixtures/labeled.example.jsonl).

```bash
sieve --config config/config.yaml replay fixtures/labeled.example.jsonl
```

It exits non-zero unless filtering **rejects ≥90% of irrelevant deals** while **keeping ≥95% of
relevant ones**; `--no-fail` prints metrics only. Replay uses a warmed offline corpus, while the
live pipeline sends its first 500 corpus documents to Gemini, so early live behaviour is more
permissive. The bundled two-line fixture documents the format only.
