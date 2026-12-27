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
AUDIENCE_TYPES = {"all", "class", "accounts"}
UNASSIGNED_CLASS = "未分班"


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


def _class_label(value: Any) -> str:
    return " ".join(str(value or "").split()) or UNASSIGNED_CLASS


def _assignment_dict(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    due_at = _parse_time(row.get("due_at"))
    audience_type = str(row.get("audience_type") or "all")
    class_name = row.get("class_name")
    audience_label = {
        "all": "全体在读学生",
        "class": str(class_name or UNASSIGNED_CLASS),
        "accounts": "指定学生",
    }.get(audience_type, "全体在读学生")
    return {
        "assignment_id": row["assignment_id"],
        "title": row["title"],
        "description": row.get("description") or "",
        "repo_name": row["repo_name"],
        "language": row.get("language") or "python",
        "due_at": row["due_at"],
        "published": bool(row.get("published")),
        "audience_type": audience_type,
        "class_name": class_name,
        "audience_label": audience_label,
        "created_by": row.get("created_by"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "overdue": bool(due_at and now > due_at),
    }


def _student_rows(db: Database) -> list[dict[str, Any]]:
    return db.query(
        "SELECT DISTINCT account, display_name, student_no, class_name FROM users "
        "WHERE role = 'student' AND active = 1 AND account IS NOT NULL AND account <> '' "
        "ORDER BY class_name, account"
    )


def _student_roster(db: Database) -> list[str]:
    return [str(row["account"]) for row in _student_rows(db)]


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


def assignment_audience(db: Database) -> dict[str, Any]:
    rows = _student_rows(db)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        label = _class_label(row.get("class_name"))
        grouped.setdefault(label, []).append(
            {
                "account": str(row["account"]),
                "display_name": str(row.get("display_name") or row["account"]),
                "student_no": row.get("student_no"),
                "class_name": label,
            }
        )
    classes = [
        {"class_name": name, "count": len(grouped[name])}
        for name in sorted(grouped, key=lambda item: (item == UNASSIGNED_CLASS, item))
    ]
    students = [student for name in sorted(grouped) for student in grouped[name]]
    return {"classes": classes, "students": students}


def _target_accounts(db: Database, assignment_id: str) -> list[str]:
    rows = db.query(
        "SELECT account FROM assignment_targets WHERE assignment_id = ? ORDER BY account",
        [assignment_id],
    )
    return [str(row["account"]) for row in rows]


def _resolve_audience(
    db: Database,
    payload: dict[str, Any],
    existing: dict[str, Any] | None,
) -> tuple[str, str | None, list[str]]:
    raw_type = payload.get("audience_type")
    if raw_type is None:
        audience_type = str(existing.get("audience_type") or "all") if existing else "all"
    else:
        audience_type = str(raw_type).strip().lower()
    if audience_type not in AUDIENCE_TYPES:
        raise BadRequest("派发对象类型仅支持 all / class / accounts")

    students = _student_rows(db)
    roster = {str(row["account"]) for row in students}
    if audience_type == "all":
        return audience_type, None, sorted(roster)

    if audience_type == "class":
        raw_class = payload.get("class_name")
        if raw_class is None and existing:
            raw_class = existing.get("class_name")
        class_name = " ".join(str(raw_class or "").split())
        if not class_name or len(class_name) > 80:
            raise BadRequest("按班级派发时必须选择一个有效班级")
        accounts = sorted(
            str(row["account"])
            for row in students
            if _class_label(row.get("class_name")) == class_name
        )
        if not accounts:
            raise BadRequest(f"班级“{class_name}”当前没有在读学生")
        return audience_type, class_name, accounts

    raw_accounts = payload.get("accounts")
    if raw_accounts is None and existing:
        raw_accounts = _target_accounts(db, str(existing["assignment_id"]))
    if not isinstance(raw_accounts, list):
        raise BadRequest("指定学生派发时 accounts 必须为账号数组")
    accounts = sorted(
        {
            str(account or "").strip().lower()
            for account in raw_accounts
            if str(account or "").strip()
        }
    )
    if not accounts:
        raise BadRequest("指定学生派发时至少选择一名学生")
    invalid = [account for account in accounts if account not in roster]
    if invalid:
        raise BadRequest("以下账号不是在读学生：" + ", ".join(invalid))
    return audience_type, None, accounts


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
    roster = set(_target_accounts(db, str(db_row["assignment_id"])))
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
    if is_student:
        account = str(actor.get("account") or "") or None
        if not account:
            return []
        rows = db.query(
            "SELECT a.* FROM assignments a WHERE a.published = 1 AND EXISTS ("
            "SELECT 1 FROM assignment_targets t "
            "WHERE t.assignment_id = a.assignment_id AND t.account = ?"
            ") ORDER BY a.published DESC, a.due_at ASC, a.assignment_id",
            [account],
        )
        return [_student_status(db, row, account, now) for row in rows]
    rows = db.query("SELECT * FROM assignments ORDER BY published DESC, due_at ASC, assignment_id")
    result: list[dict[str, Any]] = []
    for row in rows:
        item = _assignment_dict(row, now)
        item["target_accounts"] = _target_accounts(db, str(row["assignment_id"]))
        if item["audience_type"] == "accounts":
            item["audience_label"] = f"指定学生（{len(item['target_accounts'])} 人）"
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
    audience_type, class_name, target_accounts = _resolve_audience(db, payload, existing)
    if existing and existing["repo_name"] != repo_name:
        submitted = _staff_stats(db, existing)["submitted"]
        if submitted:
            raise BadRequest("已有学生提交该作业，不能再修改仓库名")
    with db.connect() as conn:
        if existing:
            conn.execute(
                "UPDATE assignments SET title = ?, description = ?, repo_name = ?, language = ?, "
                "due_at = ?, published = ?, audience_type = ?, class_name = ?, updated_at = ? "
                "WHERE assignment_id = ?",
                [
                    title,
                    description,
                    repo_name,
                    language,
                    _format_time(due_at),
                    published,
                    audience_type,
                    class_name,
                    now_text,
                    assignment_id,
                ],
            )
        else:
            conn.execute(
                "INSERT INTO assignments "
                "(assignment_id, title, description, repo_name, language, due_at, published, "
                "audience_type, class_name, created_by, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    assignment_id,
                    title,
                    description,
                    repo_name,
                    language,
                    _format_time(due_at),
                    published,
                    audience_type,
                    class_name,
                    actor,
                    now_text,
                    now_text,
                ],
            )
        conn.execute("DELETE FROM assignment_targets WHERE assignment_id = ?", [assignment_id])
        for account in target_accounts:
            conn.execute(
                "INSERT INTO assignment_targets (assignment_id, account) VALUES (?, ?)",
                [assignment_id, account],
            )
    row = db.query_one("SELECT * FROM assignments WHERE assignment_id = ?", [assignment_id])
    if not row:
        raise BadRequest("作业保存失败")
    now = datetime.now(timezone.utc)
    item = _assignment_dict(row, now)
    item["target_accounts"] = target_accounts
    if audience_type == "accounts":
        item["audience_label"] = f"指定学生（{len(target_accounts)} 人）"
    item["stats"] = _staff_stats(db, row)
    return item


def prepare_assignment_repos(
    db: Database,
    assignment_id: str,
    adapter: Any,
    *,
    accounts: list[str] | None = None,
) -> dict[str, Any]:
    """为作业对象准备目标仓库，缺少时从课程模板生成。"""
    assignment_id = str(assignment_id or "").strip()
    row = db.query_one("SELECT * FROM assignments WHERE assignment_id = ?", [assignment_id])
    if not row:
        raise BadRequest("作业不存在")
    assignment_targets = set(_target_accounts(db, assignment_id))
    emails = _student_emails(db)
    if accounts is None or not accounts:
        targets = sorted(assignment_targets)
    else:
        targets = list(dict.fromkeys(str(account or "").strip().lower() for account in accounts if account))
        invalid = [account for account in targets if account not in assignment_targets]
        if invalid:
            raise BadRequest("以下账号不在作业派发范围：" + ", ".join(invalid))
        if not targets:
            raise BadRequest("至少指定一个学生账号")
    if not targets:
        raise BadRequest("该作业尚未派发给任何学生")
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
