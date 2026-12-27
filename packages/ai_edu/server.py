"""AI_EDU HTTP 服务（零依赖，标准库 ThreadingHTTPServer）。

端点：
  GET  /healthz                   存活探针
  GET  /readyz                    就绪探针（检查数据库）
  GET  /metrics                   Prometheus 文本格式指标
  POST /webhooks/gitea            Gitea Webhook 实时接入（HMAC 验签）
  GET  /api/v1/auth/config        登录配置（本地登录/Gitea OAuth2 是否启用、角色目录）
  POST /api/v1/auth/login         本地口令登录（失败锁定 + 审计）
  POST /api/v1/auth/logout        退出登录（会话失效）
  GET  /api/v1/auth/me            当前登录态、权限与 CSRF 令牌
  POST /api/v1/auth/password      修改本人口令（校验当前口令）
  GET  /api/v1/auth/gitea/login   Gitea OAuth2 单点登录跳转
  GET  /api/v1/auth/gitea/callback Gitea OAuth2 回调
  GET  /api/v1/overview          平台总览聚合（学生按本人范围）
  GET  /api/v1/ops                运维摘要（教师/管理员）
  GET  /api/v1/signals            查询标准信号（学生仅本人）
  GET  /api/v1/events             查询只追加事件流（学生仅本人）
  GET  /api/v1/repos              仓库学习活动汇总（学生仅参与仓库）
  GET  /api/v1/repos/<owner>/<name>  仓库下钻详情
  GET  /api/v1/repo-open/<owner>/<name> 校验仓库存在后跳转代码托管
  GET  /api/v1/accounts           账号列表（学生仅本人）
  GET  /api/v1/accounts/<account> 账号下钻详情
  GET  /api/v1/assessments        查询测评记录列表（学生仅本人）
  POST /api/v1/assessments        写入自动测评结论（教师/管理员）
  GET  /api/v1/assessments/<id>   查询测评结论
  GET  /api/v1/exams/<id>/questions  获取题目
  POST /api/v1/exams/<id>/submit     提交答卷（学生强制本人学号）
  GET  /api/v1/users              用户列表（管理员）
  POST /api/v1/users              新建用户（管理员）
  PATCH /api/v1/users/<username>  修改用户角色/状态/信息（管理员）
  POST /api/v1/users/<username>/password  重置口令（管理员）
  GET  /api/v1/audit              安全审计日志（管理员）
  GET  /portal/                   本地开发时直接托管门户静态资源（生产由 Nginx 托管）
"""

from __future__ import annotations

import html
import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, unquote, urlparse

from .assignments import assignment_audience, list_assignments, prepare_assignment_repos, save_assignment
from .auth import (
    AUDIT_ACTION_LABELS,
    admin_reset_password,
    audit,
    auth_payload,
    authenticate,
    change_password,
    complete_gitea_oauth,
    create_user,
    list_audit,
    list_users,
    oauth_configured,
    resolve_session,
    revoke_session,
    start_gitea_oauth,
    update_user,
    verify_csrf,
)
from .authz import (
    PERMISSION_CATALOG,
    ROLE_LABELS,
    Forbidden,
    TooManyRequests,
    Unauthorized,
    permissions_for,
    require_any,
)
from .auto_assess import AssessmentWorker, schedule_assessment
from .config import get_settings
from .db import Database
from .exams import (
    DraftConflict,
    ExamAutoSubmitWorker,
    copy_exam,
    current_attempt,
    exam_results,
    get_attempt,
    list_exams,
    management_exams,
    release_exam_results,
    save_draft,
    save_exam_management,
    start_attempt,
    submit_attempt,
)
from .metrics import HTTP_LATENCY, HTTP_REQUESTS, REGISTRY
from .monitoring import collect_monitoring_summary
from .onboarding import onboarding_gitea_enabled, provision_real_account
from .service import (
    BadRequest,
    NotFound,
    get_account_detail,
    get_assessment,
    get_exam_questions,
    get_ops_summary,
    get_overview,
    get_repo_detail,
    list_accounts,
    list_assessments,
    list_events,
    list_repos,
    list_signals,
    record_assessment,
    review_assessment,
    submit_exam,
)

MAX_BODY = 2 * 1024 * 1024
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
STATIC_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}
SESSION_COOKIE = "ai_edu_session"
WRITE_METHODS = {"POST", "PATCH", "PUT", "DELETE"}
PASSWORD_CHANGE_ALLOWED = {"auth_me", "auth_logout", "auth_password"}

