"""CI 完成自动触发判分：Webhook → 持久任务队列 → 判分服务 → 幂等落库。"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import WEBHOOK_SECRET, sign, workflow_run_payload

from packages.adapters.gitea import GiteaAdapter
from packages.ai_edu.auto_assess import (
    GraderUnavailable,
    build_assessment_id,
    call_grader,
    claim_next_job,
    enqueue_assessment,
    parse_workflow_completion,
    process_next_job,
    recover_stale_jobs,
    run_assessment,
    schedule_assessment,
)
from packages.ai_edu.config import get_settings
from packages.ai_edu.events import utc_now
from packages.ai_edu.grading import UNDETERMINED
from packages.ai_edu.server import create_server


def completion(sha: str = "abcdef1234567890", repo: str = "class-2301/project-a") -> dict:
    return {
        "repo": repo,
        "ref": sha,
        "run_id": "101",
        "workflow": "ci",
        "conclusion": "success",
        "actor_email": "alice@stu.edu.cn",
        "commit_author_email": "alice@stu.edu.cn",
    }


def test_parse_workflow_completion_accepted_fields():
    payload = workflow_run_payload(run_id=101, sha="abcdef1234567890", actor_email="Alice@Stu.Edu.CN")
    body = json.dumps(payload).encode("utf-8")
    result = parse_workflow_completion({"x-gitea-event": "workflow_run"}, body)
    assert result is not None
    assert result["repo"] == "class-2301/project-a"
    assert result["ref"] == "abcdef1234567890"
    assert result["run_id"] == "101"
    assert result["workflow"] == "ci"
    assert result["actor_email"] == "alice@stu.edu.cn"


@pytest.mark.parametrize(
    ("headers", "mutate"),
    [
        ({"X-Gitea-Event": "push"}, None),
        ({"X-Gitea-Event": "workflow_run"}, lambda p: p.update(action="in_progress")),
        ({"X-Gitea-Event": "workflow_run"}, lambda p: p["workflow_run"].pop("head_sha")),
        ({"X-Gitea-Event": "workflow_run"}, lambda p: p["repository"].update(full_name="bad repo")),
    ],
)
def test_parse_workflow_completion_ignores_non_completion(headers, mutate):
    payload = workflow_run_payload(sha="abcdef1234567890")
    if mutate:
        mutate(payload)
    body = json.dumps(payload).encode("utf-8")
    assert parse_workflow_completion(headers, body) is None


def test_build_assessment_id_is_deterministic_and_safe():
    c = completion(sha="abcdef1234567890", repo="class-2301/project-a")
    assert build_assessment_id(c) == "ci-class-2301-project-a-abcdef123456"
    assert build_assessment_id(c) == build_assessment_id(completion())
    assert "/" not in build_assessment_id(c)


def test_run_assessment_passes_and_is_idempotent(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    settings = get_settings()
    calls: list[dict] = []

    def fake_client(url, token, payload, timeout):
        calls.append({"url": url, "token": token, "payload": payload, "timeout": timeout})
        return {
            "verdict": "PASS",
            "reasons": [],
            "manual_review": False,
            "env_ok": True,
            "env_reason": "",
            "runs": [
                {"status": "passed", "exit_code": 0, "duration_ms": 120},
                {"status": "passed", "exit_code": 0, "duration_ms": 110},
            ],
        }

    first = run_assessment(db, settings, completion(), client=fake_client)
    second = run_assessment(db, settings, completion(), client=fake_client)
    assert len(calls) == 1
    assert calls[0]["url"] == "http://grader.internal:8081"
    assert calls[0]["payload"]["repo"] == "class-2301/project-a"
    assert calls[0]["payload"]["ref"] == "abcdef1234567890"
    assert calls[0]["payload"]["timeout_s"] == settings.assessment_timeout_s
    assert first["assessment_id"] == second["assessment_id"] == "ci-class-2301-project-a-abcdef123456"
    assert first["verdict"] == "PASS" and first["account"] == "alice"
    assert first["repo"] == "class-2301/project-a" and first["commit_sha"] == "abcdef1234567890"
    assert first["assignment"] == "ci"
    count = db.query_one("SELECT COUNT(*) AS n FROM grade_results")["n"]
    assert count == 1
    audit_row = db.query_one("SELECT action, target FROM audit_log WHERE action = 'assessment.auto'")
    assert audit_row and audit_row["target"] == first["assessment_id"]


def test_grader_unavailable_is_undetermined_not_failed(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    settings = get_settings()

    def broken(url, token, payload, timeout):
        raise GraderUnavailable("connection refused")

    record = run_assessment(db, settings, completion(), client=broken)
    assert record["verdict"] == UNDETERMINED
    assert record["reasons"] == ["environment_fault"]
    assert record["detail"]["manual_review"] is True
    assert "grader_unavailable" in record["detail"]["detail"]["env"]


def test_flaky_runs_from_grader_are_undetermined_by_platform(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    settings = get_settings()

    def flaky_client(url, token, payload, timeout):
        return {
            "verdict": "UNDETERMINED",
            "reasons": ["flaky_result_mismatch"],
            "manual_review": True,
            "env_ok": True,
            "env_reason": "",
            "runs": [
                {"status": "passed", "exit_code": 0, "duration_ms": 100},
                {"status": "failed", "exit_code": 1, "duration_ms": 100, "failure_signature": "FAIL: intermittent"},
            ],
        }

    record = run_assessment(db, settings, completion(), client=flaky_client)
    assert record["verdict"] == UNDETERMINED
    assert record["reasons"] == ["flaky_result_mismatch"]
    assert record["detail"]["manual_review"] is True


def test_unmapped_email_does_not_guess_account(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    settings = get_settings()
    c = completion()
    c["actor_email"] = c["commit_author_email"] = "stranger@stu.edu.cn"

    def fake_client(url, token, payload, timeout):
        return {
            "verdict": "PASS",
            "env_ok": True,
            "env_reason": "",
            "runs": [{"status": "passed", "exit_code": 0}, {"status": "passed", "exit_code": 0}],
        }

    record = run_assessment(db, settings, c, client=fake_client)
    assert record["account"] is None and record["verdict"] == "PASS"


def test_commit_author_takes_priority_over_ci_actor(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    settings = get_settings()
    c = completion()
    c["actor_email"] = "ci-bot@stu.edu.cn"
    c["commit_author_email"] = "bob@stu.edu.cn"

    def fake_client(url, token, payload, timeout):
        return {
            "verdict": "PASS",
            "env_ok": True,
            "env_reason": "",
            "runs": [{"status": "passed", "exit_code": 0}, {"status": "passed", "exit_code": 0}],
        }

    record = run_assessment(db, settings, c, client=fake_client)
    assert record["account"] == "bob"


def test_conflicting_actor_and_author_are_not_attributed(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    settings = get_settings()
    c = completion()
    c["actor_email"] = "alice@stu.edu.cn"
    c["commit_author_email"] = "bob@stu.edu.cn"

    def fake_client(url, token, payload, timeout):
        return {
            "verdict": "PASS",
            "env_ok": True,
            "env_reason": "",
            "runs": [{"status": "passed", "exit_code": 0}, {"status": "passed", "exit_code": 0}],
        }

    record = run_assessment(db, settings, c, client=fake_client)
    assert record["account"] is None


def test_unmapped_commit_author_does_not_fall_back_to_actor(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    settings = get_settings()
    c = completion()
    c["actor_email"] = "alice@stu.edu.cn"
    c["commit_author_email"] = "stranger@stu.edu.cn"

    def fake_client(url, token, payload, timeout):
        return {
            "verdict": "PASS",
            "env_ok": True,
            "env_reason": "",
            "runs": [{"status": "passed", "exit_code": 0}, {"status": "passed", "exit_code": 0}],
        }

    record = run_assessment(db, settings, c, client=fake_client)
    assert record["account"] is None


def test_call_grader_unreachable_raises_unavailable():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    with pytest.raises(GraderUnavailable):
        call_grader(f"http://127.0.0.1:{port}", "token", {"repo": "a/b", "ref": "c"}, timeout=2)


def test_schedule_persists_idempotent_job(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    settings = get_settings()
    payload = workflow_run_payload(sha="abcdef1234567890")
    body = json.dumps(payload).encode("utf-8")
    headers = {"X-Gitea-Event": "workflow_run"}

    assert schedule_assessment(db, settings, headers, body) is True
    assert schedule_assessment(db, settings, headers, body) is True
    rows = db.query("SELECT * FROM assessment_jobs")
    assert len(rows) == 1
    assert rows[0]["assessment_id"] == "ci-class-2301-project-a-abcdef123456"
    assert rows[0]["status"] == "pending" and rows[0]["attempts"] == 0
    assert json.loads(rows[0]["payload"])["repo"] == "class-2301/project-a"


def test_queue_retries_transient_failure_then_succeeds(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    monkeypatch.setenv("ASSESSMENT_MAX_ATTEMPTS", "3")
    settings = get_settings()
    enqueue_assessment(db, settings, completion())
    calls = 0

    def client(url, token, payload, timeout):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise GraderUnavailable("temporary connection reset")
        return {
            "verdict": "PASS",
            "env_ok": True,
            "env_reason": "",
            "runs": [{"status": "passed", "exit_code": 0}, {"status": "passed", "exit_code": 0}],
        }

    assert process_next_job(db, settings, client=client) == "retrying"
    job = db.query_one("SELECT status, attempts, last_error, available_at FROM assessment_jobs")
    assert job["status"] == "pending" and job["attempts"] == 1
    assert "GraderUnavailable" in job["last_error"]
    db.execute("UPDATE assessment_jobs SET available_at = ?", [utc_now()])

    assert process_next_job(db, settings, client=client) == "done"
    assert calls == 2
    job = db.query_one("SELECT status, attempts, last_error FROM assessment_jobs")
    assert job["status"] == "done" and job["attempts"] == 2 and job["last_error"] is None
    result = db.query_one("SELECT verdict FROM grade_results WHERE assessment_id = ?", ["ci-class-2301-project-a-abcdef123456"])
    assert result["verdict"] == "PASS"


def test_queue_exhaustion_records_undetermined(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    monkeypatch.setenv("ASSESSMENT_MAX_ATTEMPTS", "2")
    settings = get_settings()
    completion_data = completion()
    enqueue_assessment(db, settings, completion_data)

    def broken(url, token, payload, timeout):
        raise GraderUnavailable("offline")

    assert process_next_job(db, settings, client=broken) == "retrying"
    db.execute("UPDATE assessment_jobs SET available_at = ?", [utc_now()])
    assert process_next_job(db, settings, client=broken) == "undetermined"

    assessment_id = build_assessment_id(completion_data)
    job = db.query_one("SELECT status, attempts, last_error FROM assessment_jobs WHERE assessment_id = ?", [assessment_id])
    assert job["status"] == "done" and job["attempts"] == 2 and "offline" in job["last_error"]
    result = db.query_one("SELECT verdict, detail FROM grade_results WHERE assessment_id = ?", [assessment_id])
    assert result["verdict"] == UNDETERMINED
    assert "after 2 attempts" in result["detail"]
    audit_row = db.query_one("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'assessment.auto'")
    assert audit_row["n"] == 1


def test_stale_running_job_is_recovered(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    settings = get_settings()
    enqueue_assessment(db, settings, completion())
    claimed = claim_next_job(db)
    assert claimed and claimed["status"] == "running" and claimed["attempts"] == 1
    assert claim_next_job(db) is None
    db.execute("UPDATE assessment_jobs SET locked_at = ?", ["2000-01-01T00:00:00.000Z"])
    assert recover_stale_jobs(db, settings.assessment_lease_s) == 1
    recovered = db.query_one("SELECT status, attempts, locked_at, last_error FROM assessment_jobs")
    assert recovered["status"] == "pending" and recovered["attempts"] == 1 and recovered["locked_at"] is None
    assert recovered["last_error"] == "worker lease expired"


def test_corrupt_job_payload_is_dead_lettered(db, monkeypatch):
    monkeypatch.setenv("GRADER_SERVICE_URL", "http://grader.internal:8081")
    settings = get_settings()
    now = utc_now()
    db.execute(
        "INSERT INTO assessment_jobs "
        "(assessment_id, payload, status, attempts, max_attempts, available_at, created_at, updated_at) "
        "VALUES (?, ?, 'pending', 0, 3, ?, ?, ?)",
        ["broken-job", "{not-json", now, now, now],
    )
    assert process_next_job(db, settings) == "failed"
    job = db.query_one("SELECT status, last_error FROM assessment_jobs WHERE assessment_id = 'broken-job'")
    assert job["status"] == "failed" and "invalid payload" in job["last_error"]


class _FakeGraderHandler(BaseHTTPRequestHandler):
    requests: list[dict] = []
    token = "grader-secret"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        _FakeGraderHandler.requests.append(
            {"path": self.path, "token": self.headers.get("X-Grader-Token"), "body": body}
        )
        if self.path != "/grade" or self.headers.get("X-Grader-Token") != self.token:
            self._reply(401, {"error": "unauthorized"})
            return
        self._reply(
            200,
            {
                "assessment_id": body.get("assessment_id"),
                "repo": body.get("repo"),
                "ref": body.get("ref"),
                "verdict": "PASS",
                "reasons": [],
                "manual_review": False,
                "env_ok": True,
                "env_reason": "",
                "runs": [
                    {"status": "passed", "exit_code": 0, "duration_ms": 90},
                    {"status": "passed", "exit_code": 0, "duration_ms": 85},
                ],
                "detail": {"runs": [], "env": "ok"},
            },
        )

    def _reply(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _post_webhook(base: str, body: bytes, delivery: str) -> tuple[int, dict]:
    req = urllib.request.Request(
        base + "/webhooks/gitea",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Gitea-Event": "workflow_run",
            "X-Gitea-Delivery": delivery,
            "X-Gitea-Signature": sign(body),
        },
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_webhook_triggers_grader_and_persists_once(db, monkeypatch):
    _FakeGraderHandler.requests = []
    grader = ThreadingHTTPServer(("127.0.0.1", 0), _FakeGraderHandler)
    threading.Thread(target=grader.serve_forever, daemon=True).start()
    grader_url = f"http://127.0.0.1:{grader.server_address[1]}"
    monkeypatch.setenv("AI_EDU_WEBHOOK_SECRET", WEBHOOK_SECRET)
    monkeypatch.setenv("GRADER_SERVICE_URL", grader_url)
    monkeypatch.setenv("GRADER_SERVICE_TOKEN", "grader-secret")

    server = create_server("127.0.0.1", 0, db=db, adapter_factory=lambda d: GiteaAdapter(d, WEBHOOK_SECRET))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        payload = workflow_run_payload(
            run_id=101, repo="class-2301/project-a", sha="abcdef1234567890", actor_email="alice@stu.edu.cn"
        )
        body = json.dumps(payload).encode("utf-8")
        code, response = _post_webhook(base, body, "del-1")
        assert code == 202 and response["status"] == "accepted"

        deadline = time.time() + 5
        row = None
        while time.time() < deadline:
            row = db.query_one(
                "SELECT * FROM grade_results WHERE assessment_id = ?", ["ci-class-2301-project-a-abcdef123456"]
            )
            if row:
                break
            time.sleep(0.05)
        assert row is not None
        assert row["verdict"] == "PASS" and row["account"] == "alice"
        assert row["repo"] == "class-2301/project-a" and row["commit_sha"] == "abcdef1234567890"
        assert _FakeGraderHandler.requests[0]["token"] == "grader-secret"
        assert _FakeGraderHandler.requests[0]["body"]["repo"] == "class-2301/project-a"
        assert _FakeGraderHandler.requests[0]["body"]["ref"] == "abcdef1234567890"

        # 同一提交重复投递：不再调用判分服务，不产生第二条记录
        code, response = _post_webhook(base, body, "del-2")
        assert code == 202
        time.sleep(0.4)
        count = db.query_one("SELECT COUNT(*) AS n FROM grade_results")["n"]
        assert count == 1
        assert len(_FakeGraderHandler.requests) == 1
    finally:
        server.shutdown()
        server.server_close()
        grader.shutdown()
        grader.server_close()
