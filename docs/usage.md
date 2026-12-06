[README](../README.md) · [Usage](usage.md) · [Sources](sources.md) · [Configuration](configuration.md) · [Architecture](architecture.md) · [Operations](operations.md) · [Development](development.md) · [Português](pt-BR/usage.md)

# Using the bot

## Members

Each member has an immutable UUIDv4; Telegram names and phone numbers are never identifiers. The
administrator (`TELEGRAM_ADMIN_USER_ID`) creates invitations with `/invite`. A member redeems the
single-use token with `/start <token>` in a private chat, sees only their own state, and can read
their UUID with `/account`. Only an active administrator can invite, list, disable or re-enable
members.

## Preferences

Write naturally: products, maximum prices, required or excluded attributes, aliases and
categories to avoid. Gemini turns the message into a proposed change, and application code always
shows the stored preferences in the reply. Small changes apply at once. Hard-rule edits, bulk or
category deletion, changes to more than five entries, dated reverts and multi-entry undo need an
ID-bound **Confirm** button; buttons expire after ten minutes and a bare "yes" never confirms.

Every change creates an audited revision; undo and rollback create new revisions, so applied
history is never erased. A promotion in progress keeps the snapshot it started with; the next one
sees the change.

Each interest keeps `search_terms`: alternative match expressions, not words that must all appear.
Keep each one short and specific (a model, product, or brand plus product). Matching ignores case,
accents, connector words, word order and letter/number spacing, but needs every significant token
of the chosen alternative.

| Command | Result |
| --- | --- |
| `/start`, `/help` | Introduction, examples and help |
| `/preferences` | Current stored preferences |
| `/history` | Recent revisions |
| `/preview <instruction>` | Interprets and validates without saving |
| `/undo` | Reverts the last change with a new revision |
| `/confirm <id>`, `/cancel <id>` | Resolves exactly one pending request |
| `/language` | English or Brazilian Portuguese |
| `/account` | Shows your member UUID |

Greetings, help requests, simple display requests and unknown commands are answered without
Gemini. Gemini-backed changes are limited to five per minute and twenty per hour, persisted across
restarts; previews count, queries and confirmations do not. Menus edit one live panel, while typed
requests, promotions and alerts create new messages.

## Language

The Telegram profile language is a hint on the first message; the choice is then stored and can be
changed with `/language`. Interface text, match reasons and research come in English or Brazilian
Portuguese. Fixed texts live in `promo_bot/locales/*.yaml`, which startup validates for missing
keys, placeholders and plural forms. Gemini writes its text directly in the recipient's language.

## Exceptional offers

Exceptional offers (proven price errors, historical lows, discounts over 50%, or a community
temperature of `pipeline.exceptional_temperature` or more) are **off by default** for every user.
Each user can turn them on in the **Offer settings** menu; saved choices survive upgrades and
restarts. When off, these offers go through normal interest filtering. A user without interests
receives nothing unless exceptional offers are on.

## What a delivered card looks like

Source posts are messy, so their text is never copied. With `gemini.presentation_enabled` (on by
default), Gemini extracts the offer facts with evidence from the post, a second request verifies
them, and a third translates them when the post is in another language; code then builds the card. Extraction is cached per post and
translation per language, so a deal costs at most three requests however many users receive it.
Each quoted evidence must appear in the post, ignoring case, accents, punctuation and spacing; an
optional fact (price, seller, coupon, highlight…) whose evidence is missing is dropped from the
card, and only a missing product name falls back to the plain card. This source post:

```text
Tênis Nike Court Lite 4 (38 a 44)
De R$ 589 por R$ 308
Use o Cupom: PRAMODA
Loja Oficial Nike no ML
menor preço histórico
```

becomes this card for a Brazilian Portuguese user:

```text
Tênis Nike Court Lite 4                    (bold)
Tamanhos 38 a 44

R$ 308,00   R$ 589,00                      (bold, strikethrough)
48% OFF · Menor preço histórico

Cupom                                      (bold)
PRAMODA                                    (code)
Aplique no carrinho

Loja: Loja Oficial Nike no ML              (italic)

Por que combinou                           (bold)
▎Combina com seu interesse em tênis Nike; R$ 308 está abaixo do seu teto de R$ 400.
[Ver oferta]
```

When presentation is off, the budget is spent, or a check fails, the card shows the title, price,
coupon codes found on lines that mention a coupon, and the reason. Formatting uses explicit UTF-16
entities (`bold`, `italic`, `strikethrough`, `code`, `blockquote`, `expandable_blockquote`,
`text_link`) instead of a parse mode, so source markup stays literal and Gemini never writes links.
Buttons come only from captured HTTP(S) URLs. Cards contain no emoji and never show source names,
internal reasons or Gemini metadata.

Images are fetched only after acceptance, never sent to Gemini, validated, limited to 10 MB, kept
under `/state/media` and deleted once every delivery finishes. A card is sent as a photo when it
fits Telegram's 1,024-character caption, otherwise as text. If the image or formatting fails, a
plain-text card is sent instead.

## Product research

With `gemini.research_enabled`, each delivered deal includes a research report in the same message:
a bold one-sentence verdict, two to four paragraphs (up to 1,500 characters, collapsed until tapped)
on quality and reliability according to reviewers and owners, common complaints and recent prices,
then the sources used and Google's Search Suggestions. A card with research is sent as text, with
the source's public image as a large link preview; Telegram photos without a public URL are left
out in that case.

The report appears only when Gemini's answer is grounded in at least one source and comes with
Search Suggestions. Research runs only after acceptance, is cached per user, product and price,
and is limited to `gemini.research_cap` requests per Pacific day, counted inside
`gemini.daily_cap`.

`gemini.research_sources` sets where to look. Each topic has a name, a description Gemini uses to
pick it, and preferred domains (technology defaults to Reddit, Linus Tech Tips, Gamers Nexus,
RTINGS, Notebookcheck, TechPowerUp and Adrenaline). `price_only` domains (Zoom and Buscapé) may be
used for prices but not to judge quality, and `avoid` lists domains never to use. The Gemini API
cannot restrict Google Search to sites, so preferences are prompt instructions; avoided domains are
also removed from the shown sources in code.

Google's terms for grounded results require showing Search Suggestions with them, unmodified, only
to the user who received the result, and restrict caching. Telegram cannot render Google's widget,
so Sieve shows each suggestion as a link to the same Google Search page, never reuses a report for
another user, and never edits it. The terms do not address chat apps, so this is a good-faith
adaptation, not a guarantee; leave research off if that is not acceptable for you.

On Gemini 3 and newer, Google bills each search query the model runs: 5,000 per month are free,
then US$ 14 per 1,000, capped at 1,500 per day (checked on 2026-12-03). One report may run several
queries.

## Cooling deals

For sources that report a community temperature (Pelando), Sieve follows each delivered card for
`cooling_window_seconds` (600 by default). If the temperature turns negative, the message is
deleted. If it falls below its value at delivery, the card gets a "Cooling" note at the top, removed
if the deal recovers. The phone notification has already fired by then. Following stops after a
restart or when the deal leaves the source's first page; set 0 to disable.
