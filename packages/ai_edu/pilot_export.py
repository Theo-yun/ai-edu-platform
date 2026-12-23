"""真实试点数据导出：生成不可逆假名化的分析数据集与可核验 manifest。"""

from __future__ import annotations

import csv
import hashlib
import hmac
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

from .db import Database
from .events import utc_now

SCHEMA_VERSION = 1


def pseudonym(salt: str, namespace: str, value: str, length: int = 16) -> str:
    digest = hmac.new(salt.encode("utf-8"), f"{namespace}:{value}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{namespace}_{digest[:length]}"


def _parse_json(value: Any, fallback: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value) if value else fallback
    except (TypeError, ValueError):
        return fallback


def _time_filter(column: str, since: str | None, until: str | None) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if since:
        clauses.append(f"{column} >= ?")
        params.append(since)
    if until:
        clauses.append(f"{column} <= ?")
        params.append(until)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def _write_csv(path: Path, columns: list[str], rows: Iterable[dict[str, Any]]) -> int:
    count = 0
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in columns})
            count += 1
    return count


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def export_pilot_dataset(
    db: Database,
    out_dir: str | Path,
    *,
    salt: str,
    cohort_id: str,
    since: str | None = None,
    until: str | None = None,
) -> dict[str, Any]:
    """导出假名化 CSV；out_dir 必须不存在或为空，避免覆盖历史快照。"""
    if len(salt) < 16:
        raise ValueError("假名化盐至少 16 个字符，建议使用随机 32 字节并单独保管")
    if not cohort_id.strip():
        raise ValueError("cohort_id 必填")
    destination = Path(out_dir)
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError(f"输出目录非空，请为每次快照使用新目录: {destination}")
    destination.mkdir(parents=True, exist_ok=True)

    identity_rows = db.query("SELECT account, student_no FROM identities ORDER BY account")
    account_to_pid: dict[str, str] = {}
    student_to_pid: dict[str, str] = {}
    participant_ids: set[str] = set()
    for row in identity_rows:
        account = str(row.get("account") or "")
        student_no = str(row.get("student_no") or "")
        pid = pseudonym(salt, "p", student_no or account)
        participant_ids.add(pid)
        if account:
            account_to_pid[account] = pid
        if student_no:
            student_to_pid[student_no] = pid

    users = db.query("SELECT account, student_no, active, created_at FROM users WHERE role = 'student'")
    user_active: dict[str, bool] = {}
    for row in users:
        pid = account_to_pid.get(str(row.get("account") or "")) or student_to_pid.get(str(row.get("student_no") or ""))
        if pid:
            user_active[pid] = bool(row.get("active"))

    where, params = _time_filter("occurred_at", since, until)
    signal_rows = db.query(f"SELECT * FROM signals{where} ORDER BY occurred_at, signal_id", params)
    signals: list[dict[str, Any]] = []
    participant_stats: dict[str, Counter[str]] = defaultdict(Counter)
    repo_stats: dict[tuple[str, str], dict[str, Any]] = {}
    for row in signal_rows:
        account = str(row.get("account") or "")
        pid = account_to_pid.get(account) or pseudonym(salt, "p", account)
        in_roster = account in account_to_pid
        payload = _parse_json(row.get("payload"), {})
        repo_id = pseudonym(salt, "repo", str(row.get("repo") or ""), 12)
        signal_type = str(row.get("signal_type") or "")
        exported = {
            "signal_id": pseudonym(salt, "sig", str(row.get("signal_id") or "")),
            "participant_id": pid,
            "in_roster": "true" if in_roster else "false",
            "signal_type": signal_type,
            "repo_id": repo_id,
            "occurred_at": row.get("occurred_at"),
            "source_event_id": pseudonym(salt, "evt", str(row.get("source_event_id") or "")),
            "commit_id": pseudonym(salt, "commit", str(payload.get("sha") or ""), 12) if payload.get("sha") else "",
            "branch": payload.get("branch", ""),
            "additions": payload.get("additions", ""),
            "deletions": payload.get("deletions", ""),
            "files_changed": payload.get("files_changed", ""),
            "run_id": payload.get("run_id", ""),
            "workflow": payload.get("workflow", ""),
            "conclusion": payload.get("conclusion", ""),
            "duration_ms": payload.get("duration_ms", ""),
            "tests_total": payload.get("tests_total", ""),
            "tests_failed": payload.get("tests_failed", ""),
            "coverage": payload.get("coverage", ""),
        }
        signals.append(exported)
        if in_roster:
            participant_stats[pid][signal_type] += 1
        key = (repo_id, pid)
        info = repo_stats.setdefault(
            key,
            {
                "repo_id": repo_id,
                "participant_id": pid,
                "in_roster": "true" if in_roster else "false",
                "signal_count": 0,
                "code_commits": 0,
                "build_tests": 0,
                "first_activity": exported["occurred_at"],
                "last_activity": exported["occurred_at"],
            },
        )
        info["signal_count"] += 1
        info["code_commits" if signal_type == "code_commit" else "build_tests"] += 1
        if info["first_activity"] > exported["occurred_at"]:
            info["first_activity"] = exported["occurred_at"]
        if info["last_activity"] < exported["occurred_at"]:
            info["last_activity"] = exported["occurred_at"]

    where, params = _time_filter("created_at", since, until)
    grade_rows = db.query(f"SELECT * FROM grade_results{where} ORDER BY created_at, assessment_id", params)
    assessments: list[dict[str, Any]] = []
    for row in grade_rows:
        account = str(row.get("account") or "")
        pid = account_to_pid.get(account) or (pseudonym(salt, "p", account) if account else "")
        in_roster = bool(account and account in account_to_pid)
        detail = _parse_json(row.get("detail"), {})
        nested = detail.get("detail") if isinstance(detail.get("detail"), dict) else {}
        runs = nested.get("runs") if isinstance(nested.get("runs"), list) else []
        reasons = _parse_json(row.get("reasons"), [])
        assessments.append(
            {
                "assessment_id": pseudonym(salt, "assess", str(row.get("assessment_id") or "")),
                "participant_id": pid,
                "in_roster": "true" if in_roster else "false",
                "repo_id": pseudonym(salt, "repo", str(row.get("repo") or ""), 12) if row.get("repo") else "",
                "commit_id": pseudonym(salt, "commit", str(row.get("commit_sha") or ""), 12) if row.get("commit_sha") else "",
                "verdict": row.get("verdict"),
                "manual_review": detail.get("manual_review", ""),
                "reason_primary": reasons[0] if isinstance(reasons, list) and reasons else "",
                "reason_all": ";".join(str(item) for item in reasons) if isinstance(reasons, list) else str(reasons),
                "runs_count": len(runs),
                "env_status": nested.get("env", ""),
                "created_at": row.get("created_at"),
            }
        )
        if pid and in_roster:
            participant_stats[pid]["assessments"] += 1
            participant_stats[pid][f"verdict_{row.get('verdict')}"] += 1

    where, params = _time_filter("submitted_at", since, until)
    exam_rows = db.query(f"SELECT * FROM exam_submissions{where} ORDER BY submitted_at, submission_id", params)
    exams: list[dict[str, Any]] = []
    for row in exam_rows:
        student_no = str(row.get("student_no") or "")
        pid = student_to_pid.get(student_no) or pseudonym(salt, "p", student_no)
        in_roster = student_no in student_to_pid
        exams.append(
            {
                "participant_id": pid,
                "in_roster": "true" if in_roster else "false",
                "exam_id": row.get("exam_id"),
                "score": row.get("score"),
                "submitted_at": row.get("submitted_at"),
            }
        )
        if in_roster:
            participant_stats[pid]["exam_submissions"] += 1

    where, params = _time_filter("created_at", since, until)
    skip_rows = db.query(f"SELECT * FROM identity_skips{where} ORDER BY created_at, skip_id", params)
    skips = [
        {
            "skip_id": pseudonym(salt, "skip", str(row.get("skip_id") or "")),
            "event_id": pseudonym(salt, "evt", str(row.get("event_id") or "")),
            "email_hash": pseudonym(salt, "email", str(row.get("email") or "").lower()),
            "reason": row.get("reason"),
            "created_at": row.get("created_at"),
        }
        for row in skip_rows
    ]

    participants = [
        {
            "participant_id": pid,
            "active": "true" if user_active.get(pid, True) else "false",
            "signals_total": participant_stats[pid]["code_commit"] + participant_stats[pid]["build_test"],
            "code_commits": participant_stats[pid]["code_commit"],
            "build_tests": participant_stats[pid]["build_test"],
            "assessments_total": participant_stats[pid]["assessments"],
            "passed": participant_stats[pid]["verdict_PASS"],
            "failed": participant_stats[pid]["verdict_FAIL"],
            "undetermined": participant_stats[pid]["verdict_UNDETERMINED"],
            "exam_submissions": participant_stats[pid]["exam_submissions"],
        }
        for pid in sorted(participant_ids)
    ]

    files_spec = {
        "participants.csv": (
            [
                "participant_id",
                "active",
                "signals_total",
                "code_commits",
                "build_tests",
                "assessments_total",
                "passed",
                "failed",
                "undetermined",
                "exam_submissions",
            ],
            participants,
        ),
        "repositories.csv": (
            [
                "repo_id",
                "participant_id",
                "in_roster",
                "signal_count",
                "code_commits",
                "build_tests",
                "first_activity",
                "last_activity",
            ],
            sorted(repo_stats.values(), key=lambda item: (item["participant_id"], item["repo_id"])),
        ),
        "signals.csv": (
            [
                "signal_id",
                "participant_id",
                "in_roster",
                "signal_type",
                "repo_id",
                "occurred_at",
                "source_event_id",
                "commit_id",
                "branch",
                "additions",
                "deletions",
                "files_changed",
                "run_id",
                "workflow",
                "conclusion",
                "duration_ms",
                "tests_total",
                "tests_failed",
                "coverage",
            ],
            signals,
        ),
        "assessments.csv": (
            [
                "assessment_id",
                "participant_id",
                "in_roster",
                "repo_id",
                "commit_id",
                "verdict",
                "manual_review",
                "reason_primary",
                "reason_all",
                "runs_count",
                "env_status",
                "created_at",
            ],
            assessments,
        ),
        "exams.csv": (["participant_id", "in_roster", "exam_id", "score", "submitted_at"], exams),
        "identity_skips.csv": (["skip_id", "event_id", "email_hash", "reason", "created_at"], skips),
    }

    file_manifest: dict[str, dict[str, Any]] = {}
    for name, (columns, rows) in files_spec.items():
        path = destination / name
        count = _write_csv(path, columns, rows)
        file_manifest[name] = {"rows": count, "size_bytes": path.stat().st_size, "sha256": _sha256_file(path)}

    queue_rows = db.query("SELECT status, COUNT(*) AS n FROM assessment_jobs GROUP BY status ORDER BY status")
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "cohort_id": cohort_id.strip(),
        "generated_at": utc_now(),
        "filters": {"since": since, "until": until},
        "privacy": {
            "pseudonymization": "HMAC-SHA256",
            "key_handling": "salt/key is not exported; keep it separately encrypted",
            "excluded_fields": [
                "display_name",
                "email",
                "account",
                "student_no",
                "commit_message",
                "exam_answers",
                "raw_repo_name",
                "raw_assessment_id",
            ],
        },
        "files": file_manifest,
        "queue_status_counts": {str(row["status"]): int(row["n"]) for row in queue_rows},
    }
    manifest_path = destination / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest
