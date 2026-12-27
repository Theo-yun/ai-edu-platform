"""初始化门户登录用户（管理员 / 教师 / 学生）并绑定实名学习账号。

用法：
  python scripts/seed_users.py --admin-password "$AI_EDU_ADMIN_PASSWORD" \
      --teacher-password "$AI_EDU_TEACHER_PASSWORD" --student-password "$AI_EDU_DEMO_PASSWORD"
未提供的口令将随机生成并仅在本次输出中打印一次（请立即记录）；加 --reset 可重置已存在用户的口令。

说明：
  - 所有口令只写入 PBKDF2-HMAC-SHA256 摘要与随机盐，不保存明文；
  - 学生账号从 identities 表同步（账号名、邮箱、学号、姓名），角色固定为 student；
  - 重复执行幂等：已存在的用户跳过（除非 --reset），不会重复写入。
"""

from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.ai_edu import auth  # noqa: E402
from packages.ai_edu.db import Database  # noqa: E402


def _generate_password() -> str:
    return "Aa1!" + secrets.token_urlsafe(9)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="初始化门户用户与角色（RBAC）")
    parser.add_argument("--db", default=None, help="数据库 URL（默认读取 AI_EDU_DB_URL 或本地 SQLite）")
    parser.add_argument("--admin-username", default="admin", help="管理员用户名（默认 admin）")
    parser.add_argument("--admin-password", default="", help="管理员口令（未提供则随机生成）")
    parser.add_argument("--admin-email", default="admin@stu.edu.cn", help="管理员邮箱")
    parser.add_argument("--teacher-username", default="teacher", help="教师用户名（默认 teacher）")
    parser.add_argument("--teacher-password", default="", help="教师口令（未提供则随机生成）")
    parser.add_argument("--teacher-email", default="teacher@stu.edu.cn", help="教师邮箱")
    parser.add_argument("--student-password", default="", help="学生统一初始口令（未提供则随机生成）")
    parser.add_argument("--student-class", default="2301班", help="同步学生账号时使用的班级名称（默认 2301班）")
    parser.add_argument("--reset", action="store_true", help="重置已存在用户的口令（会使其所有会话失效）")
    parser.add_argument("--skip-students", action="store_true", help="只建管理员与教师，不同步学生账号")
    return parser.parse_args(argv)


def _reset_password(db: Database, username: str, password: str) -> None:
    data = auth.hash_password(password)
    db.execute(
        "UPDATE users SET password_hash = ?, password_salt = ?, password_iterations = ?, updated_at = ? WHERE username = ?",
        [data["hash"], data["salt"], data["iterations"], auth.utc_now(), username],
    )
    db.execute("DELETE FROM auth_sessions WHERE username = ?", [username])


def _ensure_user(
    db: Database,
    username: str,
    password: str,
    role: str,
    *,
    email: str | None = None,
    display_name: str | None = None,
    student_no: str | None = None,
    class_name: str | None = None,
    account: str | None = None,
    reset: bool,
) -> str:
    existing = db.query_one("SELECT username, role, auth_source FROM users WHERE username = ?", [username])
    if existing:
        if reset and existing.get("auth_source") == "local":
            _reset_password(db, username, password)
            return "已存在，口令已重置"
        return "已存在，跳过"
    auth.create_user(
        db,
        username,
        password,
        role,
        email=email,
        display_name=display_name,
        student_no=student_no,
        class_name=class_name,
        account=account,
        actor="bootstrap",
        actor_role="system",
    )
    return "已创建"


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    db = Database(args.db)
    db.init_schema()

    generated: list[tuple[str, str]] = []
    admin_password = args.admin_password or _generate_password()
    if not args.admin_password:
        generated.append((args.admin_username, admin_password))
    teacher_password = args.teacher_password or _generate_password()
    if not args.teacher_password:
        generated.append((args.teacher_username, teacher_password))
    student_password = args.student_password or _generate_password()
    generated_students = False
    if not args.student_password and not args.skip_students:
        generated_students = True

    summary: list[tuple[str, str, str, str]] = []

    def _check_policy(label: str, pwd: str) -> None:
        try:
            auth.validate_password(pwd)
        except Exception as exc:  # noqa: BLE001
            raise SystemExit(f"{label}口令不符合策略：{exc}") from exc

    _check_policy("管理员", admin_password)
    _check_policy("教师", teacher_password)
    status = _ensure_user(
        db,
        args.admin_username,
        admin_password,
        "admin",
        email=args.admin_email,
        display_name="系统管理员",
        reset=args.reset,
    )
    summary.append((args.admin_username, "admin", status, "—"))
    status = _ensure_user(
        db,
        args.teacher_username,
        teacher_password,
        "teacher",
        email=args.teacher_email,
        display_name="任课教师",
        reset=args.reset,
    )
    summary.append((args.teacher_username, "teacher", status, "—"))

    if not args.skip_students:
        _check_policy("学生初始", student_password)
        identities = db.query("SELECT account, email, student_no, display_name FROM identities ORDER BY account")
        if not identities:
            print("[warn] identities 为空，未同步学生账号；请先执行 python scripts/seed_demo.py")
        for row in identities:
            account = row["account"]
            status = _ensure_user(
                db,
                account,
                student_password,
                "student",
                email=row.get("email"),
                display_name=row.get("display_name") or account,
                student_no=row.get("student_no"),
                class_name=args.student_class,
                account=account,
                reset=args.reset,
            )
            summary.append((account, "student", status, account))

    print(f"数据库：{db.backend} {db.url if db.backend == 'sqlite' else ''}".rstrip())
    print(f"{'用户名':<12} {'角色':<8} {'状态':<18} 关联学习账号")
    for username, role, status, account in summary:
        print(f"{username:<12} {role:<8} {status:<18} {account}")

    if generated or generated_students:
        print("\n以下为本次随机生成的初始口令（仅显示一次，请妥善保存）：")
        for username, pwd in generated:
            print(f"  {username:<12} {pwd}")
        if generated_students:
            print(f"  {'<学生统一>':<12} {student_password}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
