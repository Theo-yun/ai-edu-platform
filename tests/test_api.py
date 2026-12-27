"""HTTP 接口端到端测试：真实起服务、真实走 socket，覆盖认证、CSRF 与 RBAC 数据范围。"""

import json
import threading
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlparse

import pytest
from conftest import WEBHOOK_SECRET, commit, push_payload, sign, workflow_run_payload

from packages.adapters.gitea import GiteaAdapter
from packages.ai_edu import auth as auth_service
from packages.ai_edu.events import Event, ingest_events, utc_now
from packages.ai_edu.server import create_server
from packages.ai_edu.signals import materialize

PASSWORDS = {
    "admin": "Admin@2026pass",
    "teacher": "Teach@2026pass",
    "alice": "Alice@2026pass",
    "bob": "Bob@2026pass1",
}


@pytest.fixture()
def live(db, monkeypatch):
    monkeypatch.setenv("AI_EDU_WEBHOOK_SECRET", WEBHOOK_SECRET)
    monkeypatch.delenv("GITEA_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GITEA_OAUTH_CLIENT_SECRET", raising=False)
    db.execute(
        "INSERT INTO exam_questions (question_id, exam_id, prompt, answer_key, points) VALUES (?, ?, ?, ?, ?)",
        ["q1", "midterm-2026", "1+1=?", "2", 40],
    )
    db.execute(
        "INSERT INTO exam_questions (question_id, exam_id, prompt, answer_key, points) VALUES (?, ?, ?, ?, ?)",
        ["q2", "midterm-2026", "TCP 三次握手第二个报文是?", "SYN-ACK", 60],
    )
    db.execute(
        "INSERT INTO exams "
        "(exam_id, title, description, start_at, end_at, duration_minutes, attempts_allowed, "
        "result_policy, shuffle_questions, published, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            "midterm-2026",
            "网络工程期中测验",
            "测试考试",
            "2020-01-01T00:00:00Z",
            "2099-12-31T23:59:59Z",
            30,
            1,
            "immediate",
            0,
            1,
            "2026-01-01T00:00:00Z",
            "2026-01-01T00:00:00Z",
        ],
    )
    auth_service.create_user(
        db, "admin", PASSWORDS["admin"], "admin", display_name="系统管理员", email="admin@stu.edu.cn", actor="system"
    )
    auth_service.create_user(
        db, "teacher", PASSWORDS["teacher"], "teacher", display_name="任课教师", email="teacher@stu.edu.cn", actor="system"
    )
    auth_service.create_user(
        db,
        "alice",
        PASSWORDS["alice"],
        "student",
        email="alice@stu.edu.cn",
        display_name="爱丽丝",
        student_no="2328921001",
        class_name="计科2301班",
        account="alice",
        actor="system",
    )
    auth_service.create_user(
        db,
        "bob",
        PASSWORDS["bob"],
        "student",
        email="bob@stu.edu.cn",
        display_name="鲍勃",
        student_no="2328921002",
        class_name="软件2302班",
        account="bob",
        actor="system",
    )
    server = create_server("127.0.0.1", 0, db=db, adapter_factory=lambda d: GiteaAdapter(d, WEBHOOK_SECRET))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    sessions = {name: _login(base, name, pwd) for name, pwd in PASSWORDS.items()}
    yield {"base": base, "db": db, "sessions": sessions}
    server.shutdown()
    server.server_close()


def _request_full(url, method="GET", data=None, headers=None):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(
        url, data=body, method=method, headers={"Content-Type": "application/json", **(headers or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8"), resp.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8"), exc.headers


def _request(url, method="GET", data=None, headers=None):
    code, text, _ = _request_full(url, method, data, headers)
    return code, text


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirect)


def _request_noredirect(url, method="GET", data=None, headers=None):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(
        url, data=body, method=method, headers={"Content-Type": "application/json", **(headers or {})}
    )
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8"), resp.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8"), exc.headers


def _login(base, username, password):
    code, text, headers = _request_full(
        base + "/api/v1/auth/login", method="POST", data={"username": username, "password": password}
    )
    assert code == 200, f"login failed for {username}: {code} {text}"
    data = json.loads(text)
    set_cookie = headers.get("Set-Cookie") or ""
    cookie = set_cookie.split(";", 1)[0]
    assert cookie.startswith("ai_edu_session=")
    assert "HttpOnly" in set_cookie and "SameSite=Lax" in set_cookie
    return {
        "cookie": cookie,
        "csrf": data["csrf_token"],
        "headers": {"Cookie": cookie, "X-CSRF-Token": data["csrf_token"]},
        "data": data,
        "user": data["user"],
    }


def _cookie_only(headers):
    return {"Cookie": headers["Cookie"]}


def _deliver(base, event, payload, delivery):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    code, _ = _request(
        base + "/webhooks/gitea",
        method="POST",
        data=payload,
        headers={"X-Gitea-Event": event, "X-Gitea-Delivery": delivery, "X-Gitea-Signature": sign(body)},
    )
    return code


def test_health_ready_metrics(live):
    base = live["base"]
    code, text = _request(base + "/healthz")
    assert code == 200 and json.loads(text)["status"] == "ok"
    code, text = _request(base + "/readyz")
    assert code == 200 and json.loads(text)["status"] == "ready"
    code, text = _request(base + "/metrics")
    assert code == 200 and "ai_edu_http_requests_total" in text and "ai_edu_http_request_duration_seconds_bucket" in text
    code, text = _request(base + "/portal/")
    assert code == 200 and "<!doctype html>" in text.lower()
    code, text = _request(base + "/portal/assets/app.js")
    assert code == 200 and "AI_EDU" in text


def test_auth_required_login_session_csrf_and_lockout(live):
    base, db = live["base"], live["db"]
    admin = live["sessions"]["admin"]
    protected = [
        "/api/v1/overview",
        "/api/v1/ops",
        "/api/v1/ops/monitoring",
        "/api/v1/signals",
        "/api/v1/events",
        "/api/v1/repos",
        "/api/v1/repos/class-2301/project-a",
        "/api/v1/accounts",
        "/api/v1/accounts/alice",
        "/api/v1/assessments",
        "/api/v1/exams/midterm-2026/questions",
        "/api/v1/users",
        "/api/v1/audit",
    ]
    for path in protected:
        code, _ = _request(base + path)
        assert code == 401, path
    code, _ = _request(base + "/api/v1/assessments", method="POST", data={"assessment_id": "x"})
    assert code == 401

    code, text = _request(base + "/api/v1/auth/me")
    assert code == 200 and json.loads(text)["authenticated"] is False
    code, text = _request(base + "/api/v1/auth/config")
    assert code == 200
    config = json.loads(text)
    assert config["local_login_enabled"] is True and config["gitea_oauth_enabled"] is False
    assert {r["role"] for r in config["roles"]} == {"student", "teacher", "admin"}
    assert "assessments.write" in config["permission_catalog"]

    # 错误口令：第 5 次失败触发锁定，第 6 次即使口令正确也返回 429 + Retry-After
    for _ in range(4):
        code, _ = _request(
            base + "/api/v1/auth/login", method="POST", data={"username": "bob", "password": "Wrong@123456"}
        )
        assert code == 401
    code, _ = _request(base + "/api/v1/auth/login", method="POST", data={"username": "bob", "password": "Wrong@123456"})
    assert code == 401
    code, text, headers = _request_full(
        base + "/api/v1/auth/login", method="POST", data={"username": "bob", "password": PASSWORDS["bob"]}
    )
    assert code == 429 and "retry_after" in json.loads(text)
    assert int(headers.get("Retry-After") or 0) > 0
    # 其他账号不受影响；错误口令信息不区分账号是否存在/口令错误
    code, text = _request(base + "/api/v1/auth/login", method="POST", data={"username": "alice", "password": "Wrong@123456"})
    wrong_error = json.loads(text)["error"]
    assert code == 401
    code, text = _request(base + "/api/v1/auth/login", method="POST", data={"username": "nobody", "password": "Wrong@123456"})
    assert code == 401 and json.loads(text)["error"] == wrong_error

    # 登录态 /auth/me 返回权限与 CSRF
    code, text = _request(base + "/api/v1/auth/me", headers=_cookie_only(admin["headers"]))
    me = json.loads(text)
    assert code == 200 and me["authenticated"] is True and me["user"]["role"] == "admin"
    assert "audit.read" in me["permissions"] and me["csrf_token"] == admin["csrf"]
    assert "password_hash" not in text and "password_salt" not in text

    # 写请求缺 CSRF → 403，带错误令牌 → 403，带正确令牌 → 200
    code, _ = _request(base + "/api/v1/auth/logout", method="POST", headers=_cookie_only(admin["headers"]))
    assert code == 403
    code, _ = _request(
        base + "/api/v1/auth/logout", method="POST", headers={"Cookie": admin["cookie"], "X-CSRF-Token": "wrong"}
    )
    assert code == 403
    code, _ = _request(base + "/api/v1/auth/logout", method="POST", headers=admin["headers"])
    assert code == 200
    code, text = _request(base + "/api/v1/auth/me", headers=_cookie_only(admin["headers"]))
    assert code == 200 and json.loads(text)["authenticated"] is False
    code, _ = _request(base + "/api/v1/overview", headers=_cookie_only(admin["headers"]))
    assert code == 401

    # 审计：失败登录留痕且不记录明文口令
    login2 = _login(base, "admin", PASSWORDS["admin"])
    code, text = _request(base + "/api/v1/audit?action=auth.login_failed&limit=20", headers=login2["headers"])
    assert code == 200
    audit_rows = json.loads(text)["items"]
    assert any(r["action"] == "auth.login_failed" and r["actor"] == "bob" for r in audit_rows)
    assert any(r["action"] == "auth.login_failed" and r["actor"] == "alice" for r in audit_rows)
    assert "Wrong@123456" not in text and PASSWORDS["bob"] not in text
    assert db.query_one("SELECT COUNT(*) AS c FROM audit_log WHERE action = 'auth.logout'")["c"] >= 1


