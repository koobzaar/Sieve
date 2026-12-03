from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest

from promo_bot.config import ConfigurationError, load_config
from promo_bot.gemini import GeminiRequestBroker, GeminiStructuredClient
from promo_bot.models import Promotion
from promo_bot.presentation import MediaResolver, PromotionPresenter
from promo_bot.research import ResearchUnavailable, validate_research
from promo_bot.store import SQLiteStateStore


def report(**changes) -> dict:
    value = {
        "product_identified": True,
        "verdict": "good_deal",
        "quality_summary": "Bem avaliado por quem comprou; leitura rápida e estável.",
        "price_assessment": "R$ 299 está abaixo da média recente de R$ 340.",
        "typical_price_range": "R$ 320 a R$ 360",
        "pros": ["Boa velocidade", "Garantia de 3 anos"],
        "cons": ["Esquenta sem dissipador"],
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


async def prepare_all(tmp_path, gemini: Gemini, *, enabled=True, cap=25, titles=("SSD Kingston NV3 1TB",)):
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
            },
        )
        for job in store.due_deliveries():
            cards.append(await presenter.prepare(job))
    store.close()
    return cards


async def test_grounded_research_is_appended_as_a_report(tmp_path) -> None:
    gemini = Gemini(gemini_response(report(), sources=["zoom.com.br", "Tecmundo", "zoom.com.br"]))

    [card] = await prepare_all(tmp_path, gemini)

    research = card.followup_texts[-1]
    assert research.startswith("🔎 Vale a pena? Bom negócio 👍")
    assert "💰 Preço: R$ 299 está abaixo da média recente de R$ 340." in research
    assert "📊 Faixa recente: R$ 320 a R$ 360" in research
    assert "👍 Prós\n• Boa velocidade\n• Garantia de 3 anos" in research
    assert "👎 Contras\n• Esquenta sem dissipador" in research
    assert "📚 Fontes: zoom.com.br, Tecmundo" in research
    body = gemini.bodies[0]
    assert body["tools"] == [{"google_search": {}}]
    assert "responseJsonSchema" in body["generationConfig"]
    assert "SSD Kingston NV3 1TB" in body["contents"][0]["parts"][0]["text"]


async def test_match_reason_is_shown_with_a_heading(tmp_path) -> None:
    [card] = await prepare_all(tmp_path, Gemini(httpx.Response(503)), enabled=False)

    assert "💬 Por que te enviei\nCombina com seu interesse em SSD." in card.text
    assert card.followup_texts == ()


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
        gemini_response(report(pros=["Veja https://evil.test"]), sources=["x"]),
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


def test_research_validation_rejects_unknown_verdicts_and_fields() -> None:
    with pytest.raises(ResearchUnavailable):
        validate_research(report(verdict="buy_now"))
    with pytest.raises(ResearchUnavailable):
        validate_research({**report(), "extra": "x"})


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
