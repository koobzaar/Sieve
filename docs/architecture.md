[README](../README.md) · [Usage](usage.md) · [Sources](sources.md) · [Configuration](configuration.md) · [Architecture](architecture.md) · [Operations](operations.md) · [Development](development.md) · [Português](pt-BR/architecture.md)

# How it works

```mermaid
flowchart TD
    SRC[Source plugins<br/><i>Telegram, Pelando, ...</i>] --> Q[Bounded asyncio queue<br/>capacity 256]

    Q --> PS[Atomic preference snapshot]
    PS --> HF{Spam / exclusion / hard rule}
    HF -->|fixed spam, explicit exclusion,<br/>prioritized deny rule| X1[discard]
    HF --> DD{Seen or delivered before?}
    DD -->|native id, content hash,<br/>not cheaper| X2[discard]

    DD --> PC{Constraint violation?}
    PC -->|reliable price / attribute mismatch| X5[discard]
    PC --> EX{Exceptional?}
    EX -->|price error, historical low,<br/>&gt;50% discount or temperature &ge; 300| DEL[Deliver]
    EX -->|required attributes unknown| LLM
    EX -->|no| READY{BM25 ready?}
    READY -->|cold corpus or alias rebuild| LLM
    READY -->|yes| BM{Score band}
    BM -->|score &lt; 2| AUDIT{5% audit sample?}
    AUDIT -->|no| X3[discard]
    AUDIT -->|yes| ALLM[Gemini audit]
    ALLM -->|record label, never deliver| X3
    BM -->|2 &le; score &lt; 7| INT{Concrete interest match?}
    BM -->|score &ge; 7| GATE{Deterministic gates?}
    GATE -->|no| INT
    GATE -->|yes + BM25 shadow| CAND[Mark candidate]
    CAND --> INT
    GATE -->|yes + validated live mode| DEL
    INT -->|no| X4[discard]
    INT -->|yes| LLM[Gemini structured decision]

    LLM -->|forward| DEL
    LLM -->|discard| X4
    LLM -->|transient error| RQ[Retry queue<br/>100 items / 1h TTL]
    RQ --> LLM

    DEL --> OBOX[Persistent per-user outbox]
    OBOX --> CARD[Card from verified facts<br/>+ optional research]
    CARD --> OUT[sendPhoto or sendMessage]
    OUT -.->|temperature drops| COOL[Edit as cooling or delete]
```

## Stage notes

| Stage | Behaviour |
| --- | --- |
| **Spam, exclusions, hard rules** | Fixed spam checks first, then the user's explicit exclusions, then ordered `allow`/`deny` rules where the first match wins. |
| **Deduplication** | Native replay protection per source, plus per-user URL/product fingerprints across sources for 10 minutes. Delivered deals are remembered per user for `state.delivery_dedup_seconds`; a repost is announced again only if cheaper. Checked before any Gemini call. |
| **Constraints** | Proven price or attribute violations are discarded before the exceptional bypass. Unknown required attributes stay undecided. |
| **Exceptional bypass** | Skips BM25 and the LLM for users who opted in. If a required attribute cannot be proven, the promotion goes to Gemini instead. |
| **BM25** | Weighted Okapi BM25 (`k1=1.2`, `b=0.75`) with thresholds `2.0` and `7.0`. Fails open to Gemini during cold start and alias rebuilds. |
| **Interest admission** | Gemini is called only after an alias-aware structured-interest match, with at most five matching interests in a 2,500-character context. |
| **Gemini evaluation** | Optional structured decision with a reason written in the user's language; serialized requests, persisted budgets, and at most two attempts for transport/5xx failures. A 429 is never retried immediately. |
| **Delivery** | Per-user persistent outbox with restart recovery, bounded retries, visible permanent failures and a plain-text fallback. Delivery is at least once, so an ambiguous timeout may rarely duplicate a message rather than lose it. |

## Design properties

- **Pluggable everything.** Sources, evaluator and sink are resolved from `module:factory` paths in
  YAML and meet the protocols in `promo_bot/protocols.py`. Sources validate their own settings.
- **Bounded everywhere.** Input queue 256, preference queue and outbox 20, retry queue 100 items /
  1 hour, corpus 10,000 documents, preference state 500 entries / 128 KB, incremental pruning.
- **Live revisioned preferences.** SQLite is authoritative, every change is audited, and each
  promotion uses one immutable snapshot. Alias changes rebuild the index in generations of 250
  documents and switch atomically.
- **Locked-down container.** Non-root, read-only root filesystem, all capabilities dropped,
  `no-new-privileges`, 64 PIDs, 16 MB tmpfs, 10 MB × 3 log rotation.
- **Observable.** JSON logs to stdout; Telegram alerts for source transport failures, database
  errors, LLM outages and memory pressure. Source format changes (`SourceSchemaError`) are logged
  and kept in the health snapshot without alerts.

## The math

For query term `t` and promotion document `d`, Sieve uses weighted Okapi BM25:

```text
score(q, d) = Σ IDF(t) · [ f(t,d) · (k₁ + 1) ]
                         ───────────────────────── · w(t)
                         f(t,d) + k₁ · (1 - b + b · |d| / avgdl)

IDF(t) = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
```

`f(t,d)` is term frequency, `|d|` promotion length, `avgdl` average corpus document length, `N`
corpus size and `df(t)` the number of documents containing the term. Rare, specific terms carry more
evidence than common deal words. Interest importance `I` maps linearly to a term multiplier:

```text
w(I) = 0.5 + I / 100,     0 ≤ I ≤ 100       (0 → 0.5×, 50 → 1.0×, 100 → 1.5×)
```

Aliases expand indexed terms without changing stored text. Context informs Gemini but does not add
BM25 relevance.

### Why the thresholds are 2 and 7

BM25 is not a percentage or a probability; its scale changes with `N`, `df(t)`, length, aliases and
weights. For an average-length promotion with a term once, the saturation fraction is exactly `1`,
so a term contributes about `IDF(t) · w(t)`. At the first stable corpus size, `N = 500`:

| Corpus frequency | `IDF(t)` | Contribution at weight `1.0` |
| ---: | ---: | ---: |
| `df = 1` | `5.81` | `≈ 5.81` |
| `df = 10` | `3.87` | `≈ 3.87` |
| `df = 50` | `2.29` | `≈ 2.29` |

`2.0` removes weak lexical matches; `7.0` marks a strong band. It does not prove relevance: one
maximally weighted rare term can reach `5.81 × 1.5 ≈ 8.72` alone. A candidate must also match a
literal term from a structured interest, prove all required constraints and not look like an
accessory of the main product. Aliases affect BM25 but cannot satisfy that literal gate alone.

```text
score < 2.0       → discard; audit 5% with Gemini without ever delivering
2.0 ≤ score < 7.0 → Gemini decides
score ≥ 7.0       → apply gates; shadow records a candidate and still lets Gemini decide
BM25 unavailable  → Gemini decides
```

`7.0` is an experimental starting point. Consider `live` only after at least 300 eligible shadow
candidates with no confirmed false forward: with zero failures in `n` observations, the rule of
three bounds the 95% risk at about `3/n`, or `1%` for `n = 300`.

Price and attribute constraints use three values: `satisfied`, `violated` or `unknown`. A violation
is discarded before the exceptional bypass, a match keeps the bypass, and an unknown required
attribute on a possibly relevant exceptional deal goes to Gemini, so missing information is never
treated as evidence.