def test_webhook_to_signal_end_to_end(live):
    base, db = live["base"], live["db"]
    admin = live["sessions"]["admin"]["headers"]
    payload = push_payload([commit("e2e1", "alice@stu.edu.cn")])
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    code, text = _request(
        base + "/webhooks/gitea",
        method="POST",
        data=payload,
        headers={"X-Gitea-Event": "push", "X-Gitea-Delivery": "d1", "X-Gitea-Signature": sign(body)},
    )
    assert code == 202 and json.loads(text)["inserted"] == 1
    # 重复投递（不同 delivery id）不产生重复事件
    code, text = _request(
        base + "/webhooks/gitea",
        method="POST",
        data=payload,
        headers={"X-Gitea-Event": "push", "X-Gitea-Delivery": "d2", "X-Gitea-Signature": sign(body)},
    )
    assert code == 202 and json.loads(text)["duplicates"] == 1
    # 错误签名
    code, _ = _request(
        base + "/webhooks/gitea",
        method="POST",
        data=payload,
        headers={"X-Gitea-Event": "push", "X-Gitea-Signature": "deadbeef"},
    )
    assert code == 401

    materialize(db)
    code, text = _request(base + "/api/v1/signals?type=code_commit&account=alice", headers=admin)
    assert code == 200
    data = json.loads(text)
    assert data["count"] == 1 and data["items"][0]["payload"]["sha"] == "e2e1"

    code, text = _request(base + "/metrics")
    assert 'ai_edu_webhook_deliveries_total{result="accepted"}' in text
    assert 'ai_edu_webhook_deliveries_total{result="bad_signature"}' in text


def test_exam_submit_and_assessment_verdict(live):
    base, db = live["base"], live["db"]
    teacher = live["sessions"]["teacher"]["headers"]
    alice = live["sessions"]["alice"]["headers"]
    code, text = _request(base + "/api/v1/exams", headers=alice)
    assert code == 200 and json.loads(text)["items"][0]["exam_id"] == "midterm-2026"
    code, text = _request(base + "/api/v1/exams/midterm-2026/questions", headers=alice)
    assert code == 403
    code, text = _request(base + "/api/v1/exams/midterm-2026/questions", headers=teacher)
    assert code == 200 and len(json.loads(text)["questions"]) == 2

    code, text = _request(
        base + "/api/v1/exams/midterm-2026/attempts",
        method="POST",
        headers=alice,
        data={},
    )
    assert code == 201
    attempt = json.loads(text)
    attempt_id = attempt["attempt_id"]
    assert attempt["status"] == "in_progress" and attempt["student_no"] == "2328921001"
    assert attempt["remaining_seconds"] > 0 and len(attempt["questions"]) == 2

    code, text = _request(
        base + f"/api/v1/exam-attempts/{attempt_id}/draft",
        method="PUT",
        headers=alice,
        data={"revision": attempt["revision"], "answers": {"q1": "2"}},
    )
    assert code == 200
    saved = json.loads(text)
    assert saved["answers"] == {"q1": "2"} and saved["revision"] == 1
    code, text = _request(
        base + f"/api/v1/exam-attempts/{attempt_id}/draft",
        method="PUT",
        headers=alice,
        data={"revision": 0, "answers": {"q1": "", "q2": "SYN-ACK"}},
    )
    assert code == 409 and json.loads(text)["code"] == "draft_revision_conflict"
    code, text = _request(
        base + f"/api/v1/exam-attempts/{attempt_id}",
        headers=alice,
    )
    assert code == 200 and json.loads(text)["answers"] == {"q1": "2"}

    code, text = _request(
        base + f"/api/v1/exam-attempts/{attempt_id}/submit",
        method="POST",
        headers=alice,
        data={"revision": saved["revision"], "answers": {"q1": "2", "q2": "syn-ack"}},
    )
    assert code == 200
    result = json.loads(text)
    assert result["score"] == 100 and result["max_score"] == 100
    assert [r["correct"] for r in result["results"]] == [True, True]
    assert all(r["earned"] == r["points"] for r in result["results"])

    # 幂等：同一 attempt 重复提交不能覆盖第一次成绩，也不能产生第二份答卷
    code, text = _request(
        base + f"/api/v1/exam-attempts/{attempt_id}/submit",
        method="POST",
        headers=alice,
        data={"answers": {"q1": "", "q2": ""}},
    )
    assert code == 200 and json.loads(text)["score"] == 100
    assert live["db"].query_one("SELECT COUNT(*) AS n FROM exam_submissions")["n"] == 1
    code, _ = _request(base + "/api/v1/exams/midterm-2026/attempts", method="POST", headers=alice, data={})
    assert code == 400

    code, text = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=teacher,
        data={
            "assessment_id": "as-001",
            "account": "alice",
            "assignment": "lab1",
            "repo": "class-2301/project-a",
            "commit_sha": "e2e1",
            "runs": [
                {"status": "passed", "exit_code": 0, "duration_ms": 800},
                {"status": "passed", "exit_code": 0, "duration_ms": 820},
            ],
        },
    )
    assert code == 201 and json.loads(text)["verdict"] == "PASS"
    # 幂等：同一 assessment_id 重复写入返回原结论
    code, text = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=teacher,
        data={"assessment_id": "as-001", "runs": [{"status": "failed", "exit_code": 1}, {"status": "failed", "exit_code": 1}]},
    )
    assert code == 201 and json.loads(text)["verdict"] == "PASS"

    code, text = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=teacher,
        data={"assessment_id": "as-002", "runs": [{"status": "passed"}, {"status": "timeout"}], "env_ok": True},
    )
    assert code == 201
    body = json.loads(text)
    assert body["verdict"] == "UNDETERMINED" and body["detail"]["manual_review"] is True

    code, text = _request(base + "/api/v1/assessments/as-002", headers=teacher)
    assert code == 200 and json.loads(text)["verdict"] == "UNDETERMINED"
    code, _ = _request(
        base + "/api/v1/assessments/as-002/review",
        method="POST",
        headers=alice,
        data={"verdict": "PASS", "note": "学生无权复核"},
    )
    assert code == 403
    code, text = _request(
        base + "/api/v1/assessments/as-002/review",
        method="POST",
        headers=teacher,
        data={"verdict": "PASS", "note": "人工检查两次运行输出后确认通过"},
    )
    assert code == 200
    reviewed = json.loads(text)
    assert reviewed["verdict"] == "PASS" and reviewed["auto_verdict"] == "UNDETERMINED"
    assert reviewed["manual_confirmed"] is True and reviewed["manual_review"] is False
    assert reviewed["review"]["reviewed_by"] == "teacher"
    assert reviewed["detail"]["original_verdict"] == "UNDETERMINED"
    code, _ = _request(
        base + "/api/v1/assessments/as-001/review",
        method="POST",
        headers=teacher,
        data={"verdict": "FAIL", "note": "自动结论不是待确认，不能人工改判"},
    )
    assert code == 400
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM audit_log WHERE action = 'assessment.review' AND target = 'as-002'"
    )["count"] == 1

    code, text = _request(base + "/metrics")
    assert 'ai_edu_assessments_total{verdict="UNDETERMINED"}' in text
    assert 'ai_edu_exam_submissions_total{exam_id="midterm-2026"}' in text


