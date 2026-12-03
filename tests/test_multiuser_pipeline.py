from __future__ import annotations

from promo_bot.models import Decision, Evaluation, Promotion
from promo_bot.pipeline import MultiUserPromotionPipeline, PromotionPipeline
from promo_bot.preference_store import SQLitePreferenceStore
from promo_bot.preferences import (
    AtomicPreferenceProvider,
    OperationAction,
    PreferenceKind,
    PreferenceOperation,
)
from promo_bot.store import SQLiteStateStore
from tests.helpers import FakeSink


class ContextEvaluator:
    def __init__(self, *, broken_term: str | None = None) -> None:
        self.calls = []
        self.broken_term = broken_term

    async def evaluate(self, promotion, normalized, preference_context=None):
        context = preference_context or ""
        self.calls.append((promotion.id, context))
        if self.broken_term and self.broken_term in context:
            raise RuntimeError("one user failed")
        wanted = "ssd" in context.casefold() and "ssd" in normalized
        return Evaluation(
            Decision.FORWARD if wanted else Decision.DISCARD,
            "matched" if wanted else "not matched",
        )


def add_interest(store: SQLitePreferenceStore, actor: int, term: str) -> None:
    store.apply(
        [
            PreferenceOperation(
                OperationAction.ADD,
                PreferenceKind.INTEREST,
                data={"name": term, "search_terms": [term]},
            )
        ],
        base_revision=0,
        original_message=term,
        actor_id=actor,
        update_id=None,
        summary=term,
    )


def setup(tmp_path, *, broken_term=None):
    state = SQLiteStateStore(tmp_path / "state.db")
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
    evaluator = ContextEvaluator(broken_term=broken_term)
    sink = FakeSink()

    def factory(account, provider):
        return PromotionPipeline(
            store=state,
            evaluator=evaluator,
            sink=sink,
            profile="",
            aliases={},
            hard_rules=(),
            threshold=0,
            auto_forward_threshold=99,
            auto_forward_mode="off",
            cold_start_documents=0,
            preference_provider=provider,
        )

    multi = MultiUserPromotionPipeline(
        store=state,
        pipeline_factory=factory,
        preference_store_factory=lambda account: stores[account.id],
    )
    return state, admin, member, stores, evaluator, multi


async def test_each_active_user_is_evaluated_and_approved_delivery_is_per_uuid(
    tmp_path,
) -> None:
    state, admin, member, stores, evaluator, multi = setup(tmp_path)
    add_interest(stores[admin.id], admin.telegram_user_id, "ssd")
    add_interest(stores[member.id], member.telegram_user_id, "ssd")

    results = await multi.process(
        Promotion(id="1", source="telegram", title="SSD NVMe 1TB")
    )

    assert set(results) == {admin.id, member.id}
    assert all(result.decision == Decision.FORWARD for result in results.values())
    jobs = state.due_deliveries()
    assert {(job.user_id, job.chat_id) for job in jobs} == {
        (admin.id, admin.telegram_chat_id),
        (member.id, member.telegram_chat_id),
    }
    assert len(evaluator.calls) == 2
    assert state._connection.execute("SELECT COUNT(*) FROM corpus_docs").fetchone()[0] == 1
    state.close()


async def test_each_delivery_captures_the_users_current_persisted_language(tmp_path) -> None:
    state, admin, member, stores, _, multi = setup(tmp_path)
    add_interest(stores[admin.id], admin.telegram_user_id, "ssd")
    state.disable_user(admin.id, member.id)
    await multi.process(Promotion(id="lang-1", source="telegram", title="SSD Alpha"))
    assert state.due_deliveries()[0].language == "en"
    stores[admin.id].set_ui_language(admin.telegram_user_id, "pt-BR")
    await multi.process(Promotion(id="lang-2", source="telegram", title="SSD Beta"))
    languages = {job.promotion.id: job.language for job in state.due_deliveries()}
    assert languages == {"lang-1": "en", "lang-2": "pt-BR"}
    state.close()


async def test_one_user_evaluation_failure_does_not_prevent_other_users(tmp_path) -> None:
    state, admin, member, stores, _, multi = setup(tmp_path, broken_term="BROKEN")
    add_interest(stores[admin.id], admin.telegram_user_id, "BROKEN")
    add_interest(stores[member.id], member.telegram_user_id, "ssd")

    results = await multi.process(
        Promotion(id="1", source="telegram", title="SSD BROKEN NVMe 1TB")
    )

    assert results[admin.id].stage == "user_error"
    assert results[member.id].decision == Decision.FORWARD
    assert [job.user_id for job in state.due_deliveries()] == [member.id]
    state.close()


