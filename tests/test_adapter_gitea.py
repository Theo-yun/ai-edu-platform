"""Gitea Webhook 适配器：签名校验、幂等、信号产出。"""

import json
import urllib.error

from conftest import WEBHOOK_SECRET, commit, post_webhook, push_payload, workflow_run_payload

from packages.adapters.gitea import GiteaAdapter, GiteaClient
from packages.ai_edu.events import EVENT_COMMIT_PUSHED, Event, ingest_events
from packages.ai_edu.signals import materialize


def test_bad_signature_rejected(db):
    adapter = GiteaAdapter(db, secret=WEBHOOK_SECRET)
    code, body = post_webhook(adapter, "push", push_payload([commit("a1", "alice@stu.edu.cn")]), secret="wrong")
    assert code == 401 and "error" in body
    assert db.query_one("SELECT COUNT(*) AS c FROM events")["c"] == 0


def test_push_webhook_creates_commit_signals_and_is_idempotent(db):
    adapter = GiteaAdapter(db, secret=WEBHOOK_SECRET)
    payload = push_payload([commit("a1", "alice@stu.edu.cn"), commit("a2", "stranger@qq.com")])
    code, body = post_webhook(adapter, "push", payload, delivery="del-1")
    assert code == 202 and body["inserted"] == 1
    # 重复投递（相同 delivery id 或不同 delivery id）都不应重复入库
    code2, body2 = post_webhook(adapter, "push", payload, delivery="del-1")
    code3, body3 = post_webhook(adapter, "push", payload, delivery="del-2")
    assert body2["duplicates"] == 1 and body3["duplicates"] == 1
    assert db.query_one("SELECT COUNT(*) AS c FROM events")["c"] == 1

    signals, skips = materialize(db)
    assert signals == 1 and skips == 1
    row = db.query_one("SELECT * FROM signals")
    assert row["signal_type"] == "code_commit" and row["account"] == "alice" and row["repo"] == "class-2301/project-a"


def test_workflow_run_webhook_creates_build_test_signal(db):
    adapter = GiteaAdapter(db, secret=WEBHOOK_SECRET)
    code, body = post_webhook(adapter, "workflow_run", workflow_run_payload(run_id=55, conclusion="failure"), delivery="del-w1")
    assert code == 202 and body["inserted"] == 1
    # 非 completed 动作忽略
    code2, _ = post_webhook(adapter, "workflow_run", workflow_run_payload(run_id=56, action="in_progress"), delivery="del-w2")
    assert code2 == 202
    signals, _ = materialize(db)
    assert signals == 1
    row = db.query_one("SELECT * FROM signals WHERE signal_type = 'build_test'")
    assert row["account"] == "alice"
    import json
    payload = json.loads(row["payload"])
    assert payload["run_id"] == "55" and payload["passed"] is False and payload["duration_ms"] == 150000


def test_branch_delete_push_ignored(db):
    adapter = GiteaAdapter(db, secret=WEBHOOK_SECRET)
    payload = push_payload([], after="0000000000000000000000000000000000000000")
    code, body = post_webhook(adapter, "push", payload, delivery="del-zero")
    assert code == 202 and body["status"] == "ignored"


def test_gitea_repo_availability_distinguishes_missing_from_outage(monkeypatch):
    client = GiteaClient("http://gitea.invalid", "test-token")

    monkeypatch.setattr(client, "_get_json", lambda path, params=None: {"id": 1, "full_name": "class/project"})
    assert client.repo_exists("class", "project") is True

    def missing(path, params=None):
        raise urllib.error.HTTPError("http://gitea.invalid", 404, "not found", {}, None)

    monkeypatch.setattr(client, "_get_json", missing)
    assert client.repo_exists("class", "missing") is False

    def outage(path, params=None):
        raise urllib.error.URLError("temporary outage")

    monkeypatch.setattr(client, "_get_json", outage)
    assert client.repo_exists("class", "project") is None


def test_gitea_admin_create_user_sends_must_change_password(monkeypatch):
    captured = {}

    class Response:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b"{}"

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr("packages.adapters.gitea.urllib.request.urlopen", fake_urlopen)
    client = GiteaClient("http://gitea.invalid", "admin-token")
    result = client.admin_create_user("newuser", "newuser@stu.edu.cn", "新用户", "Init@2026pass")
    assert result["status"] == "created"
    payload = json.loads(captured["request"].data.decode("utf-8"))
    assert payload == {
        "username": "newuser",
        "email": "newuser@stu.edu.cn",
        "full_name": "新用户",
        "password": "Init@2026pass",
        "must_change_password": True,
        "send_notify": False,
    }
    assert captured["request"].headers["Authorization"] == "token admin-token"


def test_gitea_provision_account_is_skipped_without_admin_token(db, monkeypatch):
    monkeypatch.setenv("GITEA_BASE_URL", "http://gitea.invalid")
    monkeypatch.delenv("GITEA_ADMIN_TOKEN", raising=False)
    result = GiteaAdapter(db).provision_account("newuser", "newuser@stu.edu.cn", "新用户", "Init@2026pass")
    assert result["status"] == "skipped"
    assert "GITEA_ADMIN_TOKEN" in result["message"]


def test_gitea_generate_assignment_repo_uses_language_template(monkeypatch):
    captured = {}

    class Response:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b"{}"

    def fake_urlopen(request, timeout):
        captured["request"] = request
        return Response()

    monkeypatch.setattr("packages.adapters.gitea.urllib.request.urlopen", fake_urlopen)
    client = GiteaClient("http://gitea.invalid", "repo-admin-token")
    result = client.generate_repo_from_template(
        "class-2301",
        "template-cpp",
        "theo",
        "project-a",
        "函数作业",
    )
    assert result["status"] == "created"
    assert captured["request"].full_url.endswith("/api/v1/repos/class-2301/template-cpp/generate")
    payload = json.loads(captured["request"].data.decode("utf-8"))
    assert payload["owner"] == "theo" and payload["name"] == "project-a"
    assert payload["git_content"] is True and payload["webhook"] is False


