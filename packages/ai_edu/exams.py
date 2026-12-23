"""正式在线考试状态机：考试窗口、限次、服务端草稿、截止交卷与幂等提交。"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .authz import Forbidden
from .db import Database
from .metrics import EXAM_SUBMISSIONS
from .service import BadRequest, NotFound

SUBMIT_GRACE_SECONDS = 15
RESULT_POLICIES = {"immediate", "after_deadline", "never"}
MAX_ANSWER_CHARS = 5000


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


def _answers_match(expected: str, given: str) -> bool:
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
        "shuffle_questions": bool(row.get("shuffle_questions")),
        "published": bool(row.get("published", 1)),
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
    return [
        _exam_dict(row, now, 0 if not is_student else used.get(str(row["exam_id"]), 0))
        for row in rows
    ]


def _question_rows(db: Database, exam_id: str, order: list[str] | None = None) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT question_id, exam_id, prompt, answer_key, points FROM exam_questions WHERE exam_id = ? ORDER BY question_id",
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
        }
        for row in rows
    ]


def _clean_answers(rows: list[dict[str, Any]], answers: Any) -> dict[str, str]:
    if not isinstance(answers, dict):
        raise BadRequest("answers 必须是对象")
    valid_ids = {str(row["question_id"]) for row in rows}
    cleaned: dict[str, str] = {}
    for key, value in answers.items():
        qid = str(key)
        if qid not in valid_ids:
            continue
        text = "" if value is None else str(value)
        if len(text) > MAX_ANSWER_CHARS:
            raise BadRequest(f"题目 {qid} 的答案超过 {MAX_ANSWER_CHARS} 字符限制")
        cleaned[qid] = text
    return cleaned


def _grade(rows: list[dict[str, Any]], answers: dict[str, str]) -> tuple[int, int, list[dict[str, Any]]]:
    score = 0
    max_score = 0
    results: list[dict[str, Any]] = []
    for row in rows:
        points = int(row["points"])
        max_score += points
        correct = _answers_match(str(row["answer_key"]), str(answers.get(str(row["question_id"]), "")))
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
    return False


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
        "score = ?, max_score = ?, results = ?, updated_at = ? "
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
            "(attempt_id, exam_id, username, student_no, attempt_no, status, question_order, answers, started_at, deadline_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'in_progress', ?, '{}', ?, ?, ?, ?)",
            [
                attempt_id,
                exam_id,
                username,
                student_no,
                attempt_no,
                json.dumps(question_ids),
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


def save_draft(db: Database, attempt_id: str, actor: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    attempt = _get_attempt_row(db, attempt_id)
    _authorize_attempt(attempt, actor)
    now = datetime.now(timezone.utc)
    attempt = _auto_submit_expired(db, attempt, now)
    exam = _get_exam_row(db, str(attempt["exam_id"]))
    if attempt.get("status") != "in_progress":
        return _attempt_bundle(db, attempt, exam, now=now)
    order = json.loads(attempt.get("question_order") or "[]")
    rows = _question_rows(db, str(attempt["exam_id"]), order)
    answers = _clean_answers(rows, payload.get("answers") if isinstance(payload, dict) else None)
    now_text = _format_time(now)
    db.execute(
        "UPDATE exam_attempts SET answers = ?, last_saved_at = ?, updated_at = ? WHERE attempt_id = ? AND status = 'in_progress'",
        [json.dumps(answers, ensure_ascii=False), now_text, now_text, attempt_id],
    )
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
        stored.update(_clean_answers(rows, payload.get("answers")))
    reason = "student" if within_grace else "deadline"
    submitted_at = _format_time(now if within_grace else deadline)
    _submit_row(db, attempt_id, rows, stored, reason=reason, submitted_at=submitted_at)
    return _attempt_bundle(db, _get_attempt_row(db, attempt_id), exam, now=now)