async def test_native_replay_and_cross_group_duplicate_do_not_grow_shared_corpus(
    tmp_path,
) -> None:
    state, admin, member, stores, _, multi = setup(tmp_path)
    add_interest(stores[admin.id], admin.telegram_user_id, "ssd")
    add_interest(stores[member.id], member.telegram_user_id, "ssd")
    first = Promotion(
        id="10",
        source="telegram-group-a",
        title="SSD Kingston NV3 SNV3S 1TB",
        price=None,
        url="https://shop.test/ssd?utm_source=a",
    )
    native_replay = Promotion(
        id="10", source="telegram-group-a", title="changed replay"
    )
    cross_group = Promotion(
        id="20",
        source="telegram-group-b",
        title="SSD Kingston NV3 SNV3S 1TB",
        url="https://shop.test/ssd?utm_source=b",
    )

    await multi.process(first)
    native = await multi.process(native_replay)
    duplicate = await multi.process(cross_group)

    assert all(result.reason == "native_replay" for result in native.values())
    assert all(result.reason == "near_duplicate:url" for result in duplicate.values())
    assert state._connection.execute("SELECT COUNT(*) FROM corpus_docs").fetchone()[0] == 1
    assert state._connection.execute(
        "SELECT COUNT(*) FROM near_duplicate_fingerprints"
    ).fetchone()[0] == 2
    state.close()


def test_user_aliases_score_independently_over_shared_raw_corpus(tmp_path) -> None:
    state = SQLiteStateStore(tmp_path / "state.db")
    state.add_corpus_document(["ssd"], raw_tokens=["ssd"])
    plain = state.corpus_stats_for_aliases(["storage"], {})
    aliased = state.corpus_stats_for_aliases(["storage"], {"storage": ("ssd",)})
    assert plain[2]["storage"] == 0
    assert aliased[2]["storage"] == 1
    assert plain[:2] == aliased[:2]
    state.close()


def test_alias_corpus_statistics_count_documents_not_occurrences(tmp_path):
    state = SQLiteStateStore(tmp_path / "stats.db", corpus_limit=3)
    for tokens in (["ssd", "ssd", "oferta"], ["nvme"], [], ["gpu"]):
        state.add_corpus_document(tokens)
    size, average, frequencies = state.corpus_stats_for_aliases(
        ["storage", "storage", "gpu", "absent"], {"storage": ["ssd", "nvme"]}
    )
    assert size == 3
    assert average == 2 / 3
    assert frequencies == {"storage": 1, "gpu": 1, "absent": 0}
    assert state.corpus_stats_for_aliases([], {}) == (3, 2 / 3, {})
    state.close()


def test_cached_alias_statistics_follow_insert_eviction_and_alias_changes(tmp_path):
    from promo_bot.normalization import canonical_match_tokens

    state = SQLiteStateStore(tmp_path / "stats.db", corpus_limit=3)
    documents = []
    aliases = {"storage": ["ssd"]}
    terms = ["storage", "gpu", "absent"]
    for raw in (["ssd", "ssd"], ["gpu"], [], ["nvme"], ["ssd"]):
        # Warm the cache before every mutation, including the empty corpus.
        state.corpus_stats_for_aliases(terms, aliases)
        state.add_corpus_document(raw)
        documents = (documents + [raw])[-3:]
        normalized = [canonical_match_tokens(document, aliases) for document in documents]
        expected = (
            len(documents),
            sum(map(len, normalized)) / len(documents),
            {term: sum(term in document for document in normalized) for term in terms},
        )
        result = state.corpus_stats_for_aliases(terms, aliases)
        assert result == expected
        result[2]["storage"] = 999  # A caller cannot mutate the cached result.
        assert state.corpus_stats_for_aliases(terms, aliases) == expected
    aliases["storage"].append("nvme")
    assert state.corpus_stats_for_aliases(terms, aliases)[2]["storage"] == 2
    state.close()


def test_corpus_cache_is_rebuilt_after_rolled_back_insert(tmp_path):
    import pytest
    from promo_bot.store import StoreError

    state = SQLiteStateStore(tmp_path / "stats.db")
    state.add_corpus_document(["ssd"])
    expected = state.corpus_stats_for_aliases(["ssd"], {})
    state._connection.execute(
        "CREATE TRIGGER reject_insert BEFORE INSERT ON corpus_docs "
        "BEGIN SELECT RAISE(ABORT, 'test failure'); END"
    )
    with pytest.raises(StoreError):
        state.add_corpus_document(["gpu"])
    assert state.corpus_stats_for_aliases(["ssd"], {}) == expected
    state.close()


async def test_disabled_user_is_not_evaluated_or_delivered(tmp_path) -> None:
    state, admin, member, stores, evaluator, multi = setup(tmp_path)
    add_interest(stores[admin.id], admin.telegram_user_id, "ssd")
    add_interest(stores[member.id], member.telegram_user_id, "ssd")
    state.disable_user(admin.id, member.id)
    results = await multi.process(
        Promotion(id="1", source="telegram", title="SSD NVMe 1TB")
    )
    assert set(results) == {admin.id}
    assert len(evaluator.calls) == 1
    assert [job.user_id for job in state.due_deliveries()] == [admin.id]
    state.close()


