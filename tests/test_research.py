from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest

from promo_bot.config import ConfigurationError, load_config
from promo_bot.gemini import GeminiRequestBroker, GeminiStructuredClient
from promo_bot.models import MediaReference, Promotion
from promo_bot.presentation import MediaResolver, PromotionPresenter
from promo_bot.research import (
    DEFAULT_RESEARCH_SOURCES,
    ResearchUnavailable,
    research_prompt,
    search_suggestions,
    validate_research,
)
from promo_bot.store import SQLiteStateStore


def report(**changes) -> dict:
    value = {
        "product_identified": True,
        "headline": "Bom negócio.",
        "report": (
            "Donos no Reddit elogiam a velocidade e a estabilidade.\n\n"
            "A queixa mais comum é o aquecimento sem dissipador.\n\n"
            "R$ 299 está abaixo da média recente de R$ 340."
        ),
    }
    value.update(changes)
    return value


SUGGESTION_HTML = (
    '<style>.chip{}</style><div class="carousel">'
    '<a class="chip" href="https://www.google.com/search?q=ssd+nv3+review&amp;client=app">'
    "ssd nv3 review</a>"
    '<a class="chip" href="https://evil.test/x">evil</a></div>'
)


def gemini_response(
    value: dict, *, sources: list[str] | None = None, suggestions: bool = True
) -> httpx.Response:
    candidate: dict = {
        "content": {"parts": [{"text": json.dumps(value, ensure_ascii=False)}]}
    }
    if sources is not None:
        metadata: dict = {
            "groundingChunks": [
                {"web": {"uri": f"https://redirect.test/{index}", "title": title}}
                for index, title in enumerate(sources)
            ]
        }
        if suggestions:
            metadata["searchEntryPoint"] = {"renderedContent": SUGGESTION_HTML}
            metadata["webSearchQueries"] = ["ssd nv3 review"]
        candidate["groundingMetadata"] = metadata
    return httpx.Response(200, json={"candidates": [candidate]})


class Gemini:
    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        self.bodies: list[dict] = []
        self.paths: list[str] = []
        self.timeouts: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append(json.loads(request.content))
        self.paths.append(request.url.path)
        self.timeouts.append(request.extensions["timeout"]["read"])
        return self.response


def enqueue(store: SQLiteStateStore, account, identifier: str, title: str, **fields) -> None:
    store.enqueue_delivery(
        account.id,
        account.telegram_chat_id,
        Promotion(
            id=identifier,
            source="telegram",
            title=title,
            price=Decimal("299"),
            url=f"https://shop.test/{identifier}",
            **fields,
        ),
        "Combina com seu interesse em SSD. O preço está abaixo do seu teto.",
        language="pt-BR",
    )


async def prepare_all(
    tmp_path,
    gemini: Gemini,
    *,
    enabled=True,
    cap=25,
    titles=("SSD Kingston NV3 1TB",),
    sources=DEFAULT_RESEARCH_SOURCES,
    users=1,
    fields=None,
    research_model=None,
    extra_settings=None,
):
    store = SQLiteStateStore(tmp_path / "state.db", media_dir=tmp_path / "media")
    accounts = [store.bootstrap_admin(telegram_user_id=1, telegram_chat_id=2)]
    for number in range(1, users):
        token = store.create_invitation(accounts[0].id)
        accounts.append(
            store.redeem_invitation(
                token,
                telegram_user_id=10 + number,
                telegram_chat_id=20 + number,
                chat_type="private",
            )
        )
    for account in accounts:
        for index, title in enumerate(titles):
            enqueue(store, account, str(index), title, **(fields or {}))
    cards = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(gemini)) as http:
        broker = GeminiRequestBroker(store, {"rpm_cap": 60})
        presenter = PromotionPresenter(
            store=store,
            gemini=GeminiStructuredClient(
                api_key="secret", model="test", client=http, broker=broker
            ),
            media_resolver=MediaResolver(tmp_path / "media", client=http),
            settings={
                "presentation_enabled": False,
                "research_enabled": enabled,
                "research_cap": cap,
                "research_sources": sources,
                **(extra_settings or {}),
            },
            research_gemini=(
                GeminiStructuredClient(
                    api_key="secret",
                    model=research_model,
                    client=http,
                    broker=broker,
                    timeout_seconds=90,
                )
                if research_model
                else None
            ),
        )
        for job in store.due_deliveries():
            cards.append(await presenter.prepare(job))
    store.close()
    return cards


