# Changelog

All notable changes to Sieve are documented here.

## Unreleased

### Added

- Research-only model settings (`gemini.research_model`, `gemini.research_thinking_level`,
  `gemini.research_timeout_seconds`; `SIEVE_GEMINI_RESEARCH_MODEL`,
  `SIEVE_GEMINI_RESEARCH_THINKING_LEVEL`). With `gemini-3.5-flash-lite` and minimal thinking,
  Gemini rarely called Google Search, so research was almost never shown; a stronger model with
  medium thinking searched every time. The research output cap may now go up to 16,384 tokens
  because it includes thinking tokens.

- Per-user delivery history (`state.delivery_dedup_seconds`, 24 hours by default): a deal already
  sent to a user is not announced again, or sent to Gemini, unless its price dropped.
- Pelando temperature watch: a deal that becomes hot after evaluation is re-checked once for users
  who opted into exceptional offers. An optional `settle_seconds` delay
  (`SIEVE_PELANDO_SETTLE_SECONDS`, 0 by default) can hold new deals before evaluation.

- Pelando cooling follow-up (`cooling_window_seconds`, `SIEVE_PELANDO_COOLING_WINDOW_SECONDS`,
  600 by default): for ten minutes after delivery, a deal whose temperature turns negative is
  deleted from the chat, and one that drops below its delivered temperature is marked "Cooling"
  until it recovers.

- Optional grounded product research (`gemini.research_enabled`, `SIEVE_GEMINI_RESEARCH_ENABLED`):
  each delivered deal is followed by a prose report in the recipient's language (a bold verdict
  sentence written by Gemini, then up to four paragraphs on quality, complaints and price) with its
  sources, using Gemini's Google Search tool. Requires a paid Gemini key and is limited by
  `gemini.research_cap`. Preferred, price-only and avoided sites per topic are set in
  `gemini.research_sources`.

### Changed

- The invitation welcome message now presents Sieve as invite-only, explains what it
  monitors, gives example requests, says long and complex requests are understood (with a
  question when something is ambiguous), and shows the menu. The account ID moved out of it;
  `/account` still shows it.
- The evaluator now treats soft preferences (a preferred store, brand or spec that still
  accepts alternatives) as caveats instead of reasons to discard; only hard limits decide.
- The preference interpreter prompt now explains what Sieve can and cannot do and how each
  preference is enforced (search terms, price limits and exclusions in code; attributes and
  context by a model). It keeps every requested preference instead of silently dropping specs,
  avoids marketing-only search terms such as "gamer", and tells the user in its reply which
  parts of a request Sieve cannot do.
- A card whose post is already in the recipient's language skips the translation request and
  uses the verified facts directly; facts that exceed the card's field limits still go through
  Gemini. This saves one request per same-language delivery.
- Sources are fully pluggable: each source module validates its own settings
  (`validate_settings`/`validate_runtime` hooks) and the core no longer refers to Telegram or
  Pelando. Format changes raise the generic `SourceSchemaError`. The exceptional rule applies to
  any source that reports a community temperature, with reason code `community_temperature:`
  (queued deliveries with the old `pelando_temperature:` code still display correctly).
- Documentation moved into `docs/` (English) and `docs/pt-BR/`, with a new "Adding a source" guide;
  the READMEs now hold only the overview, quick start and an index.
- The HTTP User-Agent comes from the package version instead of six hard-coded copies.
- Cards never copy the raw post text. Gemini presentation (`gemini.presentation_enabled`,
  `SIEVE_GEMINI_PRESENTATION_ENABLED`) is now on by default and turns the post into verified facts
  (prices, coupons, seller); without it the card shows title, price, extracted coupon codes and
  reason. The separate Gemini reason rewrite was removed: the evaluator already writes the reason in
  the recipient's language.
- Product research is part of the card message instead of a second message. Long cards are sent
  as text with the public source image as a large link preview. Research results are cached per
  user and shown with Google's Search Suggestions as links, following the grounding terms.
- Promotion cards no longer use emoji (title, category, coupon, seller and "View deal" button).
  Structure comes from Telegram entities instead: long post bodies and the research report are
  collapsed quotes, the match reason has its localized heading on every card layout, and sources are
  italic.