def test_exam_audience_supports_class_and_multiple_students(live):
    base = live["base"]
    teacher = live["sessions"]["teacher"]["headers"]
    alice = live["sessions"]["alice"]["headers"]
    bob = live["sessions"]["bob"]["headers"]
    payload = {
        "exam": {
            "exam_id": "class-exam",
            "title": "计科班考试",
            "description": "",
            "start_at": "2020-01-01T00:00:00Z",
            "end_at": "2099-01-01T00:00:00Z",
            "duration_minutes": 30,
            "attempts_allowed": 1,
            "result_policy": "immediate",
            "shuffle_questions": False,
            "published": True,
            "audience_type": "class",
            "class_name": "计科2301班",
        },
        "questions": [
            {
                "question_id": "class-q1",
                "prompt": "1+1",
                "question_type": "text",
                "answer_key": "2",
                "points": 100,
                "options": [],
            }
        ],
    }
    code, text = _request(base + "/api/v1/exam-management", method="POST", headers=teacher, data=payload)
    assert code == 200
    created = json.loads(text)
    assert created["audience_type"] == "class" and created["audience_label"] == "计科2301班"
    assert created["target_accounts"] == ["alice"]
    code, text = _request(base + "/api/v1/exam-management", headers=teacher)
    assert code == 200
    classes = json.loads(text)["audience"]["classes"]
    assert {"class_name": "计科2301班", "count": 1} in classes

    code, text = _request(base + "/api/v1/exams", headers=alice)
    assert "class-exam" in {item["exam_id"] for item in json.loads(text)["items"]}
    code, text = _request(base + "/api/v1/exams", headers=bob)
    assert "class-exam" not in {item["exam_id"] for item in json.loads(text)["items"]}
    code, _ = _request(base + "/api/v1/exams/class-exam/attempts", method="POST", headers=bob, data={})
    assert code == 403
    code, text = _request(base + "/api/v1/exams/class-exam/attempts", method="POST", headers=alice, data={})
    assert code == 201

    multi = {
        "exam": {
            **payload["exam"],
            "exam_id": "multi-exam",
            "title": "指定多人考试",
            "audience_type": "accounts",
            "class_name": None,
            "accounts": ["bob", "alice", "bob"],
        },
        "questions": [
            {
                "question_id": "multi-q1",
                "prompt": "2+2",
                "question_type": "text",
                "answer_key": "4",
                "points": 100,
                "options": [],
            }
        ],
    }
    code, text = _request(base + "/api/v1/exam-management", method="POST", headers=teacher, data=multi)
    assert code == 200
    created = json.loads(text)
    assert created["target_accounts"] == ["alice", "bob"]
    assert created["audience_label"] == "指定学生（2 人）"
    code, text = _request(
        base + "/api/v1/exam-management/class-exam/copy",
        method="POST",
        headers=teacher,
        data={},
    )
    assert code == 201
    copied = json.loads(text)
    assert copied["exam_id"] != "class-exam" and copied["published"] is False and copied["editable"] is True
    code, text = _request(
        base + "/api/v1/exam-management/class-exam/release-results",
        method="POST",
        headers=teacher,
        data={},
    )
    assert code == 200 and json.loads(text)["results_released"] is True


def test_overview_events_repos_and_assessment_list(live):
    """前端平台依赖的只读聚合接口：总览、事件流、仓库、测评列表（GET/POST 同路径）。"""
    base, db = live["base"], live["db"]
    admin = live["sessions"]["admin"]["headers"]
    teacher = live["sessions"]["teacher"]["headers"]
    code = _deliver(base, "push", push_payload([commit("ov1", "alice@stu.edu.cn")]), "ov-d1")
    assert code == 202
    materialize(db)
    code, _ = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=teacher,
        data={"assessment_id": "ov-as-1", "account": "alice", "runs": [{"status": "passed"}, {"status": "passed"}]},
    )
    assert code == 201

    code, text = _request(base + "/api/v1/overview", headers=admin)
    assert code == 200
    data = json.loads(text)
    counts = data["counts"]
    assert counts["events"] == 1 and counts["signals"] == 1 and counts["assessments"] == 1
    assert counts["identities"] == 2 and counts["exam_questions"] == 2
    assert data["scope"] == {"account": None, "personal": False}
    assert data["signal_types"] == [{"signal_type": "code_commit", "count": 1}]
    assert data["verdicts"] == [{"verdict": "PASS", "count": 1}]
    assert data["repos"][0]["repo"] == "class-2301/project-a" and data["repos"][0]["commits"] == 1
    assert data["accounts"][0]["account"] == "alice" and data["accounts"][0]["display_name"] == "爱丽丝"
    assert len(data["recent_signals"]) == 1 and len(data["recent_assessments"]) == 1
    # 最近 14 天趋势：按日期升序、缺日补 0，最后一天为 UTC 今天
    from datetime import datetime, timezone

    daily = data["daily_activity"]
    assert len(daily) == 14
    assert daily[-1]["date"] == datetime.now(timezone.utc).date().isoformat()
    assert all(d["code_commit"] >= 0 and d["build_test"] >= 0 for d in daily)

    # 历史回填事件（发生时间与入库时间相差数月）不计入实时入库延迟样本
    code, text = _request(base + "/api/v1/ops", headers=admin)
    assert code == 200
    ops = json.loads(text)
    assert ops["db_backend"] == "sqlite"
    assert ops["event_types"] == [{"event_type": "commit.pushed", "count": 1}]
    assert ops["ingest_lag"]["samples"] == 0
    assert ops["uptime_seconds"] is not None
    assert ops["assessment_queue"] == {
        "pending": 0,
        "running": 0,
        "done": 0,
        "failed": 0,
        "oldest_pending_seconds": None,
    }
    # 追加一次实时事件后应有 1 个延迟样本；事件表只允许追加，不能靠 UPDATE 造样本。
    ingest_events(
        db,
        [
            Event(
                "commit.pushed",
                "test",
                utc_now(),
                {"repo": "test/live-sample", "branch": "main", "commits": []},
                source_ref="test:live-lag-sample",
            )
        ],
    )
    code, text = _request(base + "/api/v1/ops", headers=admin)
    ops = json.loads(text)
    assert ops["ingest_lag"]["samples"] == 1
    assert 0 <= ops["ingest_lag"]["avg_seconds"] < 1

    code, text = _request(base + "/api/v1/events?type=commit.pushed&account=alice@stu.edu.cn", headers=admin)
    assert code == 200
    events = json.loads(text)
    assert events["count"] == 1 and events["items"][0]["payload"]["ref"] == "refs/heads/main"

    code, text = _request(base + "/api/v1/assessments?verdict=PASS&account=alice", headers=admin)
    assert code == 200 and json.loads(text)["count"] == 1

    code, text = _request(base + "/api/v1/repos", headers=admin)
    assert code == 200 and json.loads(text)["items"][0]["builds"] == 0

    code, _ = _request(base + "/api/v1/events?limit=abc", headers=admin)
    assert code == 400