def has_research(card) -> bool:
    return "Fontes:" in card.text


def entity_slices(card) -> list[tuple[str, str, str | None]]:
    encoded = card.text.encode("utf-16-le")
    return [
        (
            entity.type,
            encoded[entity.offset * 2 : (entity.offset + entity.length) * 2].decode("utf-16-le"),
            entity.url,
        )
        for entity in card.entities
    ]


async def test_grounded_research_is_part_of_the_same_message(tmp_path) -> None:
    gemini = Gemini(
        gemini_response(report(), sources=["reddit.com", "rtings.com", "reddit.com"])
    )

    [card] = await prepare_all(tmp_path, gemini)

    body = (
        "Donos no Reddit elogiam a velocidade e a estabilidade.\n\n"
        "A queixa mais comum é o aquecimento sem dissipador.\n\n"
        "R$ 299 está abaixo da média recente de R$ 340."
    )
    assert card.followup_texts == ()
    assert card.text.endswith(
        "Por que combinou\nCombina com seu interesse em SSD. O preço está abaixo do seu teto."
        f"\n\nBom negócio.\n\n{body}\n\nFontes: reddit.com, rtings.com"
        "\nPesquisas no Google: ssd nv3 review"
    )
    slices = entity_slices(card)
    assert ("bold", "Bom negócio.", None) in slices
    assert ("expandable_blockquote", body, None) in slices
    assert ("italic", "Fontes: reddit.com, rtings.com", None) in slices
    assert (
        "text_link",
        "ssd nv3 review",
        "https://www.google.com/search?q=ssd+nv3+review&client=app",
    ) in slices
    request = gemini.bodies[0]
    assert request["tools"] == [{"google_search": {}}]
    assert "responseJsonSchema" in request["generationConfig"]
    prompt = request["contents"][0]["parts"][0]["text"]
    assert "SSD Kingston NV3 1TB" in prompt
    assert "Write headline and report in Brazilian Portuguese." in prompt


async def test_long_research_turns_a_photo_card_into_text_with_image_preview(tmp_path) -> None:
    image = tmp_path / "media" / "ssd.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    long_report = report(report="Texto longo. " * 80)
    gemini = Gemini(gemini_response(long_report, sources=["reddit.com"]))

    [card] = await prepare_all(
        tmp_path,
        gemini,
        fields={
            "media": MediaReference(
                kind="local",
                path=str(image),
                mime_type="image/png",
                url="https://img.test/ssd.png",
            )
        },
    )

    assert has_research(card)
    assert card.media_path is None
    assert card.preview_url == "https://img.test/ssd.png"


async def test_match_reason_is_shown_with_a_heading(tmp_path) -> None:
    [card] = await prepare_all(tmp_path, Gemini(httpx.Response(503)), enabled=False)

    assert "Por que combinou\nCombina com seu interesse em SSD." in card.text
    assert not has_research(card)


def test_prompt_lists_configured_sources_and_price_only_sites() -> None:
    promotion = Promotion(id="1", source="t", title="Monitor LG 27GR75Q", url="https://x.test")
    sources = {
        "topics": [
            {"name": "monitors", "description": "displays", "prefer": ["rtings.com"]},
        ],
        "price_only": ["zoom.com.br"],
        "avoid": ["example-spam.com"],
    }

    prompt = research_prompt(promotion, "en", max_chars=4_000, sources=sources)

    assert "- monitors (displays): rtings.com" in prompt
    assert "site:<domain>" in prompt
    assert "only to check recent prices, never to judge quality: zoom.com.br" in prompt
    assert "Never use these sites: example-spam.com" in prompt
    assert "Write headline and report in English." in prompt


async def test_avoided_sources_are_dropped_and_unsourced_reports_hidden(tmp_path) -> None:
    sources = {**DEFAULT_RESEARCH_SOURCES, "avoid": ["spam.test"]}
    partly = Gemini(gemini_response(report(), sources=["www.spam.test", "reddit.com"]))
    only_avoided = Gemini(gemini_response(report(), sources=["blog.spam.test"]))

    [kept] = await prepare_all(tmp_path / "a", partly, sources=sources)
    [hidden] = await prepare_all(tmp_path / "b", only_avoided, sources=sources)

    assert "Fontes: reddit.com\n" in kept.text
    assert not has_research(hidden)


