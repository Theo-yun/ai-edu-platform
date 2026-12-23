"""派生结果重放与迁移一致性校验。

用法：
    python -m packages.ai_edu.replay --db sqlite:///./data/ai_edu.db
    python -m packages.ai_edu.replay --db postgresql://... --against sqlite:///./data/ai_edu.db
"""

from __future__ import annotations

import argparse
import json

from .db import Database
from .events import canonical_json, sha256_hex
from .signals import derive, load_identities, materialize, signal_digest


def digest_from_events(db: Database) -> dict:
    """不写库，直接从事件流计算期望摘要（用于跨库比对）。"""
    events = db.query("SELECT * FROM events ORDER BY seq")
    identities = load_identities(db)
    signals, skips = derive(events, identities)
    canonical = canonical_json(
        {
            "signals": [
                {
                    "signal_id": s["signal_id"],
                    "signal_type": s["signal_type"],
                    "account": s["account"],
                    "repo": s["repo"],
                    "occurred_at": s["occurred_at"],
                    "source_event_id": s["source_event_id"],
                    "payload": s["payload"],
                }
                for s in sorted(signals, key=lambda x: x["signal_id"])
            ],
            "skips": [
                {"skip_id": k["skip_id"], "email": k["email"], "reason": k["reason"]}
                for k in sorted(skips, key=lambda x: x["skip_id"])
            ],
        }
    )
    return {
        "digest": sha256_hex(canonical),
        "signals": len(signals),
        "skips": len(skips),
        "events": len(events),
    }


def replay(db: Database) -> dict:
    db.init_schema()
    before = signal_digest(db)
    expected_before = digest_from_events(db)
    materialize(db)
    after_materialized = signal_digest(db)
    after_expected = digest_from_events(db)
    consistent = (
        before["digest"] == after_materialized["digest"] == expected_before["digest"] == after_expected["digest"]
    )
    return {
        "ok": consistent,
        "before": before,
        "after": after_materialized,
        "expected": expected_before,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI_EDU 信号重放与 PostgreSQL 迁移校验")
    parser.add_argument("--db", default=None, help="主库 DSN（默认取 AI_EDU_DB_URL）")
    parser.add_argument("--against", default=None, help="对照库 DSN（迁移前 SQLite）")
    args = parser.parse_args(argv)

    db = Database(args.db)
    if args.against:
        other = Database(args.against)
        left = digest_from_events(db)
        right = digest_from_events(other)
        report = {"mode": "migration-compare", "primary": left, "baseline": right, "ok": left["digest"] == right["digest"]}
    else:
        report = replay(db)
        report["mode"] = "replay"

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
