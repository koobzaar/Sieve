from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest

from promo_bot.evaluator import MAX_REASON_CHARS, GeminiEvaluator, RetryableEvaluationError
from promo_bot.models import (
    Decision,
    PreparedTelegramCard,
    Promotion,
    TelegramEntity,
)
from promo_bot.sink import TelegramBotSink
from promo_bot.telegram_formatter import TelegramFormatter


async def test_gemini_sends_minimal_structured_stateless_request() -> None:
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "secret"
        captured.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": '{"decision":"forward","reason":"Bom preço."}'}]}}
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        evaluator = GeminiEvaluator(
            api_key="secret",
            model="gemini-3.1-flash-lite",
            profile="perfil completo",
            client=client,
            retries=1,
        )
        result = await evaluator.evaluate(
            Promotion(id="1", source="pelando", title="SSD"), "ssd brl 299"
        )
    assert result.decision == Decision.FORWARD
    body = captured[0]
    config = body["generationConfig"]
    assert config["thinkingConfig"]["thinkingLevel"] == "minimal"
    assert config["responseMimeType"] == "application/json"
    assert config["responseSchema"]["required"] == ["decision", "reason"]
    prompt = body["contents"][0]["parts"][0]["text"]
    assert "perfil completo" in prompt and "ssd brl 299" in prompt
    assert len(body["contents"]) == 1


async def test_gemini_marks_transient_and_malformed_responses_retryable() -> None:
    for response in (
        httpx.Response(429),
        httpx.Response(200, json={"candidates": []}),
    ):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request, response=response: response)
        ) as client:
            evaluator = GeminiEvaluator(
                api_key="x",
                model="gemini-3.1-flash-lite",
                profile="p",
                client=client,
                retries=1,
            )
            with pytest.raises(RetryableEvaluationError):
                await evaluator.evaluate(Promotion(id="1", source="x", title="SSD"), "ssd")


async def test_gemini_evaluator_propagates_provider_retry_delay() -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                429,
                headers={"retry-after": "75"},
                json={
                    "error": {
                        "status": "RESOURCE_EXHAUSTED",
                        "message": "quota exhausted",
                    }
                },
            )
        )
    ) as client:
        evaluator = GeminiEvaluator(
            api_key="x",
            model="gemini-test",
            profile="p",
            client=client,
            retries=3,
        )
        with pytest.raises(RetryableEvaluationError) as raised:
            await evaluator.evaluate(
                Promotion(id="1", source="x", title="SSD"),
                "ssd",
            )

    assert raised.value.retry_after_seconds == 75


def _reason_response(reason: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {"decision": "forward", "reason": reason},
                                    ensure_ascii=False,
                                )
                            }
                        ]
                    }
                }
            ]
        },
    )


async def _evaluate_reason(reason: str) -> str:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: _reason_response(reason))
    ) as client:
        evaluator = GeminiEvaluator(
            api_key="x",
            model="gemini-3.1-flash-lite",
            profile="p",
            client=client,
            retries=1,
        )
        result = await evaluator.evaluate(Promotion(id="1", source="x", title="x"), "x")
    return result.reason


async def test_gemini_reason_keeps_a_multi_sentence_explanation() -> None:
    reason = (
        "Combina com seu interesse em SSD NVMe de 1 TB. "
        "O preço de R$ 299 está abaixo do seu teto de R$ 350. "
        "A versão exata não foi confirmada no anúncio."
    )
    assert await _evaluate_reason(reason) == reason


async def test_gemini_reason_is_clipped_at_a_sentence_boundary() -> None:
    sentence = "Esta frase explica um detalhe relevante da oferta enviada. "
    reason = await _evaluate_reason(sentence * 20)
    assert len(reason) <= MAX_REASON_CHARS
    assert reason.endswith("enviada.")


def test_evaluation_prompt_asks_for_a_detailed_forward_reason() -> None:
    evaluator = GeminiEvaluator(api_key="x", model="m", profile="p")
    body = evaluator._request(Promotion(id="1", source="x", title="SSD"), "ssd", "ssd")
    prompt = body["contents"][0]["parts"][0]["text"]
    assert "2 to 4 short sentences" in prompt
    # A preferred store, brand or spec must not be treated as a hard requirement.
    assert "never justify a discard on their own" in prompt
    assert body["generationConfig"]["maxOutputTokens"] == 320