def test_ensure_assignment_repo_installs_webhook_and_action_secrets(db, monkeypatch):
    monkeypatch.setenv("GITEA_BASE_URL", "http://gitea.invalid")
    monkeypatch.setenv("GITEA_ADMIN_TOKEN", "repo-admin-token")
    monkeypatch.setenv("AI_EDU_WEBHOOK_SECRET", "webhook-secret")
    monkeypatch.setenv("AI_EDU_WEBHOOK_URL", "http://ai-edu:8080/webhooks/gitea")
    calls = []
    monkeypatch.setattr(GiteaClient, "repo_exists", lambda self, owner, repo: False)
    monkeypatch.setattr(
        GiteaClient,
        "generate_repo_from_template",
        lambda self, template_owner, template_repo, owner, repo, description: (
            calls.append(("repo", template_repo, owner, repo))
            or {"status": "created", "message": "created"}
        ),
    )
    monkeypatch.setattr(
        GiteaClient,
        "ensure_repo_hook",
        lambda self, owner, repo, url, secret: (
            calls.append(("hook", url, secret)) or {"status": "created", "message": "created"}
        ),
    )
    monkeypatch.setattr(
        GiteaClient,
        "ensure_action_secret",
        lambda self, owner, repo, name, value: (
            calls.append(("secret", name, value)) or {"status": "created", "message": "created"}
        ),
    )
    result = GiteaAdapter(db).ensure_assignment_repo(
        "theo",
        "project-a",
        "cpp",
        "函数作业",
        "hcyyyx1990027@gmail.com",
    )
    assert result["status"] == "created"
    assert calls == [
        ("repo", "template-cpp", "theo", "project-a"),
        ("hook", "http://ai-edu:8080/webhooks/gitea", "webhook-secret"),
        ("secret", "AI_EDU_WEBHOOK_SECRET", "webhook-secret"),
        ("secret", "STUDENT_EMAIL", "hcyyyx1990027@gmail.com"),
    ]


def test_gitea_adapter_resolves_only_configured_domain_noreply_email(db, monkeypatch):
    monkeypatch.setenv("GITEA_ROOT_URL", "https://git.class2301.edu.cn/")
    monkeypatch.setenv("GITEA_BASE_URL", "http://gitea.invalid")
    monkeypatch.setenv("GITEA_ADMIN_TOKEN", "admin-token")
    requested = []
    monkeypatch.setattr(
        GiteaClient,
        "_get_json",
        lambda self, path, params=None: (
            requested.append(path)
            or {"login": "theo", "email": "hcyyyx1990027@gmail.com"}
        ),
    )
    adapter = GiteaAdapter(db, secret=WEBHOOK_SECRET)
    payload = push_payload(
        [commit("noreply1", "theo@noreply.git.class2301.edu.cn")],
        repo="theo/project-a",
    )
    events = adapter.to_events("push", payload, "delivery-noreply")
    assert events[0].payload["commits"][0]["author_email"] == "hcyyyx1990027@gmail.com"
    assert requested == ["/api/v1/users/theo"]

    spoof = push_payload(
        [commit("noreply2", "theo@noreply.evil.example")],
        repo="theo/project-a",
    )
    spoof_events = adapter.to_events("push", spoof, "delivery-spoof")
    assert spoof_events[0].payload["commits"][0]["author_email"] == "theo@noreply.evil.example"
    assert requested == ["/api/v1/users/theo"]


def test_backfill_appends_corrective_event_for_historical_noreply(db):
    class FakeClient:
        def list_commits(self, owner, repo, since=None, max_pages=3):
            return [
                {
                    "id": "corrective-sha",
                    "message": "feat: web edit",
                    "author": {"email": "theo@noreply.git.class2301.edu.cn", "name": "闫雲箫"},
                    "timestamp": "2026-12-27T07:40:45Z",
                    "stats": {"additions": 1, "deletions": 0, "total": 1},
                }
            ]

        def list_action_runs(self, owner, repo, max_pages=3):
            return []

    repo = "theo/project-a"
    db.execute(
        "INSERT INTO identities (email, account, student_no, display_name) VALUES (?, ?, ?, ?)",
        ["hcyyyx1990027@gmail.com", "theo", "3238921110", "闫雲箫"],
    )
    old_commit = {"sha": "corrective-sha", "author_email": "theo@noreply.git.class2301.edu.cn"}
    ingest_events(
        db,
        [
            Event(
                EVENT_COMMIT_PUSHED,
                "gitea",
                "2026-12-27T07:40:45Z",
                {"repo": repo, "branch": "main", "commits": [old_commit]},
                source_ref=f"{repo}:commit:corrective-sha",
            )
        ],
    )
    adapter = GiteaAdapter(db)
    adapter._resolve_noreply_email = lambda email: "hcyyyx1990027@gmail.com"
    result = adapter.backfill(FakeClient(), "theo", "project-a")
    assert result.inserted == 1
    rows = db.query("SELECT payload FROM events ORDER BY seq")
    assert len(rows) == 2
    assert "hcyyyx1990027@gmail.com" in rows[-1]["payload"]
    signals = db.query("SELECT account, signal_type FROM signals WHERE repo = ?", [repo])
    assert signals == [{"account": "theo", "signal_type": "code_commit"}]
