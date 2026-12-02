from __future__ import annotations

from decimal import Decimal

from promo_bot.models import Decision, Promotion
from promo_bot.pipeline import MultiUserPromotionPipeline, PromotionPipeline
from promo_bot.preference_store import SQLitePreferenceStore
from promo_bot.store import SQLiteStateStore
from tests.helpers import FakeSink
from tests.test_multiuser_pipeline import ContextEvaluator, add_interest


class Clock:
    def __init__(self, value: float = 1_000_000) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


def setup(tmp_path, **store_options):
    clock = Clock()
    state = SQLiteStateStore(tmp_path / "state.db", clock=clock, **store_options)
    admin = state.bootstrap_admin(telegram_user_id=101, telegram_chat_id=201)
    token = state.create_invitation(admin.id)
    member = state.redeem_invitation(
        token, telegram_user_id=102, telegram_chat_id=202, chat_type="private"
    )
    stores = {}
    for account in (admin, member):
        pref = SQLitePreferenceStore(state, user_id=account.id)
        pref.initialize(profile="", aliases={}, hard_rules=())
        stores[account.id] = pref
    evaluator = ContextEvaluator()
    snapshot_loads: list[str] = []

    def factory(account, provider):
        return PromotionPipeline(
            store=state,
            evaluator=evaluator,
            sink=FakeSink(),
            profile="",
            aliases={},
            hard_rules=(),
            threshold=0,
            auto_forward_threshold=99,
            auto_forward_mode="off",
            cold_start_documents=0,
            preference_provider=provider,
        )

    def preference_store_for(account):
        snapshot_loads.append(account.id)
        return stores[account.id]

    multi = MultiUserPromotionPipeline(
        store=state,
        pipeline_factory=factory,
        preference_store_factory=preference_store_for,
    )
    return clock, state, admin, member, stores, evaluator, multi, snapshot_loads


def offer(identifier: str, source: str, price: str, **fields) -> Promotion:
    values = {
        "title": "SSD Kingston NV3 1TB",
        "url": "https://shop.test/ssd?utm_source=" + source,
        **fields,
    }
    return Promotion(id=identifier, source=source, price=Decimal(price), **values)


def test_delivery_history_is_per_user_price_aware_and_expires(tmp_path) -> None:
    clock, state, admin, member, *_ = setup(tmp_path, delivery_dedup_seconds=3600)
    assert state.enqueue_delivery(
        admin.id, 201, offer("1", "a", "300"), "matched", language="en"
    )

    assert state.recently_delivered(admin.id, offer("2", "b", "300")) == "delivered:url"
    assert state.recently_delivered(admin.id, offer("3", "b", "320")) == "delivered:url"
    assert state.recently_delivered(admin.id, offer("4", "b", "250")) is None
    assert state.recently_delivered(member.id, offer("5", "b", "300")) is None
    clock.value += 3600
    assert state.recently_delivered(admin.id, offer("6", "b", "300")) is None


def test_zero_window_disables_delivery_history(tmp_path) -> None:
    _, state, admin, *_ = setup(tmp_path, delivery_dedup_seconds=0)
    state.enqueue_delivery(admin.id, 201, offer("1", "a", "300"), "x", language="en")

    assert state.recently_delivered(admin.id, offer("2", "b", "300")) is None
    assert state._connection.execute(
        "SELECT COUNT(*) FROM delivered_fingerprints"
    ).fetchone()[0] == 0


def test_prune_removes_expired_delivery_history(tmp_path) -> None:
    clock, state, admin, *_ = setup(tmp_path, delivery_dedup_seconds=60)
    state.enqueue_delivery(admin.id, 201, offer("1", "a", "300"), "x", language="en")
    clock.value += 61

    assert state.prune()["delivered_fingerprints"] == 1


async def test_repost_after_near_duplicate_window_is_not_announced_or_evaluated(
    tmp_path,
) -> None:
    clock, state, admin, member, stores, evaluator, multi, _ = setup(tmp_path)
    add_interest(stores[admin.id], admin.telegram_user_id, "ssd")

    first = await multi.process(offer("10", "group-a", "300"))
    assert first[admin.id].decision == Decision.FORWARD
    assert len(evaluator.calls) == 1

    clock.value += 2 * 3600
    repost = await multi.process(offer("20", "group-b", "300"))
    cheaper = await multi.process(offer("30", "group-c", "270"))

    assert repost[admin.id].stage == "deduplication"
    assert repost[admin.id].reason == "delivered:url"
    assert cheaper[admin.id].decision == Decision.FORWARD
    assert len(evaluator.calls) == 2
    assert [job.promotion.id for job in state.due_deliveries()] == ["10", "30"]


async def test_native_replay_is_rejected_before_loading_preferences(tmp_path) -> None:
    _, _, admin, member, stores, _, multi, snapshot_loads = setup(tmp_path)
    add_interest(stores[admin.id], admin.telegram_user_id, "ssd")
    await multi.process(offer("10", "group-a", "300"))
    loads_after_first = len(snapshot_loads)

    replay = await multi.process(offer("10", "group-a", "300"))

    assert loads_after_first == 2
    assert len(snapshot_loads) == loads_after_first
    assert {result.reason for result in replay.values()} == {"native_replay"}


def hot_reobservation(identifier: str, temperature: int) -> Promotion:
    return Promotion(
        id=identifier,
        source="pelando",
        title="Air fryer Mondial 4L",
        url=f"https://www.pelando.com.br/d/{identifier}",
        price=Decimal("199"),
        temperature=temperature,
        metadata={"reobservation": "temperature"},
    )


async def test_temperature_reobservation_reaches_only_opted_in_users_once(
    tmp_path,
) -> None:
    _, state, admin, member, stores, evaluator, multi, _ = setup(tmp_path)
    add_interest(stores[admin.id], admin.telegram_user_id, "monitor")
    add_interest(stores[member.id], member.telegram_user_id, "monitor")
    state.set_exceptional_offers_enabled(admin.id, True)
    cold = hot_reobservation("deal-1", 20)
    cold.metadata = {}

    first = await multi.process(cold)
    assert all(result.decision == Decision.DISCARD for result in first.values())

    hot = await multi.process(hot_reobservation("deal-1", 350))
    again = await multi.process(hot_reobservation("deal-1", 400))

    assert set(hot) == {admin.id}
    assert hot[admin.id].decision == Decision.FORWARD
    assert hot[admin.id].stage == "exceptional"
    assert again[admin.id].stage == "deduplication"
    assert evaluator.calls == []
    assert [job.user_id for job in state.due_deliveries()] == [admin.id]


async def test_reobservation_never_resends_a_deal_already_delivered(tmp_path) -> None:
    _, state, admin, _, stores, _, multi, _ = setup(tmp_path)
    add_interest(stores[admin.id], admin.telegram_user_id, "ssd")
    state.set_exceptional_offers_enabled(admin.id, True)
    first = Promotion(
        id="deal-2",
        source="pelando",
        title="SSD Kingston NV3 1TB",
        url="https://www.pelando.com.br/d/deal-2",
        price=Decimal("300"),
        temperature=30,
    )
    assert (await multi.process(first))[admin.id].decision == Decision.FORWARD

    hot = Promotion(
        id="deal-2",
        source="pelando",
        title="SSD Kingston NV3 1TB",
        url="https://www.pelando.com.br/d/deal-2",
        price=Decimal("300"),
        temperature=450,
        metadata={"reobservation": "temperature"},
    )
    result = (await multi.process(hot))[admin.id]

    assert result.decision == Decision.DISCARD
    assert result.stage == "deduplication"
    assert len(state.due_deliveries()) == 1
