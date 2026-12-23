"""端到端验证自动测评链路。

模拟一次 CI 完成上报（签名 workflow_run Webhook），平台落事件/信号后在后台调用
判分服务：判分服务从 Gitea 拉取真实仓库归档，在一次性容器沙箱中两次运行测试，
平台把结论幂等写入 grade_results。脚本随后轮询数据库打印结论。

用法（在运行中的栈内执行，环境变量已由 compose 注入）：
  docker compose exec -T ai-edu python scripts/verify_auto_assessment.py --repo class-2301/project-a

本地执行时可通过参数/环境变量提供：
  --gitea-url / GITEA_BASE_URL（默认 http://127.0.0.1:3000）
  --webhook-secret / AI_EDU_WEBHOOK_SECRET（必填）
  --portal-url / PORTAL_BASE_URL（默认 http://127.0.0.1:8080，容器内自访问）
  --gitea-token / GITEA_TOKEN（仓库非公开时必填）
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.ai_edu.auto_assess import build_assessment_id  # noqa: E402
from packages.ai_edu.db import Database  # noqa: E402


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def gitea_branch_head(gitea_url: str, token: str, repo: str, branch: str) -> tuple[str, str]:
    url = f"{gitea_url.rstrip('/')}/api/v1/repos/{repo}/branches/{branch}"
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"token {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    commit = data.get("commit") or {}
    sha = str(commit.get("id") or "")
    if not sha:
        raise RuntimeError(f"无法从 Gitea 获取 {repo}@{branch} 的最新提交")
    email = ""
    inner = (commit.get("commit") or {}).get("author") if isinstance(commit.get("commit"), dict) else {}
    if isinstance(inner, dict):
        email = str(inner.get("email") or "")
    if not email and isinstance(commit.get("author"), dict):
        email = str(commit["author"].get("email") or "")
    return sha, email.strip().lower()


def post_webhook(portal_url: str, secret: str, repo: str, sha: str, email: str) -> tuple[int, dict]:
    now = _iso_now()
    payload = {
        "action": "completed",
        "workflow_run": {
            "id": int(time.time()),
            "name": "verify-auto-assess",
            "head_sha": sha,
            "status": "completed",
            "conclusion": "success",
            "run_started_at": now,
            "updated_at": now,
            "head_commit": {"author": {"email": email}, "timestamp": now},
        },
        "repository": {"full_name": repo},
        "sender": {"login": email.split("@")[0] if email else "ci", "email": email},
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    signature = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(
        f"{portal_url.rstrip('/')}/webhooks/gitea",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Gitea-Event": "workflow_run",
            "X-Gitea-Delivery": f"verify-{int(time.time() * 1000)}",
            "X-Gitea-Signature": signature,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="端到端验证自动测评（模拟 CI workflow_run 上报）")
    parser.add_argument("--repo", default="class-2301/project-a")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--gitea-url", default=os.environ.get("GITEA_BASE_URL", "http://127.0.0.1:3000"))
    parser.add_argument("--gitea-token", default=os.environ.get("GITEA_TOKEN", ""))
    parser.add_argument("--portal-url", default=os.environ.get("PORTAL_BASE_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--webhook-secret", default=os.environ.get("AI_EDU_WEBHOOK_SECRET", ""))
    parser.add_argument("--db-url", default=os.environ.get("AI_EDU_DB_URL", "sqlite:///./data/ai_edu.db"))
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--expect", default="PASS", help="期望结论（PASS/FAIL/UNDETERMINED；留空表示不校验）")
    args = parser.parse_args(argv)
    if not args.webhook_secret:
        print("缺少 AI_EDU_WEBHOOK_SECRET（或 --webhook-secret）", file=sys.stderr)
        return 1

    sha, email = gitea_branch_head(args.gitea_url, args.gitea_token, args.repo, args.branch)
    assessment_id = build_assessment_id(
        {
            "repo": args.repo,
            "ref": sha,
            "actor_email": email,
            "commit_author_email": email,
        }
    )
    print(f"[1/4] 仓库 {args.repo}@{args.branch} → 提交 {sha}（作者 {email or 'unknown'}）")
    code, response = post_webhook(args.portal_url, args.webhook_secret, args.repo, sha, email)
    print(f"[2/4] 上报 workflow_run → HTTP {code} {json.dumps(response, ensure_ascii=False)}")
    if code != 202 or response.get("status") != "accepted":
        print("Webhook 未被接受（检查密钥/门户地址/事件签名）", file=sys.stderr)
        return 2

    db = Database(args.db_url)
    print(f"[3/4] 等待自动测评落库：assessment_id={assessment_id}（最长 {args.timeout}s）")
    deadline = time.time() + args.timeout
    record = None
    while time.time() < deadline:
        record = db.query_one("SELECT * FROM grade_results WHERE assessment_id = ?", [assessment_id])
        if record:
            break
        time.sleep(1.5)
    if not record:
        print("超时未看到测评结论，请检查：docker compose logs --tail=80 grader / ai-edu", file=sys.stderr)
        return 3
    print(f"[4/4] 自动测评完成：verdict={record['verdict']} reasons={record['reasons']}")
    print(json.dumps({k: v for k, v in record.items() if k != "detail"}, ensure_ascii=False, indent=2))
    print("detail:", record["detail"][:1200])
    if args.expect and record["verdict"] != args.expect:
        print(f"期望结论 {args.expect}，实际 {record['verdict']}", file=sys.stderr)
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
