"""双后端数据库访问层：SQLite（开发/测试）与 PostgreSQL（生产）。

同一套 SQL 通过 ``?`` 占位符书写，连接 PostgreSQL 时自动转换为 ``%s``。
只做参数化查询，禁止拼接字符串。
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterable

from .config import get_settings

SQLITE_DDL = [
    """
    CREATE TABLE IF NOT EXISTS events (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id TEXT NOT NULL UNIQUE,
        idempotency_key TEXT NOT NULL UNIQUE,
        event_type TEXT NOT NULL,
        source TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        ingested_at TEXT NOT NULL,
        actor_email TEXT,
        payload TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS identities (
        email TEXT PRIMARY KEY,
        account TEXT NOT NULL,
        student_no TEXT,
        display_name TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS signals (
        signal_id TEXT PRIMARY KEY,
        signal_type TEXT NOT NULL,
        account TEXT NOT NULL,
        repo TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        source_event_id TEXT NOT NULL,
        payload TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS identity_skips (
        skip_id TEXT PRIMARY KEY,
        event_id TEXT NOT NULL,
        email TEXT NOT NULL,
        reason TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS grade_results (
        assessment_id TEXT PRIMARY KEY,
        account TEXT,
        assignment TEXT,
        repo TEXT,
        commit_sha TEXT,
        verdict TEXT NOT NULL,
        auto_verdict TEXT,
        review_verdict TEXT,
        review_note TEXT,
        reviewed_by TEXT,
        reviewed_at TEXT,
        reasons TEXT NOT NULL,
        detail TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS assessment_jobs (
        assessment_id TEXT PRIMARY KEY,
        payload TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 3,
        available_at TEXT NOT NULL,
        locked_at TEXT,
        last_error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS assignments (
        assignment_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        repo_name TEXT NOT NULL,
        language TEXT NOT NULL DEFAULT 'python',
        due_at TEXT NOT NULL,
        published INTEGER NOT NULL DEFAULT 1,
        audience_type TEXT NOT NULL DEFAULT 'all',
        class_name TEXT,
        created_by TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS assignment_targets (
        assignment_id TEXT NOT NULL,
        account TEXT NOT NULL,
        PRIMARY KEY (assignment_id, account)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS exam_questions (
        question_id TEXT PRIMARY KEY,
        exam_id TEXT NOT NULL,
        prompt TEXT NOT NULL,
        answer_key TEXT NOT NULL,
        points INTEGER NOT NULL,
        question_type TEXT NOT NULL DEFAULT 'text',
        options TEXT NOT NULL DEFAULT '[]'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS exam_submissions (
        submission_id TEXT PRIMARY KEY,
        exam_id TEXT NOT NULL,
        student_no TEXT NOT NULL,
        answers TEXT NOT NULL,
        score INTEGER NOT NULL,
        submitted_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS exams (
        exam_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        start_at TEXT NOT NULL,
        end_at TEXT NOT NULL,
        duration_minutes INTEGER NOT NULL DEFAULT 30,
        attempts_allowed INTEGER NOT NULL DEFAULT 1,
        result_policy TEXT NOT NULL DEFAULT 'immediate',
        shuffle_questions INTEGER NOT NULL DEFAULT 0,
        published INTEGER NOT NULL DEFAULT 1,
        audience_type TEXT NOT NULL DEFAULT 'all',
        class_name TEXT,
        results_released_at TEXT,
        pass_percent INTEGER NOT NULL DEFAULT 60,
        score_policy TEXT NOT NULL DEFAULT 'latest',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS exam_targets (
        exam_id TEXT NOT NULL,
        account TEXT NOT NULL,
        PRIMARY KEY (exam_id, account)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS exam_attempts (
        attempt_id TEXT PRIMARY KEY,
        exam_id TEXT NOT NULL,
        username TEXT NOT NULL,
        student_no TEXT NOT NULL,
        attempt_no INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'in_progress',
        question_order TEXT NOT NULL,
        answers TEXT NOT NULL DEFAULT '{}',
        started_at TEXT NOT NULL,
        deadline_at TEXT NOT NULL,
        last_saved_at TEXT,
        submitted_at TEXT,
        submit_reason TEXT,
        score INTEGER,
        max_score INTEGER,
        results TEXT,
        revision INTEGER NOT NULL DEFAULT 0,
        is_practice INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (exam_id, username, attempt_no)
    )
    """,
    # ---- 认证与授权（RBAC） ----
    """
    CREATE TABLE IF NOT EXISTS users (
        username TEXT PRIMARY KEY,
        email TEXT,
        display_name TEXT,
        student_no TEXT,
        class_name TEXT,
        account TEXT,
        role TEXT NOT NULL DEFAULT 'student',
        password_hash TEXT,
        password_salt TEXT,
        password_iterations INTEGER,
        active INTEGER NOT NULL DEFAULT 1,
        auth_source TEXT NOT NULL DEFAULT 'local',
        gitea_login TEXT,
        must_change_password INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        last_login_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS auth_sessions (
        token_hash TEXT PRIMARY KEY,
        username TEXT NOT NULL,
        csrf_token TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        last_seen_at TEXT,
        ip TEXT,
        user_agent TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS auth_lockouts (
        username TEXT PRIMARY KEY,
        failures INTEGER NOT NULL DEFAULT 0,
        locked_until TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS oauth_states (
        state_hash TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        next_path TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_log (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        occurred_at TEXT NOT NULL,
        actor TEXT,
        role TEXT,
        action TEXT NOT NULL,
        target TEXT,
        result TEXT NOT NULL,
        ip TEXT,
        detail TEXT
    )
    """,
]

COMMON_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_events_type_occurred ON events(event_type, occurred_at)",
    "CREATE INDEX IF NOT EXISTS idx_events_actor_email ON events(actor_email)",
    "CREATE INDEX IF NOT EXISTS idx_signals_account_occurred ON signals(account, occurred_at)",
    "CREATE INDEX IF NOT EXISTS idx_signals_type_occurred ON signals(signal_type, occurred_at)",
    "CREATE INDEX IF NOT EXISTS idx_identity_skips_event ON identity_skips(event_id)",
    "CREATE INDEX IF NOT EXISTS idx_grade_results_account_created ON grade_results(account, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_exam_submissions_exam_student ON exam_submissions(exam_id, student_no)",
    "CREATE INDEX IF NOT EXISTS idx_exam_attempts_user_status ON exam_attempts(exam_id, username, status)",
    "CREATE INDEX IF NOT EXISTS idx_assessment_jobs_claim ON assessment_jobs(status, available_at, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_assignments_due ON assignments(published, due_at)",
    "CREATE INDEX IF NOT EXISTS idx_assignment_targets_account ON assignment_targets(account)",
    "CREATE INDEX IF NOT EXISTS idx_exam_targets_account ON exam_targets(account)",
]

POSTGRES_DDL = [
    d.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY") for d in SQLITE_DDL
]

# 审计日志只追加：应用层只有 INSERT，数据库层再用触发器拦截 UPDATE/DELETE/TRUNCATE（等保 4.3.2 / R6）
SQLITE_AUDIT_GUARDS = [
    """
    CREATE TRIGGER IF NOT EXISTS audit_log_no_update
    BEFORE UPDATE ON audit_log
    BEGIN
        SELECT RAISE(ABORT, 'audit_log is append-only');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS audit_log_no_delete
    BEFORE DELETE ON audit_log
    BEGIN
        SELECT RAISE(ABORT, 'audit_log is append-only');
    END
    """,
]

SQLITE_EVENT_GUARDS = [
    """
    CREATE TRIGGER IF NOT EXISTS events_no_update
    BEFORE UPDATE ON events
    BEGIN
        SELECT RAISE(ABORT, 'events is append-only');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS events_no_delete
    BEFORE DELETE ON events
    BEGIN
        SELECT RAISE(ABORT, 'events is append-only');
    END
    """,
]

POSTGRES_AUDIT_GUARDS = [
    """
    CREATE OR REPLACE FUNCTION audit_log_append_only() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'audit_log is append-only';
    END;
    $$ LANGUAGE plpgsql
    """,
    "DROP TRIGGER IF EXISTS audit_log_no_update_delete ON audit_log",
    """
    CREATE TRIGGER audit_log_no_update_delete
    BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_append_only()
    """,
    "DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log",
    """
    CREATE TRIGGER audit_log_no_truncate
    BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only()
    """,
]

POSTGRES_EVENT_GUARDS = [
    """
    CREATE OR REPLACE FUNCTION events_append_only() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'events is append-only';
    END;
    $$ LANGUAGE plpgsql
    """,
    "DROP TRIGGER IF EXISTS events_no_update_delete ON events",
    """
    CREATE TRIGGER events_no_update_delete
    BEFORE UPDATE OR DELETE ON events
    FOR EACH ROW EXECUTE FUNCTION events_append_only()
    """,
    "DROP TRIGGER IF EXISTS events_no_truncate ON events",
    """
    CREATE TRIGGER events_no_truncate
    BEFORE TRUNCATE ON events
    FOR EACH STATEMENT EXECUTE FUNCTION events_append_only()
    """,
]


class _ConnectionProxy:
    """连接代理：让所有直接 ``conn.execute`` 的 SQL 也统一经过占位符翻译。

    PostgreSQL 的 psycopg 只认 ``%s``；若调用方绕过 ``Database.execute`` 直接使用
    ``with db.connect() as conn: conn.execute(sql, params)``，不翻译会报
    ``the query has 0 placeholders but N parameters were passed``。
    """

    def __init__(self, conn: Any, translate):
        self._conn = conn
        self._translate = translate

    def execute(self, sql: str, params: Iterable[Any] = ()):
        return self._conn.execute(self._translate(sql), params)

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]):
        # psycopg3 的 executemany 在 cursor 上，SQLite 连接也兼容 cursor().executemany。
        cursor = self._conn.cursor()
        cursor.executemany(self._translate(sql), seq)
        return cursor

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)


class Database:
    """线程安全的轻量数据库封装：每次操作获取独立连接。"""

    def __init__(self, url: str | None = None):
        self.url = url or get_settings().db_url
        self.backend = "postgres" if self.url.startswith(("postgres://", "postgresql://")) else "sqlite"
        if self.backend == "sqlite":
            raw = self.url.split("://", 1)[1] if "://" in self.url else self.url
            if raw.endswith(":memory:"):
                self.path = ":memory:"
            else:
                # 兼容 sqlite:///C:/x.db（Windows 盘符）、sqlite:///./x.db（相对）、sqlite:////abs/x.db
                if raw.startswith("/") and ((len(raw) >= 3 and raw[2] == ":") or raw.startswith("/.")):
                    raw = raw[1:]
                self.path = raw
                directory = os.path.dirname(os.path.abspath(self.path))
                os.makedirs(directory, exist_ok=True)

    # -- 连接管理 -----------------------------------------------------------
    def _translate(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.backend == "postgres" else sql

    def _wrap(self, conn: Any) -> _ConnectionProxy:
        return _ConnectionProxy(conn, self._translate)

    @contextmanager
    def connect(self):
        if self.backend == "sqlite":
            conn = sqlite3.connect(self.path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA busy_timeout=30000")
                yield self._wrap(conn)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        else:
            try:
                import psycopg  # type: ignore
                from psycopg.rows import dict_row  # type: ignore
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError("连接 PostgreSQL 需要安装 psycopg[binary]") from exc
            conn = psycopg.connect(self.url, row_factory=dict_row)
            try:
                yield self._wrap(conn)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    # -- 初始化 -------------------------------------------------------------
    def init_schema(self) -> None:
        is_postgres = self.backend == "postgres"
        ddl = (
            POSTGRES_DDL + POSTGRES_AUDIT_GUARDS + POSTGRES_EVENT_GUARDS
            if is_postgres
            else SQLITE_DDL + SQLITE_AUDIT_GUARDS + SQLITE_EVENT_GUARDS
        )
        with self.connect() as conn:
            for stmt in ddl:
                conn.execute(stmt)
            if is_postgres:
                existing = {
                    row["column_name"]
                    for row in conn.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = ?",
                        ["exam_questions"],
                    ).fetchall()
                }
            else:
                existing = {row["name"] for row in conn.execute("PRAGMA table_info(exam_questions)").fetchall()}
            for column, definition in (
                ("question_type", "TEXT NOT NULL DEFAULT 'text'"),
                ("options", "TEXT NOT NULL DEFAULT '[]'"),
            ):
                if column not in existing:
                    conn.execute(f"ALTER TABLE exam_questions ADD COLUMN {column} {definition}")
            if is_postgres:
                user_columns = {
                    row["column_name"]
                    for row in conn.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = ?",
                        ["users"],
                    ).fetchall()
                }
            else:
                user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "must_change_password" not in user_columns:
                conn.execute("ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0")
            if "class_name" not in user_columns:
                conn.execute("ALTER TABLE users ADD COLUMN class_name TEXT")
            if is_postgres:
                assignment_columns = {
                    row["column_name"]
                    for row in conn.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = ?",
                        ["assignments"],
                    ).fetchall()
                }
            else:
                assignment_columns = {
                    row["name"] for row in conn.execute("PRAGMA table_info(assignments)").fetchall()
                }
            if "audience_type" not in assignment_columns:
                conn.execute("ALTER TABLE assignments ADD COLUMN audience_type TEXT NOT NULL DEFAULT 'all'")
            if "class_name" not in assignment_columns:
                conn.execute("ALTER TABLE assignments ADD COLUMN class_name TEXT")
            if is_postgres:
                exam_columns = {
                    row["column_name"]
                    for row in conn.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = ?",
                        ["exams"],
                    ).fetchall()
                }
                attempt_columns = {
                    row["column_name"]
                    for row in conn.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = ?",
                        ["exam_attempts"],
                    ).fetchall()
                }
            else:
                exam_columns = {row["name"] for row in conn.execute("PRAGMA table_info(exams)").fetchall()}
                attempt_columns = {
                    row["name"] for row in conn.execute("PRAGMA table_info(exam_attempts)").fetchall()
                }
            if "audience_type" not in exam_columns:
                conn.execute("ALTER TABLE exams ADD COLUMN audience_type TEXT NOT NULL DEFAULT 'all'")
            if "class_name" not in exam_columns:
                conn.execute("ALTER TABLE exams ADD COLUMN class_name TEXT")
            if "results_released_at" not in exam_columns:
                conn.execute("ALTER TABLE exams ADD COLUMN results_released_at TEXT")
            if "pass_percent" not in exam_columns:
                conn.execute("ALTER TABLE exams ADD COLUMN pass_percent INTEGER NOT NULL DEFAULT 60")
            if "score_policy" not in exam_columns:
                conn.execute("ALTER TABLE exams ADD COLUMN score_policy TEXT NOT NULL DEFAULT 'latest'")
            if is_postgres:
                grade_columns = {
                    row["column_name"]
                    for row in conn.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = ?",
                        ["grade_results"],
                    ).fetchall()
                }
            else:
                grade_columns = {
                    row["name"] for row in conn.execute("PRAGMA table_info(grade_results)").fetchall()
                }
            if "auto_verdict" not in grade_columns:
                conn.execute("ALTER TABLE grade_results ADD COLUMN auto_verdict TEXT")
                conn.execute("UPDATE grade_results SET auto_verdict = verdict")
            for column in ("review_verdict", "review_note", "reviewed_by", "reviewed_at"):
                if column not in grade_columns:
                    conn.execute(f"ALTER TABLE grade_results ADD COLUMN {column} TEXT")
            if "revision" not in attempt_columns:
                conn.execute("ALTER TABLE exam_attempts ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
            if "is_practice" not in attempt_columns:
                conn.execute("ALTER TABLE exam_attempts ADD COLUMN is_practice INTEGER NOT NULL DEFAULT 0")
                conn.execute(
                    "UPDATE exam_attempts SET is_practice = 1 WHERE username IN ("
                    "SELECT username FROM users WHERE role <> 'student'"
                    ")"
                )
            # 老版本作业没有独立对象名单，升级时按当时全体在读学生补齐，保持原统计口径。
            conn.execute(
                "INSERT INTO assignment_targets (assignment_id, account) "
                "SELECT a.assignment_id, u.account FROM assignments a "
                "JOIN users u ON u.role = 'student' AND u.active = 1 "
                "AND u.account IS NOT NULL AND u.account <> '' "
                "WHERE NOT EXISTS ("
                "SELECT 1 FROM assignment_targets t WHERE t.assignment_id = a.assignment_id"
                ")"
            )
            conn.execute(
                "INSERT INTO exam_targets (exam_id, account) "
                "SELECT e.exam_id, u.account FROM exams e "
                "JOIN users u ON u.role = 'student' AND u.active = 1 "
                "AND u.account IS NOT NULL AND u.account <> '' "
                "WHERE NOT EXISTS (SELECT 1 FROM exam_targets t WHERE t.exam_id = e.exam_id)"
            )
            for stmt in COMMON_INDEXES:
                conn.execute(stmt)

    # -- 便捷方法 -----------------------------------------------------------
    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self.connect() as conn:
            cur = conn.execute(self._translate(sql), tuple(params))
            return cur.rowcount

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> int:
        with self.connect() as conn:
            cur = conn.executemany(self._translate(sql), [tuple(p) for p in seq])
            return cur.rowcount

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self.connect() as conn:
            cur = conn.execute(self._translate(sql), tuple(params))
            rows = cur.fetchall()
            if self.backend == "sqlite":
                return [dict(r) for r in rows]
            return [dict(r) for r in rows]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def insert_ignore(self, table: str, data: dict[str, Any], conflict_cols: Iterable[str]) -> bool:
        """INSERT ... ON CONFLICT DO NOTHING，两种数据库通用。返回是否真的写入。"""
        cols = list(data.keys())
        placeholders = ", ".join("?" for _ in cols)
        conflict = ", ".join(conflict_cols)
        sql = (
            f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders}) "
            f"ON CONFLICT ({conflict}) DO NOTHING"
        )
        return self.execute(sql, [data[c] for c in cols]) > 0
