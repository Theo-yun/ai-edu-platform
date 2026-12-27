"""Gitea 适配器：Webhook 实时采集 + REST API 回补。

铁律 4：适配器只采集，不改核心；本文件是接入新代码托管平台时唯一需要改动的地方。
输出两类标准事件：commit.pushed 与 ci.completed，由核心派生出 code_commit / build_test 信号。
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

from packages.ai_edu.db import Database
from packages.ai_edu.events import (
    EVENT_CI_COMPLETED,
    EVENT_COMMIT_PUSHED,
    Event,
    IngestResult,
    ingest_events,
)
from packages.ai_edu.metrics import LAST_INGEST, SIGNALS_INSERTED, WEBHOOK_EVENTS
from packages.ai_edu.signals import materialize_events

SOURCE = "gitea"
MAX_BODY_BYTES = 2 * 1024 * 1024


def _parse_iso(value: str | None) -> str:
    if not value:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return value


def verify_signature(secret: str, body: bytes, signature: str | None) -> bool:
    """校验 X-Gitea-Signature（HMAC-SHA256 十六进制）。未配置密钥时拒绝所有请求。"""
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


def _normalize_commit(raw: dict[str, Any]) -> dict[str, Any]:
    sha = raw.get("id") or raw.get("sha") or ""
    author = raw.get("author") or {}
    commit_meta = raw.get("commit") if isinstance(raw.get("commit"), dict) else {}
    commit_author = commit_meta.get("author") or {}
    files = raw.get("files") or []
    added = raw.get("added") or []
    removed = raw.get("removed") or []
    modified = raw.get("modified") or []
    stats = raw.get("stats") or {}
    files_changed = (
        stats.get("total")
        if stats.get("total") is not None
        else (len(files) if files else len(added) + len(removed) + len(modified))
    )
    return {
        "sha": sha,
        "message": (raw.get("message") or commit_meta.get("message") or "").strip(),
        "author_email": (author.get("email") or commit_author.get("email") or "").strip().lower(),
        "author_name": author.get("name") or commit_author.get("name") or author.get("username") or "",
        "timestamp": _parse_iso(raw.get("timestamp") or commit_author.get("date")),
        "additions": int(stats.get("additions", 0)),
        "deletions": int(stats.get("deletions", 0)),
        "files_changed": int(files_changed or 0),
    }


class GiteaAdapter:
    def __init__(self, db: Database, secret: str | None = None):
        self.db = db
        self.secret = (secret if secret is not None else os.environ.get("AI_EDU_WEBHOOK_SECRET", "")).strip()
        self._noreply_cache: dict[str, str] = {}

    def _resolve_noreply_email(self, email: str | None) -> str:
        """把当前 Gitea 域名生成的 noreply 作者邮箱安全反查为账号真实邮箱。"""
        normalized = str(email or "").strip().lower()
        if not normalized:
            return ""
        if normalized in self._noreply_cache:
            return self._noreply_cache[normalized]
        root_url = os.environ.get("GITEA_ROOT_URL", "").strip()
        hostname = urllib.parse.urlparse(root_url).hostname if root_url else None
        suffix = f"@noreply.{hostname}".lower() if hostname else ""
        login, sep, _domain = normalized.partition("@")
        if not suffix or not sep or not normalized.endswith(suffix) or not login:
            self._noreply_cache[normalized] = normalized
            return normalized
        base_url = os.environ.get("GITEA_BASE_URL", "").strip()
        token = os.environ.get("GITEA_ADMIN_TOKEN", "").strip()
        if not base_url or not token:
            return normalized
        try:
            user = GiteaClient(base_url, token, timeout=5.0)._get_json(
                f"/api/v1/users/{urllib.parse.quote(login, safe='')}"
            )
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
            return normalized
        actual = str(user.get("email") or "").strip().lower() if isinstance(user, dict) else ""
        if actual:
            self._noreply_cache[normalized] = actual
            return actual
        return normalized

    # -- Webhook 实时入口 ---------------------------------------------------
    def to_events(self, gitea_event: str, payload: dict[str, Any], delivery_id: str = "") -> list[Event]:
        repo = (payload.get("repository") or {}).get("full_name", "")
        sender = payload.get("sender") or {}
        if gitea_event == "push":
            if str(payload.get("after", "")).strip("0") == "":
                return []  # 删除分支
            branch = str(payload.get("ref", "")).removeprefix("refs/heads/")
            commits = []
            for raw_commit in payload.get("commits") or []:
                normalized = _normalize_commit(raw_commit)
                normalized["author_email"] = self._resolve_noreply_email(normalized["author_email"])
                commits.append(normalized)
            commits = [c for c in commits if c["sha"]]
            if not commits:
                return []
            event = Event(
                event_type=EVENT_COMMIT_PUSHED,
                source=SOURCE,
                occurred_at=commits[-1]["timestamp"],
                actor_email=self._resolve_noreply_email((payload.get("pusher") or sender).get("email")),
                payload={
                    "repo": repo,
                    "branch": branch,
                    "commits": commits,
                    "delivery_id": delivery_id,
                    "ref": payload.get("ref", ""),
                    "compare_url": payload.get("compare_url", ""),
                },
                source_ref=f"{repo}:push:{payload.get('after') or commits[-1]['sha']}",
            )
            return [event]

        if gitea_event in ("workflow_run", "workflow_job"):
            run = payload.get("workflow_run") or {}
            action = payload.get("action", "")
            if gitea_event == "workflow_run" and action != "completed":
                return []
            conclusion = str(run.get("conclusion") or payload.get("conclusion") or "").lower()
            started = _parse_iso(run.get("run_started_at") or run.get("created_at"))
            finished = _parse_iso(run.get("updated_at") or run.get("completed_at"))
            duration_ms = 0
            try:
                duration_ms = max(
                    0,
                    int(
                        (
                            datetime.fromisoformat(finished.replace("Z", "+00:00"))
                            - datetime.fromisoformat(started.replace("Z", "+00:00"))
                        ).total_seconds()
                        * 1000
                    ),
                )
            except ValueError:
                pass
            run_id = str(run.get("id") or payload.get("id") or "")
            head_commit = run.get("head_commit") or {}
            head_author = head_commit.get("author") or {}
            sender_email = self._resolve_noreply_email(sender.get("email"))
            author_email = self._resolve_noreply_email(head_author.get("email"))
            event = Event(
                event_type=EVENT_CI_COMPLETED,
                source=SOURCE,
                occurred_at=finished,
                actor_email=sender_email or author_email,
                payload={
                    "repo": repo,
                    "run_id": run_id,
                    "workflow": run.get("name") or run.get("path") or "ci",
                    "commit_sha": run.get("head_sha") or payload.get("sha") or "",
                    "conclusion": conclusion,
                    "status": run.get("status", "completed"),
                    "started_at": started,
                    "finished_at": finished,
                    "duration_ms": duration_ms,
                    "actor_email": sender_email,
                    "commit_author_email": author_email,
                    "delivery_id": delivery_id,
                },
                source_ref=f"{repo}:run:{run_id}:{action}",
            )
            return [event]

        return []

    def handle_webhook(self, headers: dict[str, str], body: bytes) -> tuple[int, dict[str, Any]]:
        if len(body) > MAX_BODY_BYTES:
            WEBHOOK_EVENTS.inc(result="payload_too_large")
            return 413, {"error": "payload too large"}
        lowered = {k.lower(): v for k, v in headers.items()}
        signature = lowered.get("x-gitea-signature") or lowered.get("x-hub-signature-256", "").removeprefix("sha256=")
        if not verify_signature(self.secret, body, signature):
            WEBHOOK_EVENTS.inc(result="bad_signature")
            return 401, {"error": "invalid signature"}
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            WEBHOOK_EVENTS.inc(result="bad_payload")
            return 400, {"error": "invalid json"}
        gitea_event = lowered.get("x-gitea-event", "")
        delivery_id = lowered.get("x-gitea-delivery") or lowered.get("x-github-delivery", "")
        events = self.to_events(gitea_event, payload, delivery_id)
        if not events:
            WEBHOOK_EVENTS.inc(result="ignored")
            return 202, {"status": "ignored", "event": gitea_event}
        result = ingest_events(self.db, events)
        # 重复投递也尝试增量物化：若上次事件已入库但派生写入中断，可在此自愈。
        materialize_events(self.db, (event.event_id or "" for event in events))
        self._after_ingest(result)
        WEBHOOK_EVENTS.inc(result="accepted")
        return 202, {
            "status": "accepted",
            "event": gitea_event,
            "received": result.received,
            "inserted": result.inserted,
            "duplicates": result.duplicates,
        }

    def _after_ingest(self, result: IngestResult) -> None:
        if result.inserted:
            LAST_INGEST.set(time.time())
            for event_id in result.event_ids:
                row = self.db.query_one("SELECT event_type FROM events WHERE event_id = ?", [event_id])
                if row:
                    SIGNALS_INSERTED.inc(event_type=row["event_type"])

    def repo_available(self, full_name: str) -> bool | None:
        """返回代码托管仓库是否存在；未配置或临时故障返回 None，由调用方兼容处理。"""
        base_url = os.environ.get("GITEA_BASE_URL", "").strip()
        token = os.environ.get("GITEA_TOKEN", "").strip()
        owner, sep, repo = full_name.partition("/")
        if not base_url or not token or not sep or not owner or not repo:
            return None
        return GiteaClient(base_url, token, timeout=3.0).repo_exists(owner, repo)

    def provision_account(
        self,
        username: str,
        email: str,
        full_name: str,
        password: str,
    ) -> dict[str, str]:
        """使用独立管理员令牌创建 Gitea 实名账号；失败不抛出，由门户返回明确状态。"""
        base_url = os.environ.get("GITEA_BASE_URL", "").strip()
        token = os.environ.get("GITEA_ADMIN_TOKEN", "").strip()
        if not base_url or not token:
            return {
                "status": "skipped",
                "message": "未配置 GITEA_ADMIN_TOKEN，仅创建了实名映射和门户账号",
            }
        try:
            client = GiteaClient(base_url, token, timeout=8.0)
            if not password:
                try:
                    existing = client._get_json(
                        f"/api/v1/users/{urllib.parse.quote(username, safe='')}"
                    )
                except urllib.error.HTTPError as exc:
                    if exc.code == 404:
                        return {
                            "status": "skipped",
                            "message": "门户与实名账号已存在；补建 Gitea 账号需提供新的初始密码",
                        }
                    raise
                if isinstance(existing, dict) and str(existing.get("login") or "").lower() == username.lower():
                    return {"status": "existing", "message": "Gitea 同名账号已存在"}
                return {"status": "failed", "message": "Gitea 用户查询结果异常"}
            return client.admin_create_user(
                username,
                email,
                full_name,
                password,
            )
        except Exception as exc:  # noqa: BLE001 开户接口必须返回可重试状态，不能泄露凭据
            return {"status": "failed", "message": f"Gitea 开户失败：{type(exc).__name__}"}

    def ensure_assignment_repo(
        self,
        owner: str,
        repo: str,
        language: str,
        description: str,
        student_email: str,
    ) -> dict[str, str]:
        """确保学生目标仓库存在，并配置 push Webhook 与 CI 上报 Secrets。"""
        base_url = os.environ.get("GITEA_BASE_URL", "").strip()
        token = os.environ.get("GITEA_ADMIN_TOKEN", "").strip()
        if not base_url or not token:
            return {"status": "skipped", "message": "未配置 GITEA_ADMIN_TOKEN"}
        webhook_secret = os.environ.get("AI_EDU_WEBHOOK_SECRET", "").strip()
        if not webhook_secret:
            return {"status": "failed", "message": "AI_EDU_WEBHOOK_SECRET 未配置"}
        if not student_email:
            return {"status": "failed", "message": "学生实名邮箱为空，无法配置 STUDENT_EMAIL"}
        client = GiteaClient(base_url, token, timeout=15.0)
        try:
            exists = client.repo_exists(owner, repo)
            if exists is None:
                return {"status": "failed", "message": "无法确认仓库状态，可能是令牌权限不足或 Gitea 不可达"}
            repo_status = "existing"
            if exists is False:
                template = "template-cpp" if language == "cpp" else "template-python"
                generated = client.generate_repo_from_template(
                    "class-2301",
                    template,
                    owner,
                    repo,
                    description[:200] or "课程作业仓库",
                )
                if generated.get("status") not in {"created", "existing"}:
                    return generated
                repo_status = generated.get("status") or "created"
            webhook_url = os.environ.get("AI_EDU_WEBHOOK_URL", "http://ai-edu:8080/webhooks/gitea").strip()
            integration_results = [
                client.ensure_repo_hook(owner, repo, webhook_url, webhook_secret),
                client.ensure_action_secret(owner, repo, "AI_EDU_WEBHOOK_SECRET", webhook_secret),
                client.ensure_action_secret(owner, repo, "STUDENT_EMAIL", student_email),
            ]
            failed = [item for item in integration_results if item.get("status") != "existing" and item.get("status") != "created"]
            if failed:
                reason = "；".join(str(item.get("message") or "未知错误") for item in failed)
                return {
                    "status": "failed",
                    "message": f"{owner}/{repo} 仓库已存在，但自动上报配置失败：{reason}",
                }
            return {
                "status": repo_status,
                "message": f"{owner}/{repo} 已就绪，Webhook 与 Actions Secrets 已配置",
            }
        except Exception as exc:  # noqa: BLE001
            return {"status": "failed", "message": f"准备仓库失败：{type(exc).__name__}"}

    # -- REST API 回补 ------------------------------------------------------
    def backfill(self, client: "GiteaClient", owner: str, repo: str, since: str | None = None, max_pages: int = 3) -> IngestResult:
        events: list[Event] = []
        full_name = f"{owner}/{repo}"
        for commit in client.list_commits(owner, repo, since=since, max_pages=max_pages):
            normalized = _normalize_commit(commit)
            raw_email = normalized["author_email"]
            resolved_email = self._resolve_noreply_email(raw_email)
            normalized["author_email"] = resolved_email
            if not normalized["sha"]:
                continue
            # 历史 noreply 事件不可改写；追加一条使用真实邮箱的纠正事件，核心按同一 signal_id 幂等。
            source_ref = f"{full_name}:commit:{normalized['sha']}"
            if resolved_email and resolved_email != raw_email:
                source_ref += f":email:{resolved_email}"
            events.append(
                Event(
                    event_type=EVENT_COMMIT_PUSHED,
                    source=SOURCE,
                    occurred_at=normalized["timestamp"],
                    actor_email=normalized["author_email"],
                    payload={"repo": full_name, "branch": "", "commits": [normalized], "delivery_id": "api-backfill"},
                    source_ref=source_ref,
                )
            )
        for run in client.list_action_runs(owner, repo, max_pages=max_pages):
            run_id = str(run.get("id") or "")
            if not run_id:
                continue
            started = _parse_iso(run.get("run_started_at") or run.get("created_at"))
            finished = _parse_iso(run.get("updated_at") or started)
            head_commit = run.get("head_commit") or {}
            events.append(
                Event(
                    event_type=EVENT_CI_COMPLETED,
                    source=SOURCE,
                    occurred_at=finished,
                    actor_email=(run.get("trigger_user") or {}).get("email") if isinstance(run.get("trigger_user"), dict) else None,
                    payload={
                        "repo": full_name,
                        "run_id": run_id,
                        "workflow": run.get("name") or "ci",
                        "commit_sha": run.get("head_sha") or "",
                        "conclusion": str(run.get("conclusion") or "").lower(),
                        "status": run.get("status") or "completed",
                        "started_at": started,
                        "finished_at": finished,
                        "actor_email": ((run.get("trigger_user") or {}).get("email") or "").lower()
                        if isinstance(run.get("trigger_user"), dict)
                        else "",
                        "commit_author_email": ((head_commit.get("author") or {}).get("email") or "").lower(),
                        "delivery_id": "api-backfill",
                    },
                    source_ref=f"{full_name}:run:{run_id}",
                )
            )
        result = ingest_events(self.db, events)
        materialize_events(self.db, (event.event_id or "" for event in events))
        self._after_ingest(result)
        return result


class GiteaClient:
    """极简 Gitea REST 客户端（urllib 实现，无第三方依赖）。"""

    def __init__(self, base_url: str, token: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, headers={"Authorization": f"token {self.token}", "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def repo_exists(self, owner: str, repo: str) -> bool | None:
        """查询仓库是否存在；404 为确定不存在，鉴权/网络/服务故障保持未知。"""
        try:
            self._get_json(f"/api/v1/repos/{owner}/{repo}")
            return True
        except urllib.error.HTTPError as exc:
            return False if exc.code == 404 else None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return None

    def admin_create_user(
        self,
        username: str,
        email: str,
        full_name: str,
        password: str,
    ) -> dict[str, str]:
        payload = {
            "username": username,
            "email": email,
            "full_name": full_name,
            "password": password,
            "must_change_password": True,
            "send_notify": False,
        }
        request = urllib.request.Request(
            self.base_url + "/api/v1/admin/users",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"token {self.token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                response.read()
                if response.status in (200, 201):
                    return {"status": "created", "message": "Gitea 账号已创建"}
        except urllib.error.HTTPError as exc:
            if exc.code in (409, 422):
                try:
                    existing = self._get_json(f"/api/v1/users/{urllib.parse.quote(username, safe='')}")
                except urllib.error.HTTPError:
                    existing = None
                if isinstance(existing, dict) and str(existing.get("login") or "").lower() == username.lower():
                    return {"status": "existing", "message": "Gitea 同名账号已存在，未重置其密码"}
            return {
                "status": "failed",
                "message": f"Gitea 开户失败（HTTP {exc.code}）",
            }
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return {"status": "failed", "message": f"Gitea 暂不可达：{type(exc).__name__}"}
        return {"status": "failed", "message": "Gitea 未返回预期响应"}

    def generate_repo_from_template(
        self,
        template_owner: str,
        template_repo: str,
        owner: str,
        repo: str,
        description: str,
    ) -> dict[str, str]:
        payload = {
            "owner": owner,
            "name": repo,
            "private": False,
            "description": description,
            "git_content": True,
            "git_hooks": False,
            "topics": False,
            "git_label": False,
            "webhook": False,
            "avatar": False,
        }
        request = urllib.request.Request(
            f"{self.base_url}/api/v1/repos/{template_owner}/{template_repo}/generate",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"token {self.token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                response.read()
                if response.status in (200, 201):
                    return {"status": "created", "message": f"已生成 {owner}/{repo}"}
        except urllib.error.HTTPError as exc:
            return {
                "status": "failed",
                "message": f"Gitea 拒绝生成仓库（HTTP {exc.code}）",
            }
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return {"status": "failed", "message": f"Gitea 暂不可达：{type(exc).__name__}"}
        return {"status": "failed", "message": "Gitea 未返回预期响应"}

    def ensure_repo_hook(self, owner: str, repo: str, url: str, secret: str) -> dict[str, str]:
        path = f"/api/v1/repos/{owner}/{repo}/hooks"
        try:
            hooks = self._get_json(path)
            if isinstance(hooks, list) and any(
                (item.get("config") or {}).get("url") == url for item in hooks
            ):
                return {"status": "existing", "message": "push Webhook 已存在"}
            payload = {
                "type": "gitea",
                "active": True,
                "events": ["push"],
                "config": {"url": url, "content_type": "json", "secret": secret},
            }
            request = urllib.request.Request(
                self.base_url + path,
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers={
                    "Authorization": f"token {self.token}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                response.read()
                if response.status in (200, 201):
                    return {"status": "created", "message": "push Webhook 已创建"}
        except urllib.error.HTTPError as exc:
            return {"status": "failed", "message": f"Webhook 配置失败（HTTP {exc.code}）"}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return {"status": "failed", "message": f"Webhook 配置失败：{type(exc).__name__}"}
        return {"status": "failed", "message": "Webhook 配置未返回预期响应"}

    def ensure_action_secret(self, owner: str, repo: str, name: str, value: str) -> dict[str, str]:
        base = f"/api/v1/repos/{owner}/{repo}/actions/secrets"
        try:
            existing = self._get_json(base)
            if isinstance(existing, list) and any(item.get("name") == name for item in existing):
                return {"status": "existing", "message": f"Actions Secret {name} 已存在"}
            request = urllib.request.Request(
                f"{self.base_url}{base}/{urllib.parse.quote(name, safe='')}",
                data=json.dumps({"data": value}).encode("utf-8"),
                method="PUT",
                headers={
                    "Authorization": f"token {self.token}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                response.read()
                if response.status in (200, 201, 204):
                    return {"status": "created", "message": f"Actions Secret {name} 已创建"}
        except urllib.error.HTTPError as exc:
            return {"status": "failed", "message": f"Actions Secret {name} 配置失败（HTTP {exc.code}）"}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return {"status": "failed", "message": f"Actions Secret {name} 配置失败：{type(exc).__name__}"}
        return {"status": "failed", "message": f"Actions Secret {name} 未返回预期响应"}

    def list_commits(self, owner: str, repo: str, since: str | None = None, max_pages: int = 3, limit: int = 50) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            params: dict[str, Any] = {"limit": limit, "page": page}
            if since:
                params["since"] = since
            try:
                batch = self._get_json(f"/api/v1/repos/{owner}/{repo}/commits", params)
            except urllib.error.HTTPError:
                break
            if not isinstance(batch, list) or not batch:
                break
            items.extend(batch)
            if len(batch) < limit:
                break
        return items

    def list_action_runs(self, owner: str, repo: str, max_pages: int = 3, limit: int = 50) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            try:
                data = self._get_json(
                    f"/api/v1/repos/{owner}/{repo}/actions/runs", {"limit": limit, "page": page}
                )
            except urllib.error.HTTPError:
                break
            batch = data.get("workflow_runs", data) if isinstance(data, dict) else data
            if not isinstance(batch, list) or not batch:
                break
            items.extend(batch)
            if len(batch) < limit:
                break
        return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gitea 适配器：Webhook 与 API 回补")
    sub = parser.add_subparsers(dest="command", required=True)
    p_hook = sub.add_parser("webhook", help="处理一个保存到文件的 Webhook 请求")
    p_hook.add_argument("--event", required=True)
    p_hook.add_argument("--delivery", default="manual")
    p_hook.add_argument("--body", required=True, help="请求体 JSON 文件")
    p_hook.add_argument("--signature", required=True)
    p_sync = sub.add_parser("sync", help="通过 REST API 回补仓库历史")
    p_sync.add_argument("--owner", required=True)
    p_sync.add_argument("--repo", required=True)
    p_sync.add_argument("--since", default=None)
    args = parser.parse_args(argv)

    db = Database()
    adapter = GiteaAdapter(db)
    if args.command == "webhook":
        body = open(args.body, "rb").read()
        code, payload = adapter.handle_webhook(
            {"X-Gitea-Event": args.event, "X-Gitea-Delivery": args.delivery, "X-Gitea-Signature": args.signature},
            body,
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if code < 300 else 1

    client = GiteaClient(os.environ.get("GITEA_BASE_URL", ""), os.environ.get("GITEA_TOKEN", ""))
    result = adapter.backfill(client, args.owner, args.repo, since=args.since)
    print(json.dumps({"received": result.received, "inserted": result.inserted, "duplicates": result.duplicates}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
