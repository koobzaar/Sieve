"""Follow up on delivered deals whose community temperature drops soon after delivery.

Within ``window_seconds`` of a delivery, a deal whose temperature turns negative is
deleted from the user's chat, and a deal that falls below its temperature at
delivery is marked as cooling. The mark is removed if the deal recovers.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from .models import PreparedTelegramCard, Promotion, TelegramButton, TelegramEntity
from .sink import DeliveryError
from .translation import translate

logger = logging.getLogger(__name__)

CAPTION_LIMIT = 1_024
TEXT_LIMIT = 4_096


def card_payload(card: PreparedTelegramCard) -> dict[str, Any]:
    """Serializable copy of what a card needs to be edited later."""
    return {
        "text": card.text,
        "entities": [entity.to_dict() for entity in card.entities],
        "button_text": card.button_text,
        "button_url": card.button_url,
        "buttons": [{"text": button.text, "url": button.url} for button in card.buttons],
        "preview_url": card.preview_url,
    }


def card_from_payload(payload: dict[str, Any]) -> PreparedTelegramCard:
    return PreparedTelegramCard(
        text=str(payload["text"]),
        entities=tuple(TelegramEntity(**entity) for entity in payload["entities"]),
        button_text=payload.get("button_text"),
        button_url=payload.get("button_url"),
        buttons=tuple(TelegramButton(**button) for button in payload.get("buttons", [])),
        preview_url=payload.get("preview_url"),
    )


def _utf16(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def with_cooling_note(card: PreparedTelegramCard, language: str) -> PreparedTelegramCard:
    note = translate("promotion.cooling", locale=language)
    shift = _utf16(note) + 2
    return replace(
        card,
        text=f"{note}\n\n{card.text}",
        entities=(
            TelegramEntity("italic", 0, _utf16(note)),
            *(replace(entity, offset=entity.offset + shift) for entity in card.entities),
        ),
    )


class CoolingTracker:
    def __init__(
        self,
        store: Any,
        sink: Any,
        *,
        window_seconds: float,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.sink = sink
        self.window_seconds = window_seconds
        self.clock = clock

    async def observe(self, promotion: Promotion) -> None:
        temperature = promotion.temperature
        if temperature is None or self.window_seconds <= 0:
            return
        since = self.clock() - self.window_seconds
        for sent in self.store.sent_cards_since(promotion.source, promotion.id, since):
            try:
                await self._apply(sent, temperature)
            except DeliveryError as exc:
                logger.warning(
                    "cooling_update_failed",
                    extra={
                        "event": "cooling_update_failed",
                        "user_id": sent["user_id"],
                        "promotion_source": sent["source"],
                        "promotion_id": sent["native_id"],
                        "http_status": exc.status_code,
                        "error": str(exc)[:200],
                    },
                )
                if not exc.retryable and sent["state"] != "deleted" and temperature < 0:
                    # The message is gone or too old to delete; stop trying.
                    self._set_state(sent, "deleted")

    async def _apply(self, sent: dict[str, Any], temperature: int) -> None:
        state = sent["state"]
        if temperature < 0:
            await self.sink.delete_messages(sent["chat_id"], sent["message_ids"])
            self._set_state(sent, "deleted")
            self._log(sent, "deleted", temperature)
            return
        cooling = temperature < sent["delivered_temperature"]
        if cooling == (state == "cooling"):
            return
        card = card_from_payload(sent["card"])
        if cooling:
            card = with_cooling_note(card, sent["language"])
            limit = CAPTION_LIMIT if sent["kind"] == "photo" else TEXT_LIMIT
            if _utf16(card.text) > limit:
                return
        try:
            await self.sink.edit_card(sent["chat_id"], sent["message_ids"][0], sent["kind"], card)
        except DeliveryError as exc:
            if "not modified" not in str(exc):
                raise
        self._set_state(sent, "cooling" if cooling else "normal")
        self._log(sent, "cooling" if cooling else "recovered", temperature)

    def _set_state(self, sent: dict[str, Any], state: str) -> None:
        self.store.set_sent_card_state(sent["user_id"], sent["source"], sent["native_id"], state)

    @staticmethod
    def _log(sent: dict[str, Any], action: str, temperature: int) -> None:
        logger.info(
            "cooling_update",
            extra={
                "event": "cooling_update",
                "action": action,
                "user_id": sent["user_id"],
                "promotion_source": sent["source"],
                "promotion_id": sent["native_id"],
                "temperature": temperature,
                "delivered_temperature": sent["delivered_temperature"],
            },
        )
