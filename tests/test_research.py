from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest

from promo_bot.config import ConfigurationError, load_config
from promo_bot.gemini import GeminiRequestBroker, GeminiStructuredClient
from promo_bot.models import Promotion
from promo_bot.presentation import MediaResolver, PromotionPresenter
from promo_bot.research import (
    DEFAULT_RESEARCH_SOURCES,
    ResearchUnavailable,
    research_prompt,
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


def gemini_response(value: dict, *, sources: list[str] | None = None) -> httpx.Response:
    candidate: dict = {
        "content": {"parts": [{"text": json.dumps(value, ensure_ascii=False)}]}
    }
    if sources is not None:
        candidate["groundingMetadata"] = {
            "groundingChunks": [
                {"web": {"uri": f"https://redirect.test/{index}", "title": title}}
                for index, title in enumerate(sources)
            ]
        }
    return httpx.Response(200, json={"candidates": [candidate]})


class Gemini:
    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        self.bodies: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append(json.loads(request.content))
        return self.response


def enqueue(store: SQLiteStateStore, account, identifier: str, title: str) -> None:
    store.enqueue_delivery(
        account.id,
        2,
        Promotion(
            id=identifier,
            source="telegram",
            title=title,
            price=Decimal("299"),
            url=f"https://shop.test/{identifier}",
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
):
    store = SQLiteStateStore(tmp_path / "state.db", media_dir=tmp_path / "media")
    account = store.bootstrap_admin(telegram_user_id=1, telegram_chat_id=2)
    for index, title in enumerate(titles):
        enqueue(store, account, str(index), title)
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
            },
        )
        for job in store.due_deliveries():
            cards.append(await presenter.prepare(job))
    store.close()
    return cards


async def test_grounded_research_is_appended_as_prose(tmp_path) -> None:
    gemini = Gemini(
        gemini_response(report(), sources=["reddit.com", "rtings.com", "reddit.com"])
    )

    [card] = await prepare_all(tmp_path, gemini)

    text = card.followup_texts[-1]
    body = (
        "Donos no Reddit elogiam a velocidade e a estabilidade.\n\n"
        "A queixa mais comum é o aquecimento sem dissipador.\n\n"
        "R$ 299 está abaixo da média recente de R$ 340."
    )
    assert text == f"Bom negócio.\n\n{body}\n\nFontes: reddit.com, rtings.com"
    slices = [
        (entity.type, text[entity.offset : entity.offset + entity.length])
        for entity in card.followup_entities[-1]
    ]
    assert slices == [
        ("bold", "Bom negócio."),
        ("expandable_blockquote", body),
        ("italic", "Fontes: reddit.com, rtings.com"),
    ]
    body = gemini.bodies[0]
    assert body["tools"] == [{"google_search": {}}]
    assert "responseJsonSchema" in body["generationConfig"]
    prompt = body["contents"][0]["parts"][0]["text"]
    assert "SSD Kingston NV3 1TB" in prompt
    assert "Write headline and report in Brazilian Portuguese." in prompt


async def test_match_reason_is_shown_with_a_heading(tmp_path) -> None:
    [card] = await prepare_all(tmp_path, Gemini(httpx.Response(503)), enabled=False)

    assert "Por que combinou\nCombina com seu interesse em SSD." in card.text
    assert card.followup_texts == ()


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

    assert kept.followup_texts[-1].endswith("Fontes: reddit.com")
    assert hidden.followup_texts == ()


async def test_research_is_cached_per_product_and_price(tmp_path) -> None:
    gemini = Gemini(gemini_response(report(), sources=["zoom.com.br"]))

    cards = await prepare_all(
        tmp_path, gemini, titles=("SSD Kingston NV3 1TB", "SSD  kingston nv3 1TB")
    )

    assert len(gemini.bodies) == 1
    assert cards[0].followup_texts == cards[1].followup_texts


@pytest.mark.parametrize(
    "response",
    [
        gemini_response(report()),
        gemini_response(report(), sources=[]),
        gemini_response(report(product_identified=False), sources=["zoom.com.br"]),
        gemini_response(report(report="Veja https://evil.test"), sources=["x"]),
        gemini_response(report(headline="**Compre**"), sources=["x"]),
        gemini_response(report(report="a\n\nb\n\nc\n\nd\n\ne"), sources=["x"]),
        httpx.Response(400, json={"error": {"message": "grounding unavailable"}}),
    ],
)
async def test_unusable_research_never_blocks_the_card(tmp_path, response) -> None:
    [card] = await prepare_all(tmp_path, Gemini(response))

    assert card.followup_texts == ()
    assert "Combina com seu interesse em SSD." in card.text


async def test_research_respects_its_daily_cap(tmp_path) -> None:
    gemini = Gemini(gemini_response(report(), sources=["zoom.com.br"]))

    cards = await prepare_all(
        tmp_path, gemini, cap=1, titles=("SSD Kingston NV3 1TB", "Monitor LG 27GR75Q")
    )

    assert len(gemini.bodies) == 1
    assert cards[0].followup_texts and cards[1].followup_texts == ()


async def test_disabled_research_makes_no_request(tmp_path) -> None:
    gemini = Gemini(gemini_response(report(), sources=["zoom.com.br"]))

    [card] = await prepare_all(tmp_path, gemini, enabled=False)

    assert gemini.bodies == []
    assert card.followup_texts == ()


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
    ]
