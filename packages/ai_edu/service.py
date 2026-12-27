"""在线考试与自动测评结果的业务逻辑。"""

from __future__ import annotations

import json
import statistics
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .authz import Forbidden
from .db import Database
from .events import utc_now
from .grading import RunOutcome, judge
from .metrics import ASSESSMENT_VERDICTS, EXAM_SUBMISSIONS


class NotFound(Exception):
    pass


class BadRequest(Exception):
    pass


def get_exam_questions(db: Database, exam_id: str) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT question_id, exam_id, prompt, points FROM exam_questions WHERE exam_id = ? ORDER BY question_id",
        [exam_id],
    )
    if not rows:
        raise NotFound(f"exam {exam_id} not found")
    return rows


def _answer_matches(expected: str, given: str) -> bool:
    return " ".join(expected.split()).lower() == " ".join((given or "").split()).lower()


def submit_exam(db: Database, exam_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    student_no = str(payload.get("student_no") or "").strip()
    answers = payload.get("answers")
    if not student_no or not isinstance(answers, dict):
        raise BadRequest("student_no 与 answers 必填")
    questions = db.query(
        "SELECT question_id, answer_key, points FROM exam_questions WHERE exam_id = ? ORDER BY question_id",
        [exam_id],
    )
    if not questions:
        raise NotFound(f"exam {exam_id} not found")
    score = 0
    max_score = 0
    results: list[dict[str, Any]] = []
    for q in questions:
        points = int(q["points"])
        max_score += points
        correct = _answer_matches(q["answer_key"], str(answers.get(q["question_id"], "")))
        if correct:
            score += points
        results.append(
            {
                "question_id": q["question_id"],
                "correct": correct,
                "points": points,
                "earned": points if correct else 0,
            }
        )
    submission_id = "sub_" + uuid.uuid4().hex[:16]
    submitted_at = utc_now()
    db.insert_ignore(
        "exam_submissions",
        {
            "submission_id": submission_id,
            "exam_id": exam_id,
            "student_no": student_no,
            "answers": json.dumps(answers, ensure_ascii=False),
            "score": score,
            "submitted_at": submitted_at,
        },
        ["submission_id"],
    )
    EXAM_SUBMISSIONS.inc(exam_id=exam_id)
    return {
        "submission_id": submission_id,
        "exam_id": exam_id,
        "student_no": student_no,
        "score": score,
        "max_score": max_score,
        "submitted_at": submitted_at,
        "results": results,
    }


def record_assessment(db: Database, payload: dict[str, Any]) -> dict[str, Any]:
    assessment_id = str(payload.get("assessment_id") or "").strip()
    runs_raw = payload.get("runs")
    if not assessment_id or not isinstance(runs_raw, list):
        raise BadRequest("assessment_id 与 runs 列表必填")
    runs = [
        RunOutcome(
            status=str(r.get("status", "infra_error")),
            exit_code=r.get("exit_code"),
            duration_ms=int(r.get("duration_ms", 0)),
            failure_signature=str(r.get("failure_signature", "")),
            output_tail=str(r.get("output_tail", "")),
        )
        for r in runs_raw
        if isinstance(r, dict)
    ]
    verdict = judge(runs, env_ok=bool(payload.get("env_ok", True)), env_reason=str(payload.get("env_reason", "")))
    row = {
        "assessment_id": assessment_id,
        "account": payload.get("account"),
        "assignment": payload.get("assignment"),
        "repo": payload.get("repo"),
        "commit_sha": payload.get("commit_sha"),
        "verdict": verdict.verdict,
        "auto_verdict": verdict.verdict,
        "reasons": json.dumps(verdict.reasons, ensure_ascii=False),
        "detail": json.dumps(verdict.to_dict(), ensure_ascii=False),
        "created_at": utc_now(),
    }
    inserted = db.insert_ignore("grade_results", row, ["assessment_id"])
    ASSESSMENT_VERDICTS.inc(verdict=verdict.verdict)
    if not inserted:
        existing = get_assessment(db, assessment_id)
        return existing
    return get_assessment(db, assessment_id)


def _assessment_from_row(row: dict[str, Any]) -> dict[str, Any]:
    auto_verdict = row.get("auto_verdict") or row["verdict"]
    detail = json.loads(row["detail"])
    confirmed = bool(row.get("review_verdict"))
    detail["manual_review"] = bool(detail.get("manual_review")) and not confirmed
    detail["original_verdict"] = auto_verdict
    detail["manual_confirmed"] = confirmed
    return {
        "assessment_id": row["assessment_id"],
        "account": row["account"],
        "assignment": row["assignment"],
        "repo": row["repo"],
        "commit_sha": row["commit_sha"],
        "verdict": row["verdict"],
        "auto_verdict": auto_verdict,
        "manual_review": bool(detail.get("manual_review")),
        "manual_confirmed": confirmed,
        "review": {
            "verdict": row.get("review_verdict"),
            "note": row.get("review_note"),
            "reviewed_by": row.get("reviewed_by"),
            "reviewed_at": row.get("reviewed_at"),
        }
        if confirmed
        else None,
        "reasons": json.loads(row["reasons"]),
        "detail": detail,
        "created_at": row["created_at"],
    }


def get_assessment(db: Database, assessment_id: str) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM grade_results WHERE assessment_id = ?", [assessment_id])
    if not row:
        raise NotFound(f"assessment {assessment_id} not found")
    return _assessment_from_row(row)


def review_assessment(
    db: Database,
    assessment_id: str,
    payload: dict[str, Any],
    *,
    reviewed_by: str,
) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM grade_results WHERE assessment_id = ?", [assessment_id])
    if not row:
        raise NotFound(f"assessment {assessment_id} not found")
    auto_verdict = str(row.get("auto_verdict") or row.get("verdict") or "")
    if auto_verdict != "UNDETERMINED":
        raise BadRequest("只有自动结论为待确认的测评才需要人工复核")
    verdict = str(payload.get("verdict") or "").strip().upper()
    if verdict not in {"PASS", "FAIL"}:
        raise BadRequest("人工结论仅支持 PASS 或 FAIL")
    note = str(payload.get("note") or "").strip()
    if len(note) < 2 or len(note) > 1000:
        raise BadRequest("人工复核说明必填，长度需在 2-1000 字符之间")
    reviewed_at = utc_now()
    db.execute(
        "UPDATE grade_results SET auto_verdict = COALESCE(auto_verdict, verdict), verdict = ?, "
        "review_verdict = ?, review_note = ?, reviewed_by = ?, reviewed_at = ? "
        "WHERE assessment_id = ? AND COALESCE(auto_verdict, verdict) = 'UNDETERMINED'",
        [verdict, verdict, note, reviewed_by, reviewed_at, assessment_id],
    )
    return get_assessment(db, assessment_id)


def list_assessments(
    db: Database,
    limit: int = 50,
    verdict: str | None = None,
    account: str | None = None,
    repo: str | None = None,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if verdict:
        clauses.append("verdict = ?")
        params.append(verdict)
    if account:
        clauses.append("account = ?")
        params.append(account)
    if repo:
        clauses.append("repo = ?")
        params.append(repo)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.query(
        f"SELECT * FROM grade_results{where} ORDER BY created_at DESC, assessment_id LIMIT ?",
        [*params, limit],
    )
    return [_assessment_from_row(r) for r in rows]


def list_events(
    db: Database,
    limit: int = 100,
    event_type: str | None = None,
    account: str | None = None,
    repo: str | None = None,
    event_id: str | None = None,
) -> list[dict[str, Any]]:
    """按事件流倒序返回只追加事件（含 payload 解析），供前端事件流页面查看。"""
    clauses, params = [], []
    if event_type:
        clauses.append("event_type = ?")
        params.append(event_type)
    if account:
        # 既支持按实名邮箱过滤，也支持按学习账号（identities.account）过滤
        clauses.append("(actor_email = ? OR actor_email IN (SELECT email FROM identities WHERE account = ?))")
        params.extend([account, account])
    if repo:
        clauses.append("payload LIKE ?")
        params.append(f'%"repo":"{repo}"%')
    if event_id:
        clauses.append("event_id = ?")
        params.append(event_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.query(
        f"SELECT seq, event_id, event_type, source, occurred_at, ingested_at, actor_email, payload "
        f"FROM events{where} ORDER BY seq DESC LIMIT ?",
        [*params, limit],
    )
    for r in rows:
        r["payload"] = json.loads(r["payload"])
    return rows


def list_repos(db: Database, account: str | None = None) -> list[dict[str, Any]]:
    where = " WHERE account = ?" if account else ""
    rows = db.query(
        "SELECT repo, COUNT(*) AS signals, MAX(occurred_at) AS last_at, "
        "SUM(CASE WHEN signal_type = 'code_commit' THEN 1 ELSE 0 END) AS commits, "
        "SUM(CASE WHEN signal_type = 'build_test' THEN 1 ELSE 0 END) AS builds "
        f"FROM signals{where} GROUP BY repo ORDER BY last_at DESC, repo",
        [account] if account else [],
    )
    return [
        {
            "repo": r["repo"],
            "signals": int(r["signals"]),
            "commits": int(r["commits"] or 0),
            "builds": int(r["builds"] or 0),
            "last_at": r["last_at"],
        }
        for r in rows
    ]


def list_accounts(db: Database, account: str | None = None) -> list[dict[str, Any]]:
    """账号列表：实名信息（identities）左连接信号与测评统计，供下钻列表页使用。"""
    accounts: dict[str, dict[str, Any]] = {}

    def _entry(account_name: str) -> dict[str, Any]:
        return accounts.setdefault(
            account_name,
            {
                "account": account_name,
                "email": None,
                "display_name": None,
                "student_no": None,
                "signals": 0,
                "commits": 0,
                "builds": 0,
                "repos": 0,
                "assessments": 0,
                "last_at": None,
            },
        )

    if account:
        _entry(account)

    def _where(column: str) -> tuple[str, list[Any]]:
        return (f" WHERE {column} = ?", [account]) if account else ("", [])

    identity_where, identity_params = _where("account")
    for r in db.query(
        f"SELECT account, email, display_name, student_no FROM identities{identity_where}", identity_params
    ):
        entry = _entry(r["account"])
        entry["email"] = r["email"]
        entry["display_name"] = r["display_name"]
        entry["student_no"] = r["student_no"]

    signal_where, signal_params = _where("account")
    for r in db.query(
        "SELECT account, COUNT(*) AS signals, COUNT(DISTINCT repo) AS repos, MAX(occurred_at) AS last_at, "
        "SUM(CASE WHEN signal_type = 'code_commit' THEN 1 ELSE 0 END) AS commits, "
        "SUM(CASE WHEN signal_type = 'build_test' THEN 1 ELSE 0 END) AS builds "
        f"FROM signals{signal_where} GROUP BY account",
        signal_params,
    ):
        entry = _entry(r["account"])
        entry["signals"] = int(r["signals"])
        entry["repos"] = int(r["repos"] or 0)
        entry["commits"] = int(r["commits"] or 0)
        entry["builds"] = int(r["builds"] or 0)
        entry["last_at"] = r["last_at"]

    assessment_clauses = ["account IS NOT NULL"]
    assessment_params: list[Any] = []
    if account:
        assessment_clauses.append("account = ?")
        assessment_params.append(account)
    for r in db.query(
        "SELECT account, COUNT(*) AS count FROM grade_results WHERE "
        + " AND ".join(assessment_clauses)
        + " GROUP BY account",
        assessment_params,
    ):
        entry = _entry(r["account"])
        entry["assessments"] = int(r["count"])

    items = sorted(accounts.values(), key=lambda x: x["account"])
    items.sort(key=lambda x: x["last_at"] or "", reverse=True)
    return items


def _daily_activity(
    db: Database,
    days: int = 14,
    repo: str | None = None,
    account: str | None = None,
) -> list[dict[str, Any]]:
    """最近 N 天（含今天，UTC）每日派生信号数，缺失日期补 0，用于趋势图；支持按仓库/账号下钻。"""
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=days - 1)
    clauses = ["substr(occurred_at, 1, 10) >= ?"]
    params: list[Any] = [start.isoformat()]
    if repo:
        clauses.append("repo = ?")
        params.append(repo)
    if account:
        clauses.append("account = ?")
        params.append(account)
    rows = db.query(
        "SELECT substr(occurred_at, 1, 10) AS day, signal_type, COUNT(*) AS count "
        f"FROM signals WHERE {' AND '.join(clauses)} "
        "GROUP BY substr(occurred_at, 1, 10), signal_type",
        params,
    )
    by_day: dict[str, dict[str, int]] = {}
    for r in rows:
        by_day.setdefault(r["day"], {})[r["signal_type"]] = int(r["count"])
    series: list[dict[str, Any]] = []
    for offset in range(days):
        day = (start + timedelta(days=offset)).isoformat()
        counts = by_day.get(day, {})
        series.append(
            {
                "date": day,
                "code_commit": counts.get("code_commit", 0),
                "build_test": counts.get("build_test", 0),
            }
        )
    return series


def _iso_to_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def get_ops_summary(db: Database, started_at: float | None = None) -> dict[str, Any]:
    """运维页使用的轻量运行摘要（不暴露 Prometheus 全量指标文本）。"""
    event_types = [
        {"event_type": r["event_type"], "count": int(r["count"])}
        for r in db.query(
            "SELECT event_type, COUNT(*) AS count FROM events GROUP BY event_type ORDER BY count DESC, event_type"
        )
    ]
    lags: list[float] = []
    for r in db.query("SELECT occurred_at, ingested_at FROM events ORDER BY seq DESC LIMIT 50"):
        occurred = _iso_to_dt(r["occurred_at"])
        ingested = _iso_to_dt(r["ingested_at"])
        if occurred and ingested:
            lag = (ingested - occurred).total_seconds()
            # 仅统计实时接入样本：忽略回填/历史导入事件造成的超长间隔（>24h）
            if 0 <= lag <= 86400:
                lags.append(lag)
    latest_event = db.query_one("SELECT MAX(ingested_at) AS at FROM events")
    latest_signal = db.query_one("SELECT MAX(occurred_at) AS at FROM signals")
    latest_submission = db.query_one("SELECT MAX(submitted_at) AS at FROM exam_submissions")
    queue_counts = {status: 0 for status in ("pending", "running", "done", "failed")}
    oldest_pending = None
    for row in db.query(
        "SELECT status, COUNT(*) AS count, MIN(created_at) AS oldest "
        "FROM assessment_jobs GROUP BY status ORDER BY status"
    ):
        status = str(row["status"])
        queue_counts[status] = int(row["count"])
        if status == "pending":
            oldest_pending = _iso_to_dt(row["oldest"])
    oldest_age = (
        round(max(0.0, (datetime.now(timezone.utc) - oldest_pending).total_seconds()), 1)
        if oldest_pending
        else None
    )
    return {
        "generated_at": utc_now(),
        "db_backend": getattr(db, "backend", "unknown"),
        "uptime_seconds": round(time.time() - started_at, 1) if started_at else None,
        "latest_event_at": latest_event["at"] if latest_event else None,
        "latest_signal_at": latest_signal["at"] if latest_signal else None,
        "latest_submission_at": latest_submission["at"] if latest_submission else None,
        "event_types": event_types,
        "ingest_lag": {
            "samples": len(lags),
            "avg_seconds": round(statistics.mean(lags), 3) if lags else None,
            "max_seconds": round(max(lags), 3) if lags else None,
        },
        "assessment_queue": {
            **queue_counts,
            "oldest_pending_seconds": oldest_age,
        },
    }


def get_overview(db: Database, account: str | None = None) -> dict[str, Any]:
    """平台总览聚合：计数、信号分布、判分分布、仓库与账号、最近动态。

    ``account`` 非空时按学生本人范围裁剪（仅本人信号/测评/事件/答卷/仓库）。
    """

    def _count(table: str, where: str = "", params: list[Any] | None = None) -> int:
        row = db.query_one(f"SELECT COUNT(*) AS count FROM {table}{where}", params or [])
        return int(row["count"]) if row else 0

    if account:
        identity = db.query_one(
            "SELECT email, student_no FROM identities WHERE account = ? LIMIT 1", [account]
        ) or {}
        email = identity.get("email")
        student_no = identity.get("student_no")

        signal_where = " WHERE account = ?"
        verdict_where = " WHERE account = ?"
        signal_types = [
            {"signal_type": r["signal_type"], "count": int(r["count"])}
            for r in db.query(
                "SELECT signal_type, COUNT(*) AS count FROM signals WHERE account = ? "
                "GROUP BY signal_type ORDER BY count DESC, signal_type",
                [account],
            )
        ]
        verdicts = [
            {"verdict": r["verdict"], "count": int(r["count"])}
            for r in db.query(
                "SELECT verdict, COUNT(*) AS count FROM grade_results WHERE account = ? "
                "GROUP BY verdict ORDER BY count DESC, verdict",
                [account],
            )
        ]
        events_count = _count("events", " WHERE actor_email = ?", [email]) if email else 0
        submissions_count = _count("exam_submissions", " WHERE student_no = ?", [student_no]) if student_no else 0
        counts = {
            "events": events_count,
            "signals": _count("signals", signal_where, [account]),
            "identities": 1 if identity else 0,
            "assessments": _count("grade_results", verdict_where, [account]),
            "exam_questions": _count("exam_questions"),
            "exam_submissions": submissions_count,
        }
        daily = _daily_activity(db, account=account)
        repos = list_repos(db, account=account)
        accounts = list_accounts(db, account=account)
        recent_signals = list_signals(db, account=account, limit=8)
        recent_assessments = list_assessments(db, account=account, limit=5)
    else:
        signal_types = [
            {"signal_type": r["signal_type"], "count": int(r["count"])}
            for r in db.query(
                "SELECT signal_type, COUNT(*) AS count FROM signals GROUP BY signal_type ORDER BY count DESC, signal_type"
            )
        ]
        verdicts = [
            {"verdict": r["verdict"], "count": int(r["count"])}
            for r in db.query(
                "SELECT verdict, COUNT(*) AS count FROM grade_results GROUP BY verdict ORDER BY count DESC, verdict"
            )
        ]
        counts = {
            "events": _count("events"),
            "signals": _count("signals"),
            "identities": _count("identities"),
            "assessments": _count("grade_results"),
            "exam_questions": _count("exam_questions"),
            "exam_submissions": _count("exam_submissions"),
        }
        daily = _daily_activity(db)
        repos = list_repos(db)
        accounts = list_accounts(db)
        recent_signals = list_signals(db, limit=8)
        recent_assessments = list_assessments(db, limit=5)

    return {
        "generated_at": utc_now(),
        "scope": {"account": account, "personal": bool(account)},
        "counts": counts,
        "signal_types": signal_types,
        "verdicts": verdicts,
        "daily_activity": daily,
        "repos": repos,
        "accounts": accounts,
        "recent_signals": recent_signals,
        "recent_assessments": recent_assessments,
    }


def _verdict_rows(db: Database, repo: str | None = None, account: str | None = None) -> list[dict[str, Any]]:
    clauses, params = [], []
    if repo:
        clauses.append("repo = ?")
        params.append(repo)
    if account:
        clauses.append("account = ?")
        params.append(account)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return [
        {"verdict": r["verdict"], "count": int(r["count"])}
        for r in db.query(
            f"SELECT verdict, COUNT(*) AS count FROM grade_results{where} GROUP BY verdict ORDER BY count DESC, verdict",
            params,
        )
    ]


def list_signals(
    db: Database,
    signal_type: str | None = None,
    account: str | None = None,
    limit: int = 100,
    repo: str | None = None,
    date: str | None = None,
    source_event_id: str | None = None,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if signal_type:
        clauses.append("signal_type = ?")
        params.append(signal_type)
    if account:
        clauses.append("account = ?")
        params.append(account)
    if repo:
        clauses.append("repo = ?")
        params.append(repo)
    if date:
        clauses.append("substr(occurred_at, 1, 10) = ?")
        params.append(date)
    if source_event_id:
        clauses.append("source_event_id = ?")
        params.append(source_event_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.query(
        f"SELECT signal_id, signal_type, account, repo, occurred_at, source_event_id, payload "
        f"FROM signals{where} ORDER BY occurred_at DESC, signal_id LIMIT ?",
        [*params, limit],
    )
    for r in rows:
        r["payload"] = json.loads(r["payload"])
    return rows


def get_repo_detail(db: Database, repo: str, account: str | None = None) -> dict[str, Any]:
    """仓库下钻详情：活动统计、CI 结论分布、14 天趋势、贡献者、最近提交/构建/测评。

    ``account`` 非空时仅返回该学生本人在此仓库的数据；若仓库存在但本人未参与则拒绝访问。
    """
    global_row = db.query_one(
        "SELECT (SELECT COUNT(*) FROM signals WHERE repo = ?) AS signals, "
        "(SELECT COUNT(*) FROM grade_results WHERE repo = ?) AS assessments",
        [repo, repo],
    )
    if not global_row or (int(global_row["signals"]) == 0 and int(global_row["assessments"]) == 0):
        raise NotFound(f"repo {repo} not found")

    signal_scope = "repo = ?" + (" AND account = ?" if account else "")
    signal_scope_params: list[Any] = [repo, account] if account else [repo]
    if account:
        own = db.query_one(
            "SELECT (SELECT COUNT(*) FROM signals WHERE repo = ? AND account = ?) AS signals, "
            "(SELECT COUNT(*) FROM grade_results WHERE repo = ? AND account = ?) AS assessments",
            [repo, account, repo, account],
        )
        if not own or (int(own["signals"]) == 0 and int(own["assessments"]) == 0):
            raise Forbidden("无权查看该仓库")

    total_row = db.query_one(
        f"SELECT COUNT(*) AS count, MAX(occurred_at) AS last_at FROM signals WHERE {signal_scope}",
        signal_scope_params,
    )
    total_signals = int(total_row["count"]) if total_row else 0
    assessment_scope = "repo = ?" + (" AND account = ?" if account else "")
    assessment_scope_params: list[Any] = [repo, account] if account else [repo]
    assessment_row = db.query_one(
        f"SELECT COUNT(*) AS count FROM grade_results WHERE {assessment_scope}", assessment_scope_params
    )
    total_assessments = int(assessment_row["count"]) if assessment_row else 0

    signals = list_signals(db, repo=repo, account=account, limit=500)
    commits = [s for s in signals if s["signal_type"] == "code_commit"]
    builds = [s for s in signals if s["signal_type"] == "build_test"]

    conclusions: dict[str, int] = {}
    for s in builds:
        key = str((s.get("payload") or {}).get("conclusion") or "unknown")
        conclusions[key] = conclusions.get(key, 0) + 1
    conclusion_rows = [
        {"conclusion": key, "count": count}
        for key, count in sorted(conclusions.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    success = conclusions.get("success", 0)
    success_rate = round(success / len(builds) * 100, 1) if builds else None
    latest_build = builds[0] if builds else None
    latest_coverage = next(
        (
            s["payload"].get("coverage")
            for s in builds
            if isinstance(s.get("payload"), dict) and s["payload"].get("coverage") is not None
        ),
        None,
    )

    contributor_scope = "s.repo = ?" + (" AND s.account = ?" if account else "")
    contributor_params = [repo, account] if account else [repo]
    contributors = [
        {
            "account": r["account"],
            "display_name": r["display_name"],
            "student_no": r["student_no"],
            "signals": int(r["signals"]),
            "commits": int(r["commits"] or 0),
            "builds": int(r["builds"] or 0),
            "last_at": r["last_at"],
        }
        for r in db.query(
            "SELECT s.account AS account, MAX(i.display_name) AS display_name, MAX(i.student_no) AS student_no, "
            "COUNT(*) AS signals, "
            "SUM(CASE WHEN s.signal_type = 'code_commit' THEN 1 ELSE 0 END) AS commits, "
            "SUM(CASE WHEN s.signal_type = 'build_test' THEN 1 ELSE 0 END) AS builds, "
            "MAX(s.occurred_at) AS last_at "
            "FROM signals s LEFT JOIN identities i ON i.account = s.account "
            f"WHERE {contributor_scope} GROUP BY s.account ORDER BY signals DESC, s.account",
            contributor_params,
        )
    ]

    return {
        "repo": repo,
        "generated_at": utc_now(),
        "last_at": total_row["last_at"] if total_row else None,
        "counts": {
            "signals": total_signals,
            "commits": len(commits),
            "builds": len(builds),
            "contributors": len(contributors),
            "assessments": total_assessments,
        },
        "ci": {
            "total": len(builds),
            "conclusions": conclusion_rows,
            "success_rate": success_rate,
            "latest": latest_build,
            "latest_coverage": latest_coverage,
        },
        "verdicts": _verdict_rows(db, repo=repo, account=account),
        "daily_activity": _daily_activity(db, repo=repo, account=account),
        "contributors": contributors,
        "recent_commits": commits[:12],
        "recent_builds": builds[:12],
        "recent_assessments": list_assessments(db, limit=10, repo=repo, account=account),
    }


def get_account_detail(db: Database, account: str, viewer_account: str | None = None) -> dict[str, Any]:
    """账号下钻详情：实名信息、活动统计、14 天趋势、参与仓库、最近信号与测评。"""
    if viewer_account is not None and viewer_account != account:
        raise Forbidden("无权查看他人账号")
    identity = db.query_one(
        "SELECT email, account, student_no, display_name FROM identities WHERE account = ? LIMIT 1",
        [account],
    )
    stats = db.query_one(
        "SELECT COUNT(*) AS signals, COUNT(DISTINCT repo) AS repos, MAX(occurred_at) AS last_at, "
        "SUM(CASE WHEN signal_type = 'code_commit' THEN 1 ELSE 0 END) AS commits, "
        "SUM(CASE WHEN signal_type = 'build_test' THEN 1 ELSE 0 END) AS builds "
        "FROM signals WHERE account = ?",
        [account],
    )
    assessment_row = db.query_one("SELECT COUNT(*) AS count FROM grade_results WHERE account = ?", [account])
    total_signals = int(stats["signals"]) if stats else 0
    total_assessments = int(assessment_row["count"]) if assessment_row else 0
    if identity is None and total_signals == 0 and total_assessments == 0:
        raise NotFound(f"account {account} not found")

    events = 0
    if identity and identity.get("email"):
        event_row = db.query_one("SELECT COUNT(*) AS count FROM events WHERE actor_email = ?", [identity["email"]])
        events = int(event_row["count"]) if event_row else 0

    repos = [
        {
            "repo": r["repo"],
            "signals": int(r["signals"]),
            "commits": int(r["commits"] or 0),
            "builds": int(r["builds"] or 0),
            "last_at": r["last_at"],
        }
        for r in db.query(
            "SELECT repo, COUNT(*) AS signals, MAX(occurred_at) AS last_at, "
            "SUM(CASE WHEN signal_type = 'code_commit' THEN 1 ELSE 0 END) AS commits, "
            "SUM(CASE WHEN signal_type = 'build_test' THEN 1 ELSE 0 END) AS builds "
            "FROM signals WHERE account = ? GROUP BY repo ORDER BY last_at DESC, repo",
            [account],
        )
    ]

    return {
        "account": account,
        "generated_at": utc_now(),
        "identity": {
            "account": account,
            "email": identity["email"] if identity else None,
            "display_name": identity["display_name"] if identity else None,
            "student_no": identity["student_no"] if identity else None,
        },
        "counts": {
            "signals": total_signals,
            "commits": int(stats["commits"] or 0) if stats else 0,
            "builds": int(stats["builds"] or 0) if stats else 0,
            "repos": int(stats["repos"] or 0) if stats else 0,
            "assessments": total_assessments,
            "events": events,
        },
        "last_at": stats["last_at"] if stats else None,
        "verdicts": _verdict_rows(db, account=account),
        "daily_activity": _daily_activity(db, account=account),
        "repos": repos,
        "recent_signals": list_signals(db, account=account, limit=15),
        "recent_assessments": list_assessments(db, limit=10, account=account),
    }