def test_ops_monitoring_summary_is_permission_scoped_and_aggregated(live, monkeypatch):
    base = live["base"]
    admin = live["sessions"]["admin"]["headers"]
    teacher = live["sessions"]["teacher"]["headers"]
    alice = live["sessions"]["alice"]["headers"]
    captured = {}

    def fake_summary(prometheus_url, alertmanager_url, *, timeout):
        captured.update(
            prometheus_url=prometheus_url,
            alertmanager_url=alertmanager_url,
            timeout=timeout,
        )
        return {
            "available": True,
            "targets": {"up": 11, "total": 11, "down": []},
            "rules": {"healthy": 20, "total": 20, "firing": 0},
            "alerts": [],
            "alert_count": 0,
            "alertmanager_reachable": True,
            "backup": {"available": True, "last_success_at": "2026-12-27T08:00:00Z", "age_seconds": 60},
            "host": {"cpu_percent": 12.5, "memory_percent": 40.0, "disk_percent": 55.5},
            "errors": [],
        }

    monkeypatch.setattr("packages.ai_edu.server.collect_monitoring_summary", fake_summary)
    code, text = _request(base + "/api/v1/ops/monitoring", headers=admin)
    assert code == 200
    data = json.loads(text)
    assert data["available"] is True
    assert data["targets"] == {"up": 11, "total": 11, "down": []}
    assert data["host"]["cpu_percent"] == 12.5
    assert captured["prometheus_url"] == "http://prometheus:9090"
    assert captured["alertmanager_url"] == "http://alertmanager:9093"
    assert captured["timeout"] == 2.0
    code, _ = _request(base + "/api/v1/ops/monitoring", headers=teacher)
    assert code == 200
    code, _ = _request(base + "/api/v1/ops/monitoring", headers=alice)
    assert code == 403
    code, _ = _request(base + "/api/v1/ops/monitoring")
    assert code == 401


def test_drilldown_filters_and_detail_endpoints(live):
    """下钻闭环：列表过滤参数（repo/date/event）、仓库详情、账号列表与账号详情。"""
    base, db = live["base"], live["db"]
    admin = live["sessions"]["admin"]["headers"]
    teacher = live["sessions"]["teacher"]["headers"]

    assert _deliver(base, "push", push_payload([commit("a1", "alice@stu.edu.cn")], repo="class-2301/project-a"), "d-push-a") == 202
    assert _deliver(base, "push", push_payload([commit("b1", "bob@stu.edu.cn")], repo="class-2301/project-b"), "d-push-b") == 202
    assert (
        _deliver(
            base,
            "workflow_run",
            workflow_run_payload(run_id=501, repo="class-2301/project-a", conclusion="success", sha="a1"),
            "d-ci-a",
        )
        == 202
    )
    materialize(db)
    code, _ = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=teacher,
        data={"assessment_id": "dd-pass", "account": "alice", "assignment": "lab1", "repo": "class-2301/project-a",
              "runs": [{"status": "passed"}, {"status": "passed"}]},
    )
    assert code == 201
    code, _ = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=teacher,
        data={"assessment_id": "dd-fail", "account": "bob", "assignment": "lab2", "repo": "class-2301/project-b",
              "runs": [{"status": "failed", "exit_code": 1, "failure_signature": "x"},
                       {"status": "failed", "exit_code": 1, "failure_signature": "x"}]},
    )
    assert code == 201

    # 信号过滤：仓库 / 日期 / 来源事件
    code, text = _request(base + "/api/v1/signals?repo=class-2301/project-a", headers=admin)
    assert code == 200
    repo_signals = json.loads(text)["items"]
    assert len(repo_signals) == 2 and all(s["repo"] == "class-2301/project-a" for s in repo_signals)
    day = repo_signals[0]["occurred_at"][:10]
    code, text = _request(base + f"/api/v1/signals?date={day}", headers=admin)
    assert code == 200 and json.loads(text)["count"] == 3
    source_event = repo_signals[0]["source_event_id"]
    code, text = _request(base + f"/api/v1/signals?event={source_event}", headers=admin)
    assert code == 200 and json.loads(text)["count"] == 1
    code, _ = _request(base + "/api/v1/signals?date=2026/04/01", headers=admin)
    assert code == 400

    # 事件过滤：仓库 / 单条事件
    code, text = _request(base + "/api/v1/events?repo=class-2301/project-b", headers=admin)
    assert code == 200 and json.loads(text)["count"] == 1
    ev_id = json.loads(text)["items"][0]["event_id"]
    code, text = _request(base + f"/api/v1/events?event={ev_id}", headers=admin)
    assert code == 200 and json.loads(text)["count"] == 1

    # 测评过滤：仓库
    code, text = _request(base + "/api/v1/assessments?repo=class-2301/project-b", headers=admin)
    assert code == 200 and json.loads(text)["count"] == 1 and json.loads(text)["items"][0]["verdict"] == "FAIL"

    # 仓库详情
    code, text = _request(base + "/api/v1/repos/class-2301/project-a", headers=admin)
    assert code == 200
    repo = json.loads(text)
    assert repo["counts"] == {"signals": 2, "commits": 1, "builds": 1, "contributors": 1, "assessments": 1}
    assert repo["ci"]["success_rate"] == 100.0 and repo["ci"]["total"] == 1
    assert repo["ci"]["conclusions"] == [{"conclusion": "success", "count": 1}]
    assert repo["contributors"][0]["account"] == "alice"
    assert len(repo["recent_commits"]) == 1 and len(repo["recent_builds"]) == 1
    assert repo["recent_assessments"][0]["assessment_id"] == "dd-pass"
    assert len(repo["daily_activity"]) == 14
    assert repo["verdicts"] == [{"verdict": "PASS", "count": 1}]
    code, _ = _request(base + "/api/v1/repos/class-2301/missing", headers=admin)
    assert code == 404

    # 账号列表（含实名、统计与测评数）
    code, text = _request(base + "/api/v1/accounts", headers=admin)
    assert code == 200
    accounts = {a["account"]: a for a in json.loads(text)["items"]}
    assert accounts["alice"]["display_name"] == "爱丽丝" and accounts["alice"]["student_no"] == "2328921001"
    assert accounts["alice"]["signals"] == 2 and accounts["alice"]["commits"] == 1 and accounts["alice"]["builds"] == 1
    assert accounts["alice"]["assessments"] == 1 and accounts["alice"]["repos"] == 1
    assert accounts["bob"]["signals"] == 1 and accounts["bob"]["assessments"] == 1

    # 账号详情
    code, text = _request(base + "/api/v1/accounts/alice", headers=admin)
    assert code == 200
    account = json.loads(text)
    assert account["identity"]["display_name"] == "爱丽丝" and account["identity"]["email"] == "alice@stu.edu.cn"
    assert account["counts"]["signals"] == 2 and account["counts"]["assessments"] == 1 and account["counts"]["repos"] == 1
    assert account["repos"][0]["repo"] == "class-2301/project-a"
    assert account["recent_assessments"][0]["assessment_id"] == "dd-pass"
    assert account["verdicts"] == [{"verdict": "PASS", "count": 1}]
    assert len(account["daily_activity"]) == 14 and len(account["recent_signals"]) == 2
    # 无信号但已实名的账号也可下钻（bob 有信号；carol 未注册 → 404）
    code, _ = _request(base + "/api/v1/accounts/nobody", headers=admin)
    assert code == 404


def test_repo_open_validates_hosted_repo_and_handles_deleted_history(live, monkeypatch):
    base, db = live["base"], live["db"]
    admin = live["sessions"]["admin"]["headers"]
    alice = live["sessions"]["alice"]["headers"]
    assert _deliver(base, "push", push_payload([commit("open1", "alice@stu.edu.cn")], repo="class-2301/project-a"), "d-open-a") == 202
    materialize(db)

    # 托管仓库存在：只允许跳往固定仓库路径和受支持的子页面。
    monkeypatch.setattr(GiteaAdapter, "repo_available", lambda self, repo: repo == "class-2301/project-a")
    code, _, headers = _request_noredirect(base + "/api/v1/repo-open/class-2301/project-a", headers=alice)
    assert code == 302 and headers["Location"] == "/class-2301/project-a"
    code, _, headers = _request_noredirect(
        base + "/api/v1/repo-open/class-2301/project-a?path=%2Fcommit%2Fabc1234", headers=alice
    )
    assert code == 302 and headers["Location"] == "/class-2301/project-a/commit/abc1234"

    # 门户有历史记录但代码托管已删除：返回可读说明，不把用户丢到裸 404。
    monkeypatch.setattr(GiteaAdapter, "repo_available", lambda self, repo: False)
    code, text, _ = _request_noredirect(base + "/api/v1/repo-open/class-2301/project-a", headers=alice)
    assert code == 404
    assert "该仓库已不在代码托管平台" in text
    assert "/portal/#/repo/class-2301/project-a" in text

    # 校验服务未知时保留原直达能力；非门户范围和危险跳转路径仍拒绝。
    monkeypatch.setattr(GiteaAdapter, "repo_available", lambda self, repo: None)
    code, _, headers = _request_noredirect(base + "/api/v1/repo-open/class-2301/project-a", headers=admin)
    assert code == 302 and headers["Location"] == "/class-2301/project-a"
    code, _ = _request(base + "/api/v1/repo-open/class-2301/not-in-portal", headers=admin)
    assert code == 404
    code, _ = _request(
        base + "/api/v1/repo-open/class-2301/project-a?path=https%3A%2F%2Fevil.example", headers=admin
    )
    assert code == 400
    code, _ = _request(base + "/api/v1/repo-open/class-2301/project-a")
    assert code == 401


