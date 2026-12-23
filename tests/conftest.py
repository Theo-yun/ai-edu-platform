"""测试公共夹具与 Gitea 载荷构造器。"""

from __future__ import annotations

import hashlib
import hmac
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.ai_edu.db import Database  # noqa: E402

WEBHOOK_SECRET = "test-webhook-secret"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_EDU_DB_URL", f"sqlite:///{tmp_path / 'test.db'}")
    database = Database(f"sqlite:///{tmp_path / 'test.db'}")
    database.init_schema()
    database.execute(
        "INSERT INTO identities (email, account, student_no, display_name) VALUES (?, ?, ?, ?)",
        ["alice@stu.edu.cn", "alice", "2328921001", "爱丽丝"],
    )
    database.execute(
        "INSERT INTO identities (email, account, student_no, display_name) VALUES (?, ?, ?, ?)",
        ["bob@stu.edu.cn", "bob", "2328921002", "鲍勃"],
    )
    return database


def sign(body: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def commit(sha: str, email: str, message: str = "feat: demo", additions: int = 3, deletions: int = 1, files: int = 2):
    return {
        "id": sha,
        "message": message,
        "author": {"email": email, "name": email.split("@")[0], "username": email.split("@")[0]},
        "timestamp": "2026-04-01T08:00:00Z",
        "added": ["a.py"][:files],
        "removed": [],
        "modified": ["b.py"] if files > 1 else [],
        "stats": {"additions": additions, "deletions": deletions, "total": files},
    }


def push_payload(commits: list[dict], repo: str = "class-2301/project-a", branch: str = "main", after: str = "abc123"):
    return {
        "ref": f"refs/heads/{branch}",
        "before": "0000000000000000000000000000000000000000",
        "after": after,
        "commits": commits,
        "repository": {"full_name": repo, "name": repo.split("/")[-1]},
        "pusher": {"login": "alice", "email": "alice@stu.edu.cn"},
        "sender": {"login": "alice", "email": "alice@stu.edu.cn"},
    }


def workflow_run_payload(
    run_id: int = 101,
    repo: str = "class-2301/project-a",
    conclusion: str = "success",
    sha: str = "abc123",
    actor_email: str = "alice@stu.edu.cn",
    commit_author_email: str = "alice@stu.edu.cn",
    action: str = "completed",
):
    return {
        "action": action,
        "workflow_run": {
            "id": run_id,
            "name": "ci",
            "head_sha": sha,
            "status": "completed",
            "conclusion": conclusion,
            "run_started_at": "2026-04-01T08:00:00Z",
            "updated_at": "2026-04-01T08:02:30Z",
            "head_commit": {"author": {"email": commit_author_email}, "timestamp": "2026-04-01T07:59:00Z"},
        },
        "repository": {"full_name": repo},
        "sender": {"login": actor_email.split("@")[0], "email": actor_email},
    }


def post_webhook(adapter, event: str, payload: dict, delivery: str = "del-1", secret: str = WEBHOOK_SECRET):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"X-Gitea-Event": event, "X-Gitea-Delivery": delivery, "X-Gitea-Signature": sign(body, secret)}
    return adapter.handle_webhook(headers, body)
