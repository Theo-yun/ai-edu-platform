"""正式在线考试状态机：考试窗口、限次、服务端草稿、截止交卷与幂等提交。"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .assignments import assignment_audience
from .authz import Forbidden
from .db import Database
from .metrics import (
    EXAM_ACTIVE_ATTEMPTS,
    EXAM_AUTO_SUBMIT_TOTAL,
    EXAM_DRAFT_CONFLICTS,
    EXAM_OVERDUE_ATTEMPTS,
    EXAM_SUBMISSIONS,
)
from .service import BadRequest, NotFound

SUBMIT_GRACE_SECONDS = 15
RESULT_POLICIES = {"immediate", "after_deadline", "never"}
SCORE_POLICIES = {"latest", "first", "highest"}
QUESTION_TYPES = {"text", "single_choice", "multiple_choice", "code"}
ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
MAX_ANSWER_CHARS = 5000
AUDIENCE_TYPES = {"all", "class", "accounts"}


class DraftConflict(Exception):
    """客户端草稿版本落后于服务端，通常由同一账号的多个标签页并发编辑导致。"""


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _exam_target_accounts(db: Database, exam_id: str, audience_type: str = "all") -> list[str]:
    rows = db.query("SELECT account FROM exam_targets WHERE exam_id = ? ORDER BY account", [exam_id])
    if rows:
        return [str(row["account"]) for row in rows]
    if audience_type == "all":
        return sorted(str(item["account"]) for item in assignment_audience(db)["students"])
    return []


def _resolve_exam_audience(
    db: Database,
    raw_exam: dict[str, Any],
    existing: dict[str, Any] | None,
) -> tuple[str, str | None, list[str]]:
    raw_type = raw_exam.get("audience_type")
    if raw_type is None:
        audience_type = str(existing.get("audience_type") or "all") if existing else "all"
    else:
        audience_type = str(raw_type).strip().lower()
    if audience_type not in AUDIENCE_TYPES:
        raise BadRequest("考试对象类型仅支持 all / class / accounts")
    audience = assignment_audience(db)
    students = audience["students"]
    roster = {str(item["account"]) for item in students}
    if audience_type == "all":
        return audience_type, None, sorted(roster)
    if audience_type == "class":
        raw_class = raw_exam.get("class_name")
        if raw_class is None and existing:
            raw_class = existing.get("class_name")
        class_name = " ".join(str(raw_class or "").split())
        if not class_name or len(class_name) > 80:
            raise BadRequest("按班级发布考试时必须选择一个有效班级")
        accounts = sorted(
            str(item["account"]) for item in students if str(item["class_name"]) == class_name
        )
        if not accounts:
            raise BadRequest(f"班级“{class_name}”当前没有在读学生")
        return audience_type, class_name, accounts
    raw_accounts = raw_exam.get("accounts")
    if raw_accounts is None and existing:
        raw_accounts = _exam_target_accounts(db, str(existing["exam_id"]), "accounts")
    if not isinstance(raw_accounts, list):
        raise BadRequest("指定学生发布考试时 accounts 必须为账号数组")
    accounts = sorted(
        {
            str(account or "").strip().lower()
            for account in raw_accounts
            if str(account or "").strip()
        }
    )
    if not accounts:
        raise BadRequest("指定学生发布考试时至少选择一名学生")
    invalid = [account for account in accounts if account not in roster]
    if invalid:
        raise BadRequest("以下账号不是在读学生：" + ", ".join(invalid))
    return audience_type, None, accounts


def _answer_tokens(value: str) -> set[str]:
    return {item.upper() for item in re.split(r"[,，\s]+", value or "") if item}


def _normalize_code(value: str) -> str:
    lines = [line.rstrip() for line in (value or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def _answers_match(expected: str, given: str, question_type: str = "text") -> bool:
    if question_type == "single_choice":
        return (expected or "").strip().upper() == (given or "").strip().upper()
    if question_type == "multiple_choice":
        return _answer_tokens(expected) == _answer_tokens(given)
    if question_type == "code":
        return _normalize_code(expected) == _normalize_code(given)
    return " ".join(expected.split()).lower() == " ".join((given or "").split()).lower()


def _exam_dict(row: dict[str, Any], now: datetime, attempts_used: int = 0) -> dict[str, Any]:
    start_at = _parse_time(row["start_at"])
    end_at = _parse_time(row["end_at"])
    if not start_at or not end_at:
        raise BadRequest("考试时间配置无效")
    if now < start_at:
        availability = "upcoming"
    elif now > end_at:
        availability = "ended"
    else:
        availability = "active"
    allowed = max(1, int(row.get("attempts_allowed", 1)))
    remaining = max(0, allowed - attempts_used)
    audience_type = str(row.get("audience_type") or "all")
    class_name = row.get("class_name")
    audience_label = {
        "all": "全体在读学生",
        "class": str(class_name or "未分班"),
        "accounts": "指定学生",
    }.get(audience_type, "全体在读学生")
    return {
        "exam_id": row["exam_id"],
        "title": row["title"],
        "description": row.get("description") or "",
        "start_at": row["start_at"],
        "end_at": row["end_at"],
        "duration_minutes": int(row["duration_minutes"]),
        "attempts_allowed": allowed,
        "attempts_used": attempts_used,
        "attempts_remaining": remaining,
        "result_policy": row["result_policy"],
        "results_released_at": row.get("results_released_at"),
        "results_released": bool(row.get("results_released_at")),
        "pass_percent": int(row.get("pass_percent") or 60),
        "score_policy": row.get("score_policy") or "latest",
        "shuffle_questions": bool(row.get("shuffle_questions")),
        "published": bool(row.get("published", 1)),
        "audience_type": audience_type,
        "class_name": class_name,
        "audience_label": audience_label,
        "availability": availability,
        "can_start": bool(row.get("published", 1)) and availability == "active" and remaining > 0,
        "question_count": int(row.get("question_count") or 0),
        "max_score": int(row.get("max_score") or 0),
    }


def _get_exam_row(db: Database, exam_id: str) -> dict[str, Any]:
    row = db.query_one(
        "SELECT e.*, "
        "(SELECT COUNT(*) FROM exam_questions q WHERE q.exam_id = e.exam_id) AS question_count, "
        "(SELECT COALESCE(SUM(q.points), 0) FROM exam_questions q WHERE q.exam_id = e.exam_id) AS max_score "
        "FROM exams e WHERE e.exam_id = ?",
        [exam_id],
    )
    if not row:
        raise NotFound(f"exam {exam_id} not found")
    return row


def list_exams(db: Database, actor: dict[str, Any]) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    is_student = actor.get("role") == "student"
    where = " WHERE e.published = 1" if is_student else ""
    rows = db.query(
        "SELECT e.*, "
        "(SELECT COUNT(*) FROM exam_questions q WHERE q.exam_id = e.exam_id) AS question_count, "
        "(SELECT COALESCE(SUM(q.points), 0) FROM exam_questions q WHERE q.exam_id = e.exam_id) AS max_score "
        f"FROM exams e{where} ORDER BY e.start_at DESC, e.exam_id"
    )
    used = {
        str(row["exam_id"]): int(row["count"])
        for row in db.query(
            "SELECT exam_id, COUNT(*) AS count FROM exam_attempts WHERE username = ? GROUP BY exam_id",
            [str(actor.get("username") or "")],
        )
    }
    result: list[dict[str, Any]] = []
    username = str(actor.get("username") or "")
    for row in rows:
        if is_student:
            audience_type = str(row.get("audience_type") or "all")
            targets = _exam_target_accounts(db, str(row["exam_id"]), audience_type)
            if (audience_type != "all" or targets) and username not in targets:
                continue
        result.append(
            _exam_dict(row, now, 0 if not is_student else used.get(str(row["exam_id"]), 0))
        )
    return result


def _question_rows(db: Database, exam_id: str, order: list[str] | None = None) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT question_id, exam_id, prompt, answer_key, points, question_type, options "
        "FROM exam_questions WHERE exam_id = ? ORDER BY question_id",
        [exam_id],
    )
    if not rows:
        raise BadRequest("该考试暂无有效题目")
    if order:
        by_id = {str(row["question_id"]): row for row in rows}
        ordered = [by_id[qid] for qid in order if qid in by_id]
        if len(ordered) != len(rows):
            ordered.extend(row for row in rows if str(row["question_id"]) not in set(order))
        return ordered
    return rows


def _public_questions(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "question_id": row["question_id"],
            "exam_id": row["exam_id"],
            "prompt": row["prompt"],
            "points": int(row["points"]),
            "question_type": row.get("question_type") or "text",
            "options": json.loads(row.get("options") or "[]"),
        }
        for row in rows
    ]


def _clean_answers(rows: list[dict[str, Any]], answers: Any) -> dict[str, str]:
    if not isinstance(answers, dict):
        raise BadRequest("answers 必须是对象")
    by_id = {str(row["question_id"]): row for row in rows}
    cleaned: dict[str, str] = {}
    for key, value in answers.items():
        qid = str(key)
        if qid not in by_id:
            continue
        text = "" if value is None else str(value)
        if len(text) > MAX_ANSWER_CHARS:
            raise BadRequest(f"题目 {qid} 的答案超过 {MAX_ANSWER_CHARS} 字符限制")
        qtype = str(by_id[qid].get("question_type") or "text")
        if qtype == "single_choice":
            text = text.strip().upper()
        elif qtype == "multiple_choice":
            text = ",".join(sorted(_answer_tokens(text)))
        cleaned[qid] = text
    return cleaned


def _grade(rows: list[dict[str, Any]], answers: dict[str, str]) -> tuple[int, int, list[dict[str, Any]]]:
    score = 0
    max_score = 0
    results: list[dict[str, Any]] = []
    for row in rows:
        points = int(row["points"])
        max_score += points
        correct = _answers_match(
            str(row["answer_key"]),
            str(answers.get(str(row["question_id"]), "")),
            str(row.get("question_type") or "text"),
        )
        earned = points if correct else 0
        score += earned
        results.append(
            {
                "question_id": row["question_id"],
                "correct": correct,
                "points": points,
                "earned": earned,
            }
        )
    return score, max_score, results


def _reveal_results(exam: dict[str, Any], submitted_at: str | None, now: datetime) -> bool:
    policy = exam.get("result_policy") or "immediate"
    if policy == "immediate":
        return True
    if policy == "after_deadline":
        end_at = _parse_time(exam.get("end_at"))
        return bool(end_at and now >= end_at)
    return bool(exam.get("results_released_at"))


def _attempt_bundle(
    db: Database,
    attempt: dict[str, Any],
    exam: dict[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    order = json.loads(attempt.get("question_order") or "[]")
    rows = _question_rows(db, str(attempt["exam_id"]), order)
    deadline = _parse_time(attempt.get("deadline_at"))
    remaining = max(0, int((deadline - now).total_seconds())) if deadline else 0
    status = str(attempt["status"])
    answers = json.loads(attempt.get("answers") or "{}")
    results: list[dict[str, Any]] = []
    score: int | None = None
    reveal = status == "submitted" and _reveal_results(exam, attempt.get("submitted_at"), now)
    if status == "submitted":
        if reveal:
            score = int(attempt["score"]) if attempt.get("score") is not None else None
            results = json.loads(attempt.get("results") or "[]")
        else:
            score = None
    return {
        "attempt_id": attempt["attempt_id"],
        "exam": _exam_dict(exam, now, int(attempt["attempt_no"])),
        "status": status,
        "attempt_no": int(attempt["attempt_no"]),
        "revision": int(attempt.get("revision") or 0),
        "is_practice": bool(attempt.get("is_practice")),
        "student_no": attempt["student_no"],
        "started_at": attempt["started_at"],
        "deadline_at": attempt["deadline_at"],
        "server_now": _format_time(now),
        "remaining_seconds": remaining,
        "last_saved_at": attempt.get("last_saved_at"),
        "submitted_at": attempt.get("submitted_at"),
        "submit_reason": attempt.get("submit_reason"),
        "answers": answers if status == "in_progress" else {},
        "questions": _public_questions(rows),
        "score": score,
        "max_score": int(exam.get("max_score") or 0),
        "results": results,
        "results_revealed": reveal,
        "result_policy": exam.get("result_policy") or "immediate",
    }


def _get_attempt_row(db: Database, attempt_id: str) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM exam_attempts WHERE attempt_id = ?", [attempt_id])
    if not row:
        raise NotFound(f"exam attempt {attempt_id} not found")
    return row


def _authorize_attempt(attempt: dict[str, Any], actor: dict[str, Any]) -> None:
    if actor.get("role") in {"admin", "teacher"}:
        return
    if str(actor.get("username") or "") != str(attempt.get("username") or ""):
        raise Forbidden("无权访问他人的考试作答记录")


def _submit_row(
    db: Database,
    attempt_id: str,
    rows: list[dict[str, Any]],
    answers: dict[str, str],
    *,
    reason: str,
    submitted_at: str,
) -> bool:
    score, max_score, results = _grade(rows, answers)
    changed = db.execute(
        "UPDATE exam_attempts SET status = 'submitted', answers = ?, submitted_at = ?, submit_reason = ?, "
        "score = ?, max_score = ?, results = ?, revision = revision + 1, updated_at = ? "
        "WHERE attempt_id = ? AND status = 'in_progress'",
        [
            json.dumps(answers, ensure_ascii=False),
            submitted_at,
            reason,
            score,
            max_score,
            json.dumps(results, ensure_ascii=False),
            submitted_at,
            attempt_id,
        ],
    )
    if changed != 1:
        return False
    attempt = _get_attempt_row(db, attempt_id)
    inserted = db.insert_ignore(
        "exam_submissions",
        {
            "submission_id": attempt_id,
            "exam_id": attempt["exam_id"],
            "student_no": attempt["student_no"],
            "answers": json.dumps(answers, ensure_ascii=False),
            "score": score,
            "submitted_at": submitted_at,
        },
        ["submission_id"],
    )
    if inserted:
        EXAM_SUBMISSIONS.inc(exam_id=str(attempt["exam_id"]))
    return True


def _auto_submit_expired(db: Database, attempt: dict[str, Any], now: datetime) -> dict[str, Any]:
    deadline = _parse_time(attempt.get("deadline_at"))
    if attempt.get("status") != "in_progress" or not deadline or now <= deadline:
        return attempt
    order = json.loads(attempt.get("question_order") or "[]")
    rows = _question_rows(db, str(attempt["exam_id"]), order)
    answers = _clean_answers(rows, json.loads(attempt.get("answers") or "{}"))
    deadline_text = _format_time(deadline)
    _submit_row(db, str(attempt["attempt_id"]), rows, answers, reason="deadline", submitted_at=deadline_text)
    return _get_attempt_row(db, str(attempt["attempt_id"]))


def finalize_expired_attempts(
    db: Database,
    *,
    now: datetime | None = None,
    limit: int = 100,
) -> int:
    """服务端主动结算已截止 attempt；不依赖学生保持页面打开。"""
    current = now or datetime.now(timezone.utc)
    rows = db.query(
        "SELECT * FROM exam_attempts WHERE status = 'in_progress' AND deadline_at <= ? "
        "ORDER BY deadline_at LIMIT ?",
        [_format_time(current), max(1, min(int(limit), 1000))],
    )
    finalized = 0
    for attempt in rows:
        try:
            result = _auto_submit_expired(db, attempt, current)
            if result.get("status") == "submitted":
                finalized += 1
        except Exception as exc:  # noqa: BLE001 单条异常不得阻塞其他考生自动交卷
            print(f"[ai-edu] exam auto-submit failed for {attempt.get('attempt_id')}: {exc!r}", file=sys.stderr)
    update_exam_attempt_metrics(db, now=current)
    if finalized:
        EXAM_AUTO_SUBMIT_TOTAL.inc(finalized)
    return finalized


def update_exam_attempt_metrics(db: Database, *, now: datetime | None = None) -> None:
    current = now or datetime.now(timezone.utc)
    now_text = _format_time(current)
    active = db.query_one(
        "SELECT COUNT(*) AS count FROM exam_attempts "
        "WHERE status = 'in_progress' AND COALESCE(is_practice, 0) = 0"
    )
    overdue = db.query_one(
        "SELECT COUNT(*) AS count FROM exam_attempts "
        "WHERE status = 'in_progress' AND COALESCE(is_practice, 0) = 0 AND deadline_at <= ?",
        [now_text],
    )
    EXAM_ACTIVE_ATTEMPTS.set(int(active["count"]) if active else 0)
    EXAM_OVERDUE_ATTEMPTS.set(int(overdue["count"]) if overdue else 0)


class ExamAutoSubmitWorker:
    """定时扫描过期答卷，保证学生关闭浏览器后仍由服务端完成截止交卷。"""

    def __init__(self, db: Database, *, poll_seconds: float = 5.0):
        self.db = db
        self.poll_seconds = max(1.0, float(poll_seconds))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="exam-auto-submit", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                update_exam_attempt_metrics(self.db)
                finalized = finalize_expired_attempts(self.db)
                if finalized:
                    print(f"[ai-edu] exam auto-submit finalized {finalized} attempt(s)", flush=True)
            except Exception as exc:  # noqa: BLE001 worker 必须保持运行
                print(f"[ai-edu] exam auto-submit worker error: {exc!r}", file=sys.stderr)
            self._stop.wait(self.poll_seconds)


def current_attempt(db: Database, exam_id: str, actor: dict[str, Any]) -> dict[str, Any]:
    exam = _get_exam_row(db, exam_id)
    now = datetime.now(timezone.utc)
    attempt = db.query_one(
        "SELECT * FROM exam_attempts WHERE exam_id = ? AND username = ? ORDER BY attempt_no DESC LIMIT 1",
        [exam_id, str(actor.get("username") or "")],
    )
    if attempt:
        attempt = _auto_submit_expired(db, attempt, now)
    return {
        "exam": _exam_dict(exam, now, int(attempt["attempt_no"]) if attempt else 0),
        "attempt": _attempt_bundle(db, attempt, exam, now=now) if attempt else None,
    }


def start_attempt(
    db: Database,
    exam_id: str,
    actor: dict[str, Any],
    *,
    practice_student_no: str = "",
) -> dict[str, Any]:
    is_student = actor.get("role") == "student"
    username = str(actor.get("username") or "")
    student_no = str(actor.get("student_no") if is_student else (practice_student_no or f"practice-{username}")).strip()
    if not student_no:
        raise Forbidden("账号未绑定学号，请联系管理员")
    exam = _get_exam_row(db, exam_id)
    now = datetime.now(timezone.utc)
    start_at = _parse_time(exam["start_at"])
    end_at = _parse_time(exam["end_at"])
    if not start_at or not end_at:
        raise BadRequest("考试时间配置无效")
    if now < start_at:
        raise BadRequest("考试尚未开始")
    if now > end_at:
        raise BadRequest("考试已结束")
    if not exam.get("published"):
        raise BadRequest("考试尚未发布")
    if is_student:
        audience_type = str(exam.get("audience_type") or "all")
        targets = _exam_target_accounts(db, exam_id, audience_type)
        learning_account = str(actor.get("account") or username)
        if (audience_type != "all" or targets) and learning_account not in targets:
            raise Forbidden("该考试未派发给当前学生")

    existing = db.query_one(
        "SELECT * FROM exam_attempts WHERE exam_id = ? AND username = ? AND status = 'in_progress' ORDER BY attempt_no DESC LIMIT 1",
        [exam_id, username],
    )
    if existing:
        existing = _auto_submit_expired(db, existing, now)
        if existing.get("status") == "in_progress":
            return _attempt_bundle(db, existing, exam, now=now)

    used_row = db.query_one("SELECT COUNT(*) AS count, COALESCE(MAX(attempt_no), 0) AS max_no FROM exam_attempts WHERE exam_id = ? AND username = ?", [exam_id, username])
    used = int(used_row["count"]) if used_row else 0
    if is_student and used >= max(1, int(exam["attempts_allowed"])):
        raise BadRequest("已达到本场考试的最大作答次数")

    rows = _question_rows(db, exam_id)
    question_ids = [str(row["question_id"]) for row in rows]
    if exam.get("shuffle_questions"):
        question_ids.sort(key=lambda qid: hashlib.sha256(f"{username}:{qid}".encode()).hexdigest())
    attempt_id = "att_" + uuid.uuid4().hex[:20]
    deadline = min(now + timedelta(minutes=int(exam["duration_minutes"])), end_at)
    now_text = _format_time(now)
    attempt_no = int(used_row["max_no"] or 0) + 1 if used_row else 1
    try:
        db.execute(
            "INSERT INTO exam_attempts "
            "(attempt_id, exam_id, username, student_no, attempt_no, status, question_order, answers, "
            "is_practice, started_at, deadline_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'in_progress', ?, '{}', ?, ?, ?, ?, ?)",
            [
                attempt_id,
                exam_id,
                username,
                student_no,
                attempt_no,
                json.dumps(question_ids),
                0 if is_student else 1,
                now_text,
                _format_time(deadline),
                now_text,
                now_text,
            ],
        )
    except Exception:
        # 双击/并发开始请求由唯一键兜底：若另一请求已创建同一次 attempt，返回已存在记录。
        existing = db.query_one(
            "SELECT * FROM exam_attempts WHERE exam_id = ? AND username = ? AND attempt_no = ?",
            [exam_id, username, attempt_no],
        )
        if not existing:
            raise
        return _attempt_bundle(db, existing, exam, now=now)
    return _attempt_bundle(db, _get_attempt_row(db, attempt_id), exam, now=now)


def get_attempt(db: Database, attempt_id: str, actor: dict[str, Any]) -> dict[str, Any]:
    attempt = _get_attempt_row(db, attempt_id)
    _authorize_attempt(attempt, actor)
    now = datetime.now(timezone.utc)
    attempt = _auto_submit_expired(db, attempt, now)
    exam = _get_exam_row(db, str(attempt["exam_id"]))
    return _attempt_bundle(db, attempt, exam, now=now)


def _require_revision(payload: dict[str, Any], attempt: dict[str, Any]) -> int:
    if "revision" not in payload:
        EXAM_DRAFT_CONFLICTS.inc()
        raise DraftConflict("草稿缺少版本号，请刷新页面后继续作答")
    try:
        expected = int(payload["revision"])
    except (TypeError, ValueError) as exc:
        EXAM_DRAFT_CONFLICTS.inc()
        raise DraftConflict("草稿版本号无效，请刷新页面") from exc
    current = int(attempt.get("revision") or 0)
    if expected != current:
        EXAM_DRAFT_CONFLICTS.inc()
        raise DraftConflict("草稿已被其他窗口更新，请刷新页面后继续作答")
    return current


def save_draft(db: Database, attempt_id: str, actor: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    attempt = _get_attempt_row(db, attempt_id)
    _authorize_attempt(attempt, actor)
    now = datetime.now(timezone.utc)
    attempt = _auto_submit_expired(db, attempt, now)
    exam = _get_exam_row(db, str(attempt["exam_id"]))
    if attempt.get("status") != "in_progress":
        return _attempt_bundle(db, attempt, exam, now=now)
    if not isinstance(payload, dict):
        raise BadRequest("草稿请求必须为对象")
    current_revision = _require_revision(payload, attempt)
    order = json.loads(attempt.get("question_order") or "[]")
    rows = _question_rows(db, str(attempt["exam_id"]), order)
    answers = _clean_answers(rows, payload.get("answers") if isinstance(payload, dict) else None)
    now_text = _format_time(now)
    changed = db.execute(
        "UPDATE exam_attempts SET answers = ?, last_saved_at = ?, revision = revision + 1, updated_at = ? "
        "WHERE attempt_id = ? AND status = 'in_progress' AND revision = ?",
        [json.dumps(answers, ensure_ascii=False), now_text, now_text, attempt_id, current_revision],
    )
    if changed != 1:
        latest = _get_attempt_row(db, attempt_id)
        if latest.get("status") == "submitted":
            return _attempt_bundle(db, latest, exam, now=now)
        EXAM_DRAFT_CONFLICTS.inc()
        raise DraftConflict("草稿已被其他窗口更新，请刷新页面后继续作答")
    return _attempt_bundle(db, _get_attempt_row(db, attempt_id), exam, now=now)


def submit_attempt(db: Database, attempt_id: str, actor: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    attempt = _get_attempt_row(db, attempt_id)
    _authorize_attempt(attempt, actor)
    exam = _get_exam_row(db, str(attempt["exam_id"]))
    now = datetime.now(timezone.utc)
    if attempt.get("status") == "submitted":
        return _attempt_bundle(db, attempt, exam, now=now)
    deadline = _parse_time(attempt["deadline_at"])
    if not deadline:
        raise BadRequest("作答截止时间无效")
    order = json.loads(attempt.get("question_order") or "[]")
    rows = _question_rows(db, str(attempt["exam_id"]), order)
    stored = _clean_answers(rows, json.loads(attempt.get("answers") or "{}"))
    within_grace = now <= deadline + timedelta(seconds=SUBMIT_GRACE_SECONDS)
    if within_grace and isinstance(payload, dict) and "answers" in payload:
        _require_revision(payload, attempt)
        stored.update(_clean_answers(rows, payload.get("answers")))
    reason = "student" if within_grace else "deadline"
    submitted_at = _format_time(now if within_grace else deadline)
    _submit_row(db, attempt_id, rows, stored, reason=reason, submitted_at=submitted_at)
    return _attempt_bundle(db, _get_attempt_row(db, attempt_id), exam, now=now)


def _parse_question_options(raw: Any) -> list[dict[str, str]]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except ValueError:
            return []
    if not isinstance(raw, list):
        return []
    options: list[dict[str, str]] = []
    for item in raw:
        if isinstance(item, dict) and str(item.get("key") or "").strip():
            options.append({"key": str(item["key"]).strip().upper(), "text": str(item.get("text") or "").strip()})
        elif isinstance(item, str) and item.strip():
            options.append({"key": chr(65 + len(options)), "text": item.strip()})
    return options


def management_exams(db: Database) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    rows = db.query(
        "SELECT e.*, "
        "(SELECT COUNT(*) FROM exam_questions q WHERE q.exam_id = e.exam_id) AS question_count, "
        "(SELECT COALESCE(SUM(q.points), 0) FROM exam_questions q WHERE q.exam_id = e.exam_id) AS max_score "
        "FROM exams e ORDER BY e.start_at DESC, e.exam_id"
    )
    attempt_counts = {
        str(row["exam_id"]): int(row["count"])
        for row in db.query("SELECT exam_id, COUNT(*) AS count FROM exam_attempts GROUP BY exam_id")
    }
    result: list[dict[str, Any]] = []
    for row in rows:
        exam = _exam_dict(row, now, 0)
        exam_id = str(exam["exam_id"])
        exam["attempt_count"] = attempt_counts.get(exam_id, 0)
        exam["editable"] = exam["attempt_count"] == 0
        exam["target_accounts"] = _exam_target_accounts(
            db, exam_id, str(exam.get("audience_type") or "all")
        )
        if exam["audience_type"] == "accounts":
            exam["audience_label"] = f"指定学生（{len(exam['target_accounts'])} 人）"
        exam["questions"] = [
            {
                "question_id": q["question_id"],
                "prompt": q["prompt"],
                "answer_key": q["answer_key"],
                "points": int(q["points"]),
                "question_type": q.get("question_type") or "text",
                "options": _parse_question_options(q.get("options")),
            }
            for q in db.query(
                "SELECT question_id, prompt, answer_key, points, question_type, options "
                "FROM exam_questions WHERE exam_id = ? ORDER BY question_id",
                [exam_id],
            )
        ]
        result.append(exam)
    return result


def _validate_management_payload(db: Database, payload: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    raw_exam = payload.get("exam")
    raw_questions = payload.get("questions")
    if not isinstance(raw_exam, dict) or not isinstance(raw_questions, list) or not raw_questions:
        raise BadRequest("exam 与至少一道 questions 必填")
    exam_id = str(raw_exam.get("exam_id") or "").strip()
    title = str(raw_exam.get("title") or "").strip()
    if not ID_RE.match(exam_id) or not title:
        raise BadRequest("exam_id 与 title 必填，exam_id 仅允许字母数字和 ._-")
    start_at = _parse_time(raw_exam.get("start_at"))
    end_at = _parse_time(raw_exam.get("end_at"))
    if not start_at or not end_at or start_at >= end_at:
        raise BadRequest("start_at 与 end_at 必须为有效时间且开始早于结束")
    try:
        duration = int(raw_exam.get("duration_minutes") or 30)
        attempts = int(raw_exam.get("attempts_allowed") or 1)
    except (TypeError, ValueError) as exc:
        raise BadRequest("时长与次数必须为整数") from exc
    if not 1 <= duration <= 480 or not 1 <= attempts <= 20:
        raise BadRequest("作答时长需在 1-480 分钟，作答次数需在 1-20 次")
    policy = str(raw_exam.get("result_policy") or "immediate")
    if policy not in RESULT_POLICIES:
        raise BadRequest("result_policy 仅支持 immediate / after_deadline / never")
    try:
        pass_percent = int(raw_exam.get("pass_percent") or 60)
    except (TypeError, ValueError) as exc:
        raise BadRequest("及格线必须为整数百分比") from exc
    if not 1 <= pass_percent <= 100:
        raise BadRequest("及格线需在 1-100 之间")
    score_policy = str(raw_exam.get("score_policy") or "latest")
    if score_policy not in SCORE_POLICIES:
        raise BadRequest("score_policy 仅支持 latest / first / highest")
    existing = db.query_one("SELECT * FROM exams WHERE exam_id = ?", [exam_id])
    if existing and db.query_one("SELECT COUNT(*) AS count FROM exam_attempts WHERE exam_id = ?", [exam_id])["count"]:
        raise BadRequest("该考试已有作答记录，不能再修改考试或题目；请复制为新考试")
    audience_type, class_name, target_accounts = _resolve_exam_audience(db, raw_exam, existing)
    exam = {
        "exam_id": exam_id,
        "title": title[:200],
        "description": str(raw_exam.get("description") or "").strip()[:2000],
        "start_at": _format_time(start_at),
        "end_at": _format_time(end_at),
        "duration_minutes": duration,
        "attempts_allowed": attempts,
        "result_policy": policy,
        "pass_percent": pass_percent,
        "score_policy": score_policy,
        "shuffle_questions": 1 if raw_exam.get("shuffle_questions") else 0,
        "published": 1 if raw_exam.get("published", True) else 0,
        "audience_type": audience_type,
        "class_name": class_name,
        "_target_accounts": target_accounts,
    }
    questions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(raw_questions, start=1):
        if not isinstance(raw, dict):
            raise BadRequest(f"第 {index} 题格式无效")
        qid = str(raw.get("question_id") or f"{exam_id}-q{index}").strip()
        prompt = str(raw.get("prompt") or "").strip()
        answer_key = str(raw.get("answer_key") or "").strip()
        qtype = str(raw.get("question_type") or "text").strip()
        try:
            points = int(raw.get("points") or 0)
        except (TypeError, ValueError) as exc:
            raise BadRequest(f"第 {index} 题分值必须为整数") from exc
        if not ID_RE.match(qid) or qid in seen_ids:
            raise BadRequest(f"第 {index} 题 question_id 无效或重复")
        if not prompt or not answer_key or qtype not in QUESTION_TYPES or not 1 <= points <= 1000:
            raise BadRequest(f"第 {index} 题题干、答案、题型或分值无效")
        collision = db.query_one(
            "SELECT exam_id FROM exam_questions WHERE question_id = ? AND exam_id <> ?",
            [qid, exam_id],
        )
        if collision:
            raise BadRequest(f"question_id {qid} 已被其他考试使用")
        normalized_answer = answer_key.upper() if qtype in {"single_choice", "multiple_choice"} else answer_key
        options: list[dict[str, str]] = []
        if qtype in {"single_choice", "multiple_choice"}:
            options = _parse_question_options(raw.get("options"))
            keys = [item["key"] for item in options if item["key"] and item["text"]]
            if len(keys) < 2 or len(set(keys)) != len(keys):
                raise BadRequest(f"第 {index} 题选择题至少需要两个不重复选项")
            option_keys = set(keys)
            if qtype == "single_choice" and normalized_answer not in option_keys:
                raise BadRequest(f"第 {index} 题正确答案不在选项中")
            if qtype == "multiple_choice":
                answer_tokens = _answer_tokens(normalized_answer)
                if not answer_tokens or not answer_tokens.issubset(option_keys):
                    raise BadRequest(f"第 {index} 题多选答案必须全部来自选项")
                normalized_answer = ",".join(sorted(answer_tokens))
                options = [item for item in options if item["key"] in option_keys]
        if qtype == "code":
            normalized_answer = _normalize_code(answer_key)
        seen_ids.add(qid)
        questions.append(
            {
                "question_id": qid,
                "exam_id": exam_id,
                "prompt": prompt[:4000],
                "answer_key": normalized_answer,
                "points": points,
                "question_type": qtype,
                "options": json.dumps(options, ensure_ascii=False),
            }
        )
    return exam, questions


def save_exam_management(db: Database, payload: dict[str, Any]) -> dict[str, Any]:
    exam, questions = _validate_management_payload(db, payload)
    now_text = _format_time(datetime.now(timezone.utc))
    with db.connect() as conn:
        existing = conn.execute("SELECT exam_id FROM exams WHERE exam_id = ?", [exam["exam_id"]]).fetchone()
        if existing:
            conn.execute(
                "UPDATE exams SET title = ?, description = ?, start_at = ?, end_at = ?, duration_minutes = ?, "
                "attempts_allowed = ?, result_policy = ?, shuffle_questions = ?, published = ?, "
                "audience_type = ?, class_name = ?, pass_percent = ?, score_policy = ?, updated_at = ? "
                "WHERE exam_id = ?",
                [
                    exam["title"],
                    exam["description"],
                    exam["start_at"],
                    exam["end_at"],
                    exam["duration_minutes"],
                    exam["attempts_allowed"],
                    exam["result_policy"],
                    exam["shuffle_questions"],
                    exam["published"],
                    exam["audience_type"],
                    exam["class_name"],
                    exam["pass_percent"],
                    exam["score_policy"],
                    now_text,
                    exam["exam_id"],
                ],
            )
        else:
            conn.execute(
                "INSERT INTO exams "
                "(exam_id, title, description, start_at, end_at, duration_minutes, attempts_allowed, "
                "result_policy, shuffle_questions, published, audience_type, class_name, pass_percent, score_policy, "
                "created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    exam["exam_id"],
                    exam["title"],
                    exam["description"],
                    exam["start_at"],
                    exam["end_at"],
                    exam["duration_minutes"],
                    exam["attempts_allowed"],
                    exam["result_policy"],
                    exam["shuffle_questions"],
                    exam["published"],
                    exam["audience_type"],
                    exam["class_name"],
                    exam["pass_percent"],
                    exam["score_policy"],
                    now_text,
                    now_text,
                ],
            )
        conn.execute("DELETE FROM exam_targets WHERE exam_id = ?", [exam["exam_id"]])
        for account in exam["_target_accounts"]:
            conn.execute(
                "INSERT INTO exam_targets (exam_id, account) VALUES (?, ?)",
                [exam["exam_id"], account],
            )
        conn.execute("DELETE FROM exam_questions WHERE exam_id = ?", [exam["exam_id"]])
        for q in questions:
            conn.execute(
                "INSERT INTO exam_questions "
                "(question_id, exam_id, prompt, answer_key, points, question_type, options) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [q["question_id"], q["exam_id"], q["prompt"], q["answer_key"], q["points"], q["question_type"], q["options"]],
            )
    return next(item for item in management_exams(db) if item["exam_id"] == exam["exam_id"])


def release_exam_results(db: Database, exam_id: str) -> dict[str, Any]:
    exam = _get_exam_row(db, exam_id)
    if not exam.get("results_released_at"):
        db.execute(
            "UPDATE exams SET results_released_at = ?, updated_at = ? WHERE exam_id = ?",
            [_format_time(datetime.now(timezone.utc)), _format_time(datetime.now(timezone.utc)), exam_id],
        )
    return next(item for item in management_exams(db) if item["exam_id"] == exam["exam_id"])


def copy_exam(db: Database, source_exam_id: str, *, title: str | None = None) -> dict[str, Any]:
    source = _get_exam_row(db, source_exam_id)
    source_questions = _question_rows(db, source_exam_id)
    new_id = "exam-" + uuid.uuid4().hex[:10]
    new_title = (str(title or "").strip() or f"{source['title']}（副本）")[:200]
    raw_exam = {
        "exam_id": new_id,
        "title": new_title,
        "description": source.get("description") or "",
        "start_at": source["start_at"],
        "end_at": source["end_at"],
        "duration_minutes": source["duration_minutes"],
        "attempts_allowed": source["attempts_allowed"],
        "result_policy": source["result_policy"],
        "shuffle_questions": bool(source.get("shuffle_questions")),
        "published": False,
        "audience_type": source.get("audience_type") or "all",
        "class_name": source.get("class_name"),
        "accounts": _exam_target_accounts(db, source_exam_id, str(source.get("audience_type") or "all")),
        "pass_percent": source.get("pass_percent") or 60,
        "score_policy": source.get("score_policy") or "latest",
    }
    questions = []
    for index, row in enumerate(source_questions, start=1):
        questions.append(
            {
                "question_id": f"{new_id}-q{index}",
                "prompt": row["prompt"],
                "answer_key": row["answer_key"],
                "points": int(row["points"]),
                "question_type": row.get("question_type") or "text",
                "options": json.loads(row.get("options") or "[]"),
            }
        )
    return save_exam_management(db, {"exam": raw_exam, "questions": questions})


def exam_results(db: Database, exam_id: str) -> dict[str, Any]:
    exam = _get_exam_row(db, exam_id)
    rows = db.query(
        "SELECT a.*, COALESCE(u.display_name, '') AS display_name "
        "FROM exam_attempts a LEFT JOIN users u ON u.username = a.username "
        "WHERE a.exam_id = ? AND COALESCE(a.is_practice, 0) = 0 "
        "ORDER BY a.submitted_at DESC, a.student_no, a.attempt_no DESC",
        [exam_id],
    )
    assigned_accounts = _exam_target_accounts(
        db, exam_id, str(exam.get("audience_type") or "all")
    )
    question_rows = _question_rows(db, exam_id)
    per_question = {
        str(q["question_id"]): {
            "question_id": q["question_id"],
            "prompt": q["prompt"],
            "question_type": q.get("question_type") or "text",
            "points": int(q["points"]),
            "answered": 0,
            "correct": 0,
            "correct_rate": 0.0,
        }
        for q in question_rows
    }
    score_attempts_by_student: dict[str, list[tuple[int, int]]] = {}
    submitted_attempts = 0
    participant_usernames: set[str] = set()
    in_progress_usernames: set[str] = set()
    records: list[dict[str, Any]] = []
    for row in rows:
        username = str(row["username"])
        participant_usernames.add(username)
        results = json.loads(row.get("results") or "[]") if row.get("status") == "submitted" else []
        if row.get("status") == "submitted" and row.get("score") is not None:
            submitted_attempts += 1
            score_attempts_by_student.setdefault(username, []).append(
                (int(row["score"]), int(row["attempt_no"]))
            )
            answers = json.loads(row.get("answers") or "{}")
            for item in results:
                stat = per_question.get(str(item.get("question_id")))
                if not stat:
                    continue
                answered = bool(str(answers.get(str(item.get("question_id")), "")).strip())
                if not answered:
                    continue
                stat["answered"] += 1
                if item.get("correct"):
                    stat["correct"] += 1
        elif row.get("status") == "in_progress":
            in_progress_usernames.add(username)
        records.append(
            {
                "attempt_id": row["attempt_id"],
                "username": row["username"],
                "display_name": row.get("display_name") or "",
                "student_no": row["student_no"],
                "attempt_no": int(row["attempt_no"]),
                "status": row["status"],
                "is_practice": bool(row.get("is_practice")),
                "score": row.get("score"),
                "max_score": row.get("max_score") or int(exam["max_score"]),
                "started_at": row["started_at"],
                "submitted_at": row.get("submitted_at"),
                "submit_reason": row.get("submit_reason"),
            }
        )
    for stat in per_question.values():
        stat["correct_rate"] = round(stat["correct"] / stat["answered"] * 100, 1) if stat["answered"] else 0.0
    max_score = int(exam["max_score"] or 0)
    score_policy = str(exam.get("score_policy") or "latest")
    effective_scores: list[int] = []
    for attempts in score_attempts_by_student.values():
        if score_policy == "first":
            effective_scores.append(min(attempts, key=lambda item: item[1])[0])
        elif score_policy == "highest":
            effective_scores.append(max(item[0] for item in attempts))
        else:
            effective_scores.append(max(attempts, key=lambda item: item[1])[0])
    pass_percent = int(exam.get("pass_percent") or 60)
    passed = [score for score in effective_scores if max_score and score / max_score * 100 >= pass_percent]
    distribution = {"0-59%": 0, "60-69%": 0, "70-79%": 0, "80-89%": 0, "90-100%": 0}
    for score in effective_scores:
        pct = score / max_score * 100 if max_score else 0
        if pct >= 90:
            distribution["90-100%"] += 1
        elif pct >= 80:
            distribution["80-89%"] += 1
        elif pct >= 70:
            distribution["70-79%"] += 1
        elif pct >= 60:
            distribution["60-69%"] += 1
        else:
            distribution["0-59%"] += 1
    return {
        "exam": _exam_dict(exam, datetime.now(timezone.utc), 0),
        "generated_at": _format_time(datetime.now(timezone.utc)),
        "summary": {
            "assigned": len(assigned_accounts),
            "participants": len(participant_usernames),
            "not_started": max(0, len(assigned_accounts) - len(participant_usernames)),
            "attempts_total": len(rows),
            "submitted": len(score_attempts_by_student),
            "submitted_attempts": submitted_attempts,
            "in_progress": len(in_progress_usernames),
            "in_progress_attempts": sum(1 for row in rows if row["status"] == "in_progress"),
            "average_score": round(sum(effective_scores) / len(effective_scores), 1) if effective_scores else None,
            "highest_score": max(effective_scores) if effective_scores else None,
            "lowest_score": min(effective_scores) if effective_scores else None,
            "pass_rate": round(len(passed) / len(effective_scores) * 100, 1) if effective_scores else None,
            "score_basis": f"{score_policy}_submitted_attempt_per_student",
            "pass_percent": pass_percent,
            "distribution": distribution,
        },
        "per_question": list(per_question.values()),
        "records": records,
    }
