"""从事件流派生标准信号：code_commit 与 build_test。

铁律 2：身份映射不到就跳过并留下审计记录，宁可少记不能记错人。
铁律 5：派生结果完全由事件流决定，可重放、可重算。
"""

from __future__ import annotations

import json
from typing import Any, Iterable

from .db import Database
from .events import EVENT_CI_COMPLETED, EVENT_COMMIT_PUSHED, canonical_json, sha256_hex

SIGNAL_CODE_COMMIT = "code_commit"
SIGNAL_BUILD_TEST = "build_test"


def _norm_email(email: str | None) -> str:
    return (email or "").strip().lower()


def load_identities(db: Database) -> dict[str, dict[str, Any]]:
    rows = db.query("SELECT email, account, student_no, display_name FROM identities")
    return {_norm_email(r["email"]): r for r in rows if r.get("email")}


def derive(
    events: Iterable[dict[str, Any]], identities: dict[str, dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """纯函数：输入事件（按 seq 升序）与实名映射，输出 (signals, skips)。"""
    signals: list[dict[str, Any]] = []
    skips: list[dict[str, Any]] = []
    seen_signals: set[str] = set()

    for ev in events:
        payload = json.loads(ev["payload"]) if isinstance(ev["payload"], str) else ev["payload"]
        event_id = ev["event_id"]

        if ev["event_type"] == EVENT_COMMIT_PUSHED:
            repo = payload.get("repo", "")
            branch = payload.get("branch", "")
            for commit in payload.get("commits", []):
                email = _norm_email(commit.get("author_email"))
                sha = commit.get("sha", "")
                account = identities.get(email, {}).get("account") if email else None
                if not account:
                    skip_id = sha256_hex(f"skip|{event_id}|{sha}|{email}")[:24]
                    skips.append(
                        {
                            "skip_id": skip_id,
                            "event_id": event_id,
                            "email": email or "(empty)",
                            "reason": "unmapped_email",
                            "created_at": ev["ingested_at"],
                        }
                    )
                    continue
                signal_id = f"code_commit:{repo}:{sha}"
                if signal_id in seen_signals:
                    continue
                seen_signals.add(signal_id)
                signals.append(
                    {
                        "signal_id": signal_id,
                        "signal_type": SIGNAL_CODE_COMMIT,
                        "account": account,
                        "repo": repo,
                        "occurred_at": commit.get("timestamp") or ev["occurred_at"],
                        "source_event_id": event_id,
                        "payload": canonical_json(
                            {
                                "sha": sha,
                                "repo": repo,
                                "branch": branch,
                                "message": commit.get("message", ""),
                                "additions": int(commit.get("additions", 0)),
                                "deletions": int(commit.get("deletions", 0)),
                                "files_changed": int(commit.get("files_changed", 0)),
                            }
                        ),
                    }
                )

        elif ev["event_type"] == EVENT_CI_COMPLETED:
            repo = payload.get("repo", "")
            run_id = str(payload.get("run_id", ""))
            actor_email = _norm_email(payload.get("actor_email"))
            author_email = _norm_email(payload.get("commit_author_email"))
            actor_account = identities.get(actor_email, {}).get("account") if actor_email else None
            author_account = identities.get(author_email, {}).get("account") if author_email else None

            # 提交作者是归属依据；缺少作者时才使用操作者。两者映射到不同学生时拒绝归属。
            if author_email:
                account = author_account
                conflict = bool(actor_account and author_account and actor_account != author_account)
            else:
                account = actor_account
                conflict = False
            email_candidates = [author_email, actor_email]
            if conflict:
                account = None
            if not account:
                reason = "identity_conflict" if conflict else "unmapped_email"
                skip_id = sha256_hex(f"skip|{event_id}|{run_id}|{reason}|{email_candidates}")[:24]
                skips.append(
                    {
                        "skip_id": skip_id,
                        "event_id": event_id,
                        "email": "|".join(e for e in email_candidates if e) or "(empty)",
                        "reason": reason,
                        "created_at": ev["ingested_at"],
                    }
                )
                continue
            signal_id = f"build_test:{repo}:{run_id}"
            if signal_id in seen_signals:
                continue
            seen_signals.add(signal_id)
            conclusion = str(payload.get("conclusion", "")).lower()
            signals.append(
                {
                    "signal_id": signal_id,
                    "signal_type": SIGNAL_BUILD_TEST,
                    "account": account,
                    "repo": repo,
                    "occurred_at": payload.get("finished_at") or ev["occurred_at"],
                    "source_event_id": event_id,
                    "payload": canonical_json(
                        {
                            "run_id": run_id,
                            "repo": repo,
                            "workflow": payload.get("workflow", "ci"),
                            "sha": payload.get("commit_sha", ""),
                            "conclusion": conclusion,
                            "passed": conclusion == "success",
                            "duration_ms": int(payload.get("duration_ms", 0)),
                            "tests_total": int(payload.get("tests_total", 0)),
                            "tests_failed": int(payload.get("tests_failed", 0)),
                            "coverage": payload.get("coverage"),
                        }
                    ),
                }
            )
    return signals, skips


def materialize(db: Database) -> tuple[int, int]:
    """按事件流重建 signals 与 identity_skips 两张派生表。"""
    db.init_schema()
    events = db.query("SELECT * FROM events ORDER BY seq")
    identities = load_identities(db)
    signals, skips = derive(events, identities)
    signal_rows = [
        (
            s["signal_id"],
            s["signal_type"],
            s["account"],
            s["repo"],
            s["occurred_at"],
            s["source_event_id"],
            s["payload"],
        )
        for s in signals
    ]
    skip_rows = [
        (k["skip_id"], k["event_id"], k["email"], k["reason"], k["created_at"])
        for k in skips
    ]
    with db.connect() as conn:
        conn.execute("DELETE FROM signals")
        conn.execute("DELETE FROM identity_skips")
        if signal_rows:
            conn.executemany(
                "INSERT INTO signals (signal_id, signal_type, account, repo, occurred_at, source_event_id, payload) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                signal_rows,
            )
        if skip_rows:
            conn.executemany(
                "INSERT INTO identity_skips (skip_id, event_id, email, reason, created_at) VALUES (?, ?, ?, ?, ?)",
                skip_rows,
            )
    return len(signals), len(skips)


def materialize_events(db: Database, event_ids: Iterable[str]) -> tuple[int, int]:
    """实时增量物化指定事件；已有派生行保持不动，未完成写入可由重复投递自愈。"""
    ids = list(dict.fromkeys(str(event_id) for event_id in event_ids if event_id))
    if not ids:
        return 0, 0
    placeholders = ", ".join("?" for _ in ids)
    events = db.query(f"SELECT * FROM events WHERE event_id IN ({placeholders}) ORDER BY seq", ids)
    if not events:
        return 0, 0
    identities = load_identities(db)
    signals, skips = derive(events, identities)
    signal_rows = [
        (
            s["signal_id"],
            s["signal_type"],
            s["account"],
            s["repo"],
            s["occurred_at"],
            s["source_event_id"],
            s["payload"],
        )
        for s in signals
    ]
    skip_rows = [
        (k["skip_id"], k["event_id"], k["email"], k["reason"], k["created_at"])
        for k in skips
    ]
    inserted_signals = 0
    inserted_skips = 0
    with db.connect() as conn:
        if signal_rows:
            cur = conn.executemany(
                "INSERT INTO signals (signal_id, signal_type, account, repo, occurred_at, source_event_id, payload) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (signal_id) DO NOTHING",
                signal_rows,
            )
            inserted_signals = max(0, int(cur.rowcount or 0))
        if skip_rows:
            cur = conn.executemany(
                "INSERT INTO identity_skips (skip_id, event_id, email, reason, created_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT (skip_id) DO NOTHING",
                skip_rows,
            )
            inserted_skips = max(0, int(cur.rowcount or 0))
    return inserted_signals, inserted_skips


def signal_digest(db: Database) -> dict[str, Any]:
    """派生信号的规范化摘要，用于重放/迁移前后一致性比对。"""
    rows = db.query(
        "SELECT signal_id, signal_type, account, repo, occurred_at, source_event_id, payload "
        "FROM signals ORDER BY signal_id"
    )
    skip_rows = db.query("SELECT skip_id, email, reason FROM identity_skips ORDER BY skip_id")
    canonical = canonical_json({"signals": rows, "skips": skip_rows})
    return {
        "digest": sha256_hex(canonical),
        "signals": len(rows),
        "skips": len(skip_rows),
        "code_commit": sum(1 for r in rows if r["signal_type"] == SIGNAL_CODE_COMMIT),
        "build_test": sum(1 for r in rows if r["signal_type"] == SIGNAL_BUILD_TEST),
    }
