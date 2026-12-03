from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class MediaReference:
    """Serializable pointer to untrusted source media or a resolved local asset."""

    kind: str
    source: str = ""
    chat_id: int | str | None = None
    message_id: int | None = None
    url: str | None = None
    path: str | None = None
    mime_type: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MediaReference":
        allowed = {
            "kind",
            "source",
            "chat_id",
            "message_id",
            "url",
            "path",
            "mime_type",
        }
        unknown = set(data) - allowed
        if unknown:
            raise ValueError(f"unknown media reference fields: {sorted(unknown)}")
        return cls(**data)


# Metadata a source sets when it re-emits a deal it already emitted.
REOBSERVATION_KEY = "reobservation"
# The deal became hot after a cold emission (re-checked for exceptional offers).
TEMPERATURE_REOBSERVATION = "temperature"
# Only the temperature changed shortly after emission (follow-up on delivered cards).
TEMPERATURE_UPDATE = "temperature_update"


@dataclass(slots=True)
class Promotion:
    id: str
    source: str
    title: str
    text: str = ""
    price: Decimal | None = None
    url: str | None = None
    urls: tuple[str, ...] = ()
    temperature: int | None = None
    timestamp: datetime = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)
    media: MediaReference | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["price"] = str(self.price) if self.price is not None else None
        data["timestamp"] = self.timestamp.astimezone(timezone.utc).isoformat()
        data["media"] = self.media.to_dict() if self.media is not None else None
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Promotion":
        copy = dict(data)
        if copy.get("price") is not None:
            copy["price"] = Decimal(str(copy["price"]))
        stamp = copy.get("timestamp")
        if isinstance(stamp, str):
            copy["timestamp"] = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        media = copy.get("media")
        if isinstance(media, dict):
            copy["media"] = MediaReference.from_dict(media)
        urls = copy.get("urls")
        if isinstance(urls, list):
            copy["urls"] = tuple(str(url) for url in urls)
        return cls(**copy)


class Decision(StrEnum):
    FORWARD = "forward"
    DISCARD = "discard"
    RETRY = "retry"


@dataclass(frozen=True, slots=True)
class Evaluation:
    decision: Decision
    reason: str


@dataclass(frozen=True, slots=True)
class PipelineResult:
    decision: Decision
    stage: str
    reason: str
    score: float | None = None
    exceptional: bool = False
    shadow_decision: Decision | None = None
    auto_forward_candidate: bool = False


@dataclass(frozen=True, slots=True)
class RetryJob:
    id: int
    user_id: str
    promotion: Promotion
    due_at: datetime
    expires_at: datetime
    attempts: int


@dataclass(frozen=True, slots=True)
class DeliveryJob:
    id: int
    user_id: str
    chat_id: int
    promotion: Promotion
    reason: str
    language: str
    attempts: int
    created_at: float
    next_attempt_at: float


@dataclass(frozen=True, slots=True)
class TelegramEntity:
    type: str
    offset: int
    length: int
    url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(frozen=True, slots=True)
class SentCard:
    """Telegram messages that carry one delivered card; the first is the card itself."""

    message_ids: tuple[int, ...]
    # "photo" when the card is a photo caption, "text" for a text message.
    kind: str


@dataclass(frozen=True, slots=True)
class TelegramButton:
    text: str
    url: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PreparedTelegramCard:
    text: str
    entities: tuple[TelegramEntity, ...]
    button_text: str | None
    button_url: str | None
    media_path: str | None = None
    media_mime_type: str | None = None
    followup_texts: tuple[str, ...] = ()
    # Optional entities per follow-up, aligned with followup_texts by index.
    followup_entities: tuple[tuple[TelegramEntity, ...], ...] = ()
    fallback: bool = False
    buttons: tuple[TelegramButton, ...] = ()
    # Public image shown as a large link preview when the card is sent as text.
    preview_url: str | None = None
