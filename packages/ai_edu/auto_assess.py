"""CI 完成后自动触发沙箱测评并落库（铁律「判不了 ≠ 判错」在流水线中的落地）。

Gitea 1.22.3 无原生 workflow_run Webhook，CI 收尾作业主动以 workflow_run 负载上报到
/webhooks/gitea；平台验签并写入事件/信号后，把测评任务持久化到 assessment_jobs，由可恢复
worker 调用判分服务 POST /grade。进程重启后未完成任务仍会继续，瞬时不可达会退避重试。
平台把最终结论按 assessment_id 幂等写入 grade_results。

判分服务不可达 / 超时 / 返回异常时落 UNDETERMINED（environment_fault，manual_review=true），
不记为学生失败。
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .auth import audit
from .config import Settings
from .db import Database
from .events import utc_now
from .metrics import ASSESSMENT_JOB_EVENTS, ASSESSMENT_QUEUE_DEPTH, ASSESSMENT_QUEUE_OLDEST_AGE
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
    defer_errors: bool = False,
) -> dict[str, Any]:
    """同步执行一次自动测评；defer_errors=True 时把不可达抛给队列重试。"""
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
        if defer_errors:
            raise GraderUnavailable(f"grader unavailable: {exc}") from exc
        runs, env_ok, env_reason = [], False, f"grader_unavailable: {exc}"[:200]
    return _persist_result(db, base, account, runs=runs, env_ok=env_ok, env_reason=env_reason)


def _persist_result(
    db: Database,
    base: dict[str, Any],
    account: str | None,
    *,
    runs: list[dict[str, Any]],
    env_ok: bool,
    env_reason: str,
) -> dict[str, Any]:
    assessment_id = str(base["assessment_id"])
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
    """Webhook 验签并落库后调用：只持久化任务，不阻塞 Webhook 响应。"""
    if not settings.grader_service_url:
        return False
    completion = parse_workflow_completion(headers, body)
    if not completion:
        return False
    enqueue_assessment(db, settings, completion)
    return True


def enqueue_assessment(db: Database, settings: Settings, completion: dict[str, Any]) -> bool:
    """幂等写入持久任务；重复 Webhook 不会创建第二条任务。"""
    assessment_id = build_assessment_id(completion)
    now = utc_now()
    inserted = db.insert_ignore(
        "assessment_jobs",
        {
            "assessment_id": assessment_id,
            "payload": json.dumps(completion, ensure_ascii=False, separators=(",", ":")),
            "status": "pending",
            "attempts": 0,
            "max_attempts": settings.assessment_max_attempts,
            "available_at": now,
            "locked_at": None,
            "last_error": None,
            "created_at": now,
            "updated_at": now,
        },
        ["assessment_id"],
    )
    if inserted:
        ASSESSMENT_JOB_EVENTS.inc(event="enqueued")
        update_queue_metrics(db)
    return inserted


def _iso_after(seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _iso_before(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def update_queue_metrics(db: Database) -> None:
    rows = db.query("SELECT status, COUNT(*) AS n, MIN(created_at) AS oldest FROM assessment_jobs GROUP BY status")
    by_status = {str(r["status"]): int(r["n"]) for r in rows}
    for status in ("pending", "running", "done", "failed"):
        ASSESSMENT_QUEUE_DEPTH.set(by_status.get(status, 0), status=status)
    pending = next((r for r in rows if r["status"] == "pending"), None)
    oldest = _parse_iso(str(pending["oldest"])) if pending else None
    age = max(0.0, (datetime.now(timezone.utc) - oldest).total_seconds()) if oldest else 0.0
    ASSESSMENT_QUEUE_OLDEST_AGE.set(age)


def recover_stale_jobs(db: Database, lease_s: int) -> int:
    """回收崩溃 worker 遗留的 running 任务；正常任务通常数秒内完成。"""
    cutoff = _iso_before(lease_s)
    now = utc_now()
    changed = db.execute(
        "UPDATE assessment_jobs SET status = 'pending', available_at = ?, locked_at = NULL, "
        "last_error = COALESCE(last_error, 'worker lease expired'), updated_at = ? "
        "WHERE status = 'running' AND (locked_at IS NULL OR locked_at < ?)",
        [now, now, cutoff],
    )
    if changed:
        ASSESSMENT_JOB_EVENTS.inc(changed, event="recovered")
        update_queue_metrics(db)
    return changed


def claim_next_job(db: Database) -> dict[str, Any] | None:
    """并发安全地领取一个到期 pending 任务；UPDATE 条件保证只有一个 worker 成功。"""
    now = utc_now()
    candidates = db.query(
        "SELECT assessment_id FROM assessment_jobs "
        "WHERE status = 'pending' AND available_at <= ? ORDER BY created_at, assessment_id LIMIT 20",
        [now],
    )
    for candidate in candidates:
        assessment_id = str(candidate["assessment_id"])
        changed = db.execute(
            "UPDATE assessment_jobs SET status = 'running', attempts = attempts + 1, "
            "locked_at = ?, updated_at = ? "
            "WHERE assessment_id = ? AND status = 'pending' AND available_at <= ?",
            [now, now, assessment_id, now],
        )
        if changed == 1:
            return db.query_one("SELECT * FROM assessment_jobs WHERE assessment_id = ?", [assessment_id])
    return None


def _finish_job(db: Database, assessment_id: str, status: str, *, error: str | None = None) -> None:
    db.execute(
        "UPDATE assessment_jobs SET status = ?, locked_at = NULL, last_error = ?, updated_at = ? "
        "WHERE assessment_id = ?",
        [status, error, utc_now(), assessment_id],
    )


def process_next_job(
    db: Database,
    settings: Settings,
    *,
    client: Callable[[str, str, dict[str, Any], float], dict[str, Any]] = call_grader,
) -> str | None:
    """处理一条任务，返回 done/retrying/undetermined/failed；无任务返回 None。"""
    job = claim_next_job(db)
    if not job:
        return None
    assessment_id = str(job["assessment_id"])
    attempts = int(job["attempts"])
    max_attempts = max(1, int(job["max_attempts"]))
    try:
        completion = json.loads(job["payload"])
        if not isinstance(completion, dict):
            raise ValueError("job payload is not an object")
    except (ValueError, TypeError) as exc:
        _finish_job(db, assessment_id, "failed", error=f"invalid payload: {exc}"[:500])
        ASSESSMENT_JOB_EVENTS.inc(event="invalid_payload")
        update_queue_metrics(db)
        return "failed"

    try:
        run_assessment(db, settings, completion, client=client, defer_errors=True)
    except Exception as exc:  # noqa: BLE001 队列必须捕获所有瞬时故障并留下状态
        error = f"{type(exc).__name__}: {exc}"[:500]
        if attempts < max_attempts:
            delay = settings.assessment_retry_backoff_s * (2 ** (attempts - 1))
            db.execute(
                "UPDATE assessment_jobs SET status = 'pending', available_at = ?, locked_at = NULL, "
                "last_error = ?, updated_at = ? WHERE assessment_id = ?",
                [_iso_after(delay), error, utc_now(), assessment_id],
            )
            ASSESSMENT_JOB_EVENTS.inc(event="retrying")
            update_queue_metrics(db)
            return "retrying"

        account = resolve_account(db, completion)
        base = {
            "assessment_id": assessment_id,
            "account": account,
            "assignment": completion.get("workflow") or "ci",
            "repo": completion["repo"],
            "commit_sha": completion["ref"],
        }
        _persist_result(
            db,
            base,
            account,
            runs=[],
            env_ok=False,
            env_reason=f"grader_unavailable after {attempts} attempts: {error}"[:200],
        )
        _finish_job(db, assessment_id, "done", error=error)
        ASSESSMENT_JOB_EVENTS.inc(event="retry_exhausted")
        update_queue_metrics(db)
        return "undetermined"

    _finish_job(db, assessment_id, "done")
    ASSESSMENT_JOB_EVENTS.inc(event="completed")
    update_queue_metrics(db)
    return "done"


class AssessmentWorker:
    """数据库轮询 worker；多副本可同时运行，依靠条件 UPDATE 抢占任务。"""

    def __init__(
        self,
        db: Database,
        settings: Settings,
        *,
        client: Callable[[str, str, dict[str, Any], float], dict[str, Any]] = call_grader,
    ):
        self.db = db
        self.settings = settings
        self.client = client
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="assessment-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        last_recovery = 0.0
        update_queue_metrics(self.db)
        while not self._stop.is_set():
            try:
                now = time.monotonic()
                if now - last_recovery >= max(1.0, self.settings.assessment_lease_s / 3):
                    recover_stale_jobs(self.db, self.settings.assessment_lease_s)
                    last_recovery = now
                action = process_next_job(self.db, self.settings, client=self.client)
                if action is None:
                    self._stop.wait(self.settings.assessment_worker_poll_s)
            except Exception as exc:  # noqa: BLE001 worker 不得因单次数据库抖动退出
                print(f"[ai-edu] assessment worker error: {exc!r}", file=sys.stderr)
                self._stop.wait(max(1.0, self.settings.assessment_worker_poll_s))
