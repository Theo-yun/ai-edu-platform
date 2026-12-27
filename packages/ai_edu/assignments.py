"""编程作业派发：教师发布作业，按学生账号与仓库名跟踪提交和测评状态。"""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone
from typing import Any

from .db import Database
from .events import utc_now
from .service import BadRequest

ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
REPO_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
LANGUAGES = {"python", "cpp"}


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _assignment_dict(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    due_at = _parse_time(row.get("due_at"))
    return {
        "assignment_id": row["assignment_id"],
        "title": row["title"],
        "description": row.get("description") or "",
        "repo_name": row["repo_name"],
        "language": row.get("language") or "python",
        "due_at": row["due_at"],
        "published": bool(row.get("published")),
        "created_by": row.get("created_by"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "overdue": bool(due_at and now > due_at),
    }


def _student_roster(db: Database) -> list[str]:
    rows = db.query(
        "SELECT DISTINCT account FROM users "
        "WHERE role = 'student' AND active = 1 AND account IS NOT NULL AND account <> '' "
        "ORDER BY account"
    )
    return [str(row["account"]) for row in rows]


def _student_emails(db: Database) -> dict[str, str]:
    rows = db.query(
        "SELECT account, email FROM users "
        "WHERE role = 'student' AND active = 1 AND account IS NOT NULL AND account <> ''"
    )
    return {
        str(row["account"]): str(row.get("email") or "").strip().lower()
        for row in rows
        if row.get("account")
    }


def _student_status(
    db: Database,
    db_row: dict[str, Any],
    account: str | None,
    now: datetime,
) -> dict[str, Any]:
    item = _assignment_dict(db_row, now)
    target_repo = f"{account}/{db_row['repo_name']}" if account else ""
    item["target_repo"] = target_repo
    item["submitted_at"] = None
    item["verdict"] = None
    item["assessment_id"] = None
    item["submission_status"] = "not_submitted"
    if not account:
        return item
    commit = db.query_one(
        "SELECT MAX(occurred_at) AS submitted_at FROM signals "
        "WHERE signal_type = 'code_commit' AND account = ? AND repo = ? AND occurred_at >= ?",
        [account, target_repo, db_row["created_at"]],
    )
    submitted_at = commit["submitted_at"] if commit else None
    grade = db.query_one(
        "SELECT assessment_id, verdict FROM grade_results "
        "WHERE account = ? AND repo = ? AND created_at >= ? "
        "ORDER BY created_at DESC, assessment_id DESC LIMIT 1",
        [account, target_repo, db_row["created_at"]],
    )
    item["submitted_at"] = submitted_at
    if grade:
        item["verdict"] = grade["verdict"]
        item["assessment_id"] = grade["assessment_id"]
        item["submission_status"] = "graded"
    elif submitted_at:
        item["submission_status"] = "submitted"
    elif item["overdue"]:
        item["submission_status"] = "overdue"
    return item


def _staff_stats(db: Database, db_row: dict[str, Any]) -> dict[str, Any]:
    roster = set(_student_roster(db))
    repo_name = str(db_row["repo_name"])
    targets = {f"{account}/{repo_name}": account for account in roster}
    submitted: set[str] = set()
    if targets:
        signal_rows = db.query(
            "SELECT DISTINCT account, repo FROM signals "
            "WHERE signal_type = 'code_commit' AND occurred_at >= ?",
            [db_row["created_at"]],
        )
        for row in signal_rows:
            account = str(row.get("account") or "")
            if account in roster and row.get("repo") in targets:
                submitted.add(account)
    graded: set[str] = set()
    passed: set[str] = set()
    grade_rows = db.query(
        "SELECT DISTINCT account, repo, verdict FROM grade_results WHERE created_at >= ?",
        [db_row["created_at"]],
    )
    for row in grade_rows:
        account = str(row.get("account") or "")
        repo = str(row.get("repo") or "")
        if account not in roster or not repo.endswith("/" + repo_name):
            continue
        if repo != f"{account}/{repo_name}":
            continue
        graded.add(account)
        if row.get("verdict") == "PASS":
            passed.add(account)
    return {
        "assigned": len(roster),
        "submitted": len(submitted),
        "graded": len(graded),
        "passed": len(passed),
    }


def list_assignments(db: Database, actor: dict[str, Any]) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    is_student = actor.get("role") == "student"
    where = " WHERE published = 1" if is_student else ""
    rows = db.query(
        f"SELECT * FROM assignments{where} ORDER BY published DESC, due_at ASC, assignment_id"
    )
    if is_student:
        account = str(actor.get("account") or "") or None
        return [_student_status(db, row, account, now) for row in rows]
    result: list[dict[str, Any]] = []
    for row in rows:
        item = _assignment_dict(row, now)
        item["stats"] = _staff_stats(db, row)
        result.append(item)
    return result


def save_assignment(
    db: Database,
    payload: dict[str, Any],
    *,
    actor: str,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise BadRequest("作业内容必须为对象")
    title = str(payload.get("title") or "").strip()
    description = str(payload.get("description") or "").strip()
    repo_name = str(payload.get("repo_name") or "").strip().lower()
    language = str(payload.get("language") or "python").strip().lower()
    due_at = _parse_time(payload.get("due_at"))
    if not title or len(title) > 200:
        raise BadRequest("作业标题必填且不超过 200 字")
    if len(description) > 4000:
        raise BadRequest("作业说明不超过 4000 字")
    if not REPO_NAME_RE.match(repo_name) or repo_name in {".", ".."}:
        raise BadRequest("仓库名仅允许小写字母、数字和 ._-，并以字母或数字开头")
    if language not in LANGUAGES:
        raise BadRequest("语言仅支持 python / cpp")
    if not due_at:
        raise BadRequest("请填写有效的截止时间")
    assignment_id = str(payload.get("assignment_id") or "").strip()
    if not assignment_id:
        assignment_id = "hw-" + secrets.token_hex(5)
    if not ID_RE.match(assignment_id):
        raise BadRequest("作业编号仅允许字母、数字和 ._-")
    published = 1 if payload.get("published", True) else 0
    now_text = utc_now()
    existing = db.query_one("SELECT * FROM assignments WHERE assignment_id = ?", [assignment_id])
    if existing and existing["repo_name"] != repo_name:
        submitted = _staff_stats(db, existing)["submitted"]
        if submitted:
            raise BadRequest("已有学生提交该作业，不能再修改仓库名")
    if existing:
        db.execute(
            "UPDATE assignments SET title = ?, description = ?, repo_name = ?, language = ?, "
            "due_at = ?, published = ?, updated_at = ? WHERE assignment_id = ?",
            [title, description, repo_name, language, _format_time(due_at), published, now_text, assignment_id],
        )
    else:
        db.execute(
            "INSERT INTO assignments "
            "(assignment_id, title, description, repo_name, language, due_at, published, created_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                assignment_id,
                title,
                description,
                repo_name,
                language,
                _format_time(due_at),
                published,
                actor,
                now_text,
                now_text,
            ],
        )
    row = db.query_one("SELECT * FROM assignments WHERE assignment_id = ?", [assignment_id])
    if not row:
        raise BadRequest("作业保存失败")
    now = datetime.now(timezone.utc)
    item = _assignment_dict(row, now)
    item["stats"] = _staff_stats(db, row)
    return item


def prepare_assignment_repos(
    db: Database,
    assignment_id: str,
    adapter: Any,
    *,
    accounts: list[str] | None = None,
) -> dict[str, Any]:
    """为指定或全部在读学生准备作业目标仓库，缺少时从课程模板生成。"""
    assignment_id = str(assignment_id or "").strip()
    row = db.query_one("SELECT * FROM assignments WHERE assignment_id = ?", [assignment_id])
    if not row:
        raise BadRequest("作业不存在")
    roster = _student_roster(db)
    emails = _student_emails(db)
    if accounts is None or not accounts:
        targets = roster
    else:
        targets = list(dict.fromkeys(str(account or "").strip().lower() for account in accounts if account))
        invalid = [account for account in targets if account not in roster]
        if invalid:
            raise BadRequest("以下账号不是在读学生：" + ", ".join(invalid))
        if not targets:
            raise BadRequest("至少指定一个学生账号")
    description = f"{row['title']} · 课程作业仓库"
    results: list[dict[str, str]] = []
    for account in targets:
        result = adapter.ensure_assignment_repo(
            account,
            str(row["repo_name"]),
            str(row.get("language") or "python"),
            description,
            emails.get(account, ""),
        )
        results.append({"account": account, "repo": f"{account}/{row['repo_name']}", **result})
    summary = {
        status: sum(1 for item in results if item.get("status") == status)
        for status in ("created", "existing", "skipped", "failed")
    }
    return {
        "assignment_id": assignment_id,
        "repo_name": row["repo_name"],
        "summary": summary,
        "results": results,
    }
