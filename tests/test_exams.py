"""正式在线考试状态机：窗口、限次、草稿、截止交卷、成绩策略与幂等。"""

from __future__ import annotations

import pytest

from packages.ai_edu.authz import Forbidden
from packages.ai_edu.exams import (
    DraftConflict,
    copy_exam,
    current_attempt,
    exam_results,
    finalize_expired_attempts,
    get_attempt,
    management_exams,
    release_exam_results,
    save_draft,
    save_exam_management,
    start_attempt,
    submit_attempt,
)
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

    saved = save_draft(
        db,
        started["attempt_id"],
        ALICE,
        {"revision": started["revision"], "answers": {"q1": "2", "unknown": "ignored"}},
    )
    assert saved["answers"] == {"q1": "2"} and saved["last_saved_at"]
    assert saved["revision"] == 1
    assert current_attempt(db, "exam-1", ALICE)["attempt"]["answers"] == {"q1": "2"}

    first = submit_attempt(
        db,
        started["attempt_id"],
        ALICE,
        {"revision": saved["revision"], "answers": {"q2": "syn-ack"}},
    )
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
        save_draft(
            db,
            started["attempt_id"],
            ALICE,
            {"revision": started["revision"], "answers": {"q1": "x" * 5001}},
        )


def test_concurrent_tabs_cannot_overwrite_newer_draft(db):
    _seed_exam(db)
    started = start_attempt(db, "exam-1", ALICE)
    saved = save_draft(
        db,
        started["attempt_id"],
        ALICE,
        {"revision": 0, "answers": {"q1": "2"}},
    )
    with pytest.raises(DraftConflict, match="其他窗口"):
        save_draft(
            db,
            started["attempt_id"],
            ALICE,
            {"revision": 0, "answers": {"q1": "", "q2": "SYN-ACK"}},
        )
    current = get_attempt(db, started["attempt_id"], ALICE)
    assert current["answers"] == {"q1": "2"} and current["revision"] == saved["revision"] == 1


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


def test_background_worker_finalizes_expired_attempt_without_student_request(db):
    _seed_exam(db)
    started = start_attempt(db, "exam-1", ALICE)
    db.execute(
        "UPDATE exam_attempts SET answers = ?, deadline_at = ? WHERE attempt_id = ?",
        ['{"q1":"2"}', "2000-01-01T00:00:00.000Z", started["attempt_id"]],
    )
    assert finalize_expired_attempts(db) == 1
    row = db.query_one("SELECT status, submit_reason, score FROM exam_attempts WHERE attempt_id = ?", [started["attempt_id"]])
    assert row == {"status": "submitted", "submit_reason": "deadline", "score": 40}
    assert finalize_expired_attempts(db) == 0


def test_after_deadline_result_policy_hides_until_exam_end(db):
    _seed_exam(db, result_policy="after_deadline")
    started = start_attempt(db, "exam-1", ALICE)
    submitted = submit_attempt(
        db,
        started["attempt_id"],
        ALICE,
        {"revision": started["revision"], "answers": {"q1": "2", "q2": "SYN-ACK"}},
    )
    assert submitted["status"] == "submitted" and submitted["score"] is None and submitted["results"] == []
    db.execute("UPDATE exams SET end_at = ? WHERE exam_id = 'exam-1'", ["2000-01-01T00:00:00Z"])
    revealed = get_attempt(db, started["attempt_id"], ALICE)
    assert revealed["score"] == 100 and len(revealed["results"]) == 2


def test_manual_result_release_and_exam_copy(db):
    _seed_exam(db, result_policy="never")
    started = start_attempt(db, "exam-1", ALICE)
    submitted = submit_attempt(
        db,
        started["attempt_id"],
        ALICE,
        {"revision": started["revision"], "answers": {"q1": "2", "q2": "SYN-ACK"}},
    )
    assert submitted["score"] is None and submitted["results_revealed"] is False
    released = release_exam_results(db, "exam-1")
    assert released["results_released"] is True
    revealed = get_attempt(db, started["attempt_id"], ALICE)
    assert revealed["score"] == 100 and len(revealed["results"]) == 2

    copied = copy_exam(db, "exam-1")
    assert copied["exam_id"] != "exam-1"
    assert copied["title"] == "正式考试（副本）"
    assert copied["published"] is False and copied["editable"] is True
    assert copied["question_count"] == 2
    assert all(q["question_id"].startswith(copied["exam_id"]) for q in copied["questions"])
    assert copied["results_released"] is False


def test_exam_window_and_publish_checks(db):
    _seed_exam(db, start_at="2099-01-01T00:00:00Z")
    with pytest.raises(BadRequest, match="尚未开始"):
        start_attempt(db, "exam-1", ALICE)
    db.execute("UPDATE exams SET start_at = ?, end_at = ? WHERE exam_id = 'exam-1'", ["2020-01-01T00:00:00Z", "2020-02-01T00:00:00Z"])
    with pytest.raises(BadRequest, match="已结束"):
        start_attempt(db, "exam-1", ALICE)


