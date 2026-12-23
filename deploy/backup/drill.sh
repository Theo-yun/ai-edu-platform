#!/usr/bin/env bash
# 恢复演练：从最新备份恢复到临时库 → 校验关键表行数 → 输出 RTO/RPO 报告 → 清理临时库
# 用法：deploy/backup/drill.sh [--file xxx.dump[.age]] [--report-dir reports/generated]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
# shellcheck source=deploy/backup/common.sh
source "${SCRIPT_DIR}/common.sh"
REPORT_DIR="${ROOT_DIR}/reports/generated"
FILE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --file) FILE="$2"; shift 2 ;;
    --report-dir) REPORT_DIR="$2"; shift 2 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done
mkdir -p "$REPORT_DIR"

BACKUP_DIR="${BACKUP_DIR:-/var/backups/ai-edu}"
if [[ -z "$FILE" ]]; then
  FILE="$(ls -1t "${BACKUP_DIR}"/ai_edu_*.dump "${BACKUP_DIR}"/ai_edu_*.dump.age 2>/dev/null | head -n1 || true)"
fi
[[ -n "$FILE" && -f "$FILE" ]] || { echo "找不到备份文件，请先运行 backup.sh" >&2; exit 1; }

# 与恢复脚本一致，先验证异地取回的归档校验和。
if [[ -f "${FILE}.sha256" ]]; then
  (cd "$(dirname "$FILE")" && sha256sum -c "$(basename "${FILE}.sha256")")
fi

PGHOST="${PGHOST:?需要 PGHOST}"
PGPORT="${PGPORT:-5432}"
PGUSER="${PGUSER:-ai_edu}"
export PGHOST PGPORT PGUSER
export PGPASSWORD="${PGPASSWORD:-}"

STAMP="$(date -u +%Y%m%d%H%M%S)"
DRILL_DB="ai_edu_drill_${STAMP}"
DRILL_TEMP=""
cleanup() {
  [[ -n "$DRILL_TEMP" ]] && backup_remove_file "$DRILL_TEMP"
}
trap cleanup EXIT

RESTORE_FILE="$FILE"
ENCRYPTED=false
if backup_is_encrypted "$FILE"; then
  ENCRYPTED=true
  DRILL_TEMP="$(mktemp "${TMPDIR:-/tmp}/ai-edu-drill.XXXXXX")"
  echo "[drill] decrypting age archive to temporary file"
  backup_decrypt_to "$FILE" "$DRILL_TEMP"
  [[ -s "$DRILL_TEMP" ]] || {
    echo "解密结果为空，终止演练" >&2
    exit 1
  }
  RESTORE_FILE="$DRILL_TEMP"
fi

START_TS=$(date +%s)
psql -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE \"${DRILL_DB}\" OWNER \"${PGUSER}\";"
pg_restore -d "$DRILL_DB" --no-owner --no-privileges --exit-on-error "$RESTORE_FILE"
END_TS=$(date +%s)
RTO=$((END_TS - START_TS))

# 源库（若存在）与演练库行数比对
source_events="null"; source_signals="null"; source_identities="null"
if psql -d "${SOURCE_DB:-ai_edu}" -At -c "SELECT 1" >/dev/null 2>&1; then
  source_events="$(psql -d "${SOURCE_DB:-ai_edu}" -At -c 'SELECT count(*) FROM events;')"
  source_signals="$(psql -d "${SOURCE_DB:-ai_edu}" -At -c 'SELECT count(*) FROM signals;')"
  source_identities="$(psql -d "${SOURCE_DB:-ai_edu}" -At -c 'SELECT count(*) FROM identities;')"
fi

dr_events="$(psql -d "$DRILL_DB" -At -c 'SELECT count(*) FROM events;')"
dr_signals="$(psql -d "$DRILL_DB" -At -c 'SELECT count(*) FROM signals;')"
dr_identities="$(psql -d "$DRILL_DB" -At -c 'SELECT count(*) FROM identities;')"

# RPO：备份文件时间到当前时间的间隔（秒）
FILE_TS=$(date -r "$FILE" +%s 2>/dev/null || stat -c %Y "$FILE")
NOW_TS=$(date +%s)
RPO=$((NOW_TS - FILE_TS))

# 一致性校验：演练库内跑一次派生重放验证（若本机有 Python 环境）
# 主机 python3 未安装 psycopg 时，回退到 ai-edu 容器内执行（镜像已带 psycopg 且与 postgres 同网络）
REPLAY_OK="skipped"
REPLAY_BACKEND="none"
if command -v python3 >/dev/null 2>&1 && [[ -f "${ROOT_DIR}/packages/ai_edu/replay.py" ]]; then
  set +e
  DRILL_URL="postgresql://${PGUSER}:${PGPASSWORD}@${PGHOST}:${PGPORT}/${DRILL_DB}"
  rc=2
  if python3 -c "import psycopg" >/dev/null 2>&1; then
    (cd "$ROOT_DIR" && PYTHONPATH=. python3 -m packages.ai_edu.replay --db "$DRILL_URL" >/dev/null 2>&1)
    rc=$?
    REPLAY_BACKEND="host"
  elif command -v docker >/dev/null 2>&1 && [[ -f "${ROOT_DIR}/deploy/compose/docker-compose.yml" ]]; then
    # 容器内访问宿主机 127.0.0.1 指向容器自身，需改用 Compose 网络内的服务名 postgres
    DRILL_URL_CONTAINER="postgresql://${PGUSER}:${PGPASSWORD}@postgres:5432/${DRILL_DB}"
    docker compose -f "${ROOT_DIR}/deploy/compose/docker-compose.yml" exec -T ai-edu \
      python -m packages.ai_edu.replay --db "$DRILL_URL_CONTAINER" >/dev/null 2>&1
    rc=$?
    REPLAY_BACKEND="container:ai-edu"
  fi
  if [[ $rc -eq 0 ]]; then
    REPLAY_OK="true"
  elif [[ $rc -eq 1 ]]; then
    REPLAY_OK="false"
  else
    REPLAY_OK="skipped"
  fi
  set -e
fi

psql -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS \"${DRILL_DB}\";"

REPORT_FILE="${REPORT_DIR}/restore-drill-${STAMP}.json"
cat > "$REPORT_FILE" <<EOF
{
  "timestamp_utc": "${STAMP}",
  "backup_file": "${FILE}",
  "encrypted": ${ENCRYPTED},
  "measurement": {"rto_seconds": ${RTO}, "rpo_seconds": ${RPO}},
  "targets": {"rto_seconds": 1800, "rpo_seconds": 86400},
  "meets_target": $([[ "$RTO" -le 1800 ]] && echo true || echo false),
  "row_counts": {
    "events": {"source": ${source_events}, "restored": ${dr_events}},
    "signals": {"source": ${source_signals}, "restored": ${dr_signals}},
    "identities": {"source": ${source_identities}, "restored": ${dr_identities}}
  },
  "rows_match": $([[ "$source_events" == "null" || ( "$source_events" == "$dr_events" && "$source_signals" == "$dr_signals" && "$source_identities" == "$dr_identities" ) ]] && echo true || echo false),
  "replay_consistent": "${REPLAY_OK}",
  "replay_backend": "${REPLAY_BACKEND}"
}
EOF

cat "$REPORT_FILE"
