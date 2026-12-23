"""标准化事件定义与追加写入（铁律 1：事件只追加，不改写）。

跨模块共享的小工具放在这里，避免循环依赖。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .db import Database

# 核心标准事件类型
EVENT_COMMIT_PUSHED = "commit.pushed"
EVENT_CI_COMPLETED = "ci.completed"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Event:
    event_type: str
    source: str
    occurred_at: str
    payload: dict[str, Any]
    actor_email: str | None = None
    event_id: str | None = None
    idempotency_key: str | None = None
    source_ref: str = ""

    def finalize(self) -> "Event":
        if self.idempotency_key is None:
            # 以内容指纹作为幂等键：重复投递（哪怕 delivery id 不同）不会产生第二条事件
            self.idempotency_key = sha256_hex(
                "|".join([self.event_type, self.source, self.source_ref or canonical_json(self.payload)])
            )
        if self.event_id is None:
            self.event_id = "evt_" + self.idempotency_key[:20]
        return self


@dataclass
class IngestResult:
    received: int = 0
    inserted: int = 0
    duplicates: int = 0
    event_ids: list[str] = field(default_factory=list)


def append_event(db: Database, event: Event) -> bool:
    """追加一条事件；幂等键冲突时静默忽略并返回 False。"""
    event.finalize()
    row = {
        "event_id": event.event_id,
        "idempotency_key": event.idempotency_key,
        "event_type": event.event_type,
        "source": event.source,
        "occurred_at": event.occurred_at,
        "ingested_at": utc_now(),
        "actor_email": (event.actor_email or "").strip().lower() or None,
        "payload": canonical_json(event.payload),
    }
    return db.insert_ignore("events", row, ["idempotency_key"])


def ingest_events(db: Database, events: list[Event]) -> IngestResult:
    db.init_schema()
    result = IngestResult()
    for event in events:
        result.received += 1
        event.finalize()
        if append_event(db, event):
            result.inserted += 1
            result.event_ids.append(event.event_id)
        else:
            result.duplicates += 1
    return result