def test_choice_multiple_and_code_question_types(db):
    _seed_exam(db)
    db.execute(
        "INSERT INTO exam_questions (question_id, exam_id, prompt, answer_key, points, question_type, options) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ["q3", "exam-1", "选择正确选项", "B", 10, "single_choice", '[{"key":"A","text":"错"},{"key":"B","text":"对"}]'],
    )
    db.execute(
        "INSERT INTO exam_questions (question_id, exam_id, prompt, answer_key, points, question_type, options) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ["q4", "exam-1", "多选", "A,C", 10, "multiple_choice", '[{"key":"A","text":"甲"},{"key":"B","text":"乙"},{"key":"C","text":"丙"}]'],
    )
    db.execute(
        "INSERT INTO exam_questions (question_id, exam_id, prompt, answer_key, points, question_type, options) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ["q5", "exam-1", "写代码", "return x + 1", 10, "code", "[]"],
    )
    attempt = start_attempt(db, "exam-1", ALICE)
    saved = save_draft(
        db,
        attempt["attempt_id"],
        ALICE,
        {
            "revision": attempt["revision"],
            "answers": {"q3": "b", "q4": "C,A", "q5": "return x + 1   \n"},
        },
    )
    assert saved["answers"]["q3"] == "B" and saved["answers"]["q4"] == "A,C"
    result = submit_attempt(
        db,
        attempt["attempt_id"],
        ALICE,
        {"revision": saved["revision"], "answers": {}},
    )
    by_id = {item["question_id"]: item for item in result["results"]}
    assert by_id["q3"]["correct"] and by_id["q4"]["correct"] and by_id["q5"]["correct"]


def test_teacher_management_and_result_analytics(db):
    payload = {
        "exam": {
            "exam_id": "new-exam",
            "title": "新考试",
            "description": "teacher created",
            "start_at": "2020-01-01T00:00:00Z",
            "end_at": "2099-01-01T00:00:00Z",
            "duration_minutes": 20,
            "attempts_allowed": 2,
            "result_policy": "after_deadline",
            "shuffle_questions": True,
            "published": True,
        },
        "questions": [
            {
                "question_id": "new-q1",
                "prompt": "pick",
                "question_type": "single_choice",
                "options": [{"key": "A", "text": "one"}, {"key": "B", "text": "two"}],
                "answer_key": "B",
                "points": 100,
            }
        ],
    }
    saved = save_exam_management(db, payload)
    assert saved["question_count"] == 1 and saved["editable"] is True
    assert management_exams(db)[0]["questions"][0]["answer_key"] == "B"

    attempt = start_attempt(db, "new-exam", ALICE)
    submit_attempt(
        db,
        attempt["attempt_id"],
        ALICE,
        {"revision": attempt["revision"], "answers": {"new-q1": "B"}},
    )
    analytics = exam_results(db, "new-exam")
    assert analytics["summary"]["submitted"] == 1
    assert analytics["summary"]["highest_score"] == 100 and analytics["summary"]["pass_rate"] == 100.0
    assert analytics["per_question"][0]["correct_rate"] == 100.0
    assert analytics["records"][0]["student_no"] == "2328921001"

    with pytest.raises(BadRequest, match="已有作答记录"):
        save_exam_management(db, payload)


def test_result_analytics_counts_students_not_attempts_and_only_real_answers(db):
    _seed_exam(db, attempts_allowed=3)
    first = start_attempt(db, "exam-1", ALICE)
    submit_attempt(db, first["attempt_id"], ALICE, {"revision": first["revision"], "answers": {"q1": "2"}})
    second = start_attempt(db, "exam-1", ALICE)
    submit_attempt(
        db,
        second["attempt_id"],
        ALICE,
        {"revision": second["revision"], "answers": {"q1": "", "q2": "SYN-ACK"}},
    )
    practice = start_attempt(db, "exam-1", {"username": "teacher", "role": "teacher"})
    submit_attempt(
        db,
        practice["attempt_id"],
        {"username": "teacher", "role": "teacher"},
        {"revision": practice["revision"], "answers": {"q1": "2", "q2": "SYN-ACK"}},
    )
    analytics = exam_results(db, "exam-1")
    summary = analytics["summary"]
    assert summary["submitted"] == 1
    assert summary["submitted_attempts"] == 2
    assert summary["average_score"] == 60.0
    assert summary["highest_score"] == 60
    assert summary["score_basis"] == "latest_submitted_attempt_per_student"
    assert [record["username"] for record in analytics["records"]] == ["alice", "alice"]
    by_id = {item["question_id"]: item for item in analytics["per_question"]}
    assert by_id["q1"]["answered"] == 1 and by_id["q1"]["correct_rate"] == 100.0
    assert by_id["q2"]["answered"] == 1 and by_id["q2"]["correct_rate"] == 100.0
    db.execute("UPDATE exams SET score_policy = 'first' WHERE exam_id = 'exam-1'")
    first_policy = exam_results(db, "exam-1")["summary"]
    assert first_policy["average_score"] == 40.0 and first_policy["score_basis"].startswith("first_")
    db.execute("UPDATE exams SET score_policy = 'highest', pass_percent = 70 WHERE exam_id = 'exam-1'")
    strict = exam_results(db, "exam-1")["summary"]
    assert strict["highest_score"] == 60 and strict["pass_percent"] == 70 and strict["pass_rate"] == 0.0


def test_management_rejects_invalid_choice_answer(db):
    payload = {
        "exam": {
            "exam_id": "bad-exam",
            "title": "bad",
            "start_at": "2020-01-01T00:00:00Z",
            "end_at": "2099-01-01T00:00:00Z",
        },
        "questions": [
            {
                "question_id": "bad-q1",
                "prompt": "pick",
                "question_type": "single_choice",
                "options": [{"key": "A", "text": "one"}, {"key": "B", "text": "two"}],
                "answer_key": "C",
                "points": 10,
            }
        ],
    }
    with pytest.raises(BadRequest, match="不在选项中"):
        save_exam_management(db, payload)