async def test_telegram_sink_formats_live_audible_notification_without_test_banner() -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {}})

    promotion = Promotion(
        id="1",
        source="pelando",
        title="SSD",
        price=Decimal("1299.90"),
        temperature=301,
        url="https://x.test/p",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        sink = TelegramBotSink(token="token", chat_id="42", client=client)
        await sink.send(promotion, "Menor preço.")
        await sink.alert("parser alterado")
    assert "Test delivery" not in bodies[0]["text"]
    assert "Envio de teste" not in bodies[0]["text"]
    assert "R$ 1,299.90" in bodies[0]["text"]
    assert bodies[0]["parse_mode"] == "HTML"
    assert bodies[0]["disable_notification"] is False
    assert bodies[1]["disable_notification"] is False
    assert "Sieve alert" in bodies[1]["text"]
    assert TelegramFormatter("en").promotion_card(promotion, "x")[0].startswith("<b>SSD</b>")


async def test_sink_and_evaluator_follow_persistent_ui_language() -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {}})

    promotion = Promotion(
        id="1",
        source="pelando & cia",
        title="SSD <rápido>",
        price=Decimal("1299.90"),
        url="https://x.test/p?a=1&b=2",
    )
    language = "pt-BR"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        sink = TelegramBotSink(
            token="token",
            chat_id="42",
            client=client,
            language_provider=lambda: language,
        )
        await sink.send(promotion, "Combina <muito>.")
    text = bodies[0]["text"]
    assert "<b>R$ 1.299,90</b>" in text
    assert "Por que combinou" in text
    assert "&lt;rápido&gt;" in text and "&amp;" in text
    assert "<blockquote>Combina &lt;muito&gt;.</blockquote>" in text
    assert bodies[0]["link_preview_options"] == {"is_disabled": True}
    assert bodies[0]["reply_markup"]["inline_keyboard"][0][0]["text"].endswith(
        "Ver promoção"
    )

    evaluator = GeminiEvaluator(
        api_key="x",
        model="gemini-test",
        language_provider=lambda: language,
    )
    request = evaluator._request(promotion, "ssd")
    prompt = request["contents"][0]["parts"][0]["text"]
    assert "Brazilian Portuguese" in prompt
    await evaluator.close()


def test_promotion_omits_unavailable_fields_and_escapes_reason() -> None:
    promotion = Promotion(
        id="missing",
        source="",
        title="Deal <today>",
    )
    text = TelegramFormatter("en").promotion_card(promotion, "Matches <unsafe>")[0]

    assert "R$" not in text
    assert "Source:" not in text
    assert "Temperature:" not in text
    assert "&lt;today&gt;" in text
    assert "<blockquote>Matches &lt;unsafe&gt;</blockquote>" in text


def test_evaluation_reason_uses_the_recipient_language() -> None:
    evaluator = GeminiEvaluator(
        api_key="x", model="m", profile="p", language_provider=lambda: "pt-BR"
    )
    promotion = Promotion(id="1", source="x", title="SSD")
    own = evaluator._request(promotion, "ssd", "ssd", "en")
    default = evaluator._request(promotion, "ssd", "ssd")
    assert "in English" in own["contents"][0]["parts"][0]["text"]
    assert "in Brazilian Portuguese" in default["contents"][0]["parts"][0]["text"]


async def test_sink_sends_follow_up_entities_and_button_on_last_message() -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {}})

    card = PreparedTelegramCard(
        text="SSD",
        entities=(),
        button_text="View deal",
        button_url="https://x.test/p",
        followup_texts=("Good deal. Owners like it.\n\nSources: reddit.com",),
        followup_entities=((TelegramEntity("bold", 0, 10),),),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        sink = TelegramBotSink(token="token", chat_id="42", client=client)
        await sink.send_card(42, card)

    assert "reply_markup" not in bodies[0]
    assert bodies[1]["entities"] == [{"type": "bold", "offset": 0, "length": 10}]
    assert "reply_markup" in bodies[1]


async def test_sink_shows_image_as_large_link_preview_for_text_cards() -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {}})

    card = PreparedTelegramCard(
        text="SSD\n\nGood deal.",
        entities=(TelegramEntity("text_link", 0, 3, "https://www.google.com/search?q=ssd"),),
        button_text="View deal",
        button_url="https://x.test/p",
        preview_url="https://img.test/ssd.png",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        sink = TelegramBotSink(token="token", chat_id="42", client=client)
        await sink.send_card(42, card)

    [body] = bodies
    assert body["link_preview_options"] == {
        "url": "https://img.test/ssd.png",
        "prefer_large_media": True,
        "show_above_text": True,
    }
    assert body["entities"] == [
        {"type": "text_link", "offset": 0, "length": 3, "url": "https://www.google.com/search?q=ssd"}
    ]
