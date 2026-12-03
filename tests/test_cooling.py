from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest

from promo_bot.config import ConfigurationError, load_config
from promo_bot.cooling import CoolingTracker, card_payload
from promo_bot.delivery import TelegramDeliveryWorker
from promo_bot.models import (
    PreparedTelegramCard,
    Promotion,
    SentCard,
    TelegramButton,
    TelegramEntity,
)
from promo_bot.pipeline import MultiUserPromotionPipeline, is_temperature_update
from promo_bot.sink import DeliveryError, TelegramBotSink
from promo_bot.sources.pelando import PelandoSource
from promo_bot.store import SQLiteStateStore


class Clock:
    def __init__(self, value: float = 1_000_000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


def deal(temperature: int, **metadata) -> Promotion:
    return Promotion(
        id="deal-1",
        source="pelando",
        title="Monitor LG 27GR75Q",
        url="https://www.pelando.com.br/d/deal-1",
        price=Decimal("999"),
        temperature=temperature,
        metadata=metadata,
    )


CARD = PreparedTelegramCard(
    text="Monitor LG 27GR75Q\nR$ 999,00",
    entities=(TelegramEntity("bold", 0, 18),),
    button_text="Ver oferta",
    button_url="https://shop.test/monitor",
    buttons=(TelegramButton("Ver oferta", "https://shop.test/monitor"),),
)


class RecordingSink:
    def __init__(self, error: DeliveryError | None = None) -> None:
        self.edits: list[tuple[int, int, str, PreparedTelegramCard]] = []
        self.deletes: list[tuple[int, list[int]]] = []
        self.error = error

    async def edit_card(self, chat_id, message_id, kind, card) -> None:
        if self.error:
            raise self.error
        self.edits.append((chat_id, message_id, kind, card))

    async def delete_messages(self, chat_id, message_ids) -> None:
        if self.error:
            raise self.error
        self.deletes.append((chat_id, list(message_ids)))


def setup(tmp_path, *, kind="text", card=CARD, delivered=120, sink=None):
    clock = Clock()
    store = SQLiteStateStore(tmp_path / "state.db", clock=clock)
    account = store.bootstrap_admin(telegram_user_id=1, telegram_chat_id=2)
    store.record_sent_card(
        user_id=account.id,
        chat_id=2,
        promotion=deal(delivered),
        language="pt-BR",
        message_ids=[55],
        kind=kind,
        card=card_payload(card),
    )
    sink = sink or RecordingSink()
    tracker = CoolingTracker(store, sink, window_seconds=600, clock=clock)
    return clock, store, sink, tracker


async def test_negative_temperature_deletes_the_card_once(tmp_path) -> None:
    _, store, sink, tracker = setup(tmp_path)

    await tracker.observe(deal(-5))
    await tracker.observe(deal(-20))

    assert sink.deletes == [(2, [55])]
    assert store.sent_cards_since("pelando", "deal-1", 0) == []


async def test_drop_marks_cooling_and_recovery_restores_the_card(tmp_path) -> None:
    _, store, sink, tracker = setup(tmp_path)

    await tracker.observe(deal(90))
    await tracker.observe(deal(60))
    await tracker.observe(deal(130))

    assert len(sink.edits) == 2
    _, message_id, kind, cooled = sink.edits[0]
    assert (message_id, kind) == (55, "text")
    assert cooled.text == (
        "Esfriando: a oferta perdeu votos desde o envio.\n\nMonitor LG 27GR75Q\nR$ 999,00"
    )
    assert cooled.entities[0].type == "italic"
    assert cooled.entities[1].offset == len("Esfriando: a oferta perdeu votos desde o envio.") + 2
    assert cooled.buttons == CARD.buttons
    assert sink.edits[1][3].text == CARD.text
    assert store.sent_cards_since("pelando", "deal-1", 0)[0]["state"] == "normal"


async def test_updates_after_the_window_are_ignored(tmp_path) -> None:
    clock, _, sink, tracker = setup(tmp_path)
    clock.value += 601

    await tracker.observe(deal(-50))

    assert sink.deletes == [] and sink.edits == []


async def test_photo_caption_that_would_overflow_is_not_edited(tmp_path) -> None:
    long_card = PreparedTelegramCard(
        text="x" * 1_000, entities=(), button_text=None, button_url=None
    )
    _, _, sink, tracker = setup(tmp_path, kind="photo", card=long_card)

    await tracker.observe(deal(10))

    assert sink.edits == []


async def test_failed_delete_of_a_gone_message_stops_retrying(tmp_path) -> None:
    error = DeliveryError("Telegram Bot API rejected deleteMessages", retryable=False, status_code=400)
    _, store, _, tracker = setup(tmp_path, sink=RecordingSink(error))

    await tracker.observe(deal(-1))

    assert store.sent_cards_since("pelando", "deal-1", 0) == []


async def test_temperature_update_reaches_observer_without_evaluation(tmp_path) -> None:
    store = SQLiteStateStore(tmp_path / "state.db")
    store.bootstrap_admin(telegram_user_id=1, telegram_chat_id=2)
    observed: list[Promotion] = []

    async def observer(promotion: Promotion) -> None:
        observed.append(promotion)

    def unexpected(*_args):
        raise AssertionError("updates must not load preferences or pipelines")

    pipeline = MultiUserPromotionPipeline(
        store=store,
        pipeline_factory=unexpected,
        preference_store_factory=unexpected,
        temperature_observer=observer,
    )
    update = deal(-3, reobservation="temperature_update")

    assert is_temperature_update(update)
    assert await pipeline.process(update) == {}
    assert observed == [update]
    assert not store.check_and_mark_native(deal(10))


def watcher(clock: Clock, **options) -> PelandoSource:
    return PelandoSource(client=None, clock=clock, **options)  # type: ignore[arg-type]


def test_pelando_reports_temperature_changes_only_inside_the_window() -> None:
    clock = Clock(0)
    source = watcher(clock, cooling_window_seconds=600)
    assert [item.id for item in source.select_ready([deal(10)])] == ["deal-1"]

    clock.value = 120
    assert source.select_ready([deal(10)]) == []
    [update] = source.select_ready([deal(4)])
    assert update.temperature == 4 and is_temperature_update(update)

    # The window includes a margin for delivery latency, then updates stop.
    clock.value = 1_201
    assert source.select_ready([deal(-8)]) == []


def test_pelando_without_cooling_window_reports_nothing() -> None:
    clock = Clock(0)
    source = watcher(clock)
    source.select_ready([deal(10)])
    clock.value = 60

    assert source.select_ready([deal(-8)]) == []


async def test_delivery_remembers_cards_for_deals_with_temperature(tmp_path) -> None:
    store = SQLiteStateStore(tmp_path / "state.db")
    account = store.bootstrap_admin(telegram_user_id=1, telegram_chat_id=2)
    store.enqueue_delivery(account.id, 2, deal(120), "matched", language="pt-BR")

    class Presenter:
        async def prepare(self, job):
            return CARD

    class Sink:
        async def send_card(self, chat_id, card):
            return SentCard((77, 78), "photo")

    assert await TelegramDeliveryWorker(store, Sink(), presenter=Presenter()).drain_once() == 1

    [sent] = store.sent_cards_since("pelando", "deal-1", 0)
    assert (sent["message_ids"], sent["kind"], sent["delivered_temperature"]) == ([77, 78], "photo", 120)
    assert sent["card"]["text"] == CARD.text


async def test_sink_returns_ids_edits_captions_and_deletes() -> None:
    calls: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        calls.append((method, json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 91}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        sink = TelegramBotSink(token="token", chat_id="42", client=client)
        sent = await sink.send_card(42, CARD)
        await sink.edit_card(42, 91, "photo", CARD)
        await sink.delete_messages(42, [91])

    assert sent == SentCard((91,), "text")
    assert [method for method, _ in calls] == ["sendMessage", "editMessageCaption", "deleteMessages"]
    assert calls[1][1]["caption"] == CARD.text
    assert calls[1][1]["reply_markup"]["inline_keyboard"]
    assert calls[2][1] == {"chat_id": 42, "message_ids": [91]}


def test_cooling_window_is_validated(tmp_path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "state: {path: state.db}\n"
        "evaluator: {factory: example:evaluator, settings: {model: m}}\n"
        "sink: {factory: example:sink, settings: {}}\n"
        "sources:\n"
        "  - name: pelando\n"
        "    factory: promo_bot.sources.pelando:create_pelando_source\n"
        "    settings: {cooling_window_seconds: 7200}\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match="cooling_window_seconds"):
        load_config(path)
