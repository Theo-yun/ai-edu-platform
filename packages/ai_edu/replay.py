"""派生结果重放与迁移一致性校验。

用法：
    python -m packages.ai_edu.replay --db sqlite:///./data/ai_edu.db
    python -m packages.ai_edu.replay --db postgresql://... --against sqlite:///./data/ai_edu.db
"""

from __future__ import annotations

import argparse
import json
import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from .db import Database
from .events import canonical_json, sha256_hex
from .signals import derive, load_identities, materialize

SIGNAL_FIELDS = (
    "signal_id",
    "signal_type",
    "account",
    "repo",
    "occurred_at",
    "source_event_id",
    "payload",
)
SKIP_FIELDS = ("skip_id", "email", "reason")


def _stored_rows(db: Database) -> tuple[list[dict], list[dict]]:
    signals = db.query(
        "SELECT signal_id, signal_type, account, repo, occurred_at, source_event_id, payload "
        "FROM signals ORDER BY signal_id"
    )
    skips = db.query("SELECT skip_id, email, reason FROM identity_skips ORDER BY skip_id")
    return signals, skips


def _expected_rows(db: Database) -> tuple[list[dict], list[dict], int]:
    events = db.query("SELECT * FROM events ORDER BY seq")
    identities = load_identities(db)
    derived_signals, derived_skips = derive(events, identities)
    signals = [{field: signal[field] for field in SIGNAL_FIELDS} for signal in derived_signals]
    skips = [{field: skip[field] for field in SKIP_FIELDS} for skip in derived_skips]
    return (
        sorted(signals, key=lambda row: row["signal_id"]),
        sorted(skips, key=lambda row: row["skip_id"]),
        len(events),
    )


def _digest(signals: list[dict], skips: list[dict], events: int | None = None) -> dict:
    canonical = canonical_json({"signals": signals, "skips": skips})
    result = {
        "digest": sha256_hex(canonical),
        "signals": len(signals),
        "skips": len(skips),
    }
    if events is not None:
        result["events"] = events
    else:
        result["code_commit"] = sum(1 for row in signals if row["signal_type"] == "code_commit")
        result["build_test"] = sum(1 for row in signals if row["signal_type"] == "build_test")
    return result


def _compare_rows(
    stored: list[dict],
    expected: list[dict],
    key: str,
    fields: tuple[str, ...],
    limit: int = 20,
) -> dict:
    """列出源库实际派生行与从事件流重新计算所得行的差异。"""
    stored_by_id = {row[key]: row for row in stored}
    expected_by_id = {row[key]: row for row in expected}
    missing = sorted(expected_by_id.keys() - stored_by_id.keys())
    unexpected = sorted(stored_by_id.keys() - expected_by_id.keys())
    changed = []
    for identifier in sorted(stored_by_id.keys() & expected_by_id.keys()):
        field_diffs = {
            field: {"stored": stored_by_id[identifier].get(field), "expected": expected_by_id[identifier].get(field)}
            for field in fields
            if stored_by_id[identifier].get(field) != expected_by_id[identifier].get(field)
        }
        if field_diffs:
            changed.append({"id": identifier, "fields": field_diffs})
    omitted = max(0, len(missing) - limit) + max(0, len(unexpected) - limit) + max(0, len(changed) - limit)
    return {
        "missing_count": len(missing),
        "unexpected_count": len(unexpected),
        "changed_count": len(changed),
        "missing_ids": missing[:limit],
        "unexpected_ids": unexpected[:limit],
        "changed": changed[:limit],
        "truncated": omitted > 0,
    }


def compare_rows(stored_signals: list[dict], stored_skips: list[dict], expected_signals: list[dict], expected_skips: list[dict]) -> dict:
    return {
        "signals": _compare_rows(stored_signals, expected_signals, "signal_id", SIGNAL_FIELDS),
        "skips": _compare_rows(stored_skips, expected_skips, "skip_id", SKIP_FIELDS),
    }


def with_database_name(dsn: str, database_name: str) -> str:
    """在 PostgreSQL DSN 中只替换数据库名，保留已编码的用户名、密码与查询参数。"""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", database_name):
        raise ValueError("database_name 仅允许字母、数字和下划线，且不能以数字开头")
    parsed = urlsplit(dsn)
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise ValueError("database_name 仅支持 PostgreSQL DSN")
    return urlunsplit((parsed.scheme, parsed.netloc, f"/{quote(database_name, safe='')}", parsed.query, parsed.fragment))


def _redact_error(message: str, *dsns: str | None) -> str:
    redacted = message
    for dsn in dsns:
        if not dsn:
            continue
        try:
            password = urlsplit(dsn).password
        except ValueError:
            password = None
        if password and len(password) >= 4:
            redacted = redacted.replace(password, "***").replace(unquote(password), "***")
    redacted = re.sub(r"(?i)(postgres(?:ql)?://[^:/@\s]+:)[^@\s]+@", r"\1***@", redacted)
    return redacted[:1000]


def digest_from_events(db: Database) -> dict:
    """不写库，直接从事件流计算期望摘要（用于跨库比对）。"""
    signals, skips, events = _expected_rows(db)
    return _digest(signals, skips, events)


def replay(db: Database) -> dict:
    db.init_schema()
    stored_before, stored_skips_before = _stored_rows(db)
    expected_signals, expected_skips, event_count = _expected_rows(db)
    before = _digest(stored_before, stored_skips_before)
    expected_before = _digest(expected_signals, expected_skips, event_count)
    differences_before = compare_rows(stored_before, stored_skips_before, expected_signals, expected_skips)
    materialize(db)
    stored_after, stored_skips_after = _stored_rows(db)
    after_materialized = _digest(stored_after, stored_skips_after)
    after_expected = digest_from_events(db)
    differences_after = compare_rows(stored_after, stored_skips_after, expected_signals, expected_skips)
    consistent = (
        before["digest"] == after_materialized["digest"] == expected_before["digest"] == after_expected["digest"]
    )
    return {
        "ok": consistent,
        "before": before,
        "after": after_materialized,
        "expected": expected_before,
        "differences": {"before": differences_before, "after": differences_after},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI_EDU 信号重放与 PostgreSQL 迁移校验")
    parser.add_argument("--db", default=None, help="主库 DSN（默认取 AI_EDU_DB_URL）")
    parser.add_argument(
        "--database-name",
        default=None,
        help="只替换主库 DSN 中的 PostgreSQL 数据库名；容器内可复用环境变量中的凭据",
    )
    parser.add_argument("--against", default=None, help="对照库 DSN（迁移前 SQLite）")
    args = parser.parse_args(argv)

    mode = "migration-compare" if args.against else "replay"
    dsn = args.db
    try:
        if args.database_name:
            base_dsn = args.db or Database().url
            dsn = with_database_name(base_dsn, args.database_name)
        db = Database(dsn)
        if args.against:
            other = Database(args.against)
            left = digest_from_events(db)
            right = digest_from_events(other)
            report = {
                "mode": mode,
                "primary": left,
                "baseline": right,
                "ok": left["digest"] == right["digest"],
            }
        else:
            report = replay(db)
            report["mode"] = mode
    except Exception as exc:  # 配置、连接或执行异常必须与“派生结果不一致”区分
        report = {
            "mode": mode,
            "ok": False,
            "error": {
                "type": type(exc).__name__,
                "message": _redact_error(str(exc), args.db, dsn),
            },
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