async def test_exceptional_setting_defaults_off_and_opt_in_persists_across_restart(
    tmp_path,
) -> None:
    path = tmp_path / "state.db"
    state = SQLiteStateStore(path)
    admin = state.bootstrap_admin(telegram_user_id=101, telegram_chat_id=201)
    assert state.exceptional_offers_enabled(admin.id) is False
    assert state.set_exceptional_offers_enabled(admin.id, True) is True
    state.close()

    reopened = SQLiteStateStore(path)
    assert reopened.exceptional_offers_enabled(admin.id) is True
    reopened.set_exceptional_offers_enabled(admin.id, False)
    reopened.close()

    disabled = SQLiteStateStore(path)
    assert disabled.exceptional_offers_enabled(admin.id) is False
    disabled.close()


async def test_exceptional_offer_uses_normal_interest_filtering_by_default(
    tmp_path,
) -> None:
    state, admin, member, stores, evaluator, multi = setup(tmp_path)
    state.disable_user(admin.id, member.id)
    add_interest(stores[admin.id], admin.telegram_user_id, "ssd")
    assert state.exceptional_offers_enabled(admin.id) is False

    matching = await multi.process(
        Promotion(
            id="hot-ssd",
            source="pelando",
            title="SSD NVMe 1TB",
            temperature=500,
        )
    )
    unrelated = await multi.process(
        Promotion(
            id="hot-pan",
            source="pelando",
            title="Jogo de panelas",
            temperature=500,
        )
    )

    assert matching[admin.id].decision == Decision.FORWARD
    assert matching[admin.id].stage == "llm"
    assert unrelated[admin.id].decision == Decision.DISCARD
    assert unrelated[admin.id].stage == "interest_admission"
    assert len(evaluator.calls) == 1
    assert [job.promotion.id for job in state.due_deliveries()] == ["hot-ssd"]
    state.close()


async def test_only_opted_in_user_receives_exceptional_offer_without_interests(tmp_path):
    state, admin, member, _, evaluator, multi = setup(tmp_path)
    state.set_exceptional_offers_enabled(member.id, True)
    results = await multi.process(
        Promotion(id="hot-pan", source="pelando", title="Jogo de panelas", temperature=500)
    )
    assert results[admin.id].decision == Decision.DISCARD
    assert results[admin.id].stage == "idle"
    assert results[member.id].decision == Decision.FORWARD
    assert results[member.id].stage == "exceptional"
    assert evaluator.calls == []
    assert [job.user_id for job in state.due_deliveries()] == [member.id]
    state.close()


async def test_idle_user_skips_dedup_corpus_and_evaluation_while_peer_continues(
    tmp_path,
) -> None:
    state, admin, member, stores, evaluator, multi = setup(tmp_path)
    state.set_exceptional_offers_enabled(admin.id, False)
    add_interest(stores[member.id], member.telegram_user_id, "ssd")

    results = await multi.process(
        Promotion(
            id="shared",
            source="telegram",
            title="SSD Kingston NV3 SNV3S 1TB",
            price=None,
        )
    )

    assert results[admin.id].stage == "idle"
    assert results[admin.id].reason == "no_interests_and_exceptional_disabled"
    assert results[member.id].decision == Decision.FORWARD
    assert len(evaluator.calls) == 1
    assert state._connection.execute(
        "SELECT COUNT(*) FROM corpus_docs"
    ).fetchone()[0] == 1
    fingerprint_users = {
        row[0]
        for row in state._connection.execute(
            "SELECT DISTINCT user_id FROM near_duplicate_fingerprints"
        )
    }
    assert fingerprint_users == {member.id}
    assert [job.user_id for job in state.due_deliveries()] == [member.id]
    state.close()


async def test_all_idle_users_do_not_touch_promotion_work_tables(tmp_path) -> None:
    state, admin, member, _, evaluator, multi = setup(tmp_path)
    state.set_exceptional_offers_enabled(admin.id, False)
    state.set_exceptional_offers_enabled(member.id, False)

    results = await multi.process(
        Promotion(id="idle", source="telegram", title="SSD NVMe 1TB")
    )

    assert all(result.stage == "idle" for result in results.values())
    assert evaluator.calls == []
    for table in (
        "near_duplicate_fingerprints",
        "corpus_docs",
        "delivery_outbox",
    ):
        assert state._connection.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()[0] == 0
    state.close()


async def test_each_user_gets_the_evaluation_reason_in_their_language(tmp_path) -> None:
    class LanguageEvaluator:
        def __init__(self) -> None:
            self.languages: list[str | None] = []

        async def evaluate(self, promotion, normalized, preference_context=None, language=None):
            self.languages.append(language)
            return Evaluation(Decision.FORWARD, "ok")

    state = SQLiteStateStore(tmp_path / "state.db")
    admin = state.bootstrap_admin(telegram_user_id=101, telegram_chat_id=201)
    pref = SQLitePreferenceStore(state, user_id=admin.id)
    pref.initialize(profile="", aliases={}, hard_rules=())
    add_interest(pref, admin.telegram_user_id, "ssd")
    evaluator = LanguageEvaluator()
    pipeline = PromotionPipeline(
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
        preference_provider=AtomicPreferenceProvider(pref.current_snapshot()),
    )
    pipeline.bind_user(admin.id, 201, language="en")

    await pipeline.process(Promotion(id="1", source="telegram", title="SSD NVMe 1TB"))

    assert evaluator.languages == ["en"]