def test_teacher_assignment_dispatch_and_student_status_flow(live, monkeypatch):
    base, db = live["base"], live["db"]
    teacher = live["sessions"]["teacher"]["headers"]
    alice = live["sessions"]["alice"]["headers"]
    repo_calls: list[tuple[str, str, str]] = []
    monkeypatch.setattr(GiteaAdapter, "repo_available", lambda self, repo: True)
    monkeypatch.setattr(
        GiteaAdapter,
        "ensure_assignment_repo",
        lambda self, owner, repo, language, description, student_email: (
            repo_calls.append((owner, repo, language))
            or {"status": "created", "message": f"已生成 {owner}/{repo}"}
        ),
    )
    payload = {
        "title": "函数与单元测试作业",
        "description": "在本人 project-a 仓库完成函数和测试",
        "repo_name": "project-a",
        "language": "python",
        "due_at": "2099-01-01T00:00:00Z",
        "published": True,
    }
    code, text = _request(base + "/api/v1/assignments", method="POST", headers=teacher, data=payload)
    assert code == 200
    created = json.loads(text)
    assignment_id = created["assignment_id"]
    assert created["published"] is True and created["stats"]["assigned"] == 2
    assert created["stats"]["submitted"] == 0

    code, text = _request(base + "/api/v1/assignments", headers=alice)
    assert code == 200
    student_item = json.loads(text)["items"][0]
    assert student_item["target_repo"] == "alice/project-a"
    assert student_item["submission_status"] == "not_submitted"
    code, _ = _request(base + "/api/v1/assignments", method="POST", headers=alice, data=payload)
    assert code == 403
    code, _, headers = _request_noredirect(base + "/api/v1/repo-open/alice/project-a", headers=alice)
    assert code == 302 and headers["Location"] == "/alice/project-a"
    code, text = _request(
        base + f"/api/v1/assignments/{assignment_id}/repos",
        method="POST",
        headers=teacher,
        data={"accounts": ["alice"]},
    )
    assert code == 200
    repo_result = json.loads(text)
    assert repo_result["summary"]["created"] == 1
    # 学生首次打开会自愈检查一次，教师随后手动准备会再幂等检查一次。
    assert repo_calls == [("alice", "project-a", "python"), ("alice", "project-a", "python")]
    code, _ = _request(
        base + f"/api/v1/assignments/{assignment_id}/repos",
        method="POST",
        headers=alice,
        data={"accounts": ["alice"]},
    )
    assert code == 403

    assignment_commit = commit("assign1", "alice@stu.edu.cn")
    assignment_commit["timestamp"] = utc_now()
    assert _deliver(
        base,
        "push",
        push_payload([assignment_commit], repo="alice/project-a"),
        "assignment-push",
    ) == 202
    materialize(db)
    code, text = _request(base + "/api/v1/assignments", headers=alice)
    assert json.loads(text)["items"][0]["submission_status"] == "submitted"

    code, _ = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=teacher,
        data={
            "assessment_id": "assignment-pass",
            "account": "alice",
            "assignment": "project-a",
            "repo": "alice/project-a",
            "runs": [{"status": "passed"}, {"status": "passed"}],
        },
    )
    assert code == 201
    code, text = _request(base + "/api/v1/assignments", headers=alice)
    graded = json.loads(text)["items"][0]
    assert graded["submission_status"] == "graded" and graded["verdict"] == "PASS"

    code, text = _request(base + "/api/v1/assignments", headers=teacher)
    staff_item = next(item for item in json.loads(text)["items"] if item["assignment_id"] == assignment_id)
    assert staff_item["stats"] == {"assigned": 2, "submitted": 1, "graded": 1, "passed": 1}

    # 草稿仅教师可见；已有提交后不能改变目标仓库名。
    draft = {**payload, "title": "未发布草稿", "published": False}
    code, text = _request(base + "/api/v1/assignments", method="POST", headers=teacher, data=draft)
    assert code == 200
    draft_created = json.loads(text)
    assert draft_created["assignment_id"] != assignment_id
    code, text = _request(base + "/api/v1/assignments", headers=alice)
    assert json.loads(text)["count"] == 1
    code, text = _request(base + "/api/v1/assignments", headers=teacher)
    assert json.loads(text)["count"] == 2
    code, _ = _request(
        base + "/api/v1/assignments",
        method="POST",
        headers=teacher,
        data={**payload, "assignment_id": assignment_id, "repo_name": "project-b"},
    )
    assert code == 400


def test_assignment_audience_supports_class_and_multi_student_targets(live):
    base, db = live["base"], live["db"]
    teacher = live["sessions"]["teacher"]["headers"]
    admin = live["sessions"]["admin"]["headers"]
    alice = live["sessions"]["alice"]["headers"]
    bob = live["sessions"]["bob"]["headers"]

    code, text = _request(base + "/api/v1/assignments/audience", headers=teacher)
    assert code == 200
    audience = json.loads(text)
    assert audience["classes"] == [
        {"class_name": "计科2301班", "count": 1},
        {"class_name": "软件2302班", "count": 1},
    ]
    assert {item["account"]: item["class_name"] for item in audience["students"]} == {
        "alice": "计科2301班",
        "bob": "软件2302班",
    }
    code, _ = _request(base + "/api/v1/assignments/audience", headers=alice)
    assert code == 403
    code, text = _request(base + "/api/v1/users", headers=admin)
    assert code == 200
    assert json.loads(text)["classes"] == [
        {"class_name": "计科2301班", "count": 1},
        {"class_name": "软件2302班", "count": 1},
    ]

    class_payload = {
        "title": "计科班函数作业",
        "description": "只派发给计科2301班",
        "repo_name": "project-class",
        "language": "python",
        "due_at": "2099-01-01T00:00:00Z",
        "published": True,
        "audience_type": "class",
        "class_name": "计科2301班",
    }
    code, text = _request(base + "/api/v1/assignments", method="POST", headers=teacher, data=class_payload)
    assert code == 200
    created = json.loads(text)
    class_id = created["assignment_id"]
    assert created["audience_type"] == "class" and created["audience_label"] == "计科2301班"
    assert created["target_accounts"] == ["alice"]
    assert created["stats"]["assigned"] == 1

    code, text = _request(base + "/api/v1/assignments", headers=alice)
    assert [item["assignment_id"] for item in json.loads(text)["items"]] == [class_id]
    code, text = _request(base + "/api/v1/assignments", headers=bob)
    assert json.loads(text)["items"] == []

    alice_commit = commit("class-alice", "alice@stu.edu.cn")
    alice_commit["timestamp"] = utc_now()
    bob_commit = commit("class-bob", "bob@stu.edu.cn")
    bob_commit["timestamp"] = utc_now()
    assert _deliver(
        base,
        "push",
        push_payload([alice_commit], repo="alice/project-class"),
        "class-alice-push",
    ) == 202
    assert _deliver(
        base,
        "push",
        push_payload([bob_commit], repo="bob/project-class", after="class-bob"),
        "class-bob-push",
    ) == 202
    materialize(db)
    code, text = _request(base + "/api/v1/assignments", headers=teacher)
    class_item = next(item for item in json.loads(text)["items"] if item["assignment_id"] == class_id)
    assert class_item["stats"] == {"assigned": 1, "submitted": 1, "graded": 0, "passed": 0}

    multi_payload = {
        **class_payload,
        "title": "指定多人作业",
        "repo_name": "project-multi",
        "audience_type": "accounts",
        "class_name": None,
        "accounts": ["bob", "alice", "bob"],
    }
    code, text = _request(base + "/api/v1/assignments", method="POST", headers=teacher, data=multi_payload)
    assert code == 200
    multi = json.loads(text)
    assert multi["audience_type"] == "accounts"
    assert multi["target_accounts"] == ["alice", "bob"]
    assert multi["audience_label"] == "指定学生（2 人）"
    assert multi["stats"]["assigned"] == 2
    code, text = _request(base + "/api/v1/assignments", headers=bob)
    assert [item["assignment_id"] for item in json.loads(text)["items"]] == [multi["assignment_id"]]


