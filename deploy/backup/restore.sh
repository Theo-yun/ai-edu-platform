#!/usr/bin/env bash
# 从备份文件恢复 PostgreSQL 数据库并校验；输出恢复耗时（RTO 实测）
# 用法：restore.sh --file /var/backups/ai-edu/ai_edu_xxx.dump[.age] [--target-db ai_edu_restore]
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deploy/backup/common.sh
source "${SCRIPT_DIR}/common.sh"

FILE=""
TARGET_DB=""
SOURCE_DB="${PGDATABASE:-ai_edu}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --file) FILE="$2"; shift 2 ;;
    --target-db) TARGET_DB="$2"; shift 2 ;;
    --source-db) SOURCE_DB="$2"; shift 2 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$FILE" ]]; then
  FILE="$(ls -1t "${BACKUP_DIR:-/var/backups/ai-edu}"/ai_edu_*.dump \
    "${BACKUP_DIR:-/var/backups/ai-edu}"/ai_edu_*.dump.age 2>/dev/null | head -n1 || true)"
fi
[[ -n "$FILE" && -f "$FILE" ]] || { echo "找不到备份文件" >&2; exit 1; }

# 校验 sha256
if [[ -f "${FILE}.sha256" ]]; then
  (cd "$(dirname "$FILE")" && sha256sum -c "$(basename "${FILE}.sha256")")
fi

STAMP="$(date -u +%Y%m%d%H%M%S)"
TARGET_DB="${TARGET_DB:-ai_edu_restore_${STAMP}}"
[[ "$TARGET_DB" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || {
  echo "目标数据库名仅允许字母、数字与下划线，且不能以数字开头" >&2
  exit 1
}
export PGHOST="${PGHOST:?需要 PGHOST}" PGPORT="${PGPORT:-5432}" PGUSER="${PGUSER:-ai_edu}" PGPASSWORD="${PGPASSWORD:-}"

RESTORE_TEMP=""
cleanup() {
  [[ -n "$RESTORE_TEMP" ]] && backup_remove_file "$RESTORE_TEMP"
}
trap cleanup EXIT

RESTORE_FILE="$FILE"
if backup_is_encrypted "$FILE"; then
  RESTORE_TEMP="$(mktemp "${TMPDIR:-/tmp}/ai-edu-restore.XXXXXX")"
  echo "[restore] decrypting age archive to temporary file"
  backup_decrypt_to "$FILE" "$RESTORE_TEMP"
  [[ -s "$RESTORE_TEMP" ]] || {
    echo "解密结果为空，终止恢复" >&2
    exit 1
  }
  RESTORE_FILE="$RESTORE_TEMP"
fi

START_TS=$(date +%s)
echo "[restore] $(date -u +%FT%TZ) restoring $FILE -> database $TARGET_DB"
psql -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS \"${TARGET_DB}\";"
psql -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE \"${TARGET_DB}\" OWNER \"${PGUSER}\";"
pg_restore -d "$TARGET_DB" --no-owner --no-privileges --exit-on-error "$RESTORE_FILE"
END_TS=$(date +%s)
RTO=$((END_TS - START_TS))

EVENTS=$(psql -d "$TARGET_DB" -At -c "SELECT count(*) FROM events;")
SIGNALS=$(psql -d "$TARGET_DB" -At -c "SELECT count(*) FROM signals;")
IDENTITIES=$(psql -d "$TARGET_DB" -At -c "SELECT count(*) FROM identities;")

echo "[restore] done target_db=$TARGET_DB rto_seconds=$RTO events=$EVENTS signals=$SIGNALS identities=$IDENTITIES"
echo "RESTORE_RTO_SECONDS=$RTO"
echo "RESTORE_TARGET_DB=$TARGET_DB"
