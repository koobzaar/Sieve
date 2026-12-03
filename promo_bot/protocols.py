from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Protocol, runtime_checkable

from .models import Evaluation, PipelineResult, Promotion, RetryJob
from .preferences import (
    PreferenceClarificationContext,
    PreferenceProposal,
    PreferenceSnapshot,
)

PromotionEmitter = Callable[[Promotion], Awaitable[None]]
# Called by a source after each poll with None on success or the failure.
HealthReporter = Callable[[str, Exception | None], Awaitable[None]]


class SourceSchemaError(ValueError):
    """The source's content no longer has the expected format (site changes).

    The runtime records these failures in logs and health without Telegram
    alerts, since they need a code update rather than an operator action.
    """


@runtime_checkable
class PromotionSource(Protocol):
    """A promotion source plugged in through a ``module:factory`` path in YAML.

    The factory receives ``settings`` plus keyword arguments it declares (``name``,
    ``http_client``, ``health_reporter``, ``state_store``, ``exceptional_temperature``).
    The module may also define ``validate_settings(name, settings)`` for static
    checks and ``validate_runtime(name, settings)`` for environment checks; both
    raise ``ConfigurationError``.
    """

    name: str

    async def run(self, emit: PromotionEmitter, stop: Any) -> None: ...

    async def close(self) -> None: ...


@runtime_checkable
class PipelineStage(Protocol):
    async def process(self, promotion: Promotion) -> PipelineResult | None: ...


@runtime_checkable
class LLMEvaluator(Protocol):
    async def evaluate(
        self,
        promotion: Promotion,
        normalized: str,
        preference_context: str | None = None,
    ) -> Evaluation: ...

    async def close(self) -> None: ...


@runtime_checkable
class PromotionSink(Protocol):
    async def send(self, promotion: Promotion, reason: str) -> None: ...

    async def alert(self, message: str) -> None: ...

    async def close(self) -> None: ...


@runtime_checkable
class StateStore(Protocol):
    def check_and_mark_seen(self, promotion: Promotion, content_hash: str) -> bool: ...

    def add_corpus_document(self, tokens: Sequence[str], now: float | None = None) -> int: ...

    def corpus_stats(self, terms: Sequence[str]) -> tuple[int, float, dict[str, int]]: ...

    def add_decision(self, promotion: Promotion, result: PipelineResult) -> None: ...

    def claim_delivery(self, promotion: Promotion) -> bool: ...

    def enqueue_retry(
        self,
        promotion: Promotion,
        error: str,
        user_id: str | None = None,
        retry_after_seconds: float | None = None,
    ) -> bool: ...

    def due_retries(self, limit: int = 10) -> list[RetryJob]: ...

    def complete_retry(self, job_id: int) -> None: ...

    def reschedule_retry(
        self,
        job_id: int,
        error: str,
        retry_after_seconds: float | None = None,
    ) -> bool: ...

    def reserve_gemini_attempt(
        self,
        *,
        quota_day: str,
        reset_at: float,
        model: str,
        stage: str,
        quota_stage: str,
        daily_cap: int,
        stage_cap: int | None,
        rpm_cap: int,
        now: float | None = None,
    ) -> dict[str, object]: ...

    def complete_gemini_attempt(
        self,
        reservation_id: int,
        *,
        outcome: str,
        http_status: int | None = None,
        prompt_tokens: int | None = None,
        output_tokens: int | None = None,
        thinking_tokens: int | None = None,
        total_tokens: int | None = None,
        now: float | None = None,
    ) -> None: ...

    def open_gemini_circuit(
        self,
        scope: str,
        *,
        open_until: float,
        reason: str,
        now: float | None = None,
    ) -> None: ...

    def close_gemini_circuit(self, scope: str) -> None: ...

    def gemini_budget_status(
        self,
        *,
        quota_day: str,
        daily_cap: int,
        evaluation_cap: int,
        preference_cap: int,
        now: float | None = None,
    ) -> dict[str, object]: ...

    def retry_depth(self) -> int: ...

    def prune(self) -> dict[str, int]: ...

    def close(self) -> None: ...


@runtime_checkable
class PreferenceProvider(Protocol):
    def get_snapshot(self) -> PreferenceSnapshot: ...


@runtime_checkable
class PreferenceStore(Protocol):
    def current_snapshot(self) -> PreferenceSnapshot: ...

    def apply(
        self,
        operations: Sequence[Any],
        *,
        base_revision: int,
        original_message: str,
        actor_id: int | None,
        update_id: int | None,
        summary: str,
    ) -> PreferenceSnapshot: ...


@runtime_checkable
class PreferenceInterpreter(Protocol):
    async def interpret(
        self,
        message: str,
        snapshot: PreferenceSnapshot,
        *,
        local_timestamp: str,
        language: str = "en",
        clarification_context: PreferenceClarificationContext | None = None,
    ) -> PreferenceProposal: ...

    async def close(self) -> None: ...