# (method, regex, template, handler_name)
ROUTE_TABLE: list[tuple[str, re.Pattern[str], str, str]] = [
    ("GET", re.compile(r"^/healthz$"), "/healthz", "healthz"),
    ("GET", re.compile(r"^/readyz$"), "/readyz", "readyz"),
    ("GET", re.compile(r"^/metrics$"), "/metrics", "metrics"),
    ("POST", re.compile(r"^/webhooks/gitea$"), "/webhooks/gitea", "gitea_webhook"),
    ("GET", re.compile(r"^/api/v1/auth/config$"), "/api/v1/auth/config", "auth_config"),
    ("POST", re.compile(r"^/api/v1/auth/login$"), "/api/v1/auth/login", "auth_login"),
    ("POST", re.compile(r"^/api/v1/auth/logout$"), "/api/v1/auth/logout", "auth_logout"),
    ("GET", re.compile(r"^/api/v1/auth/me$"), "/api/v1/auth/me", "auth_me"),
    ("POST", re.compile(r"^/api/v1/auth/password$"), "/api/v1/auth/password", "auth_password"),
    ("GET", re.compile(r"^/api/v1/auth/gitea/login$"), "/api/v1/auth/gitea/login", "auth_gitea_login"),
    ("GET", re.compile(r"^/api/v1/auth/gitea/callback$"), "/api/v1/auth/gitea/callback", "auth_gitea_callback"),
    ("GET", re.compile(r"^/api/v1/overview$"), "/api/v1/overview", "overview"),
    ("GET", re.compile(r"^/api/v1/ops$"), "/api/v1/ops", "ops"),
    ("GET", re.compile(r"^/api/v1/ops/monitoring$"), "/api/v1/ops/monitoring", "ops_monitoring"),
    ("GET", re.compile(r"^/api/v1/signals$"), "/api/v1/signals", "signals"),
    ("GET", re.compile(r"^/api/v1/events$"), "/api/v1/events", "events"),
    ("GET", re.compile(r"^/api/v1/repos$"), "/api/v1/repos", "repos"),
    ("GET", re.compile(r"^/api/v1/repos/(?P<owner>[A-Za-z0-9._\-]+)/(?P<name>[A-Za-z0-9._\-]+)$"), "/api/v1/repos/{owner}/{name}", "repo_detail"),
    ("GET", re.compile(r"^/api/v1/repo-open/(?P<owner>[A-Za-z0-9._\-]+)/(?P<name>[A-Za-z0-9._\-]+)$"), "/api/v1/repo-open/{owner}/{name}", "repo_open"),
    ("GET", re.compile(r"^/api/v1/accounts$"), "/api/v1/accounts", "accounts"),
    ("GET", re.compile(r"^/api/v1/accounts/(?P<account>[A-Za-z0-9._\-]+)$"), "/api/v1/accounts/{account}", "account_detail"),
    ("GET", re.compile(r"^/api/v1/assessments$"), "/api/v1/assessments", "assessments"),
    ("POST", re.compile(r"^/api/v1/assessments$"), "/api/v1/assessments", "create_assessment"),
    ("GET", re.compile(r"^/api/v1/assessments/(?P<assessment_id>[A-Za-z0-9._\-]+)$"), "/api/v1/assessments/{assessment_id}", "get_assessment"),
    ("POST", re.compile(r"^/api/v1/assessments/(?P<assessment_id>[A-Za-z0-9._\-]+)/review$"), "/api/v1/assessments/{assessment_id}/review", "assessment_review"),
    ("GET", re.compile(r"^/api/v1/assignments$"), "/api/v1/assignments", "assignments_list"),
    ("POST", re.compile(r"^/api/v1/assignments$"), "/api/v1/assignments", "assignment_save"),
    ("GET", re.compile(r"^/api/v1/assignments/audience$"), "/api/v1/assignments/audience", "assignment_audience"),
    ("POST", re.compile(r"^/api/v1/assignments/(?P<assignment_id>[A-Za-z0-9._\-]+)/repos$"), "/api/v1/assignments/{assignment_id}/repos", "assignment_prepare_repos"),
    ("GET", re.compile(r"^/api/v1/exams/?$"), "/api/v1/exams", "exams_list"),
    ("GET", re.compile(r"^/api/v1/exams/(?P<exam_id>[A-Za-z0-9._\-]+)/attempts/current$"), "/api/v1/exams/{exam_id}/attempts/current", "exam_attempt_current"),
    ("POST", re.compile(r"^/api/v1/exams/(?P<exam_id>[A-Za-z0-9._\-]+)/attempts$"), "/api/v1/exams/{exam_id}/attempts", "exam_attempt_start"),
    ("GET", re.compile(r"^/api/v1/exams/(?P<exam_id>[A-Za-z0-9._\-]+)/questions$"), "/api/v1/exams/{exam_id}/questions", "exam_questions"),
    ("POST", re.compile(r"^/api/v1/exams/(?P<exam_id>[A-Za-z0-9._\-]+)/submit$"), "/api/v1/exams/{exam_id}/submit", "exam_submit"),
    ("GET", re.compile(r"^/api/v1/exam-attempts/(?P<attempt_id>[A-Za-z0-9._\-]+)$"), "/api/v1/exam-attempts/{attempt_id}", "exam_attempt_get"),
    ("PUT", re.compile(r"^/api/v1/exam-attempts/(?P<attempt_id>[A-Za-z0-9._\-]+)/draft$"), "/api/v1/exam-attempts/{attempt_id}/draft", "exam_attempt_draft"),
    ("POST", re.compile(r"^/api/v1/exam-attempts/(?P<attempt_id>[A-Za-z0-9._\-]+)/submit$"), "/api/v1/exam-attempts/{attempt_id}/submit", "exam_attempt_submit"),
    ("GET", re.compile(r"^/api/v1/exam-management/?$"), "/api/v1/exam-management", "exam_management_list"),
    ("POST", re.compile(r"^/api/v1/exam-management/?$"), "/api/v1/exam-management", "exam_management_save"),
    ("POST", re.compile(r"^/api/v1/exam-management/(?P<exam_id>[A-Za-z0-9._\-]+)/copy$"), "/api/v1/exam-management/{exam_id}/copy", "exam_copy"),
    ("POST", re.compile(r"^/api/v1/exam-management/(?P<exam_id>[A-Za-z0-9._\-]+)/release-results$"), "/api/v1/exam-management/{exam_id}/release-results", "exam_release_results"),
    ("GET", re.compile(r"^/api/v1/exams/(?P<exam_id>[A-Za-z0-9._\-]+)/results$"), "/api/v1/exams/{exam_id}/results", "exam_results"),
    ("GET", re.compile(r"^/api/v1/users$"), "/api/v1/users", "users_list"),
    ("POST", re.compile(r"^/api/v1/users$"), "/api/v1/users", "users_create"),
    ("POST", re.compile(r"^/api/v1/onboarding/accounts$"), "/api/v1/onboarding/accounts", "onboarding_create"),
    ("PATCH", re.compile(r"^/api/v1/users/(?P<username>[A-Za-z0-9._\-]+)$"), "/api/v1/users/{username}", "user_update"),
    ("POST", re.compile(r"^/api/v1/users/(?P<username>[A-Za-z0-9._\-]+)/password$"), "/api/v1/users/{username}/password", "user_reset_password"),
    ("GET", re.compile(r"^/api/v1/audit$"), "/api/v1/audit", "audit_list"),
    ("GET", re.compile(r"^/$"), "/", "index"),
]

