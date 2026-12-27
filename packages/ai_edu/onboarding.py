"""管理员实名账号开通：一次完成 identities、门户用户和可选 Gitea 账号。"""

from __future__ import annotations

import os
import re
import secrets
from typing import Any

from .auth import (
    audit,
    hash_password,
    normalize_class_name,
    normalize_username,
    validate_password,
    validate_role,
    validate_username,
)
from .db import Database
from .events import utc_now
from .service import BadRequest

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def onboarding_gitea_enabled() -> bool:
    return bool(
        os.environ.get("GITEA_BASE_URL", "").strip()
        and os.environ.get("GITEA_ADMIN_TOKEN", "").strip()
    )


def generate_initial_password() -> str:
    """生成满足门户口令策略的随机初始密码。"""
    return "Aa1!" + secrets.token_urlsafe(9)


def _row_dict(row: Any) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def provision_real_account(
    db: Database,
    payload: dict[str, Any],
    adapter: Any,
    *,
    actor: str,
    actor_role: str = "admin",
    ip: str | None = None,
    provision_gitea: bool = True,
) -> dict[str, Any]:
    """事务内写实名映射与门户账号，事务外创建 Gitea 账号并返回一次性初始密码。"""
    username = validate_username(normalize_username(payload.get("username")))
    role = validate_role(payload.get("role") or "student")
    email = str(payload.get("email") or "").strip().lower()
    display_name = str(payload.get("display_name") or "").strip()
    student_no = str(payload.get("student_no") or "").strip()
    class_name = normalize_class_name(payload.get("class_name")) if role == "student" else None
    if not email or not EMAIL_RE.match(email):
        raise BadRequest("实名邮箱格式无效")
    if not display_name:
        raise BadRequest("显示姓名必填")
    if role == "student" and not student_no:
        raise BadRequest("学生账号必须填写学号")

    supplied_password = payload.get("initial_password")
    initial_password = validate_password(supplied_password) if supplied_password else generate_initial_password()
    pwd_data = hash_password(initial_password)
    now = utc_now()
    identity_created = False
    portal_created = False
    portal_password_updated = False
    identity_completed = False

    with db.connect() as conn:
        user_row = _row_dict(
            conn.execute("SELECT * FROM users WHERE username = ?", [username]).fetchone()
        )
        email_identity = _row_dict(
            conn.execute("SELECT * FROM identities WHERE LOWER(email) = ?", [email]).fetchone()
        )
        account_identity = _row_dict(
            conn.execute("SELECT * FROM identities WHERE account = ? LIMIT 1", [username]).fetchone()
        )
        identity_row = email_identity or account_identity
        if email_identity and account_identity and email_identity["email"].lower() != account_identity["email"].lower():
            raise BadRequest("实名邮箱与学习账号分别绑定了不同身份")
        if identity_row:
            if str(identity_row.get("email") or "").lower() != email or identity_row.get("account") != username:
                raise BadRequest("实名邮箱或学习账号已被其他身份绑定")
            existing_no = str(identity_row.get("student_no") or "").strip()
            if student_no and existing_no and existing_no != student_no:
                raise BadRequest("该学习账号已绑定其他学号")
            if student_no and not existing_no:
                conn.execute("UPDATE identities SET student_no = ? WHERE email = ?", [student_no, identity_row["email"]])
                identity_completed = True
        else:
            if student_no:
                student_conflict = conn.execute(
                    "SELECT email FROM identities WHERE student_no = ? LIMIT 1", [student_no]
                ).fetchone()
                if student_conflict:
                    raise BadRequest("该学号已绑定其他实名身份")
            conn.execute(
                "INSERT INTO identities (email, account, student_no, display_name) VALUES (?, ?, ?, ?)",
                [email, username, student_no or None, display_name],
            )
            identity_created = True

        if user_row:
            if str(user_row.get("role") or "") != role:
                raise BadRequest("同名门户账号已存在，但角色不一致")
            if str(user_row.get("email") or "").lower() != email:
                raise BadRequest("同名门户账号已存在，但邮箱不一致")
            if str(user_row.get("account") or "") != username:
                raise BadRequest("同名门户账号已存在，但关联学习账号不一致")
            portal_password = ""
            if supplied_password:
                if user_row.get("auth_source") != "local":
                    raise BadRequest("统一认证账号不能在门户重置初始密码")
                conn.execute("DELETE FROM auth_sessions WHERE username = ?", [username])
                conn.execute(
                    "UPDATE users SET password_hash = ?, password_salt = ?, password_iterations = ?, "
                    "display_name = ?, student_no = ?, class_name = ?, must_change_password = 1, "
                    "updated_at = ? WHERE username = ?",
                    [
                        pwd_data["hash"],
                        pwd_data["salt"],
                        pwd_data["iterations"],
                        display_name,
                        student_no or user_row.get("student_no"),
                        class_name or user_row.get("class_name"),
                        now,
                        username,
                    ],
                )
                portal_password = initial_password
                portal_password_updated = True
            elif class_name and class_name != user_row.get("class_name"):
                conn.execute(
                    "UPDATE users SET class_name = ?, updated_at = ? WHERE username = ?",
                    [class_name, now, username],
                )
        else:
            conn.execute(
                "INSERT INTO users "
                "(username, email, display_name, student_no, class_name, account, role, password_hash, password_salt, "
                "password_iterations, active, auth_source, gitea_login, must_change_password, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'local', NULL, 1, ?, ?)",
                [
                    username,
                    email,
                    display_name,
                    student_no or None,
                    class_name,
                    username,
                    role,
                    pwd_data["hash"],
                    pwd_data["salt"],
                    pwd_data["iterations"],
                    now,
                    now,
                ],
            )
            portal_created = True
            portal_password = initial_password

    gitea_result = {"status": "skipped", "message": "未请求创建 Gitea 账号"}
    if provision_gitea:
        try:
            gitea_result = adapter.provision_account(
                username,
                email,
                display_name,
                portal_password,
            )
        except Exception as exc:  # noqa: BLE001
            gitea_result = {"status": "failed", "message": f"Gitea 开户失败：{type(exc).__name__}"}

    audit(
        db,
        "user.onboard",
        actor=actor,
        role=actor_role,
        target=username,
        result="ok",
        ip=ip,
        detail={
            "role": role,
            "identity_created": identity_created,
            "identity_completed": identity_completed,
            "portal_created": portal_created,
            "portal_password_updated": portal_password_updated,
            "gitea_status": gitea_result.get("status"),
        },
    )
    return {
        "ok": True,
        "username": username,
        "email": email,
        "display_name": display_name,
        "student_no": student_no or None,
        "class_name": class_name,
        "role": role,
        "identity_status": "created" if identity_created else ("updated" if identity_completed else "existing"),
        "portal_status": "created" if portal_created else "existing",
        "gitea": gitea_result,
        "portal_password_updated": portal_password_updated,
        "initial_password": initial_password if portal_created or portal_password_updated else None,
        "must_change_password": True if portal_created or portal_password_updated else None,
    }
