from __future__ import annotations

import asyncio

import httpx

from promo_bot.models import Promotion
from promo_bot.pipeline import is_temperature_reobservation
from promo_bot.sources.pelando import PelandoSource


class Clock:
    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value


def deal(identifier: str, temperature: int) -> Promotion:
    return Promotion(
        id=identifier,
        source="pelando",
        title=f"Deal {identifier}",
        url=f"https://www.pelando.com.br/d/{identifier}",
        temperature=temperature,
    )


def watcher(clock: Clock, **options) -> PelandoSource:
    settings = {"settle_seconds": 600, "hot_temperature": 300, **options}
    return PelandoSource(client=None, clock=clock, **settings)  # type: ignore[arg-type]


def test_new_deal_is_held_until_settled_with_latest_temperature() -> None:
    clock = Clock()
    source = watcher(clock)

    assert source.select_ready([deal("a", 10)]) == []
    clock.value = 599
    assert source.select_ready([deal("a", 80)]) == []
    clock.value = 600
    ready = source.select_ready([deal("a", 120)])

    assert [(item.id, item.temperature) for item in ready] == [("a", 120)]
    assert not is_temperature_reobservation(ready[0])


def test_hot_deal_skips_settle_window() -> None:
    clock = Clock()
    source = watcher(clock)

    assert source.select_ready([deal("cold", 5)]) == []
    clock.value = 60
    ready = source.select_ready([deal("cold", 320), deal("new-hot", 400)])

    assert [item.id for item in ready] == ["cold", "new-hot"]
    assert not any(is_temperature_reobservation(item) for item in ready)


def test_settled_deal_is_released_even_after_leaving_the_feed() -> None:
    clock = Clock()
    source = watcher(clock)
    source.select_ready([deal("gone", 15)])
    clock.value = 700

    assert [item.id for item in source.select_ready([])] == ["gone"]


def test_emitted_deal_is_not_reemitted_until_it_becomes_hot_once() -> None:
    clock = Clock()
    source = watcher(clock, settle_seconds=0)

    assert [item.id for item in source.select_ready([deal("a", 10)])] == ["a"]
    assert source.select_ready([deal("a", 50)]) == []
    hot = source.select_ready([deal("a", 310)])
    assert [item.id for item in hot] == ["a"]
    assert is_temperature_reobservation(hot[0])
    assert hot[0].temperature == 310
    assert source.select_ready([deal("a", 500)]) == []


def test_deal_emitted_hot_is_never_reobserved() -> None:
    clock = Clock()
    source = watcher(clock)

    assert [item.id for item in source.select_ready([deal("a", 350)])] == ["a"]
    assert source.select_ready([deal("a", 600)]) == []


def test_full_watch_list_releases_pending_deals_instead_of_dropping() -> None:
    clock = Clock()
    source = watcher(clock, watch_limit=2)

    assert source.select_ready([deal("a", 1), deal("b", 1)]) == []
    ready = source.select_ready([deal("c", 1)])

    assert [item.id for item in ready] == ["a"]
    assert list(source._watch) == ["b", "c"]


def test_expired_watch_entries_are_forgotten() -> None:
    clock = Clock()
    source = watcher(clock, settle_seconds=0, watch_ttl_seconds=100)
    source.select_ready([deal("a", 1)])
    clock.value = 100

    assert source.select_ready([]) == []
    assert not source._watch


def test_without_hot_threshold_deals_are_never_reobserved() -> None:
    clock = Clock()
    source = watcher(clock, settle_seconds=0, hot_temperature=None)

    assert len(source.select_ready([deal("a", 10)])) == 1
    assert source.select_ready([deal("a", 10_000)]) == []


async def test_run_emits_each_feed_deal_once_across_polls(monkeypatch) -> None:
    html = (
        '<html><body><script id="feed-schema" type="application/ld+json">'
        '{"@type":"ItemList","itemListElement":[{"position":1,"item":{'
        '"@type":"Product","name":"SSD","url":"https://www.pelando.com.br/d/ssd",'
        '"productID":"ssd","temperature":42,'
        '"offers":{"@type":"Offer","price":"299","priceCurrency":"BRL"}}}]}'
        "</script></body></html>"
    )
    stop = asyncio.Event()
    emitted: list[str] = []
    polls = 0

    async def fake_wait_for(awaitable, timeout: float):
        nonlocal polls
        awaitable.close()
        polls += 1
        if polls == 3:
            stop.set()
            return None
        raise TimeoutError

    monkeypatch.setattr("promo_bot.sources.pelando.asyncio.wait_for", fake_wait_for)

    async def emit(promotion: Promotion) -> None:
        emitted.append(promotion.id)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/d/ssd":
            return httpx.Response(404)
        return httpx.Response(200, text=html)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        source = PelandoSource(client=client, settle_seconds=0, hot_temperature=300)
        await source.run(emit, stop)

    assert polls == 3
    assert emitted == ["ssd"]