def test_repo_open_auto_prepares_assignment_repository(live, monkeypatch):
    base = live["base"]
    teacher = live["sessions"]["teacher"]["headers"]
    alice = live["sessions"]["alice"]["headers"]
    bob = live["sessions"]["bob"]["headers"]
    code, text = _request(
        base + "/api/v1/assignments",
        method="POST",
        headers=teacher,
        data={
            "title": "自动准备仓库测试",
            "description": "学生首次点击时自动生成",
            "repo_name": "project-auto",
            "language": "python",
            "due_at": "2099-01-01T00:00:00Z",
            "published": True,
        },
    )
    assert code == 200
    calls: list[tuple[str, str, str]] = []
    monkeypatch.setattr(GiteaAdapter, "repo_available", lambda self, repo: False)

    def prepared(self, owner, repo, language, description, student_email):
        calls.append((owner, repo, language, student_email))
        if owner == "alice":
            return {"status": "created", "message": "已生成"}
        return {"status": "failed", "message": "Gitea 用户不存在"}

    monkeypatch.setattr(GiteaAdapter, "ensure_assignment_repo", prepared)
    code, _, headers = _request_noredirect(base + "/api/v1/repo-open/alice/project-auto", headers=alice)
    assert code == 302 and headers["Location"] == "/alice/project-auto"
    assert calls == [("alice", "project-auto", "python", "alice@stu.edu.cn")]
    code, text, _ = _request_noredirect(base + "/api/v1/repo-open/bob/project-auto", headers=bob)
    assert code == 404
    assert "作业目标仓库暂未准备好" in text and "Gitea 用户不存在" in text


def test_student_scope_teacher_access_and_permission_denials(live):
    base, db = live["base"], live["db"]
    teacher = live["sessions"]["teacher"]["headers"]
    alice = live["sessions"]["alice"]
    assert _deliver(base, "push", push_payload([commit("sa1", "alice@stu.edu.cn")], repo="class-2301/project-a"), "s-a") == 202
    assert _deliver(base, "push", push_payload([commit("sb1", "bob@stu.edu.cn")], repo="class-2301/project-b"), "s-b") == 202
    materialize(db)
    code, _ = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=teacher,
        data={"assessment_id": "alice-pass", "account": "alice", "repo": "class-2301/project-a",
              "runs": [{"status": "passed"}, {"status": "passed"}]},
    )
    assert code == 201
    code, _ = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=teacher,
        data={"assessment_id": "bob-fail", "account": "bob", "repo": "class-2301/project-b",
              "runs": [{"status": "failed", "exit_code": 1}, {"status": "failed", "exit_code": 1}]},
    )
    assert code == 201

    ah = alice["headers"]
    # 学生总览：仅本人范围
    code, text = _request(base + "/api/v1/overview", headers=ah)
    overview = json.loads(text)
    assert code == 200 and overview["scope"] == {"account": "alice", "personal": True}
    assert overview["counts"]["signals"] == 1 and overview["counts"]["assessments"] == 1
    assert [r["repo"] for r in overview["repos"]] == ["class-2301/project-a"]
    assert [a["account"] for a in overview["accounts"]] == ["alice"]
    assert all(s["account"] == "alice" for s in overview["recent_signals"])

    # 列表与详情：访问他人数据一律 403
    code, text = _request(base + "/api/v1/signals", headers=ah)
    assert code == 200 and json.loads(text)["count"] == 1 and json.loads(text)["items"][0]["account"] == "alice"
    for path in [
        "/api/v1/signals?account=bob",
        "/api/v1/events?account=bob",
        "/api/v1/assessments?account=bob",
        "/api/v1/accounts/bob",
        "/api/v1/repos/class-2301/project-b",
        "/api/v1/assessments/bob-fail",
        "/api/v1/ops",
        "/api/v1/exam-management",
        "/api/v1/users",
        "/api/v1/audit",
    ]:
        code, _ = _request(base + path, headers=ah)
        assert code == 403, path
    code, _ = _request(base + "/api/v1/assessments", method="POST", headers=ah, data={"assessment_id": "student-write"})
    assert code == 403
    code, text = _request(base + "/api/v1/accounts", headers=ah)
    assert code == 200 and [a["account"] for a in json.loads(text)["items"]] == ["alice"]
    code, text = _request(base + "/api/v1/repos", headers=ah)
    assert code == 200 and [r["repo"] for r in json.loads(text)["items"]] == ["class-2301/project-a"]
    code, text = _request(base + "/api/v1/accounts/alice", headers=ah)
    assert code == 200 and json.loads(text)["account"] == "alice"
    code, text = _request(base + "/api/v1/repos/class-2301/project-a", headers=ah)
    repo = json.loads(text)
    assert code == 200 and repo["counts"]["signals"] == 1 and [c["account"] for c in repo["contributors"]] == ["alice"]
    code, text = _request(base + "/api/v1/assessments/alice-pass", headers=ah)
    assert code == 200 and json.loads(text)["account"] == "alice"

    # 考试：缺 CSRF 403；即使伪造学号，attempt 仍绑定会话学号
    code, _ = _request(
        base + "/api/v1/exams/midterm-2026/attempts",
        method="POST",
        headers=_cookie_only(ah),
        data={"student_no": "2328921002"},
    )
    assert code == 403
    code, text = _request(
        base + "/api/v1/exams/midterm-2026/attempts",
        method="POST",
        headers=ah,
        data={"student_no": "2328921002", "answers": {"q1": "2", "q2": "SYN-ACK"}},
    )
    assert code == 201
    attempt = json.loads(text)
    assert attempt["student_no"] == "2328921001"
    attempt_id = attempt["attempt_id"]
    code, _ = _request(
        base + f"/api/v1/exam-attempts/{attempt_id}/submit",
        method="POST",
        headers=_cookie_only(ah),
        data={"answers": {"q1": "2", "q2": "SYN-ACK"}},
    )
    assert code == 403
    code, text = _request(
        base + f"/api/v1/exam-attempts/{attempt_id}/submit",
        method="POST",
        headers=ah,
        data={"revision": attempt["revision"], "answers": {"q1": "2", "q2": "SYN-ACK"}},
    )
    assert code == 200
    result = json.loads(text)
    assert result["student_no"] == "2328921001" and result["score"] == 100

    # 教师：可看全班、可写测评，但用户管理与审计仍为 403
    code, text = _request(base + "/api/v1/overview", headers=teacher)
    assert code == 200 and json.loads(text)["scope"]["personal"] is False
    code, text = _request(base + "/api/v1/accounts", headers=teacher)
    assert code == 200 and len(json.loads(text)["items"]) == 2
    code, _ = _request(base + "/api/v1/ops", headers=teacher)
    assert code == 200
    code, text = _request(base + "/api/v1/exam-management", headers=teacher)
    assert code == 200 and json.loads(text)["items"][0]["exam_id"] == "midterm-2026"
    for path in ["/api/v1/users", "/api/v1/audit"]:
        code, _ = _request(base + path, headers=teacher)
        assert code == 403
    code, _ = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=_cookie_only(teacher),
        data={"assessment_id": "t-no-csrf", "runs": [{"status": "passed"}]},
    )
    assert code == 403
    code, _ = _request(
        base + "/api/v1/assessments",
        method="POST",
        headers=teacher,
        data={"assessment_id": "t-pass", "account": "alice", "runs": [{"status": "passed"}, {"status": "passed"}]},
    )
    assert code == 201

    # 业务写操作与越权尝试同样进入审计
    code, text = _request(
        base + "/api/v1/audit?actor=teacher&limit=20",
        headers=live["sessions"]["admin"]["headers"],
    )
    teacher_actions = {item["action"] for item in json.loads(text)["items"]}
    assert code == 200 and "assessment.create" in teacher_actions
    code, text = _request(
        base + "/api/v1/audit?actor=alice&limit=20",
        headers=live["sessions"]["admin"]["headers"],
    )
    alice_actions = {item["action"] for item in json.loads(text)["items"]}
    assert code == 200 and "exam.submit" in alice_actions


