"""真实试点导出：假名化、过滤字段、跨文件一致性与清单校验。"""

from __future__ import annotations

import csv
import json

import pytest

from packages.ai_edu.events import canonical_json, utc_now
from packages.ai_edu.pilot_export import _sha256_file, export_pilot_dataset

SALT = "0123456789abcdef-pilot-secret-key"


def _seed_export_data(db):
    db.execute(
        "INSERT INTO signals (signal_id, signal_type, account, repo, occurred_at, source_event_id, payload) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            "code_commit:class-2301/project-a:deadbeefraw",
            "code_commit",
            "alice",
            "class-2301/project-a",
            "2026-04-01T08:00:00.000Z",
            "evt_raw_commit",
            canonical_json(
                {
                    "sha": "deadbeefraw",
                    "branch": "main",
                    "message": "private commit message with phone 13800000000",
                    "additions": 12,
                    "deletions": 3,
                    "files_changed": 2,
                }
            ),
        ],
    )
    db.execute(
        "INSERT INTO signals (signal_id, signal_type, account, repo, occurred_at, source_event_id, payload) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            "build_test:class-2301/project-a:101",
            "build_test",
            "alice",
            "class-2301/project-a",
            "2026-04-01T08:02:00.000Z",
            "evt_raw_ci",
            canonical_json(
                {
                    "run_id": "101",
                    "workflow": "ci",
                    "sha": "deadbeefraw",
                    "conclusion": "success",
                    "duration_ms": 1200,
                    "tests_total": 5,
                    "tests_failed": 0,
                    "coverage": 100.0,
                }
            ),
        ],
    )
    db.execute(
        "INSERT INTO grade_results (assessment_id, account, assignment, repo, commit_sha, verdict, reasons, detail, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            "ci-class-2301-project-a-deadbeefraw",
            "alice",
            "ci",
            "class-2301/project-a",
            "deadbeefraw",
            "PASS",
            json.dumps([]),
            json.dumps(
                {
                    "verdict": "PASS",
                    "reasons": [],
                    "manual_review": False,
                    "detail": {"runs": [{"status": "passed"}, {"status": "passed"}], "env": "ok"},
                }
            ),
            "2026-04-01T08:03:00.000Z",
        ],
    )
    db.execute(
        "INSERT INTO exam_submissions (submission_id, exam_id, student_no, answers, score, submitted_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            "sub_raw_001",
            "midterm-2026",
            "2328921001",
            json.dumps({"q1": "private answer 42"}),
            95,
            "2026-04-02T09:00:00.000Z",
        ],
    )
    db.execute(
        "INSERT INTO identity_skips (skip_id, event_id, email, reason, created_at) VALUES (?, ?, ?, ?, ?)",
        ["skip_raw_1", "evt_raw_1", "Private.Student@Example.com", "unmapped_email", "2026-04-02T10:00:00.000Z"],
    )
    now = utc_now()
    db.execute(
        "INSERT INTO assessment_jobs "
        "(assessment_id, payload, status, attempts, max_attempts, available_at, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ["ci-class-2301-project-a-deadbeefraw", "{}", "done", 1, 3, now, now, now],
    )


def test_export_is_pseudonymous_complete_and_hash_verified(db, tmp_path):
    _seed_export_data(db)
    out = tmp_path / "snapshot"
    manifest = export_pilot_dataset(
        db,
        out,
        salt=SALT,
        cohort_id="networks-2026",
        since="2026-04-01T00:00:00.000Z",
        until="2026-04-30T23:59:59.999Z",
    )
    assert manifest["schema_version"] == 1
    assert manifest["queue_status_counts"] == {"done": 1}
    assert manifest["files"]["signals.csv"]["rows"] == 2
    assert manifest["files"]["participants.csv"]["rows"] == 2
    assert manifest["files"]["exams.csv"]["rows"] == 1
    for name, info in manifest["files"].items():
        assert info["sha256"] == _sha256_file(out / name)
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8")) == manifest

    with (out / "participants.csv").open(encoding="utf-8") as handle:
        participants = list(csv.DictReader(handle))
    with (out / "signals.csv").open(encoding="utf-8") as handle:
        signals = list(csv.DictReader(handle))
    with (out / "assessments.csv").open(encoding="utf-8") as handle:
        assessments = list(csv.DictReader(handle))
    with (out / "exams.csv").open(encoding="utf-8") as handle:
        exams = list(csv.DictReader(handle))

    pid = signals[0]["participant_id"]
    person = next(row for row in participants if row["participant_id"] == pid)
    assert person["code_commits"] == "1" and person["build_tests"] == "1"
    assert person["passed"] == "1" and person["exam_submissions"] == "1"
    assert len({row["participant_id"] for row in signals}) == 1
    assert all(row["in_roster"] == "true" for row in signals)
    assert assessments[0]["participant_id"] == pid and assessments[0]["in_roster"] == "true"
    assert assessments[0]["env_status"] == "ok"
    assert exams[0]["participant_id"] == pid and exams[0]["in_roster"] == "true" and exams[0]["score"] == "95"

    exported_text = "\n".join(path.read_text(encoding="utf-8") for path in out.glob("*.csv"))
    for forbidden in [
        "alice@stu.edu.cn",
        "Private.Student@Example.com",
        "爱丽丝",
        "class-2301/project-a",
        "deadbeefraw",
        "private commit message",
        "private answer 42",
        "sub_raw_001",
    ]:
        assert forbidden not in exported_text


def test_different_salt_produces_different_pseudonyms(db, tmp_path):
    _seed_export_data(db)
    first = export_pilot_dataset(db, tmp_path / "one", salt=SALT, cohort_id="cohort-a")
    second = export_pilot_dataset(db, tmp_path / "two", salt="fedcba9876543210-another-secret", cohort_id="cohort-a")
    assert first["files"]["participants.csv"]["sha256"] != second["files"]["participants.csv"]["sha256"]


def test_export_refuses_nonempty_directory_and_short_salt(db, tmp_path):
    out = tmp_path / "existing"
    out.mkdir()
    (out / "keep.txt").write_text("do not overwrite", encoding="utf-8")
    with pytest.raises(FileExistsError):
        export_pilot_dataset(db, out, salt=SALT, cohort_id="cohort-a")
    with pytest.raises(ValueError):
        export_pilot_dataset(db, tmp_path / "short", salt="too-short", cohort_id="cohort-a")