- Gemini match reasons are now two to four sentences (matched interest, price versus your limit,
  caveats) and appear under the localized "Why it matched" heading; `evaluator.settings.max_output_tokens`
  defaults to 320.
- Pelando no longer re-emits every visible deal on each poll, and native replays are rejected
  before loading any per-user preference snapshot, so replays no longer fill the decision history.

### Removed

- Unused `sink.format_promotion` helper and the leftover reason-stage constants in presentation.

### Fixed

- The same deal reposted by several Telegram channels (each with its own affiliate link and
  wording) is now recognized as a duplicate: a shared model code at the same price, or very
  similar wording at a near-equal price when no model code is present. A lower price, or a
  different capacity or other stated spec, still counts as a new deal.
- Card extraction no longer falls back to the plain card when one optional fact's evidence is not
  an exact quote. Evidence is matched ignoring case, accents, punctuation and spacing, and an
  unsupported optional fact (price, seller, coupon, highlight and similar) is dropped; only an
  unsupported product name still falls back.
- Each Gemini client now sends its own timeout with every request. The runtime's shared HTTP
  client (20 s) silently overrode longer per-client timeouts, which made slower grounded research
  time out.

## 1.1.0-beta.2 - 2026-07-28

### Added

- A persisted Gemini request ledger and circuit breaker with Pacific-day budgets, per-stage caps,
  a five-request-per-minute serialized admission limit, token accounting, and maintenance
  telemetry.

### Changed

- Gemini evaluation now requires an alias-aware structured-interest match and receives at most five
  matching interests in a 2,500-character context instead of the complete preference profile.
- Daily quota exhaustion fails locally until the Pacific reset, does not create new retry jobs, and
  clears existing retry jobs without provider probes.
- Promotion cards are rendered deterministically by default; optional Gemini presentation no
  longer multiplies validation retries.

## 1.1.0-beta.1 - 2026-07-20

### Added

- Private multi-user tenancy with immutable UUIDv4 identities, administrator invitations, membership controls, and UUID-scoped preferences, revisions, decisions, retries, deduplication, and delivery.
- Single-use, 24-hour invitations stored only as cryptographic hashes. Telegram numeric user and private-chat IDs authenticate delivery; usernames, display names, contacts, and phone numbers are not persisted.
- Per-user cross-group near-duplicate suppression with canonical URL and strong product/model/price matching over a 24-hour window.
- A persistent Telegram delivery outbox with restart recovery, bounded exponential retry, `retry_after` support, and visible permanent failures.
- Multi-user fan-out over one shared raw BM25 corpus, with per-user terms and alias expansion.
- Health visibility for active users, BM25 readiness, queue depth, outbox depth and age, retries, and failed deliveries.
- Privacy-safe structured failure logs with provider method/status/code, retry timing, consecutive counts, alert decisions, and bounded polling backoff; unexpected polling, command, and outbox errors are contained and retain tracebacks.
- `/account`, `/invite`, `/users`, `/disable`, and `/enable` membership commands.
- QR-only Telethon session authorization; Sieve no longer accepts a phone number argument.

### Changed

- Existing single-owner databases migrate transactionally to one generated administrator UUID while retaining preference history, decisions, retries, deliveries, and corpus data.
- Configuration is consolidated in `config/config.yaml`; `preferences.admin_telegram_user_id_env` replaces owner settings and `preferences.max_users` defaults to 10.
- Package version is `1.1.0b1` and the release tag is `v1.1.0-beta.1`.

### Removed

- Deployment-wide and per-source promotion shadow modes, silent promotion delivery, the sink `shadow` argument, and the “Envio de teste” banner.
- Legacy owner/chat configuration keys, sink chat destination configuration, layered `extends` configuration, and phone-number CLI arguments.

### Upgrade warning

- Back up the SQLite state before upgrading. Downgrades require restoring the pre-migration backup; an upgraded database is not downgraded in place.
- Review removed configuration keys before starting this version. BM25's independent `off`/`shadow`/`live` auto-forward calibration mode remains available.