def test_real_account_onboarding_and_forced_password_change(live, monkeypatch):
    base, db = live["base"], live["db"]
    admin = live["sessions"]["admin"]["headers"]
    teacher = live["sessions"]["teacher"]["headers"]
    adapter_calls: list[tuple[str, str, str, str]] = []

    def provision(self, username, email, display_name, password):
        adapter_calls.append((username, email, display_name, password))
        return {
            "status": "created" if password else "existing",
            "message": "Gitea 账号已创建" if password else "Gitea 同名账号已存在",
        }

    monkeypatch.setattr(GiteaAdapter, "provision_account", provision)
    monkeypatch.setenv("GITEA_BASE_URL", "http://gitea.test")
    monkeypatch.setenv("GITEA_ADMIN_TOKEN", "admin-token")
    code, text = _request(base + "/api/v1/users", headers=admin)
    assert code == 200 and json.loads(text)["onboarding"]["gitea_provisioning_enabled"] is True
    payload = {
        "username": "realuser",
        "role": "student",
        "display_name": "真实学生",
        "email": "realuser@stu.edu.cn",
        "student_no": "2328921099",
        "provision_gitea": True,
    }
    code, text = _request(base + "/api/v1/onboarding/accounts", method="POST", headers=admin, data=payload)
    assert code == 201
    result = json.loads(text)
    assert result["identity_status"] == "created"
    assert result["portal_status"] == "created"
    assert result["gitea"]["status"] == "created"
    assert result["must_change_password"] is True
    password = result["initial_password"]
    assert password and len(password) >= 10
    assert adapter_calls[-1] == ("realuser", "realuser@stu.edu.cn", "真实学生", password)
    assert db.query_one("SELECT account, student_no FROM identities WHERE email = ?", ["realuser@stu.edu.cn"]) == {
        "account": "realuser",
        "student_no": "2328921099",
    }

    # 重试幂等：已有账号不重复创建，也不再次返回初始密码。
    code, text = _request(base + "/api/v1/onboarding/accounts", method="POST", headers=admin, data=payload)
    assert code == 200
    repeated = json.loads(text)
    assert repeated["identity_status"] == "existing"
    assert repeated["portal_status"] == "existing"
    assert repeated["initial_password"] is None
    assert adapter_calls[-1][3] == ""

    # 首次登录后业务接口被服务端拦截；改密后同一会话恢复访问。
    new_session = _login(base, "realuser", password)
    assert new_session["user"]["must_change_password"] is True
    code, text = _request(base + "/api/v1/overview", headers=new_session["headers"])
    assert code == 403 and "首次登录必须先修改初始密码" in text
    code, text = _request(
        base + "/api/v1/auth/password",
        method="POST",
        headers=new_session["headers"],
        data={"current_password": password, "new_password": "NewReal@2026pass"},
    )
    assert code == 200 and json.loads(text)["must_change_password"] is False
    code, _ = _request(base + "/api/v1/overview", headers=new_session["headers"])
    assert code == 200

    # 不同用户名占用同一实名邮箱必须拒绝；教师无用户管理权限。
    conflict = {**payload, "username": "another", "student_no": "2328921100"}
    code, _ = _request(base + "/api/v1/onboarding/accounts", method="POST", headers=admin, data=conflict)
    assert code == 400
    code, _ = _request(base + "/api/v1/onboarding/accounts", method="POST", headers=teacher, data=payload)
    assert code == 403


def test_onboarding_upgrades_existing_local_user_and_creates_gitea(live, monkeypatch):
    base = live["base"]
    admin = live["sessions"]["admin"]["headers"]
    calls: list[str] = []
    monkeypatch.setattr(
        GiteaAdapter,
        "provision_account",
        lambda self, username, email, display_name, password: (
            calls.append(password) or {"status": "created", "message": "Gitea 账号已创建"}
        ),
    )
    old_password = "Existing@2026pass"
    new_initial = "ResetForGitea@2026"
    code, _ = _request(
        base + "/api/v1/users",
        method="POST",
        headers=admin,
        data={
            "username": "existinguser",
            "password": old_password,
            "role": "student",
            "display_name": "已有账号",
            "email": "existinguser@stu.edu.cn",
            "student_no": "2328921101",
        },
    )
    assert code == 201
    code, text = _request(
        base + "/api/v1/onboarding/accounts",
        method="POST",
        headers=admin,
        data={
            "username": "existinguser",
            "role": "student",
            "display_name": "已有账号",
            "email": "existinguser@stu.edu.cn",
            "student_no": "2328921101",
            "initial_password": new_initial,
            "provision_gitea": True,
        },
    )
    assert code == 200
    result = json.loads(text)
    assert result["portal_status"] == "existing"
    assert result["portal_password_updated"] is True
    assert result["initial_password"] == new_initial
    assert result["must_change_password"] is True
    assert result["gitea"]["status"] == "created"
    assert calls == [new_initial]
    code, _ = _request(
        base + "/api/v1/auth/login",
        method="POST",
        data={"username": "existinguser", "password": old_password},
    )
    assert code == 401
    session = _login(base, "existinguser", new_initial)
    assert session["user"]["must_change_password"] is True
    code, _ = _request(base + "/api/v1/overview", headers=session["headers"])
    assert code == 403