# 不需要登录会话的处理器（其中 auth_me / auth_logout 允许匿名访问但会尝试解析会话）
AUTH_EXEMPT = {
    "index",
    "healthz",
    "readyz",
    "metrics",
    "gitea_webhook",
    "auth_config",
    "auth_login",
    "auth_me",
    "auth_logout",
    "auth_gitea_login",
    "auth_gitea_callback",
}
AUTH_OPTIONAL = {"auth_me", "auth_logout"}
# 写请求免 CSRF 的处理器（Webhook 用 HMAC、登录建立新会话、OAuth 跳转为跨站顶层导航）
CSRF_EXEMPT = {
    "gitea_webhook",
    "auth_login",
    "auth_config",
    "auth_me",
    "auth_gitea_login",
    "auth_gitea_callback",
}
# 处理器所需权限（满足任意一项即可；所有权/数据范围在处理器内进一步校验）
HANDLER_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "overview": ("overview.read",),
    "ops": ("ops.read",),
    "ops_monitoring": ("ops.read",),
    "signals": ("signals.read",),
    "events": ("events.read",),
    "repos": ("repos.read",),
    "repo_detail": ("repos.read",),
    "repo_open": ("repos.read",),
    "accounts": ("accounts.read.self", "accounts.read.all"),
    "account_detail": ("accounts.read.self", "accounts.read.all"),
    "assessments": ("assessments.read",),
    "create_assessment": ("assessments.write",),
    "get_assessment": ("assessments.read",),
    "assessment_review": ("assessments.write",),
    "assignments_list": ("assignments.read",),
    "assignment_save": ("assignments.manage",),
    "assignment_audience": ("assignments.manage",),
    "assignment_prepare_repos": ("assignments.manage",),
    "exam_questions": ("exams.read",),
    "exam_submit": ("exams.submit",),
    "exams_list": ("exams.read",),
    "exam_attempt_current": ("exams.read",),
    "exam_attempt_start": ("exams.submit",),
    "exam_attempt_get": ("exams.read",),
    "exam_attempt_draft": ("exams.submit",),
    "exam_attempt_submit": ("exams.submit",),
    "exam_management_list": ("exams.manage",),
    "exam_management_save": ("exams.manage",),
    "exam_copy": ("exams.manage",),
    "exam_release_results": ("exams.manage",),
    "exam_results": ("exams.manage",),
    "users_list": ("users.manage",),
    "users_create": ("users.manage",),
    "onboarding_create": ("users.manage",),
    "user_update": ("users.manage",),
    "user_reset_password": ("users.manage",),
    "audit_list": ("audit.read",),
}


class AppServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, db: Database, adapter_factory: Callable[[Database], Any] | None = None):
        super().__init__(server_address, Handler)
        self.db = db
        self.adapter_factory = adapter_factory
        self.started_at = time.time()
        self.assessment_worker: AssessmentWorker | None = None
        self.exam_auto_submit_worker: ExamAutoSubmitWorker | None = None

    def server_close(self) -> None:
        if self.assessment_worker is not None:
            self.assessment_worker.stop()
        if self.exam_auto_submit_worker is not None:
            self.exam_auto_submit_worker.stop()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ai-edu/1.0"

    # -- 基础工具 -----------------------------------------------------------
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    @property
    def db(self) -> Database:
        return self.server.db  # type: ignore[attr-defined]

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for name, value in getattr(self, "_pending_headers", []):
            self.send_header(name, value)
        self._pending_headers = []
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: Any, extra_headers: dict[str, str] | None = None) -> None:
        if extra_headers:
            self._pending_headers = list(getattr(self, "_pending_headers", [])) + list(extra_headers.items())
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _redirect(self, location: str, status: int = 302) -> None:
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        for name, value in getattr(self, "_pending_headers", []):
            self.send_header(name, value)
        self._pending_headers = []
        self.end_headers()

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length > MAX_BODY:
            raise BadRequest("payload too large")
        return self.rfile.read(length) if length > 0 else b""

    def _read_json(self) -> dict[str, Any]:
        raw = self._read_body()
        try:
            payload = json.loads(raw or b"{}")
        except (ValueError, UnicodeDecodeError) as exc:
            raise BadRequest("请求体必须为合法 JSON") from exc
        if not isinstance(payload, dict):
            raise BadRequest("请求体必须为 JSON 对象")
        return payload

    def _adapter(self):
        if self.server.adapter_factory is None:  # type: ignore[attr-defined]
            from packages.adapters.gitea import GiteaAdapter

            self.server.adapter_factory = lambda db: GiteaAdapter(db)  # type: ignore[attr-defined]
        return self.server.adapter_factory(self.db)  # type: ignore[attr-defined]

    # -- 认证 / CSRF 工具 ---------------------------------------------------
    def _client_ip(self) -> str | None:
        real = (self.headers.get("X-Real-IP") or "").strip()
        if real:
            return real
        forwarded = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if forwarded:
            return forwarded
        return self.client_address[0] if self.client_address else None

    def _cookie_token(self) -> str | None:
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            name, sep, value = part.strip().partition("=")
            if sep and name == SESSION_COOKIE:
                return value.strip() or None
        return None

    def _is_https(self) -> bool:
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        return proto == "https"

    def _cookie_secure(self) -> bool:
        flag = get_settings().cookie_secure
        return flag in {"1", "true", "yes", "on"} or (flag == "auto" and self._is_https())

    def _set_session_cookie(self, token: str, max_age: int) -> None:
        parts = [f"{SESSION_COOKIE}={token}", "Path=/", "HttpOnly", "SameSite=Lax", f"Max-Age={max_age}"]
        if self._cookie_secure():
            parts.append("Secure")
        self._pending_headers = list(getattr(self, "_pending_headers", [])) + [("Set-Cookie", "; ".join(parts))]

    def _clear_session_cookie(self) -> None:
        parts = [f"{SESSION_COOKIE}=", "Path=/", "HttpOnly", "SameSite=Lax", "Max-Age=0"]
        if self._cookie_secure():
            parts.append("Secure")
        self._pending_headers = list(getattr(self, "_pending_headers", [])) + [("Set-Cookie", "; ".join(parts))]

    def _oauth_redirect_uri(self) -> str:
        settings = get_settings()
        if settings.gitea_oauth_redirect_uri:
            return settings.gitea_oauth_redirect_uri
        scheme = "https" if self._is_https() else "http"
        host = (
            (self.headers.get("X-Forwarded-Host") or "").split(",")[0].strip()
            or self.headers.get("Host")
            or f"127.0.0.1:{self.server.server_address[1]}"
        )
        return f"{scheme}://{host}/api/v1/auth/gitea/callback"

    def _load_session(self, required: bool) -> None:
        token = self._cookie_token()
        context = resolve_session(self.db, token)
        if context:
            self.current_user = context["user"]
            self.current_session = context["session"]
            self.current_token_hash = context["token_hash"]
        elif required:
            raise Unauthorized("未登录或会话已过期，请重新登录")

    def _check_csrf(self) -> None:
        provided = self.headers.get("X-CSRF-Token")
        if not self.current_session or not verify_csrf(self.current_session, provided):
            raise Forbidden("CSRF 校验失败，请刷新页面后重试")

    # -- 路由处理 -----------------------------------------------------------
    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        started = time.perf_counter()
        template = "unmatched"
        status = 404
        self._pending_headers: list[tuple[str, str]] = []
        self.current_user: dict[str, Any] | None = None
        self.current_session: dict[str, Any] | None = None
        self.current_token_hash: str | None = None
        try:
            method_mismatch = False
            for route_method, pattern, route_template, handler_name in ROUTE_TABLE:
                match = pattern.match(parsed.path)
                if not match:
                    continue
                if route_method != method:
                    method_mismatch = True
                    template = route_template
                    continue
                template = route_template
                # 1) 认证：除公开端点外必须携带有效会话
                if handler_name not in AUTH_EXEMPT:
                    self._load_session(required=True)
                elif handler_name in AUTH_OPTIONAL:
                    self._load_session(required=False)
                if (
                    self.current_user is not None
                    and self.current_user.get("must_change_password")
                    and handler_name not in PASSWORD_CHANGE_ALLOWED
                ):
                    raise Forbidden("首次登录必须先修改初始密码")
                # 2) CSRF：会话型写请求必须携带与会话绑定的令牌
                if method in WRITE_METHODS and handler_name not in CSRF_EXEMPT:
                    if self.current_session is not None:
                        self._check_csrf()
                    elif handler_name not in AUTH_EXEMPT:
                        raise Unauthorized("未登录或会话已过期，请重新登录")
                # 3) 角色权限
                if self.current_user is not None:
                    perms = HANDLER_PERMISSIONS.get(handler_name)
                    if perms is not None:
                        require_any(self.current_user["role"], perms)
                status = int(
                    getattr(self, f"handle_{handler_name}")(**match.groupdict(), query=parse_qs(parsed.query))
                )
                return
            if method_mismatch:
                status = 405
                self._json(405, {"error": "method not allowed"})
                return
            self._json(404, {"error": "not found"})
        except DraftConflict as exc:
            status = 409
            self._json(409, {"error": str(exc), "code": "draft_revision_conflict"})
        except BadRequest as exc:
            status = 400
            self._json(400, {"error": str(exc)})
        except Unauthorized as exc:
            status = 401
            self._json(401, {"error": str(exc)}, extra_headers={"WWW-Authenticate": 'Session realm="ai-edu"'})
        except Forbidden as exc:
            status = 403
            self._json(403, {"error": str(exc)})
        except TooManyRequests as exc:
            status = 429
            self._json(
                429,
                {"error": str(exc), "retry_after": exc.retry_after},
                extra_headers={"Retry-After": str(exc.retry_after)},
            )
        except NotFound as exc:
            status = 404
            self._json(404, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            status = 500
            print(f"[ai-edu] internal error on {parsed.path}: {exc!r}", file=sys.stderr)
            try:
                self._json(500, {"error": "internal server error"})
            except Exception:  # noqa: BLE001
                pass
        finally:
            elapsed = time.perf_counter() - started
            HTTP_REQUESTS.inc(method=method, path=template, status=str(status))
            HTTP_LATENCY.observe(elapsed, method=method, path=template)

    def do_GET(self) -> None:  # noqa: N802
        if self._serve_portal():
            return
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PATCH(self) -> None:  # noqa: N802
        self._dispatch("PATCH")

    def do_PUT(self) -> None:  # noqa: N802
        self._dispatch("PUT")

    def do_DELETE(self) -> None:  # noqa: N802
        self._dispatch("DELETE")

    def _serve_portal(self) -> bool:
        """本地开发直接托管 frontend/（生产环境由 Nginx 挂载同一目录）。"""
        parsed = urlparse(self.path)
        if parsed.path == "/portal":
            self.send_response(302)
            self.send_header("Location", "/portal/" + (f"?{parsed.query}" if parsed.query else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return True
        if not parsed.path.startswith("/portal/"):
            return False
        root = FRONTEND_DIR.resolve()
        index = root / "index.html"
        if not index.is_file():
            return False
        rel = unquote(parsed.path[len("/portal/"):]) or "index.html"
        target = (root / rel).resolve()
        if root not in target.parents and target != root:
            self._json(404, {"error": "not found"})
            return True
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            target = index
        self._send(200, target.read_bytes(), STATIC_MIME.get(target.suffix.lower(), "application/octet-stream"))
        return True

    # -- 公开端点 -----------------------------------------------------------
    def handle_index(self, query) -> int:
        self._json(
            200,
            {
                "service": "ai-edu",
                "version": "1.1.0",
                "endpoints": [
                    "/healthz",
                    "/readyz",
                    "/metrics",
                    "/webhooks/gitea",
                    "/api/v1/auth/config",
                    "/api/v1/auth/login",
                    "/api/v1/auth/logout",
                    "/api/v1/auth/me",
                    "/api/v1/auth/password",
                    "/api/v1/auth/gitea/login",
                    "/api/v1/auth/gitea/callback",
                    "/api/v1/overview",
                    "/api/v1/ops",
                    "/api/v1/ops/monitoring",
                    "/api/v1/signals",
                    "/api/v1/events",
                    "/api/v1/repos",
                    "/api/v1/repos/{owner}/{name}",
                    "/api/v1/repo-open/{owner}/{name}",
                    "/api/v1/accounts",
                    "/api/v1/accounts/{account}",
                    "/api/v1/assessments",
                    "/api/v1/assignments",
                    "/api/v1/assignments/audience",
                    "/api/v1/assignments/{assignment_id}/repos",
                    "/api/v1/exams/{id}/questions",
                    "/api/v1/exams/{id}/submit",
                    "/api/v1/users",
                    "/api/v1/users/{username}",
                    "/api/v1/users/{username}/password",
                    "/api/v1/onboarding/accounts",
                    "/api/v1/audit",
                ],
            },
        )
        return 200

    def handle_healthz(self, query) -> int:
        self._json(200, {"status": "ok"})
        return 200

    def handle_readyz(self, query) -> int:
        self.db.query_one("SELECT 1 AS ok")
        self._json(200, {"status": "ready", "db": self.db.backend})
        return 200

    def handle_metrics(self, query) -> int:
        self._send(200, REGISTRY.render().encode("utf-8"), "text/plain; version=0.0.4; charset=utf-8")
        return 200

    def handle_gitea_webhook(self, query) -> int:
        body = self._read_body()
        headers = {k: v for k, v in self.headers.items()}
        code, payload = self._adapter().handle_webhook(headers, body)
        if code == 202 and payload.get("status") == "accepted":
            # 先持久化任务再确认 Webhook；落任务失败时让 Gitea 重试投递。
            schedule_assessment(self.db, get_settings(), headers, body)
        self._json(code, payload)
        return code

    # -- 认证端点 -----------------------------------------------------------
    def _auth_capabilities(self) -> dict[str, Any]:
        settings = get_settings()
        return {
            "local_login_enabled": settings.local_login_enabled,
            "gitea_oauth_enabled": oauth_configured(settings),
            "session_ttl_hours": settings.session_ttl_hours,
            "password_policy": "至少 10 位，且包含大写字母、小写字母、数字、符号中的至少三类",
        }

    def handle_auth_config(self, query) -> int:
        self._json(
            200,
            {
                **self._auth_capabilities(),
                "roles": [
                    {"role": role, "label": label, "permissions": sorted(permissions_for(role))}
                    for role, label in ROLE_LABELS.items()
                ],
                "permission_catalog": PERMISSION_CATALOG,
            },
        )
        return 200

    def handle_auth_login(self, query) -> int:
        settings = get_settings()
        if not settings.local_login_enabled:
            raise BadRequest("本地口令登录已关闭，请使用 Gitea 账号登录")
        payload = self._read_json()
        result = authenticate(
            self.db,
            payload.get("username"),
            payload.get("password"),
            ip=self._client_ip(),
            user_agent=self.headers.get("User-Agent"),
        )
        session = result["session"]
        self._set_session_cookie(session["token"], int(session["ttl_hours"]) * 3600)
        self._json(200, {**auth_payload(result["user"], session), **self._auth_capabilities()})
        return 200

    def handle_auth_logout(self, query) -> int:
        if self.current_user and self.current_session and self.current_token_hash:
            audit(
                self.db,
                "auth.logout",
                actor=self.current_user["username"],
                role=self.current_user["role"],
                target=self.current_user["username"],
                ip=self._client_ip(),
            )
            revoke_session(self.db, self.current_token_hash)
        self._clear_session_cookie()
        self._json(200, {"ok": True})
        return 200

    def handle_auth_me(self, query) -> int:
        if self.current_user and self.current_session:
            self._json(200, {**auth_payload(self.current_user, self.current_session), **self._auth_capabilities()})
        else:
            self._json(200, {"authenticated": False, "user": None, "permissions": [], **self._auth_capabilities()})
        return 200

    def handle_auth_password(self, query) -> int:
        payload = self._read_json()
        change_password(
            self.db,
            self.current_user["username"],
            payload.get("current_password"),
            payload.get("new_password"),
            keep_token_hash=self.current_token_hash,
            ip=self._client_ip(),
        )
        self._json(
            200,
            {
                "ok": True,
                "message": "密码已修改，其他设备的会话已失效",
                "must_change_password": False,
            },
        )
        return 200

    def handle_auth_gitea_login(self, query) -> int:
        next_path = (query.get("next") or ["/portal/"])[0]
        url = start_gitea_oauth(self.db, self._oauth_redirect_uri(), next_path)
        self._redirect(url)
        return 302

    def handle_auth_gitea_callback(self, query) -> int:
        if (query.get("error") or [None])[0]:
            raise Unauthorized("Gitea 授权被拒绝或已取消")
        result, next_path = complete_gitea_oauth(
            self.db,
            (query.get("code") or [None])[0],
            (query.get("state") or [None])[0],
            self._oauth_redirect_uri(),
            ip=self._client_ip(),
            user_agent=self.headers.get("User-Agent"),
        )
        session = result["session"]
        self._set_session_cookie(session["token"], int(session["ttl_hours"]) * 3600)
        self._redirect(next_path)
        return 302

    # -- 数据范围辅助 -------------------------------------------------------
    def _scoped_account(self, requested: str | None) -> str | None:
        """学生强制限定到本人学习账号；教师/管理员可按参数自由查询。"""
        if self.current_user and self.current_user["role"] == "student":
            own = self.current_user.get("account")
            if not own:
                raise Forbidden("账号未关联学习账号，请联系管理员")
            if requested and requested != own:
                raise Forbidden("无权访问他人数据")
            return own
        return requested

    # -- 业务端点 -----------------------------------------------------------
    @staticmethod
    def _limit(query: dict[str, list[str]], default: int = 100, maximum: int = 500) -> int:
        raw = (query.get("limit") or [str(default)])[0]
        try:
            value = int(raw)
        except ValueError as exc:
            raise BadRequest("limit 必须为整数") from exc
        return max(1, min(value, maximum))

    def handle_overview(self, query) -> int:
        account = self._scoped_account(None)
        self._json(200, get_overview(self.db, account=account))
        return 200

    def handle_ops(self, query) -> int:
        self._json(200, get_ops_summary(self.db, started_at=getattr(self.server, "started_at", None)))
        return 200

    def handle_ops_monitoring(self, query) -> int:
        settings = get_settings()
        self._json(
            200,
            collect_monitoring_summary(
                settings.monitoring_prometheus_url,
                settings.monitoring_alertmanager_url,
                timeout=settings.monitoring_timeout_s,
            ),
        )
        return 200

    def handle_events(self, query) -> int:
        event_type = (query.get("type") or [None])[0]
        account = self._scoped_account((query.get("account") or [None])[0])
        repo = (query.get("repo") or [None])[0]
        event_id = (query.get("event") or [None])[0]
        rows = list_events(
            self.db,
            limit=self._limit(query),
            event_type=event_type,
            account=account,
            repo=repo,
            event_id=event_id,
        )
        self._json(200, {"count": len(rows), "items": rows})
        return 200

    def handle_repos(self, query) -> int:
        rows = list_repos(self.db, account=self._scoped_account(None))
        self._json(200, {"count": len(rows), "items": rows})
        return 200

    def handle_repo_detail(self, owner: str, name: str, query) -> int:
        self._json(200, get_repo_detail(self.db, f"{owner}/{name}", account=self._scoped_account(None)))
        return 200

    def handle_repo_open(self, owner: str, name: str, query) -> int:
        """经门户校验后再打开代码托管，避免历史数据中的已删除仓库跳到裸 404。"""
        full_name = f"{owner}/{name}"
        visible_repos = {
            str(item.get("repo"))
            for item in list_repos(self.db, account=self._scoped_account(None))
        }
        assignment_target: dict[str, Any] | None = None
        if self.current_user and self.current_user.get("role") == "student":
            student_assignments = list_assignments(self.db, self.current_user)
            assignment_target = next(
                (item for item in student_assignments if item.get("target_repo") == full_name),
                None,
            )
            visible_repos.update(
                str(item["target_repo"])
                for item in student_assignments
                if item.get("target_repo")
            )
        if full_name not in visible_repos:
            raise NotFound(f"repo {full_name} not found")

        suffix = (query.get("path") or [""])[0]
        if suffix == "/commit/":
            suffix = ""
        if suffix and not re.fullmatch(r"/(?:actions|commit/[0-9a-fA-F]{7,64})", suffix):
            raise BadRequest("仓库跳转路径不受支持")

        adapter = self._adapter()
        availability = adapter.repo_available(full_name)
        preparation_error = ""
        if assignment_target:
            prepared = adapter.ensure_assignment_repo(
                owner,
                name,
                str(assignment_target.get("language") or "python"),
                f"{assignment_target.get('title', '课程作业')} · 自动准备仓库",
                str(self.current_user.get("email") or "").strip().lower(),
            )
            audit(
                self.db,
                "assignment.repo.auto",
                actor=self.current_user["username"],
                role=self.current_user["role"],
                target=full_name,
                ip=self._client_ip(),
                result="ok" if prepared.get("status") in {"created", "existing"} else "denied",
                detail={"assignment_id": assignment_target.get("assignment_id"), "status": prepared.get("status")},
            )
            if prepared.get("status") in {"created", "existing"}:
                availability = True
            else:
                availability = False
                preparation_error = str(prepared.get("message") or "模板仓库生成失败")
        if availability is False:
            safe_name = html.escape(full_name)
            if preparation_error:
                title = "作业目标仓库暂未准备好"
                heading = "作业目标仓库暂未准备好"
                message_html = (
                    f"<p>系统已尝试为 <code>{safe_name}</code> 自动准备模板仓库，但未成功："
                    f"{html.escape(preparation_error)}。</p>"
                    "<p>请管理员确认该学生的 Gitea 账号已通过“实名开通”创建，并且服务令牌具有仓库模板生成权限后，再重新点击“提交代码”。</p>"
                )
                actions = '<a href="/portal/#/repos">返回我的作业</a>'
            else:
                title = "仓库已不在代码托管平台"
                heading = "该仓库已不在代码托管平台"
                message_html = (
                    f"<p><code>{safe_name}</code> 仍保留门户中的历史学习记录，但代码托管平台中已不存在，可能已被删除或改名。</p>"
                    "<p>你可以返回门户查看历史提交、自动检查与测评记录，或联系教师确认仓库的新名称。</p>"
                )
                detail_url = f"/portal/#/repo/{quote(owner, safe='')}/{quote(name, safe='')}"
                actions = (
                    f'<a href="{html.escape(detail_url, quote=True)}">查看门户仓库详情</a>'
                    '<a class="secondary" href="/portal/#/repos">返回代码与作业</a>'
                )
            body = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>body{{font-family:system-ui,sans-serif;background:#f3f6fb;color:#162033;margin:0}}.box{{max-width:620px;margin:10vh auto;background:#fff;border:1px solid #dce4f0;border-radius:16px;padding:32px;box-shadow:0 12px 36px rgba(22,32,51,.08)}}h1{{font-size:22px;margin:0 0 12px}}p{{line-height:1.75;color:#536078}}code{{background:#f3f6fb;padding:2px 6px;border-radius:5px}}.actions{{display:flex;gap:12px;flex-wrap:wrap;margin-top:24px}}a{{display:inline-block;padding:10px 16px;border-radius:9px;text-decoration:none;background:#2563eb;color:#fff}}a.secondary{{background:#eef3fb;color:#1d4ed8}}</style>
</head><body><main class="box"><h1>{heading}</h1>
{message_html}
<div class="actions">{actions}</div>
</main></body></html>"""
            self._send(404, body.encode("utf-8"), STATIC_MIME[".html"])
            return 404

        target = "/" + quote(owner, safe="") + "/" + quote(name, safe="") + suffix
        self._redirect(target)
        return 302

    def handle_accounts(self, query) -> int:
        rows = list_accounts(self.db, account=self._scoped_account(None))
        self._json(200, {"count": len(rows), "items": rows})
        return 200

    def handle_account_detail(self, account: str, query) -> int:
        viewer = self._scoped_account(account)
        self._json(200, get_account_detail(self.db, account, viewer_account=viewer))
        return 200

    def handle_assessments(self, query) -> int:
        verdict = (query.get("verdict") or [None])[0]
        account = self._scoped_account((query.get("account") or [None])[0])
        repo = (query.get("repo") or [None])[0]
        rows = list_assessments(
            self.db,
            limit=self._limit(query, default=50),
            verdict=verdict,
            account=account,
            repo=repo,
        )
        self._json(200, {"count": len(rows), "items": rows})
        return 200

    def handle_assignments_list(self, query) -> int:
        rows = list_assignments(self.db, self.current_user)
        self._json(200, {"count": len(rows), "items": rows})
        return 200

    def handle_assignment_audience(self, query) -> int:
        self._json(200, assignment_audience(self.db))
        return 200

    def handle_assignment_save(self, query) -> int:
        payload = self._read_json()
        record = save_assignment(self.db, payload, actor=self.current_user["username"])
        audit(
            self.db,
            "assignment.publish",
            actor=self.current_user["username"],
            role=self.current_user["role"],
            target=record["assignment_id"],
            ip=self._client_ip(),
            detail={
                "title": record["title"],
                "repo_name": record["repo_name"],
                "published": record["published"],
                "audience_type": record["audience_type"],
                "class_name": record.get("class_name"),
                "assigned": record["stats"]["assigned"],
            },
        )
        self._json(200, record)
        return 200

    def handle_assignment_prepare_repos(self, assignment_id: str, query) -> int:
        payload = self._read_json()
        accounts = payload.get("accounts")
        if accounts is not None and not isinstance(accounts, list):
            raise BadRequest("accounts 必须为账号数组")
        result = prepare_assignment_repos(
            self.db,
            assignment_id,
            self._adapter(),
            accounts=accounts,
        )
        audit(
            self.db,
            "assignment.prepare",
            actor=self.current_user["username"],
            role=self.current_user["role"],
            target=assignment_id,
            ip=self._client_ip(),
            detail=result["summary"],
        )
        self._json(200, result)
        return 200

    def handle_signals(self, query) -> int:
        signal_type = (query.get("type") or [None])[0]
        account = self._scoped_account((query.get("account") or [None])[0])
        repo = (query.get("repo") or [None])[0]
        date = (query.get("date") or [None])[0]
        if date and not DATE_RE.match(date):
            raise BadRequest("date 必须为 YYYY-MM-DD")
        event_id = (query.get("event") or [None])[0]
        rows = list_signals(
            self.db,
            signal_type=signal_type,
            account=account,
            limit=self._limit(query),
            repo=repo,
            date=date,
            source_event_id=event_id,
        )
        self._json(200, {"count": len(rows), "items": rows})
        return 200

    def handle_create_assessment(self, query) -> int:
        payload = self._read_json()
        record = record_assessment(self.db, payload)
        audit(
            self.db,
            "assessment.create",
            actor=self.current_user["username"],
            role=self.current_user["role"],
            target=record["assessment_id"],
            ip=self._client_ip(),
            detail={
                "account": record.get("account"),
                "repo": record.get("repo"),
                "verdict": record.get("verdict"),
            },
        )
        self._json(201, record)
        return 201

    def handle_get_assessment(self, assessment_id: str, query) -> int:
        record = get_assessment(self.db, assessment_id)
        if self.current_user["role"] == "student":
            own = self.current_user.get("account")
            if not own or record.get("account") != own:
                raise Forbidden("无权查看他人测评记录")
        self._json(200, record)
        return 200

    def handle_assessment_review(self, assessment_id: str, query) -> int:
        payload = self._read_json()
        record = review_assessment(
            self.db,
            assessment_id,
            payload,
            reviewed_by=self.current_user["username"],
        )
        audit(
            self.db,
            "assessment.review",
            actor=self.current_user["username"],
            role=self.current_user["role"],
            target=assessment_id,
            ip=self._client_ip(),
            detail={
                "auto_verdict": record.get("auto_verdict"),
                "review_verdict": record.get("verdict"),
                "note": (record.get("review") or {}).get("note"),
            },
        )
        self._json(200, record)
        return 200

    def handle_exam_questions(self, exam_id: str, query) -> int:
        if self.current_user["role"] == "student":
            raise Forbidden("正式考试题目只能通过已开始的作答记录获取")
        self._json(200, {"exam_id": exam_id, "questions": get_exam_questions(self.db, exam_id)})
        return 200

    def handle_exams_list(self, query) -> int:
        self._json(200, {"items": list_exams(self.db, self.current_user)})
        return 200

    def handle_exam_attempt_current(self, exam_id: str, query) -> int:
        self._json(200, current_attempt(self.db, exam_id, self.current_user))
        return 200

    def handle_exam_attempt_start(self, exam_id: str, query) -> int:
        payload = self._read_json()
        result = start_attempt(
            self.db,
            exam_id,
            self.current_user,
            practice_student_no=str(payload.get("student_no") or "").strip(),
        )
        audit(
            self.db,
            "exam.start",
            actor=self.current_user["username"],
            role=self.current_user["role"],
            target=result["attempt_id"],
            ip=self._client_ip(),
            detail={"exam_id": exam_id, "attempt_no": result["attempt_no"], "deadline_at": result["deadline_at"]},
        )
        self._json(201, result)
        return 201

    def handle_exam_attempt_get(self, attempt_id: str, query) -> int:
        self._json(200, get_attempt(self.db, attempt_id, self.current_user))
        return 200

    def handle_exam_attempt_draft(self, attempt_id: str, query) -> int:
        payload = self._read_json()
        self._json(200, save_draft(self.db, attempt_id, self.current_user, payload))
        return 200

    def handle_exam_attempt_submit(self, attempt_id: str, query) -> int:
        payload = self._read_json()
        result = submit_attempt(self.db, attempt_id, self.current_user, payload)
        audit(
            self.db,
            "exam.submit",
            actor=self.current_user["username"],
            role=self.current_user["role"],
            target=attempt_id,
            ip=self._client_ip(),
            detail={
                "exam_id": result["exam"]["exam_id"],
                "student_no": result["student_no"],
                "score": result.get("score"),
                "submit_reason": result.get("submit_reason"),
            },
        )
        self._json(200 if result.get("status") == "submitted" else 202, result)
        return 200 if result.get("status") == "submitted" else 202

    def handle_exam_submit(self, exam_id: str, query) -> int:
        payload = self._read_json()
        if self.current_user["role"] == "student":
            raise BadRequest("正式考试请通过 attempts 接口开始并提交，旧提交入口仅用于教师压测/练习")
        result = submit_exam(self.db, exam_id, payload)
        audit(
            self.db,
            "exam.submit",
            actor=self.current_user["username"],
            role=self.current_user["role"],
            target=exam_id,
            ip=self._client_ip(),
            detail={
                "student_no": result.get("student_no"),
                "score": result.get("score"),
                "submission_id": result.get("submission_id"),
            },
        )
        self._json(201, result)
        return 201

    def handle_exam_management_list(self, query) -> int:
        self._json(
            200,
            {
                "items": management_exams(self.db),
                "audience": assignment_audience(self.db),
            },
        )
        return 200

    def handle_exam_management_save(self, query) -> int:
        payload = self._read_json()
        record = save_exam_management(self.db, payload)
        audit(
            self.db,
            "exam.manage",
            actor=self.current_user["username"],
            role=self.current_user["role"],
            target=record["exam_id"],
            ip=self._client_ip(),
            detail={"title": record["title"], "question_count": record["question_count"]},
        )
        self._json(200, record)
        return 200

    def handle_exam_copy(self, exam_id: str, query) -> int:
        payload = self._read_json()
        record = copy_exam(self.db, exam_id, title=payload.get("title"))
        audit(
            self.db,
            "exam.manage",
            actor=self.current_user["username"],
            role=self.current_user["role"],
            target=record["exam_id"],
            ip=self._client_ip(),
            detail={"copied_from": exam_id, "title": record["title"]},
        )
        self._json(201, record)
        return 201

    def handle_exam_release_results(self, exam_id: str, query) -> int:
        record = release_exam_results(self.db, exam_id)
        audit(
            self.db,
            "exam.manage",
            actor=self.current_user["username"],
            role=self.current_user["role"],
            target=exam_id,
            ip=self._client_ip(),
            detail={"action": "release_results", "results_released_at": record.get("results_released_at")},
        )
        self._json(200, record)
        return 200

    def handle_exam_results(self, exam_id: str, query) -> int:
        self._json(200, exam_results(self.db, exam_id))
        return 200

    # -- 用户管理（管理员） -------------------------------------------------
    def handle_users_list(self, query) -> int:
        rows = list_users(self.db)
        class_rows = [
            item
            for item in assignment_audience(self.db)["classes"]
            if item.get("class_name") != "未分班"
        ]
        self._json(
            200,
            {
                "count": len(rows),
                "items": rows,
                "classes": class_rows,
                "roles": [
                    {"role": role, "label": label, "permissions": sorted(permissions_for(role))}
                    for role, label in ROLE_LABELS.items()
                ],
                "permission_catalog": PERMISSION_CATALOG,
                "onboarding": {
                    "gitea_provisioning_enabled": onboarding_gitea_enabled(),
                },
            },
        )
        return 200

    def handle_users_create(self, query) -> int:
        payload = self._read_json()
        user = create_user(
            self.db,
            payload.get("username"),
            payload.get("password"),
            payload.get("role", "student"),
            email=payload.get("email"),
            display_name=payload.get("display_name"),
            student_no=payload.get("student_no"),
            class_name=payload.get("class_name"),
            account=payload.get("account"),
            actor=self.current_user["username"],
            actor_role=self.current_user["role"],
            ip=self._client_ip(),
        )
        self._json(201, user)
        return 201

    def handle_onboarding_create(self, query) -> int:
        payload = self._read_json()
        result = provision_real_account(
            self.db,
            payload,
            self._adapter(),
            actor=self.current_user["username"],
            actor_role=self.current_user["role"],
            ip=self._client_ip(),
            provision_gitea=payload.get("provision_gitea", True) is not False,
        )
        self._json(201 if result["portal_status"] == "created" else 200, result)
        return 201 if result["portal_status"] == "created" else 200

    def handle_user_update(self, username: str, query) -> int:
        payload = self._read_json()
        target = str(username or "").strip().lower()
        if target == self.current_user["username"]:
            if payload.get("active") is False:
                raise BadRequest("不能停用当前登录的管理员账号")
            if payload.get("role") and str(payload["role"]).lower() != self.current_user["role"]:
                raise BadRequest("不能修改当前登录管理员的角色")
        user = update_user(
            self.db,
            username,
            payload,
            actor=self.current_user["username"],
            actor_role=self.current_user["role"],
            ip=self._client_ip(),
        )
        self._json(200, user)
        return 200

    def handle_user_reset_password(self, username: str, query) -> int:
        payload = self._read_json()
        admin_reset_password(
            self.db,
            username,
            payload.get("new_password"),
            actor=self.current_user["username"],
            actor_role=self.current_user["role"],
            ip=self._client_ip(),
        )
        self._json(200, {"ok": True, "message": "密码已重置，该用户所有会话已失效"})
        return 200

    def handle_audit_list(self, query) -> int:
        rows = list_audit(
            self.db,
            limit=self._limit(query, default=100, maximum=500),
            action=(query.get("action") or [None])[0],
            actor=(query.get("actor") or [None])[0],
            result=(query.get("result") or [None])[0],
        )
        self._json(200, {"count": len(rows), "items": rows, "actions": AUDIT_ACTION_LABELS})
        return 200


def create_server(
    host: str | None = None,
    port: int | None = None,
    db: Database | None = None,
    adapter_factory: Callable[[Database], Any] | None = None,
) -> AppServer:
    settings = get_settings()
    database = db or Database(settings.db_url)
    database.init_schema()
    server = AppServer(
        (host or settings.host, port if port is not None else settings.port),
        database,
        adapter_factory=adapter_factory,
    )
    if settings.assessment_worker_enabled and settings.grader_service_url:
        server.assessment_worker = AssessmentWorker(database, settings)
        server.assessment_worker.start()
    if settings.exam_auto_submit_enabled:
        server.exam_auto_submit_worker = ExamAutoSubmitWorker(
            database,
            poll_seconds=settings.exam_auto_submit_poll_s,
        )
        server.exam_auto_submit_worker.start()
    return server


def main() -> int:
    settings = get_settings()
    server = create_server(settings.host, settings.port)
    host, port = server.server_address[:2]
    print(f"[ai-edu] listening on http://{host}:{port} db={server.db.backend}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
