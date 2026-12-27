"""认证与授权业务层：本地口令登录、会话、锁定、审计、用户管理、Gitea OAuth2。

安全要点：
  - 口令使用 PBKDF2-HMAC-SHA256（随机盐、24 万次迭代），校验用常量时间比较；
  - 会话令牌仅以 SHA-256 摘要落库，Cookie 为 HttpOnly + SameSite=Lax（HTTPS 时 Secure）；
  - 连续登录失败达阈值后按账号临时锁定，降低在线爆破风险；
  - 所有登录、登出、改密、用户管理、审计查询与业务写操作均写入只追加审计日志；
  - Gitea OAuth2 仅对已存在实名映射（identities）或已建用户生效，不开放自助注册。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from .authz import ROLE_LABELS, Forbidden, TooManyRequests, Unauthorized, permissions_for
from .config import Settings, get_settings
from .db import Database
from .events import utc_now
from .service import BadRequest, NotFound

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
PBKDF2_ITERATIONS = 240_000
ROLE_NAMES = tuple(ROLE_LABELS.keys())

AUDIT_ACTION_LABELS: dict[str, str] = {
    "auth.login": "登录成功",
    "auth.login_failed": "登录失败",
    "auth.logout": "退出登录",
    "auth.password_change": "修改密码",
    "auth.oauth_login": "Gitea 单点登录",
    "user.create": "新建用户",
    "user.onboard": "开通实名账号",
    "user.update": "修改用户",
    "user.password_reset": "重置密码",
    "assessment.create": "写入测评结论",
    "assessment.auto": "自动测评完成",
    "assessment.review": "人工复核测评",
    "assignment.publish": "发布或更新作业",
    "assignment.prepare": "准备作业仓库",
    "assignment.repo.auto": "按作业自动准备仓库",
    "exam.start": "开始考试",
    "exam.submit": "提交答卷",
    "exam.manage": "发布或编辑考试",
    "audit.read": "查看审计日志",
    "user.list": "查看用户列表",
}
AUDIT_ACTIONS = tuple(AUDIT_ACTION_LABELS.keys())


# ---------------------------------------------------------------------------
# 时间与口令工具
# ---------------------------------------------------------------------------
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _bool(value: Any) -> bool:
    return bool(value)


def normalize_username(raw: Any) -> str:
    return str(raw or "").strip().lower()


def validate_username(username: str) -> str:
    if not USERNAME_RE.match(username):
        raise BadRequest("用户名需为 2~32 位小写字母/数字/._-，且以字母或数字开头")
    return username


def validate_role(role: Any) -> str:
    value = str(role or "").strip().lower()
    if value not in ROLE_LABELS:
        raise BadRequest(f"角色必须为 {' / '.join(ROLE_NAMES)}")
    return value


def normalize_class_name(raw: Any) -> str | None:
    value = " ".join(str(raw or "").split())
    if len(value) > 80:
        raise BadRequest("班级名称不超过 80 个字符")
    return value or None


def validate_password(password: Any) -> str:
    value = str(password or "")
    if len(value) < 10:
        raise BadRequest("密码至少 10 位")
    if len(value) > 128:
        raise BadRequest("密码长度不能超过 128 位")
    classes = sum(
        [
            any(c.islower() for c in value),
            any(c.isupper() for c in value),
            any(c.isdigit() for c in value),
            any(not c.isalnum() for c in value),
        ]
    )
    if classes < 3:
        raise BadRequest("密码需包含大写字母、小写字母、数字、符号中的至少三类")
    return value


def hash_password(password: str, salt_hex: str | None = None, iterations: int = PBKDF2_ITERATIONS) -> dict[str, Any]:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return {"salt": salt.hex(), "hash": digest.hex(), "iterations": iterations}


def verify_password(password: str, salt_hex: str | None, expected_hex: str | None, iterations: int | None) -> bool:
    if not salt_hex or not expected_hex:
        # 仍执行一次等价计算，降低通过响应时间枚举账号的可能性
        hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"), b"dummy-salt-00000", PBKDF2_ITERATIONS)
        return False
    try:
        iters = int(iterations or PBKDF2_ITERATIONS)
        salt = bytes.fromhex(salt_hex)
    except (ValueError, TypeError):
        return False
    digest = hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"), salt, iters)
    return hmac.compare_digest(digest.hex(), expected_hex)


# ---------------------------------------------------------------------------
# 审计日志（只追加，无更新/删除接口）
# ---------------------------------------------------------------------------
def audit(
    db: Database,
    action: str,
    *,
    actor: str | None = None,
    role: str | None = None,
    target: str | None = None,
    result: str = "ok",
    ip: str | None = None,
    detail: Any = None,
) -> None:
    detail_text = None
    if detail is not None:
        try:
            detail_text = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            detail_text = str(detail)
        if detail_text and len(detail_text) > 1000:
            detail_text = detail_text[:1000] + "…"
    try:
        db.execute(
            "INSERT INTO audit_log (occurred_at, actor, role, action, target, result, ip, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [utc_now(), actor, role, action, target, result, ip, detail_text],
        )
    except Exception as exc:  # noqa: BLE001 审计失败不掩盖业务错误，但必须打印到日志
        print(f"[ai-edu] audit write failed: {exc!r}", file=sys.stderr)


def _audit_row(row: dict[str, Any]) -> dict[str, Any]:
    detail = row.get("detail")
    if isinstance(detail, str) and detail:
        try:
            detail = json.loads(detail)
        except ValueError:
            pass
    return {
        "seq": int(row["seq"]),
        "occurred_at": row["occurred_at"],
        "actor": row["actor"],
        "role": row["role"],
        "action": row["action"],
        "action_label": AUDIT_ACTION_LABELS.get(str(row["action"]), str(row["action"])),
        "target": row["target"],
        "result": row["result"],
        "ip": row["ip"],
        "detail": detail,
    }


def list_audit(
    db: Database,
    limit: int = 100,
    action: str | None = None,
    actor: str | None = None,
    result: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if action:
        if "." in action:
            clauses.append("action = ?")
            params.append(action)
        else:
            clauses.append("action LIKE ?")
            params.append(f"{action}.%")
    if actor:
        clauses.append("actor = ?")
        params.append(normalize_username(actor))
    if result:
        clauses.append("result = ?")
        params.append(result)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.query(
        f"SELECT seq, occurred_at, actor, role, action, target, result, ip, detail "
        f"FROM audit_log{where} ORDER BY seq DESC LIMIT ?",
        [*params, max(1, min(int(limit), 500))],
    )
    return [_audit_row(r) for r in rows]


# ---------------------------------------------------------------------------
# 用户读取与序列化
# ---------------------------------------------------------------------------
def _user_row(db: Database, username: str) -> dict[str, Any] | None:
    return db.query_one("SELECT * FROM users WHERE username = ?", [normalize_username(username)])


def public_user(row: dict[str, Any]) -> dict[str, Any]:
    role = str(row.get("role") or "student")
    return {
        "username": row["username"],
        "email": row.get("email"),
        "display_name": row.get("display_name") or row["username"],
        "student_no": row.get("student_no"),
        "class_name": row.get("class_name"),
        "account": row.get("account"),
        "role": role,
        "role_label": ROLE_LABELS.get(role, role),
        "active": _bool(row.get("active")),
        "auth_source": row.get("auth_source") or "local",
        "gitea_login": row.get("gitea_login"),
        "must_change_password": _bool(row.get("must_change_password")),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "last_login_at": row.get("last_login_at"),
    }


def list_users(db: Database) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT u.*, "
        "(SELECT COUNT(*) FROM signals s WHERE s.account = u.account) AS signals, "
        "(SELECT COUNT(*) FROM grade_results g WHERE g.account = u.account) AS assessments "
        "FROM users u ORDER BY CASE u.role WHEN 'admin' THEN 0 WHEN 'teacher' THEN 1 ELSE 2 END, u.username"
    )
    items = []
    for r in rows:
        item = public_user(r)
        item["signals"] = int(r.get("signals") or 0)
        item["assessments"] = int(r.get("assessments") or 0)
        items.append(item)
    return items


def get_user(db: Database, username: str) -> dict[str, Any]:
    row = _user_row(db, username)
    if not row:
        raise NotFound(f"用户 {username} 不存在")
    return public_user(row)


def _check_username_available(db: Database, username: str) -> None:
    if _user_row(db, username):
        raise BadRequest(f"用户名 {username} 已存在")


def _account_taken(db: Database, account: str, exclude: str | None = None) -> bool:
    if exclude:
        row = db.query_one("SELECT username FROM users WHERE account = ? AND username <> ?", [account, exclude])
    else:
        row = db.query_one("SELECT username FROM users WHERE account = ?", [account])
    return bool(row)


# ---------------------------------------------------------------------------
# 用户管理（管理员调用；函数内部不做权限判定，由 HTTP 层校验）
# ---------------------------------------------------------------------------
def create_user(
    db: Database,
    username: Any,
    password: Any,
    role: Any,
    *,
    email: Any = None,
    display_name: Any = None,
    student_no: Any = None,
    class_name: Any = None,
    account: Any = None,
    auth_source: str = "local",
    gitea_login: str | None = None,
    must_change_password: bool = False,
    actor: str = "system",
    actor_role: str | None = "admin",
    ip: str | None = None,
) -> dict[str, Any]:
    name = validate_username(normalize_username(username))
    role_value = validate_role(role)
    _check_username_available(db, name)
    is_local = auth_source == "local"
    pwd_data: dict[str, Any] | None = None
    if is_local:
        pwd = validate_password(password)
        pwd_data = hash_password(pwd)
    elif auth_source != "gitea":
        raise BadRequest("auth_source 必须为 local 或 gitea")

    account_value = normalize_username(account) if account else None
    if role_value == "student":
        account_value = account_value or name
    if account_value:
        if not USERNAME_RE.match(account_value):
            raise BadRequest("关联学习账号格式无效")
        if _account_taken(db, account_value):
            raise BadRequest(f"学习账号 {account_value} 已绑定其他用户")

    now = utc_now()
    row = {
        "username": name,
        "email": str(email).strip().lower() if email else None,
        "display_name": str(display_name).strip() if display_name else name,
        "student_no": str(student_no).strip() if student_no else None,
        "class_name": normalize_class_name(class_name),
        "account": account_value,
        "role": role_value,
        "password_hash": pwd_data["hash"] if pwd_data else None,
        "password_salt": pwd_data["salt"] if pwd_data else None,
        "password_iterations": pwd_data["iterations"] if pwd_data else None,
        "active": 1,
        "auth_source": auth_source,
        "gitea_login": normalize_username(gitea_login) if gitea_login else None,
        "must_change_password": 1 if must_change_password else 0,
        "created_at": now,
        "updated_at": now,
        "last_login_at": None,
    }
    columns = list(row.keys())
    db.execute(
        f"INSERT INTO users ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
        [row[c] for c in columns],
    )
    audit(
        db,
        "user.create",
        actor=actor,
        role=actor_role,
        target=name,
        result="ok",
        ip=ip,
        detail={"role": role_value, "account": account_value, "auth_source": auth_source},
    )
    return get_user(db, name)


def _revoke_user_sessions(db: Database, username: str, keep_token_hash: str | None = None) -> int:
    if keep_token_hash:
        return db.execute(
            "DELETE FROM auth_sessions WHERE username = ? AND token_hash <> ?", [username, keep_token_hash]
        )
    return db.execute("DELETE FROM auth_sessions WHERE username = ?", [username])


def update_user(
    db: Database,
    username: str,
    patch: dict[str, Any],
    *,
    actor: str,
    actor_role: str = "admin",
    ip: str | None = None,
) -> dict[str, Any]:
    name = normalize_username(username)
    row = _user_row(db, name)
    if not row:
        raise NotFound(f"用户 {username} 不存在")
    allowed = {"email", "display_name", "student_no", "class_name", "account", "role", "active"}
    unknown = set(patch.keys()) - allowed
    if unknown:
        raise BadRequest(f"不支持修改字段：{', '.join(sorted(unknown))}")

    updates: dict[str, Any] = {}
    changes: dict[str, Any] = {}
    if "role" in patch:
        role_value = validate_role(patch["role"])
        if role_value != row["role"]:
            updates["role"] = role_value
            changes["role"] = {"from": row["role"], "to": role_value}
    if "account" in patch:
        account_value = normalize_username(patch["account"]) if patch["account"] else None
        if account_value:
            if not USERNAME_RE.match(account_value):
                raise BadRequest("关联学习账号格式无效")
            if _account_taken(db, account_value, exclude=name):
                raise BadRequest(f"学习账号 {account_value} 已绑定其他用户")
        updates["account"] = account_value
        changes["account"] = {"from": row.get("account"), "to": account_value}
    for key in ("email", "display_name", "student_no", "class_name"):
        if key in patch:
            raw = patch[key]
            if key == "class_name":
                value = normalize_class_name(raw)
            else:
                value = str(raw).strip() if raw is not None and str(raw).strip() else None
            if key == "email" and value:
                value = value.lower()
            updates[key] = value
            changes[key] = {"from": row.get(key), "to": value}
    if "active" in patch:
        value = 1 if patch["active"] else 0
        updates["active"] = value
        changes["active"] = {"from": bool(row.get("active")), "to": bool(value)}
    if not updates:
        return public_user(row)

    new_role = updates.get("role", row["role"])
    new_active = int(updates.get("active", row.get("active") or 0))
    if row.get("role") == "admin" and (new_role != "admin" or not new_active):
        other_admins = db.query_one(
            "SELECT COUNT(*) AS count FROM users WHERE role = 'admin' AND active = 1 AND username <> ?", [name]
        )
        if not other_admins or int(other_admins["count"]) == 0:
            raise BadRequest("系统至少需要保留一个启用的管理员")
    if new_role == "student" and updates.get("account", row.get("account")) is None:
        candidate = updates.get("account") or name
        if _account_taken(db, candidate, exclude=name):
            raise BadRequest(f"学习账号 {candidate} 已绑定其他用户")
        updates["account"] = candidate
        changes["account"] = {"from": row.get("account"), "to": candidate}

    updates["updated_at"] = utc_now()
    assignments = ", ".join(f"{col} = ?" for col in updates)
    db.execute(f"UPDATE users SET {assignments} WHERE username = ?", [*updates.values(), name])

    # 停用或角色变化后旧会话立即失效，避免权限滞后
    if updates.get("active") == 0 or "role" in updates:
        _revoke_user_sessions(db, name)
    audit(db, "user.update", actor=actor, role=actor_role, target=name, ip=ip, detail={"changes": changes})
    return get_user(db, name)


def admin_reset_password(
    db: Database,
    username: str,
    new_password: Any,
    *,
    actor: str,
    actor_role: str = "admin",
    ip: str | None = None,
) -> None:
    name = normalize_username(username)
    row = _user_row(db, name)
    if not row:
        raise NotFound(f"用户 {username} 不存在")
    if row.get("auth_source") != "local":
        raise BadRequest("该账号使用 Gitea 登录，请在 Gitea 中重置密码")
    pwd = validate_password(new_password)
    data = hash_password(pwd)
    db.execute(
        "UPDATE users SET password_hash = ?, password_salt = ?, password_iterations = ?, "
        "must_change_password = 1, updated_at = ? WHERE username = ?",
        [data["hash"], data["salt"], data["iterations"], utc_now(), name],
    )
    _revoke_user_sessions(db, name)
    audit(db, "user.password_reset", actor=actor, role=actor_role, target=name, ip=ip)
    audit(db, "auth.password_change", actor=name, role=row["role"], target=name, result="reset_by_admin", ip=ip)


# ---------------------------------------------------------------------------
# 会话
# ---------------------------------------------------------------------------
def create_session(
    db: Database, username: str, *, ip: str | None = None, user_agent: str | None = None
) -> dict[str, Any]:
    settings = get_settings()
    now = _now()
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    expires = now + timedelta(hours=settings.session_ttl_hours)
    now_iso = _iso(now)
    # 顺手清理过期会话，避免表无限增长
    db.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", [now_iso])
    db.execute(
        "INSERT INTO auth_sessions (token_hash, username, csrf_token, created_at, expires_at, last_seen_at, ip, user_agent) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            _sha256(token),
            username,
            csrf,
            now_iso,
            _iso(expires),
            now_iso,
            ip,
            (user_agent or "")[:240],
        ],
    )
    return {"token": token, "csrf_token": csrf, "expires_at": _iso(expires), "ttl_hours": settings.session_ttl_hours}


def resolve_session(db: Database, token: str | None) -> dict[str, Any] | None:
    """返回 {user, session}；无效/过期/用户停用返回 None，并顺手清理坏会话。"""
    if not token:
        return None
    token_hash = _sha256(token)
    session = db.query_one(
        "SELECT token_hash, username, csrf_token, created_at, expires_at, last_seen_at, ip, user_agent "
        "FROM auth_sessions WHERE token_hash = ?",
        [token_hash],
    )
    if not session:
        return None
    if str(session["expires_at"]) <= utc_now():
        db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", [token_hash])
        return None
    row = _user_row(db, session["username"])
    if not row or not _bool(row.get("active")):
        db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", [token_hash])
        return None
    # 每分钟最多刷新一次 last_seen_at，降低写入放大
    last_seen = _parse_iso(session.get("last_seen_at"))
    if not last_seen or (_now() - last_seen).total_seconds() > 60:
        db.execute("UPDATE auth_sessions SET last_seen_at = ? WHERE token_hash = ?", [utc_now(), token_hash])
    return {"user": public_user(row), "session": session, "token_hash": token_hash}


def verify_csrf(session: dict[str, Any], provided: str | None) -> bool:
    expected = str(session.get("csrf_token") or "")
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected, str(provided))


def revoke_session(db: Database, token_hash: str) -> None:
    db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", [token_hash])


def auth_payload(user: dict[str, Any], session: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "authenticated": True,
        "user": user,
        "permissions": sorted(permissions_for(user["role"])),
    }
    if session is not None:
        payload["csrf_token"] = session["csrf_token"]
        payload["expires_at"] = session["expires_at"]
    return payload


# ---------------------------------------------------------------------------
# 登录 / 登出 / 改密
# ---------------------------------------------------------------------------
def _lock_remaining(row: dict[str, Any] | None) -> int:
    if not row:
        return 0
    locked = _parse_iso(row.get("locked_until"))
    if not locked:
        return 0
    remain = (locked - _now()).total_seconds()
    return int(math.ceil(remain)) if remain > 0 else 0


def _record_login_failure(db: Database, username: str, settings: Settings) -> None:
    now = _iso(_now())
    row = db.query_one("SELECT failures FROM auth_lockouts WHERE username = ?", [username])
    failures = (int(row["failures"]) if row else 0) + 1
    locked_until = None
    if failures >= settings.login_max_failures:
        locked_until = _iso(_now() + timedelta(seconds=settings.login_lock_seconds))
        failures = 0
    if row:
        db.execute(
            "UPDATE auth_lockouts SET failures = ?, locked_until = ?, updated_at = ? WHERE username = ?",
            [failures, locked_until, now, username],
        )
    else:
        db.execute(
            "INSERT INTO auth_lockouts (username, failures, locked_until, updated_at) VALUES (?, ?, ?, ?)",
            [username, failures, locked_until, now],
        )


def _clear_login_failures(db: Database, username: str) -> None:
    db.execute("DELETE FROM auth_lockouts WHERE username = ?", [username])


def authenticate(
    db: Database,
    username: Any,
    password: Any,
    *,
    ip: str | None = None,
    user_agent: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.local_login_enabled:
        raise Unauthorized("本地口令登录已关闭，请使用 Gitea 账号登录")
    name = normalize_username(username)
    if not name or not isinstance(password, str) or not password:
        raise BadRequest("用户名与密码必填")

    lock_row = db.query_one("SELECT * FROM auth_lockouts WHERE username = ?", [name])
    remain = _lock_remaining(lock_row)
    if remain > 0:
        audit(db, "auth.login_failed", actor=name, target=name, result="locked", ip=ip, detail={"retry_after": remain})
        raise TooManyRequests(f"登录失败次数过多，请 {math.ceil(remain / 60)} 分钟后再试", retry_after=remain)

    row = _user_row(db, name)
    if not row:
        verify_password(password, None, None, None)
        audit(db, "auth.login_failed", actor=name, target=name, result="denied", ip=ip, detail={"reason": "unknown_user"})
        raise Unauthorized("用户名或密码错误")
    if row.get("auth_source") != "local" or not row.get("password_hash"):
        verify_password(password, None, None, None)
        audit(db, "auth.login_failed", actor=name, target=name, result="denied", ip=ip, detail={"reason": "not_local"})
        raise Unauthorized("该账号使用 Gitea 登录，请点击“Gitea 账号登录”")

    ok = verify_password(password, row.get("password_salt"), row.get("password_hash"), row.get("password_iterations"))
    if not ok:
        _record_login_failure(db, name, settings)
        audit(db, "auth.login_failed", actor=name, target=name, result="denied", ip=ip, detail={"reason": "bad_password"})
        raise Unauthorized("用户名或密码错误")
    if not _bool(row.get("active")):
        audit(db, "auth.login_failed", actor=name, target=name, result="denied", ip=ip, detail={"reason": "inactive"})
        raise Forbidden("账号已停用，请联系管理员")

    _clear_login_failures(db, name)
    db.execute("UPDATE users SET last_login_at = ? WHERE username = ?", [utc_now(), name])
    session = create_session(db, name, ip=ip, user_agent=user_agent)
    user = public_user(_user_row(db, name))
    audit(db, "auth.login", actor=name, role=row["role"], target=name, ip=ip, detail={"method": "password"})
    return {"user": user, "session": session}


def change_password(
    db: Database,
    username: str,
    current_password: Any,
    new_password: Any,
    *,
    keep_token_hash: str | None = None,
    ip: str | None = None,
) -> None:
    row = _user_row(db, username)
    if not row:
        raise Unauthorized("会话无效")
    if row.get("auth_source") != "local":
        raise BadRequest("该账号使用 Gitea 登录，请在 Gitea 中修改密码")
    if not verify_password(str(current_password or ""), row.get("password_salt"), row.get("password_hash"), row.get("password_iterations")):
        audit(db, "auth.password_change", actor=username, role=row["role"], target=username, result="denied", ip=ip, detail={"reason": "bad_current"})
        raise Unauthorized("当前密码不正确")
    pwd = validate_password(new_password)
    if pwd == str(current_password or ""):
        raise BadRequest("新密码不能与当前密码相同")
    data = hash_password(pwd)
    db.execute(
        "UPDATE users SET password_hash = ?, password_salt = ?, password_iterations = ?, "
        "must_change_password = 0, updated_at = ? WHERE username = ?",
        [data["hash"], data["salt"], data["iterations"], utc_now(), username],
    )
    revoked = _revoke_user_sessions(db, username, keep_token_hash=keep_token_hash)
    audit(db, "auth.password_change", actor=username, role=row["role"], target=username, ip=ip, detail={"revoked_sessions": revoked})


# ---------------------------------------------------------------------------
# Gitea OAuth2 单点登录
# ---------------------------------------------------------------------------
def oauth_configured(settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    return bool(s.gitea_base_url and s.gitea_oauth_client_id and s.gitea_oauth_client_secret)


def _safe_next(next_path: str | None) -> str:
    value = str(next_path or "").strip()
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/portal/"


def start_gitea_oauth(db: Database, redirect_uri: str, next_path: str | None = None) -> str:
    settings = get_settings()
    if not oauth_configured(settings):
        raise BadRequest("未配置 Gitea OAuth2 单点登录")
    now = _now()
    state = secrets.token_urlsafe(24)
    db.execute("DELETE FROM oauth_states WHERE expires_at <= ?", [utc_now()])
    db.execute(
        "INSERT INTO oauth_states (state_hash, created_at, expires_at, next_path) VALUES (?, ?, ?, ?)",
        [_sha256(state), _iso(now), _iso(now + timedelta(minutes=10)), _safe_next(next_path)],
    )
    query = urllib.parse.urlencode(
        {
            "client_id": settings.gitea_oauth_client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state,
        }
    )
    return f"{settings.gitea_base_url.rstrip('/')}/login/oauth/authorize?{query}"


def _oauth_post_form(url: str, form: dict[str, str]) -> dict[str, Any]:
    data = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        raise Unauthorized(f"Gitea 授权码交换失败（HTTP {exc.code}）") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise BadRequest("无法连接 Gitea 认证服务") from exc


def _oauth_fetch_user(url: str, access_token: str) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "Authorization": f"token {access_token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        raise Unauthorized("获取 Gitea 用户信息失败") from exc


def complete_gitea_oauth(
    db: Database,
    code: str | None,
    state: str | None,
    redirect_uri: str,
    *,
    ip: str | None = None,
    user_agent: str | None = None,
) -> tuple[dict[str, Any], str]:
    """完成 OAuth 回调，返回 (登录结果, 跳转地址)。"""
    settings = get_settings()
    if not oauth_configured(settings):
        raise BadRequest("未配置 Gitea OAuth2 单点登录")
    if not code or not state:
        raise BadRequest("缺少 code 或 state")
    state_hash = _sha256(state)
    row = db.query_one("SELECT state_hash, expires_at, next_path FROM oauth_states WHERE state_hash = ?", [state_hash])
    if not row:
        raise BadRequest("OAuth state 无效或已使用")
    db.execute("DELETE FROM oauth_states WHERE state_hash = ?", [state_hash])
    if str(row["expires_at"]) <= utc_now():
        raise BadRequest("OAuth state 已过期，请重新登录")

    token_data = _oauth_post_form(
        f"{settings.gitea_base_url.rstrip('/')}/login/oauth/access_token",
        {
            "client_id": settings.gitea_oauth_client_id,
            "client_secret": settings.gitea_oauth_client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        },
    )
    access_token = str(token_data.get("access_token") or "")
    if not access_token:
        audit(db, "auth.oauth_login", target="gitea", result="denied", ip=ip, detail={"reason": "no_access_token"})
        raise Unauthorized("Gitea 未返回有效的访问令牌")
    info = _oauth_fetch_user(f"{settings.gitea_base_url.rstrip('/')}/api/v1/user", access_token)
    login = normalize_username(info.get("login"))
    if not login:
        raise Unauthorized("Gitea 用户信息缺少登录名")

    user_row = db.query_one(
        "SELECT * FROM users WHERE gitea_login = ? OR username = ? ORDER BY CASE WHEN gitea_login = ? THEN 0 ELSE 1 END LIMIT 1",
        [login, login, login],
    )
    if not user_row:
        identity = db.query_one(
            "SELECT email, account, student_no, display_name FROM identities WHERE account = ? LIMIT 1", [login]
        )
        if not identity:
            audit(db, "auth.oauth_login", actor=login, target=login, result="denied", ip=ip, detail={"reason": "unmapped"})
            raise Forbidden("该 Gitea 账号未映射到平台用户，请联系管理员开通")
        try:
            created = create_user(
                db,
                login,
                None,
                "student",
                email=identity.get("email") or info.get("email"),
                display_name=identity.get("display_name") or info.get("full_name") or login,
                student_no=identity.get("student_no"),
                account=identity.get("account") or login,
                auth_source="gitea",
                gitea_login=login,
                actor="system",
                actor_role="system",
                ip=ip,
            )
        except BadRequest:
            # 并发首次登录：再查一次
            user_row = _user_row(db, login)
            if not user_row:
                raise
        else:
            user_row = _user_row(db, created["username"])
    if not user_row:
        raise Forbidden("该 Gitea 账号未映射到平台用户")
    if not _bool(user_row.get("active")):
        audit(db, "auth.oauth_login", actor=user_row["username"], role=user_row["role"], target=user_row["username"], result="denied", ip=ip, detail={"reason": "inactive"})
        raise Forbidden("账号已停用，请联系管理员")

    session = create_session(db, user_row["username"], ip=ip, user_agent=user_agent)
    db.execute("UPDATE users SET last_login_at = ?, gitea_login = COALESCE(gitea_login, ?) WHERE username = ?", [utc_now(), login, user_row["username"]])
    audit(db, "auth.oauth_login", actor=user_row["username"], role=user_row["role"], target=user_row["username"], ip=ip, detail={"method": "gitea", "gitea_login": login})
    user = public_user(_user_row(db, user_row["username"]))
    return {"user": user, "session": session}, _safe_next(row.get("next_path"))
