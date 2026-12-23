"""CI 完成后自动触发沙箱测评并落库（铁律「判不了 ≠ 判错」在流水线中的落地）。

Gitea 1.22.3 无原生 workflow_run Webhook，CI 收尾作业主动以 workflow_run 负载上报到
/webhooks/gitea；平台验签并写入事件/信号后，若配置了 GRADER_SERVICE_URL，则在后台线程
调用判分服务的 POST /grade：由判分服务拉取仓库归档、在容器沙箱中重复运行两次并返回
结论。平台把结论按 assessment_id 幂等写入 grade_results。

判分服务不可达 / 超时 / 返回异常时落 UNDETERMINED（environment_fault，manual_review=true），
不记为学生失败。
"""

from __future__ import annotations

import json
import re
import sys
import threading
import urllib.error
import urllib.request
from typing import Any, Callable

from .auth import audit
from .config import Settings
from .db import Database
from .service import get_assessment, record_assessment

REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
SHA_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
UNSAFE_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")


class GraderUnavailable(RuntimeError):
    """判分服务不可达、超时或返回了不可解析的响应。"""


def parse_workflow_completion(headers: dict[str, str], body: bytes) -> dict[str, Any] | None:
    """从已验签的 Webhook 请求中提取 workflow_run 完成事件；不符合时返回 None。"""
    lowered = {k.lower(): v for k, v in headers.items()}
    if lowered.get("x-gitea-event", "") != "workflow_run":
        return None
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("action") != "completed":
        return None
    run = payload.get("workflow_run") or {}
    if not isinstance(run, dict):
        return None
    status = str(run.get("status") or "completed").lower()
    if status != "completed":
        return None
    repository = payload.get("repository") or {}
    repo = str(repository.get("full_name") or "").strip() if isinstance(repository, dict) else ""
    ref = str(run.get("head_sha") or payload.get("sha") or "").strip()
    if not REPO_RE.match(repo) or not SHA_RE.match(ref):
        return None
    sender = payload.get("sender") or {}
    head_commit = run.get("head_commit") or {}
    head_author = head_commit.get("author") if isinstance(head_commit, dict) else {}
    return {
        "repo": repo,
        "ref": ref,
        "run_id": str(run.get("id") or ""),
        "workflow": str(run.get("name") or run.get("path") or "ci"),
        "conclusion": str(run.get("conclusion") or payload.get("conclusion") or "").lower(),
        "actor_email": str(sender.get("email") or "").strip().lower() if isinstance(sender, dict) else "",
        "commit_author_email": str(head_author.get("email") or "").strip().lower()
        if isinstance(head_author, dict)
        else "",
    }


def build_assessment_id(completion: dict[str, Any]) -> str:
    """确定性幂等键：同一仓库同一提交只产生一条自动测评结论。"""
    slug = UNSAFE_ID_RE.sub("-", completion["repo"]).strip("-")
    return f"ci-{slug}-{completion['ref'][:12]}"[:120]


def resolve_account(db: Database, completion: dict[str, Any]) -> str | None:
    """按实名映射解析学生账号；提交作者优先，冲突或未映射均不猜测。"""
    author_email = str(completion.get("commit_author_email") or "").strip().lower()
    actor_email = str(completion.get("actor_email") or "").strip().lower()
    mapped: dict[str, str] = {}
    seen_emails: set[str] = set()
    for email in (author_email, actor_email):
        if not email or email in seen_emails:
            continue
        seen_emails.add(email)
        row = db.query_one("SELECT account FROM identities WHERE LOWER(email) = ?", [email])
        if row and row.get("account"):
            mapped[email] = str(row["account"])

    # 提交作者缺失时才允许使用操作者；作者存在却无法映射时不得退给操作者。
    if author_email and author_email not in mapped:
        return None
    accounts = set(mapped.values())
    return next(iter(accounts)) if len(accounts) == 1 else None


def call_grader(url: str, token: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    endpoint = f"{url.rstrip('/')}/grade"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Grader-Token"] = token
    request = urllib.request.Request(endpoint, data=data, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            raw = resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GraderUnavailable(f"grader service unreachable: {exc}") from exc
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise GraderUnavailable("grader returned invalid json") from exc
    if not isinstance(parsed, dict) or "verdict" not in parsed:
        raise GraderUnavailable("grader response missing verdict")
    return parsed


def run_assessment(
    db: Database,
    settings: Settings,
    completion: dict[str, Any],
    *,
    client: Callable[[str, str, dict[str, Any], float], dict[str, Any]] = call_grader,
) -> dict[str, Any]:
    """同步执行一次自动测评（HTTP 后台线程调用；测试可直接调用）。"""
    assessment_id = build_assessment_id(completion)
    existing = db.query_one("SELECT assessment_id FROM grade_results WHERE assessment_id = ?", [assessment_id])
    if existing:
        return get_assessment(db, assessment_id)
    account = resolve_account(db, completion)
    base = {
        "assessment_id": assessment_id,
        "account": account,
        "assignment": completion.get("workflow") or "ci",
        "repo": completion["repo"],
        "commit_sha": completion["ref"],
    }
    request_payload = {
        "assessment_id": assessment_id,
        "repo": completion["repo"],
        "ref": completion["ref"],
        "timeout_s": settings.assessment_timeout_s,
    }
    http_timeout = max(15.0, settings.assessment_timeout_s * 2 + 45.0)
    try:
        response = client(settings.grader_service_url, settings.grader_service_token, request_payload, http_timeout)
        runs = response.get("runs") if isinstance(response.get("runs"), list) else []
        env_ok = bool(response.get("env_ok", True))
        env_reason = str(response.get("env_reason", ""))
        if response.get("verdict") == "UNDETERMINED" and env_ok and not runs:
            # 判分服务声明未判定却未给出环境标记时，平台侧兜底按环境故障处理
            env_ok = False
            env_reason = env_reason or "grader_undetermined"
    except Exception as exc:  # noqa: BLE001 判分服务不可用同样是「判不了」，不得记失败
        runs, env_ok, env_reason = [], False, f"grader_unavailable: {exc}"[:200]
    record = record_assessment(
        db,
        {
            **base,
            "env_ok": env_ok,
            "env_reason": env_reason,
            "runs": runs,
        },
    )
    audit(
        db,
        "assessment.auto",
        actor="system",
        role="system",
        target=assessment_id,
        result="ok",
        detail={
            "repo": base["repo"],
            "account": account,
            "commit_sha": base["commit_sha"],
            "verdict": record.get("verdict"),
            "reasons": record.get("reasons"),
        },
    )
    return record


def schedule_assessment(db: Database, settings: Settings, headers: dict[str, str], body: bytes) -> bool:
    """Webhook 验签并落库后调用：条件满足则起后台线程判分，不阻塞 Webhook 响应。"""
    if not settings.grader_service_url:
        return False
    completion = parse_workflow_completion(headers, body)
    if not completion:
        return False
    thread = threading.Thread(
        target=_run_in_background,
        args=(db, settings, completion),
        name=f"auto-assess-{completion.get('run_id') or completion['ref'][:8]}",
        daemon=True,
    )
    thread.start()
    return True


def _run_in_background(db: Database, settings: Settings, completion: dict[str, Any]) -> None:
    try:
        run_assessment(db, settings, completion)
    except Exception as exc:  # noqa: BLE001 后台线程兜底：失败必须留痕，不能静默
        print(f"[ai-edu] auto assessment failed: {exc!r}", file=sys.stderr)
