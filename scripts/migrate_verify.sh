#!/usr/bin/env bash
# 真实 PostgreSQL 迁移与跨库重放校验：
#   把 data/ai_edu.db（SQLite 基线）迁移到临时 PostgreSQL 库 ai_edu_migcheck，
#   再比较「临时 PG 库」与「SQLite 基线」按事件流重新派生的信号摘要，必须一致。
#   全程只操作临时库，不改动线上 ai_edu 库；结束后自动 DROP 临时库。
#
# 前提：Compose 全栈已启动（ai-edu 容器与 postgres 可用）、data/ai_edu.db 存在。
# 用法：bash scripts/migrate_verify.sh
# 产物：reports/generated/migration-verify-<UTC>.json
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
DC=(docker compose -f deploy/compose/docker-compose.yml)

[[ -f data/ai_edu.db ]] || { echo "缺少 SQLite 基线 data/ai_edu.db" >&2; exit 1; }

OUT="reports/generated/migration-verify-$(date -u +%Y%m%dT%H%M%SZ).json"
mkdir -p reports/generated
chmod 644 data/ai_edu.db

echo "[migrate-verify] 1/3 将 SQLite 基线写入 ai-edu 容器 /tmp/ai_edu.db"
# ai-edu 容器启用了 read_only 根文件系统，docker cp 会报 "container rootfs is marked read-only"；
# 容器内 /tmp 是可写 tmpfs，改用 stdin 流式写入，不依赖根文件系统可写。
"${DC[@]}" exec -T ai-edu python -c 'import pathlib, sys; pathlib.Path("/tmp/ai_edu.db").write_bytes(sys.stdin.buffer.read())' < data/ai_edu.db

echo "[migrate-verify] 2/3 在临时 PG 库 ai_edu_migcheck 上执行迁移并比对派生摘要"
"${DC[@]}" exec -T ai-edu python - <<'PY' | tee "$OUT"
import json
import os
from urllib.parse import urlsplit, urlunsplit

import psycopg

from packages.ai_edu.db import Database
from packages.ai_edu.replay import digest_from_events

base = os.environ["AI_EDU_DB_URL"]
tmp_db = "ai_edu_migcheck"


def swap_db(url: str, name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "/" + name, parts.query, parts.fragment))


admin_dsn = swap_db(base, "postgres")
target_dsn = swap_db(base, tmp_db)
with psycopg.connect(admin_dsn, autocommit=True) as conn:
    conn.execute(f"DROP DATABASE IF EXISTS {tmp_db} (FORCE)")
    conn.execute(f"CREATE DATABASE {tmp_db}")

try:
    target = Database(target_dsn)
    target.init_schema()
    src = Database("sqlite:///tmp/ai_edu.db")

    for row in src.query("SELECT * FROM events ORDER BY seq"):
        row.pop("seq", None)
        target.insert_ignore("events", row, ["idempotency_key"])
    for row in src.query("SELECT * FROM identities"):
        target.insert_ignore("identities", row, ["email"])
    for row in src.query("SELECT * FROM exam_questions"):
        target.insert_ignore("exam_questions", row, ["question_id"])

    left = digest_from_events(target)
    right = digest_from_events(src)
    report = {
        "mode": "migration-compare",
        "target": "postgresql://…/" + tmp_db,
        "baseline": "sqlite:///data/ai_edu.db",
        "primary": left,
        "baseline_digest": right,
        "ok": left["digest"] == right["digest"],
    }
finally:
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {tmp_db} (FORCE)")

print(json.dumps(report, ensure_ascii=False, indent=2))
raise SystemExit(0 if report["ok"] else 1)
PY

# 清理容器 /tmp 下的临时基线（tmpfs，容器重启也会自动消失）
"${DC[@]}" exec -T ai-edu python -c 'import pathlib; [p.unlink(missing_ok=True) for p in pathlib.Path("/tmp").glob("ai_edu.db*")]' || true

echo "[migrate-verify] 3/3 完成，结果已保存: ${OUT}"
