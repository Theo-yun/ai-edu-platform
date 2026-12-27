"""环境变量配置。铁律 6：密钥与地址全部来自环境，不写进代码。"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _flag(name: str, default: bool) -> bool:
    raw = _env(name).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    db_url: str
    webhook_secret: str
    gitea_base_url: str
    gitea_token: str
    service_name: str
    host: str
    port: int
    assessment_timeout_s: int
    grader_backend: str
    grader_image: str
    grader_service_url: str
    grader_service_token: str
    session_ttl_hours: int
    cookie_secure: str
    local_login_enabled: bool
    gitea_oauth_client_id: str
    gitea_oauth_client_secret: str
    gitea_oauth_redirect_uri: str
    login_max_failures: int
    login_lock_seconds: int
    assessment_max_attempts: int
    assessment_retry_backoff_s: float
    assessment_lease_s: int
    assessment_worker_poll_s: float
    assessment_worker_enabled: bool
    monitoring_prometheus_url: str
    monitoring_alertmanager_url: str
    monitoring_timeout_s: float
    exam_auto_submit_enabled: bool
    exam_auto_submit_poll_s: float


def get_settings() -> Settings:
    return Settings(
        db_url=_env("AI_EDU_DB_URL", "sqlite:///./data/ai_edu.db"),
        webhook_secret=_env("AI_EDU_WEBHOOK_SECRET"),
        gitea_base_url=_env("GITEA_BASE_URL"),
        gitea_token=_env("GITEA_TOKEN"),
        service_name=_env("AI_EDU_SERVICE_NAME", "ai-edu"),
        host=_env("AI_EDU_HOST", "0.0.0.0"),
        port=int(_env("AI_EDU_PORT", "8080")),
        assessment_timeout_s=int(_env("ASSESSMENT_TIMEOUT_S", "30")),
        grader_backend=_env("GRADER_BACKEND", "local"),
        grader_image=_env("GRADER_IMAGE", "ai-edu/grader-python:3.12"),
        grader_service_url=_env("GRADER_SERVICE_URL"),
        grader_service_token=_env("GRADER_SERVICE_TOKEN"),
        session_ttl_hours=max(1, int(_env("AI_EDU_SESSION_TTL_HOURS", "8"))),
        cookie_secure=_env("AI_EDU_COOKIE_SECURE", "auto").lower(),
        local_login_enabled=_flag("AI_EDU_LOCAL_LOGIN", True),
        gitea_oauth_client_id=_env("GITEA_OAUTH_CLIENT_ID"),
        gitea_oauth_client_secret=_env("GITEA_OAUTH_CLIENT_SECRET"),
        gitea_oauth_redirect_uri=_env("GITEA_OAUTH_REDIRECT_URI"),
        login_max_failures=max(2, int(_env("AI_EDU_LOGIN_MAX_FAILURES", "5"))),
        login_lock_seconds=max(30, int(_env("AI_EDU_LOGIN_LOCK_SECONDS", "600"))),
        assessment_max_attempts=max(1, int(_env("ASSESSMENT_MAX_ATTEMPTS", "3"))),
        assessment_retry_backoff_s=max(0.1, float(_env("ASSESSMENT_RETRY_BACKOFF_S", "5"))),
        assessment_lease_s=max(30, int(_env("ASSESSMENT_LEASE_S", "600"))),
        assessment_worker_poll_s=max(0.05, float(_env("ASSESSMENT_WORKER_POLL_S", "0.5"))),
        assessment_worker_enabled=_flag("ASSESSMENT_WORKER_ENABLED", True),
        monitoring_prometheus_url=_env("AI_EDU_PROMETHEUS_URL", "http://prometheus:9090"),
        monitoring_alertmanager_url=_env("AI_EDU_ALERTMANAGER_URL", "http://alertmanager:9093"),
        monitoring_timeout_s=max(0.2, float(_env("AI_EDU_MONITORING_TIMEOUT_S", "2.0"))),
        exam_auto_submit_enabled=_flag("AI_EDU_EXAM_AUTO_SUBMIT_ENABLED", True),
        exam_auto_submit_poll_s=max(1.0, float(_env("AI_EDU_EXAM_AUTO_SUBMIT_POLL_S", "5"))),
    )