async def test_research_is_cached_per_user_product_and_price(tmp_path) -> None:
    gemini = Gemini(gemini_response(report(), sources=["reddit.com"]))

    cards = await prepare_all(
        tmp_path,
        gemini,
        titles=("SSD Kingston NV3 1TB", "SSD  kingston nv3 1TB"),
        users=2,
    )

    # One request per user: grounded results are never shown to another user.
    assert len(gemini.bodies) == 2
    assert all(has_research(card) for card in cards)


@pytest.mark.parametrize(
    "response",
    [
        gemini_response(report()),
        gemini_response(report(), sources=[]),
        gemini_response(report(), sources=["reddit.com"], suggestions=False),
        gemini_response(report(product_identified=False), sources=["zoom.com.br"]),
        gemini_response(report(report="Veja https://evil.test"), sources=["x"]),
        gemini_response(report(headline="**Compre**"), sources=["x"]),
        gemini_response(report(report="a\n\nb\n\nc\n\nd\n\ne"), sources=["x"]),
        httpx.Response(400, json={"error": {"message": "grounding unavailable"}}),
    ],
)
async def test_unusable_research_never_blocks_the_card(tmp_path, response) -> None:
    [card] = await prepare_all(tmp_path, Gemini(response))

    assert not has_research(card)
    assert "Combina com seu interesse em SSD." in card.text


async def test_research_respects_its_daily_cap(tmp_path) -> None:
    gemini = Gemini(gemini_response(report(), sources=["zoom.com.br"]))

    cards = await prepare_all(
        tmp_path, gemini, cap=1, titles=("SSD Kingston NV3 1TB", "Monitor LG 27GR75Q")
    )

    assert len(gemini.bodies) == 1
    assert has_research(cards[0]) and not has_research(cards[1])


async def test_research_uses_its_own_model_and_thinking_level(tmp_path) -> None:
    gemini = Gemini(gemini_response(report(), sources=["rtings.com"]))

    [card] = await prepare_all(
        tmp_path,
        gemini,
        research_model="strong",
        extra_settings={"research_thinking_level": "medium"},
    )

    assert has_research(card)
    assert gemini.paths == ["/v1beta/models/strong:generateContent"]
    assert gemini.timeouts == [90]
    assert gemini.bodies[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "medium"}


async def test_research_inherits_model_and_thinking_level_by_default(tmp_path) -> None:
    gemini = Gemini(gemini_response(report(), sources=["rtings.com"]))

    await prepare_all(tmp_path, gemini)

    assert gemini.paths == ["/v1beta/models/test:generateContent"]
    assert gemini.bodies[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "minimal"}


async def test_disabled_research_makes_no_request(tmp_path) -> None:
    gemini = Gemini(gemini_response(report(), sources=["zoom.com.br"]))

    [card] = await prepare_all(tmp_path, gemini, enabled=False)

    assert gemini.bodies == []
    assert not has_research(card)


def test_search_suggestions_keep_only_google_links_and_fall_back_to_queries() -> None:
    payload = json.loads(gemini_response(report(), sources=["x"]).content)
    assert search_suggestions(payload) == [
        {
            "text": "ssd nv3 review",
            "url": "https://www.google.com/search?q=ssd+nv3+review&client=app",
        }
    ]
    metadata = payload["candidates"][0]["groundingMetadata"]
    metadata["searchEntryPoint"] = {"renderedContent": "<div>no links</div>"}
    metadata["webSearchQueries"] = [f"query {index}" for index in range(7)]
    fallback = search_suggestions(payload)
    assert len(fallback) == 5
    assert fallback[0] == {
        "text": "query 0",
        "url": "https://www.google.com/search?q=query+0",
    }


def test_research_validation_rejects_bad_headlines_and_fields() -> None:
    with pytest.raises(ResearchUnavailable):
        validate_research(report(headline="   "))
    with pytest.raises(ResearchUnavailable):
        validate_research(report(headline="x" * 141))
    with pytest.raises(ResearchUnavailable):
        validate_research({**report(), "extra": "x"})
    assert validate_research(report())["headline"] == "Bom negócio."


