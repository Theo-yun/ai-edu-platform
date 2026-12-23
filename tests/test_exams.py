"""正式在线考试状态机：窗口、限次、草稿、截止交卷、成绩策略与幂等。"""

from __future__ import annotations

import pytest

from packages.ai_edu.authz import Forbidden
from packages.ai_edu.exams import current_attempt, get_attempt, save_draft, start_attempt, submit_attempt
from packages.ai_edu.service import BadRequest

ALICE = {"username": "alice", "role": "student", "student_no": "2328921001"}
BOB = {"username": "bob", "role": "student", "student_no": "2328921002"}


def _seed_exam(db, **overrides):
    row = {
        "exam_id": "exam-1",
        "title": "正式考试",
        "description": "test",
        "start_at": "2020-01-01T00:00:00Z",
        "end_at": "2099-12-31T23:59:59Z",
        "duration_minutes": 30,
        "attempts_allowed": 1,
        "result_policy": "immediate",
        "shuffle_questions": 0,
        "published": 1,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    row.update(overrides)
    cols = list(row)
    db.execute(
        f"INSERT INTO exams ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
        [row[c] for c in cols],
    )
    for qid, answer, points in [("q1", "2", 40), ("q2", "SYN-ACK", 60)]:
        db.execute(
            "INSERT INTO exam_questions (question_id, exam_id, prompt, answer_key, points) VALUES (?, ?, ?, ?, ?)",
            [qid, row["exam_id"], f"question {qid}", answer, points],
        )
    return row


def test_start_resume_draft_and_idempotent_submit(db):
    _seed_exam(db)
    started = start_attempt(db, "exam-1", ALICE)
    assert started["status"] == "in_progress" and started["student_no"] == "2328921001"
    again = start_attempt(db, "exam-1", ALICE)
    assert again["attempt_id"] == started["attempt_id"]

    saved = save_draft(db, started["attempt_id"], ALICE, {"answers": {"q1": "2", "unknown": "ignored"}})
    assert saved["answers"] == {"q1": "2"} and saved["last_saved_at"]
    assert current_attempt(db, "exam-1", ALICE)["attempt"]["answers"] == {"q1": "2"}

    first = submit_attempt(db, started["attempt_id"], ALICE, {"answers": {"q2": "syn-ack"}})
    assert first["status"] == "submitted" and first["score"] == 100
    second = submit_attempt(db, started["attempt_id"], ALICE, {"answers": {"q1": "", "q2": ""}})
    assert second["score"] == 100 and second["submitted_at"] == first["submitted_at"]
    assert db.query_one("SELECT COUNT(*) AS n FROM exam_submissions")["n"] == 1

    with pytest.raises(BadRequest, match="最大作答次数"):
        start_attempt(db, "exam-1", ALICE)


def test_attempt_ownership_and_question_validation(db):
    _seed_exam(db)
    started = start_attempt(db, "exam-1", ALICE)
    with pytest.raises(Forbidden):
        get_attempt(db, started["attempt_id"], BOB)
    with pytest.raises(Forbidden):
        save_draft(db, started["attempt_id"], BOB, {"answers": {"q1": "x"}})
    with pytest.raises(BadRequest, match="字符限制"):
        save_draft(db, started["attempt_id"], ALICE, {"answers": {"q1": "x" * 5001}})


def test_deadline_auto_submits_saved_draft(db):
    _seed_exam(db)
    started = start_attempt(db, "exam-1", ALICE)
    db.execute(
        "UPDATE exam_attempts SET answers = ?, deadline_at = ? WHERE attempt_id = ?",
        ['{"q1":"2"}', "2000-01-01T00:00:00.000Z", started["attempt_id"]],
    )
    result = get_attempt(db, started["attempt_id"], ALICE)
    assert result["status"] == "submitted" and result["submit_reason"] == "deadline"
    assert result["score"] == 40 and result["results"][0]["correct"] is True
    assert result["results"][1]["correct"] is False


def test_after_deadline_result_policy_hides_until_exam_end(db):
    _seed_exam(db, result_policy="after_deadline")
    started = start_attempt(db, "exam-1", ALICE)
    submitted = submit_attempt(db, started["attempt_id"], ALICE, {"answers": {"q1": "2", "q2": "SYN-ACK"}})
    assert submitted["status"] == "submitted" and submitted["score"] is None and submitted["results"] == []
    db.execute("UPDATE exams SET end_at = ? WHERE exam_id = 'exam-1'", ["2000-01-01T00:00:00Z"])
    revealed = get_attempt(db, started["attempt_id"], ALICE)
    assert revealed["score"] == 100 and len(revealed["results"]) == 2


def test_exam_window_and_publish_checks(db):
    _seed_exam(db, start_at="2099-01-01T00:00:00Z")
    with pytest.raises(BadRequest, match="尚未开始"):
        start_attempt(db, "exam-1", ALICE)
    db.execute("UPDATE exams SET start_at = ?, end_at = ? WHERE exam_id = 'exam-1'", ["2020-01-01T00:00:00Z", "2020-02-01T00:00:00Z"])
    with pytest.raises(BadRequest, match="已结束"):
        start_attempt(db, "exam-1", ALICE)
