[README](../README.md) · [Usage](usage.md) · [Sources](sources.md) · [Configuration](configuration.md) · [Architecture](architecture.md) · [Operations](operations.md) · [Development](development.md) · [Português](pt-BR/sources.md)

# Promotion sources

Sources are plugins. Each entry under `sources` names a `module:factory` path, and the core never
refers to a specific source. Both bundled sources are disabled in the tracked configuration; at
least one must be enabled before `run`.

| Source | Factory | Coverage | Needs |
| --- | --- | --- | --- |
| Telegram groups/channels | `promo_bot.sources.telegram:create_telegram_source` | Any group or channel your user account can see | Telethon API credentials and a logged-in session |
| [Pelando `/recentes`](https://www.pelando.com.br/recentes) | `promo_bot.sources.pelando:create_pelando_source` | Brazil-focused deal site | Nothing; polling interval, timeout and user agent are optional |

```yaml
sources:
  - name: telegram-principal
    factory: promo_bot.sources.telegram:create_telegram_source
    enabled: true
    settings:
      chat_ids: [-1001234567890]

  - name: pelando
    factory: promo_bot.sources.pelando:create_pelando_source
    enabled: false
```

## Telegram

`chat_ids` are imported as enabled groups only the first time a source is seen in a fresh
database; they may be empty. SQLite is authoritative afterward: groups are chosen in the
administrator-only **Groups** menu, and that choice survives restarts and YAML changes. The
account refreshes its visible groups and channels into that menu; new ones stay disabled until
selected. With zero enabled groups the account stays connected for discovery but emits nothing.

## Pelando

Deals are evaluated as soon as they appear and are not re-emitted on every poll. If an evaluated
deal later reaches `pipeline.exceptional_temperature` while still in the feed, it is re-checked
once, only for users who enabled exceptional offers, and never re-sent to anyone who received it.
`settle_seconds` (default 0) optionally holds new deals so their temperature can develop; deals
that are already hot skip the wait. Watch state is in memory, bounded by `watch_limit` and
`watch_ttl_seconds`; after a restart, deals still in the feed are not sent again. Temperature
changes within `cooling_window_seconds` of a delivery drive [Cooling deals](usage.md#cooling-deals).

## Adding a source

A source is a module with a factory that returns an object implementing `PromotionSource`
(`promo_bot/protocols.py`):

```python
from promo_bot.config import ConfigurationError, env_secret
from promo_bot.models import Promotion
from promo_bot.protocols import HealthReporter, SourceSchemaError


def validate_settings(name: str, settings: dict) -> None:
    """Optional. Static checks, run by validate-config and at startup."""
    if "feed_url" not in settings:
        raise ConfigurationError(f"source {name}.feed_url is required")


def validate_runtime(name: str, settings: dict) -> None:
    """Optional. Environment checks, run by validate-config --runtime."""
    env_secret(settings.get("token_env", "MY_SOURCE_TOKEN"))


class MySource:
    def __init__(self, settings, name, http_client, health_reporter: HealthReporter):
        self.name = name
        ...

    async def run(self, emit, stop) -> None:
        while not stop.is_set():
            ...  # fetch; raise SourceSchemaError if the page format changed
            await emit(Promotion(id=native_id, source=self.name, title=title, url=url))
            await self.health_reporter(self.name, None)

    async def close(self) -> None: ...


def create_my_source(settings, *, name, http_client, health_reporter) -> MySource:
    return MySource(settings, name, http_client, health_reporter)
```

- The factory receives `settings` plus the keyword arguments it declares: `name`, `http_client`
  (shared `httpx.AsyncClient`), `health_reporter`, `state_store` and `exceptional_temperature`.
- `validate_settings` and `validate_runtime` are optional and raise `ConfigurationError`. Never put
  secrets in settings; reference environment variables with `*_env` keys.
- Raise `SourceSchemaError` when the source's format changes: it is logged and recorded in health
  without Telegram alerts. Report other failures through `health_reporter`.
- Do not re-emit unchanged items. Set `Promotion.temperature` if the source has community votes;
  the exceptional rule and cooling use it without knowing the source.
- Media is a `MediaReference(kind="url", url=...)`, resolved only after acceptance.
- Add deterministic tests with saved fixtures under `tests/`, as `tests/test_sources.py` does.