def test_research_cap_must_fit_the_daily_budget(tmp_path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "state: {path: state.db}\n"
        "evaluator: {factory: example:evaluator, settings: {model: m}}\n"
        "gemini: {research_enabled: true, research_cap: 26}\n"
        "sink: {factory: example:sink, settings: {}}\n"
        "sources: []\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match="research_cap"):
        load_config(path)


@pytest.mark.parametrize(
    ("gemini", "message"),
    [
        ("{research_thinking_level: extreme}", "research_thinking_level"),
        ("{research_timeout_seconds: 500}", "research_timeout_seconds"),
        ("{stages: {research: {max_output_tokens: 20000}}}", "research.max_output_tokens"),
        ("{stages: {extraction: {max_output_tokens: 8192}}}", "extraction.max_output_tokens"),
    ],
)
def test_invalid_research_model_settings_are_rejected(tmp_path, gemini, message) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "state: {path: state.db}\n"
        "evaluator: {factory: example:evaluator, settings: {model: m}}\n"
        f"gemini: {gemini}\n"
        "sink: {factory: example:sink, settings: {}}\n"
        "sources: []\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match=message):
        load_config(path)


def test_research_model_settings_are_loaded(tmp_path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "state: {path: state.db}\n"
        "evaluator: {factory: example:evaluator, settings: {model: m}}\n"
        "gemini: {research_model: ' strong ', research_thinking_level: high,"
        " research_timeout_seconds: 90, stages: {research: {max_output_tokens: 12288}}}\n"
        "sink: {factory: example:sink, settings: {}}\n"
        "sources: []\n",
        encoding="utf-8",
    )
    gemini = load_config(path).gemini
    assert gemini["research_model"] == "strong"
    assert gemini["research_thinking_level"] == "high"
    assert gemini["research_timeout_seconds"] == 90
    assert gemini["stages"]["research"]["max_output_tokens"] == 12288


@pytest.mark.parametrize(
    ("sources", "message"),
    [
        ("{topics: []}", "topics"),
        ("{topics: [{name: t, description: d, prefer: ['not a domain']}]}", "invalid domain"),
        ("{topics: [{name: t, description: d, prefer: [a.com]}], avoid: [a.com]}", "conflicts"),
        ("{topics: [{name: t, description: d, prefer: [a.com]}], extra: []}", "unknown keys"),
    ],
)
def test_invalid_research_sources_are_rejected(tmp_path, sources, message) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "state: {path: state.db}\n"
        "evaluator: {factory: example:evaluator, settings: {model: m}}\n"
        f"gemini: {{research_sources: {sources}}}\n"
        "sink: {factory: example:sink, settings: {}}\n"
        "sources: []\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match=message):
        load_config(path)


def test_research_sources_are_normalized(tmp_path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "state: {path: state.db}\n"
        "evaluator: {factory: example:evaluator, settings: {model: m}}\n"
        "gemini: {research_sources: {topics: [{name: t, description: d, "
        "prefer: [Reddit.com, reddit.com]}]}}\n"
        "sink: {factory: example:sink, settings: {}}\n"
        "sources: []\n",
        encoding="utf-8",
    )
    settings = load_config(path).gemini["research_sources"]
    assert settings == {
        "topics": [{"name": "t", "description": "d", "prefer": ["reddit.com"]}],
        "price_only": [],
        "avoid": [],
    }


def test_research_entities_use_utf16_offsets() -> None:
    from promo_bot.research import render_research

    text, entities = render_research(
        {"headline": "Ótimo 😄 negócio.", "paragraphs": ["Bom 😄 SSD.", "Barato."]},
        ["reddit.com"],
        [{"text": "ssd 😄", "url": "https://www.google.com/search?q=ssd"}],
        "en",
    )
    encoded = text.encode("utf-16-le")
    slices = [
        (e.type, encoded[e.offset * 2 : (e.offset + e.length) * 2].decode("utf-16-le"))
        for e in entities
    ]
    assert slices == [
        ("bold", "Ótimo 😄 negócio."),
        ("expandable_blockquote", "Bom 😄 SSD.\n\nBarato."),
        ("italic", "Sources: reddit.com"),
        ("text_link", "ssd 😄"),
    ]
    assert entities[-1].url == "https://www.google.com/search?q=ssd"