def test_admin_user_management_password_and_audit(live):
    base = live["base"]
    admin = live["sessions"]["admin"]
    ah = admin["headers"]
    code, text = _request(base + "/api/v1/users", headers=ah)
    assert code == 200
    users = json.loads(text)["items"]
    assert {u["username"] for u in users} == {"admin", "teacher", "alice", "bob"}
    assert all("password_hash" not in u and "password_salt" not in u for u in users)
    assert {r["role"] for r in json.loads(text)["roles"]} == {"student", "teacher", "admin"}

    # 新建用户：校验用户名唯一、角色与口令强度
    payload = {"username": "carol", "password": "Carol@2026pass", "role": "student",
               "display_name": "苏然", "email": "carol@stu.edu.cn", "student_no": "2328921003"}
    code, text = _request(base + "/api/v1/users", method="POST", headers=ah, data=payload)
    assert code == 201
    carol = json.loads(text)
    assert carol["role"] == "student" and carol["account"] == "carol" and carol["auth_source"] == "local"
    code, _ = _request(base + "/api/v1/users", method="POST", headers=ah, data=payload)
    assert code == 400
    code, _ = _request(base + "/api/v1/users", method="POST", headers=ah,
                       data={"username": "weakuser", "password": "short", "role": "student"})
    assert code == 400
    code, _ = _request(base + "/api/v1/users", method="POST", headers=ah,
                       data={"username": "badrole", "password": "BadRole@2026", "role": "root"})
    assert code == 400
    code, _ = _request(base + "/api/v1/users", method="POST", headers=ah,
                       data={"username": "dupaccount", "password": "DupAcct@2026", "role": "student", "account": "alice"})
    assert code == 400

    # 新用户登录后可访问自身数据；角色变更会吊销旧会话，重新登录后权限生效
    carol_session = _login(base, "carol", "Carol@2026pass")
    assert carol_session["user"]["role"] == "student"
    assert "assessments.write" not in carol_session["data"]["permissions"]
    code, _ = _request(
        base + "/api/v1/users/carol",
        method="PATCH",
        headers=ah,
        data={"display_name": "苏然老师", "role": "teacher"},
    )
    assert code == 200
    code, text = _request(base + "/api/v1/auth/me", headers=_cookie_only(carol_session["headers"]))
    assert code == 200 and json.loads(text)["authenticated"] is False
    code, _ = _request(base + "/api/v1/overview", headers=carol_session["headers"])
    assert code == 401
    carol_session = _login(base, "carol", "Carol@2026pass")
    assert carol_session["user"]["role"] == "teacher" and carol_session["user"]["display_name"] == "苏然老师"
    code, _ = _request(base + "/api/v1/ops", headers=carol_session["headers"])
    assert code == 200

    # 停用后无法登录，已有会话失效
    code, text = _request(base + "/api/v1/users/carol", method="PATCH", headers=ah, data={"active": False})
    assert code == 200 and json.loads(text)["active"] is False
    code, _ = _request(base + "/api/v1/auth/login", method="POST", data={"username": "carol", "password": "Carol@2026pass"})
    assert code == 403
    code, _ = _request(base + "/api/v1/overview", headers=carol_session["headers"])
    assert code == 401

    # 管理员重置口令：旧会话与旧口令失效
    code, _ = _request(
        base + "/api/v1/users/bob/password", method="POST", headers=ah, data={"new_password": "BobNew@2026x"}
    )
    assert code == 200
    code, _ = _request(base + "/api/v1/overview", headers=live["sessions"]["bob"]["headers"])
    assert code == 401
    code, _ = _request(base + "/api/v1/auth/login", method="POST", data={"username": "bob", "password": PASSWORDS["bob"]})
    assert code == 401
    bob_new = _login(base, "bob", "BobNew@2026x")
    assert bob_new["user"]["username"] == "bob"
    assert bob_new["user"]["must_change_password"] is True

    # 管理员不能停用/降级自己（且系统至少保留一个启用管理员）
    code, _ = _request(base + "/api/v1/users/admin", method="PATCH", headers=ah, data={"active": False})
    assert code == 400
    code, _ = _request(base + "/api/v1/users/admin", method="PATCH", headers=ah, data={"role": "teacher"})
    assert code == 400

    # 本人改密：校验当前口令、新口令强度，成功后其他设备会话失效
    alice = _login(base, "alice", PASSWORDS["alice"])
    code, _ = _request(
        base + "/api/v1/auth/password",
        method="POST",
        headers=alice["headers"],
        data={"current_password": "Wrong@2026pass", "new_password": "AliceNew@2026x"},
    )
    assert code == 401
    code, _ = _request(
        base + "/api/v1/auth/password",
        method="POST",
        headers=alice["headers"],
        data={"current_password": PASSWORDS["alice"], "new_password": "short"},
    )
    assert code == 400
    code, _ = _request(
        base + "/api/v1/auth/password",
        method="POST",
        headers=alice["headers"],
        data={"current_password": PASSWORDS["alice"], "new_password": "AliceNew@2026x"},
    )
    assert code == 200
    # 当前会话保留，旧会话（fixture 登录的那个）失效
    code, _ = _request(base + "/api/v1/overview", headers=alice["headers"])
    assert code == 200
    code, _ = _request(base + "/api/v1/overview", headers=live["sessions"]["alice"]["headers"])
    assert code == 401
    code, _ = _request(base + "/api/v1/auth/login", method="POST", data={"username": "alice", "password": PASSWORDS["alice"]})
    assert code == 401
    _login(base, "alice", "AliceNew@2026x")

    # 审计日志：动作、结果、操作者过滤；教师无权访问
    code, text = _request(base + "/api/v1/audit?limit=200", headers=ah)
    assert code == 200
    actions = {item["action"] for item in json.loads(text)["items"]}
    for expected in {
        "auth.login",
        "auth.login_failed",
        "auth.password_change",
        "user.create",
        "user.update",
        "user.password_reset",
    }:
        assert expected in actions, expected
    code, text = _request(base + "/api/v1/audit?action=user&result=ok&actor=admin&limit=50", headers=ah)
    rows = json.loads(text)["items"]
    assert code == 200 and rows and all(r["action"].startswith("user.") for r in rows)
    assert all(r["actor"] == "admin" and r["result"] == "ok" for r in rows)
    code, text = _request(base + "/api/v1/audit?result=denied&limit=10", headers=ah)
    assert code == 200 and all(r["result"] == "denied" for r in json.loads(text)["items"])
    code, _ = _request(base + "/api/v1/audit", headers=live["sessions"]["teacher"]["headers"])
    assert code == 403


def test_gitea_oauth_flow(live, monkeypatch):
    base = live["base"]
    code, text = _request(base + "/api/v1/auth/config")
    assert code == 200 and json.loads(text)["gitea_oauth_enabled"] is False
    code, _ = _request(base + "/api/v1/auth/gitea/login")
    assert code == 400

    monkeypatch.setenv("GITEA_OAUTH_CLIENT_ID", "client-123")
    monkeypatch.setenv("GITEA_OAUTH_CLIENT_SECRET", "secret-456")
    monkeypatch.setenv("GITEA_BASE_URL", "http://gitea.test")
    code, text = _request(base + "/api/v1/auth/config")
    assert code == 200 and json.loads(text)["gitea_oauth_enabled"] is True

    code, _, headers = _request_noredirect(base + "/api/v1/auth/gitea/login?next=/portal/%23/overview")
    assert code == 302
    location = headers["Location"]
    parsed = urlparse(location)
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == "http://gitea.test/login/oauth/authorize"
    query = parse_qs(parsed.query)
    assert query["client_id"] == ["client-123"] and query["response_type"] == ["code"]
    assert query["redirect_uri"][0].endswith("/api/v1/auth/gitea/callback")
    state = query["state"][0]

    monkeypatch.setattr("packages.ai_edu.auth._oauth_post_form", lambda url, form: {"access_token": "tok-1"})
    monkeypatch.setattr(
        "packages.ai_edu.auth._oauth_fetch_user",
        lambda url, token: {"login": "alice", "email": "alice@stu.edu.cn", "full_name": "林晓"},
    )
    code, _, headers = _request_noredirect(base + f"/api/v1/auth/gitea/callback?code=abc&state={state}")
    assert code == 302 and headers["Location"] == "/portal/#/overview"
    cookie = (headers.get("Set-Cookie") or "").split(";", 1)[0]
    assert cookie.startswith("ai_edu_session=")
    code, text = _request(base + "/api/v1/auth/me", headers={"Cookie": cookie})
    me = json.loads(text)
    assert code == 200 and me["authenticated"] is True and me["user"]["username"] == "alice"
    assert me["user"]["role"] == "student"

    # state 一次性：重放返回 400
    code, _ = _request(base + f"/api/v1/auth/gitea/callback?code=abc&state={state}")
    assert code == 400
    # 未映射的 Gitea 账号：403，不自动开通
    code, _, headers = _request_noredirect(base + "/api/v1/auth/gitea/login")
    assert code == 302
    state2 = parse_qs(urlparse(headers["Location"]).query)["state"][0]
    monkeypatch.setattr(
        "packages.ai_edu.auth._oauth_fetch_user",
        lambda url, token: {"login": "ghost", "email": "ghost@stu.edu.cn", "full_name": "未映射"},
    )
    code, text = _request(base + f"/api/v1/auth/gitea/callback?code=abc&state={state2}")
    assert code == 403
    assert "未映射" in json.loads(text)["error"]


def test_audit_log_append_only_triggers(db):
    auth_service.audit(db, "auth.login", actor="alice", role="student", target="alice", result="ok")
    before = db.query_one("SELECT COUNT(*) AS n FROM audit_log")["n"]
    assert before >= 1
    with pytest.raises(Exception, match="append-only"):
        db.execute("UPDATE audit_log SET detail = ? WHERE actor = ?", ["tampered", "alice"])
    with pytest.raises(Exception, match="append-only"):
        db.execute("DELETE FROM audit_log WHERE actor = ?", ["alice"])
    after = db.query_one("SELECT COUNT(*) AS n FROM audit_log")["n"]
    assert after == before
    row = db.query_one("SELECT detail FROM audit_log WHERE actor = ?", ["alice"])
    assert row["detail"] is None


def test_event_store_append_only_triggers(db):
    event = Event(
        "commit.pushed",
        "test",
        utc_now(),
        {"repo": "class-2301/project-a", "branch": "main", "commits": []},
        source_ref="test:append-only",
    )
    assert ingest_events(db, [event]).inserted == 1
    before = db.query_one("SELECT COUNT(*) AS n FROM events")["n"]
    with pytest.raises(Exception, match="append-only"):
        db.execute("UPDATE events SET actor_email = ? WHERE event_id = ?", ["tampered@example.com", event.event_id])
    with pytest.raises(Exception, match="append-only"):
        db.execute("DELETE FROM events WHERE event_id = ?", [event.event_id])
    after = db.query_one("SELECT COUNT(*) AS n FROM events")["n"]
    assert after == before
    row = db.query_one("SELECT actor_email FROM events WHERE event_id = ?", [event.event_id])
    assert row["actor_email"] is None
