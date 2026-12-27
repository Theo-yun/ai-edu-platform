"""角色与权限矩阵（RBAC 的唯一事实来源）。

角色：
  - student 学生：仅可访问本人学习数据（信号/事件/测评/仓库/账号）与在线考试；
  - teacher 教师：可查看全班数据、写入/重跑测评结论、查看运维摘要；
  - admin   管理员：全部权限，含用户管理、审计日志与系统运维。

权限在 HTTP 层强制校验（服务端），前端仅依据 ``permissions`` 控制显示；
角色与权限的映射集中在本模块，便于审计与测试。
"""

from __future__ import annotations

from typing import Iterable

ROLE_LABELS: dict[str, str] = {
    "student": "学生",
    "teacher": "教师",
    "admin": "管理员",
}

PERMISSION_CATALOG: dict[str, str] = {
    "overview.read": "查看平台/个人总览",
    "signals.read": "查看学习信号（学生仅本人）",
    "events.read": "查看事件流（学生仅本人）",
    "repos.read": "查看仓库与 CI（学生仅参与仓库）",
    "assessments.read": "查看测评记录（学生仅本人）",
    "assessments.write": "写入/重跑测评结论",
    "assignments.read": "查看本人或班级作业",
    "assignments.manage": "创建、派发和管理作业",
    "exams.read": "查看考试题目",
    "exams.submit": "提交答卷",
    "exams.manage": "发布考试与管理题目、查看成绩",
    "accounts.read.self": "查看本人学习账号",
    "accounts.read.all": "查看全部学习账号",
    "ops.read": "查看运维与监控摘要",
    "users.manage": "管理用户、角色与密码",
    "audit.read": "查看安全审计日志",
}

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "student": frozenset(
        {
            "overview.read",
            "signals.read",
            "events.read",
            "repos.read",
            "assessments.read",
            "assignments.read",
            "exams.read",
            "exams.submit",
            "accounts.read.self",
        }
    ),
    "teacher": frozenset(
        {
            "overview.read",
            "signals.read",
            "events.read",
            "repos.read",
            "assessments.read",
            "assessments.write",
            "assignments.read",
            "assignments.manage",
            "exams.read",
            "exams.submit",
            "exams.manage",
            "accounts.read.self",
            "accounts.read.all",
            "ops.read",
        }
    ),
    "admin": frozenset(PERMISSION_CATALOG.keys()),
}


class Unauthorized(Exception):
    """未登录或会话失效（HTTP 401）。"""


class Forbidden(Exception):
    """已登录但无权限（HTTP 403）。"""


class TooManyRequests(Exception):
    """登录失败次数过多被暂时锁定（HTTP 429）。"""

    def __init__(self, message: str, retry_after: int = 600):
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))


def permissions_for(role: str) -> frozenset[str]:
    return ROLE_PERMISSIONS.get(role, frozenset())


def has_permission(role: str, permission: str) -> bool:
    return permission in permissions_for(role)


def has_any(role: str, permissions: Iterable[str]) -> bool:
    owned = permissions_for(role)
    return any(p in owned for p in permissions)


def require_any(role: str, permissions: Iterable[str], message: str = "无权执行此操作") -> None:
    if not has_any(role, permissions):
        raise Forbidden(message)
