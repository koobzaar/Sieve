[README](../README.md) · [Usage](usage.md) · [Sources](sources.md) · [Configuration](configuration.md) · [Architecture](architecture.md) · [Operations](operations.md) · [Development](development.md) · [Português](pt-BR/configuration.md)

# Configuration

The complete settings live in [`config/config.yaml`](../config/config.yaml); there is no
configuration inheritance. To use an untracked local copy, copy it to `config/config.local.yaml`
and set `SIEVE_CONFIG_FILE=./config/config.local.yaml` in `.env`; Compose mounts it read-only.

Whole YAML values support `${VARIABLE:-default}`, and the default sets the type: numeric and
boolean defaults require values of those types, string defaults stay strings (including `off`).
`${VARIABLE}` without a default requires a nonempty variable. Compose passes `.env` through
`env_file`; local runs must export variables. Secrets stay as variable names in `*_env` settings.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | required | Gemini key; research needs a paid key |
| `TELEGRAM_BOT_TOKEN` | required | Delivery and preference bot |
| `TELEGRAM_ADMIN_USER_ID` | required | Administrator's numeric Telegram ID |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | — | Telegram user account, only for group reading |
| `SIEVE_PREFERENCES_ENABLED` | `false` | Preference bot |
| `SIEVE_PELANDO_ENABLED` | `false` | Pelando source |
| `SIEVE_TELEGRAM_ENABLED` | `false` | Telegram source |
| `SIEVE_GEMINI_MODEL` | `gemini-3.5-flash-lite` | Model for every Gemini call except research when set |
| `SIEVE_GEMINI_EVALUATION_ENABLED` | `true` | Gemini decides uncertain promotions |
| `SIEVE_GEMINI_PRESENTATION_ENABLED` | `true` | Gemini organizes card facts |
| `SIEVE_GEMINI_RESEARCH_ENABLED` | `false` | Grounded product research |
| `SIEVE_GEMINI_RESEARCH_CAP` | `25` | Research reports per Pacific day |
| `SIEVE_GEMINI_RESEARCH_MODEL` | empty | Research-only model (empty = `SIEVE_GEMINI_MODEL`) |
| `SIEVE_GEMINI_RESEARCH_THINKING_LEVEL` | empty | `minimal`, `low`, `medium` or `high` for research (empty = `thinking_level`) |
| `SIEVE_GEMINI_DAILY_CAP` | `400` | All Gemini requests per Pacific day |
| `SIEVE_BM25_THRESHOLD` | `2.0` | Lower BM25 score |
| `SIEVE_BM25_AUTO_FORWARD_THRESHOLD` | `7.0` | Upper BM25 score |
| `SIEVE_BM25_AUTO_FORWARD_MODE` | `shadow` | `off`, `shadow` or `live` |
| `SIEVE_PELANDO_SETTLE_SECONDS` | `0` | Wait before evaluating a new Pelando deal |
| `SIEVE_PELANDO_COOLING_WINDOW_SECONDS` | `600` | Follow delivered Pelando cards; 0 disables |
| `SIEVE_DELIVERY_DEDUP_SECONDS` | `86400` | Do not repeat a deal to a user unless cheaper; 0 disables |
| `SIEVE_LOG_LEVEL` | `INFO` | Log level |
| `SIEVE_CONFIG` / `SIEVE_CONFIG_FILE` | — | CLI config path / host file mounted by Compose |

Defaults are those of `config/config.yaml`; `.env.example` turns on the bot, Pelando and research.

## YAML sections

| Block | Notable keys |
| --- | --- |
| `runtime` | `queue_capacity`, `memory_limit_mb`, `failure_alert_threshold`, `llm_outage_alert_seconds`, `shutdown_timeout_seconds` |
| `state` | `path`, `media_path`, retention, corpus and retry bounds, `delivery_dedup_seconds` |
| `pipeline` | `gemini_evaluation_enabled`, BM25 thresholds, mode and audit, `exceptional_temperature`, profile, aliases, hard rules |
| `evaluator` | Evaluator factory and its `max_output_tokens` |
| `gemini` | Key, model, presentation and research toggles, `research_sources`, daily, per-stage and per-minute caps, stage bounds |
| `preferences` | Enablement, administrator variable, `max_users`, polling, confirmation TTL, state caps |
| `sink` | Factory, token variable, API URL, timeouts, media size |
| `sources` | List of `{name, factory, enabled, settings}` |

The **profile** is imported once as a baseline note and adds BM25 terms. **Aliases** are
bidirectional: `placa_video: ["gpu", "graphics card", "geforce", "radeon"]` makes a listing with any
of those terms match a mention of any other. **Hard rules** run after the spam checks in ascending
`priority`; each has an `id`, an `allow` or `deny` action and `any` phrases or `all` groups. The
first matching rule wins, so narrow allows can precede broad denials. Matching ignores accents and
works on whole tokens.

On the first startup of a database, the YAML profile, aliases and rules become revision zero.
They are never imported again; SQLite is authoritative afterward, and deleting the preference
database is the only automatic reseed.

## Gemini budget

Gemini attempts are serialized and recorded before each HTTP request. By default a Pacific quota day
allows 400 attempts, of which at most 350 evaluations, 25 preference calls and 25 research reports,
with five requests per rolling minute. When the day's budget runs out, calls fail locally until the
next Pacific midnight without growing the retry backlog; cards fall back to the plain format.

## Deterministic promotion filtering

To keep Gemini for preferences but not for judging promotions:

```yaml
pipeline:
  gemini_evaluation_enabled: false
  bm25_threshold: 2.0
  bm25_auto_forward_threshold: 7.0  # Tune for your sources and profile
  bm25_auto_forward_mode: live      # Use shadow while validating the threshold
```

Without evaluation, uncertain promotions are discarded instead of sent to Gemini. Only proven
exceptional deals and candidates above the upper threshold that pass every gate in `live` mode are
delivered. BM25 has no universal scale, so collect replay and shadow evidence before using `live`.

## Upgrading from the layered configuration

Back up the database, then keep your existing file as the complete configuration:

```bash
mv config/config.local.yaml config/config.yaml
```

Remove any `extends` line and compare the result with the tracked `config/config.yaml`. Removed
runtime/source modes, owner/chat keys and sink chat destinations fail validation with a clear
message and must be deleted.
