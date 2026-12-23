#!/usr/bin/env bash
# 数据库每日自动备份：pg_dump 自定义格式 + 校验 + 可选 age 加密 + 异地复制 + 清理 + 指标
# 建议 crontab：15 2 * * * /opt/ai-edu/deploy/backup/backup.sh >> /var/log/ai-edu-backup.log 2>&1
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deploy/backup/common.sh
source "${SCRIPT_DIR}/common.sh"

BACKUP_DIR="${BACKUP_DIR:-/var/backups/ai-edu}"
RETAIN_DAYS="${RETAIN_DAYS:-14}"
METRICS_DIR="${METRICS_DIR:-/var/lib/ai-edu-backup}"
ENCRYPTION_MODE="$(backup_encryption_mode)"
if [[ "$ENCRYPTION_MODE" == "age" ]]; then
  backup_require_age_recipient
fi

# 优先从 DATABASE_URL 解析连接参数
if [[ -n "${DATABASE_URL:-}" && -z "${PGHOST:-}" ]]; then
  proto_removed="${DATABASE_URL#*://}"
  creds="${proto_removed%%@*}"
  hostpart="${proto_removed#*@}"
  export PGHOST="${hostpart%%[:/]*}"
  rest="${hostpart#*:}"
  export PGPORT="${rest%%/*}"
  export PGDATABASE="${rest#*/}"
  export PGUSER="${creds%%:*}"
  export PGPASSWORD="${creds#*:}"
fi
: "${PGHOST:?需要设置 PGHOST 或 DATABASE_URL}"
: "${PGDATABASE:=ai_edu}"
: "${PGUSER:=ai_edu}"

export PGPASSWORD="${PGPASSWORD:-}"
mkdir -p "$BACKUP_DIR" "$METRICS_DIR"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
if [[ "$ENCRYPTION_MODE" == "age" ]]; then
  FILE="$BACKUP_DIR/ai_edu_${STAMP}.dump.age"
else
  FILE="$BACKUP_DIR/ai_edu_${STAMP}.dump"
fi
GITEA_FILE=""
START_TS=$(date +%s)
TEMP_PATHS=()

cleanup() {
  local path
  for path in ${TEMP_PATHS[@]+"${TEMP_PATHS[@]}"}; do
    backup_remove_file "$path"
  done
}
trap cleanup EXIT

publish_backup() {
  local source_file="$1"
  local destination="$2"
  if [[ "$ENCRYPTION_MODE" == "none" ]]; then
    mv "$source_file" "$destination"
    return
  fi
  local encrypted_tmp="${destination}.tmp.$$"
  TEMP_PATHS+=("$encrypted_tmp")
  age --recipient "$BACKUP_AGE_RECIPIENT" --output "$encrypted_tmp" "$source_file"
  [[ -s "$encrypted_tmp" ]] || {
    echo "age 输出为空，终止备份" >&2
    exit 1
  }
  chmod 600 "$encrypted_tmp"
  mv "$encrypted_tmp" "$destination"
}

write_checksum() {
  local path="$1"
  local dir base
  dir="$(dirname "$path")"
  base="$(basename "$path")"
  # 只记录 basename，异地取回后放到任意目录仍可执行 sha256sum -c。
  (cd "$dir" && sha256sum "$base" > "${base}.sha256")
}

echo "[backup] $(date -u +%FT%TZ) start dump -> $FILE (encryption=${ENCRYPTION_MODE})"
PLAIN_FILE="$(mktemp "${BACKUP_DIR}/.ai_edu_${STAMP}.XXXXXX")"
TEMP_PATHS+=("$PLAIN_FILE")
pg_dump -Fc --no-owner --no-privileges -f "$PLAIN_FILE"

# 先在明文归档上确认 pg_restore 可读，再加密和原子发布。
pg_restore --list "$PLAIN_FILE" > /dev/null
publish_backup "$PLAIN_FILE" "$FILE"
write_checksum "$FILE"
CHECKSUM="$(cut -d' ' -f1 "${FILE}.sha256")"

# 独立 Gitea 数据库（新部署启用分库时设置 GITEA_DATABASE_URL；旧同库部署留空即可）
GITEA_SIZE_BYTES=0
if [[ -n "${GITEA_DATABASE_URL:-}" ]]; then
  gitea_proto="${GITEA_DATABASE_URL#*://}"
  gitea_creds="${gitea_proto%%@*}"
  gitea_hostpart="${gitea_proto#*@}"
  gitea_host="${gitea_hostpart%%[:/]*}"
  gitea_rest="${gitea_hostpart#*:}"
  gitea_port="${gitea_rest%%/*}"
  gitea_name="${gitea_rest#*/}"
  gitea_user="${gitea_creds%%:*}"
  gitea_password="${gitea_creds#*:}"
  if [[ "$ENCRYPTION_MODE" == "age" ]]; then
    GITEA_FILE="$BACKUP_DIR/gitea_${STAMP}.dump.age"
  else
    GITEA_FILE="$BACKUP_DIR/gitea_${STAMP}.dump"
  fi
  GITEA_PLAIN_FILE="$(mktemp "${BACKUP_DIR}/.gitea_${STAMP}.XXXXXX")"
  TEMP_PATHS+=("$GITEA_PLAIN_FILE")
  echo "[backup] dump isolated Gitea database -> $GITEA_FILE"
  env PGHOST="$gitea_host" PGPORT="$gitea_port" PGDATABASE="$gitea_name" PGUSER="$gitea_user" \
    PGPASSWORD="$gitea_password" pg_dump -Fc --no-owner --no-privileges -f "$GITEA_PLAIN_FILE"
  pg_restore --list "$GITEA_PLAIN_FILE" > /dev/null
  publish_backup "$GITEA_PLAIN_FILE" "$GITEA_FILE"
  write_checksum "$GITEA_FILE"
  GITEA_SIZE_BYTES=$(wc -c < "$GITEA_FILE")
fi

# 异地保存一份（rclone 远端，例如 BACKUP_RCLONE_REMOTE=oss:ai-edu-backups）
if [[ -n "${BACKUP_RCLONE_REMOTE:-}" ]]; then
  echo "[backup] copying to offsite remote ${BACKUP_RCLONE_REMOTE}"
  rclone copy "$FILE" "${BACKUP_RCLONE_REMOTE}/ai-edu/backups/"
  rclone copy "${FILE}.sha256" "${BACKUP_RCLONE_REMOTE}/ai-edu/backups/"
  if [[ -n "$GITEA_FILE" ]]; then
    rclone copy "$GITEA_FILE" "${BACKUP_RCLONE_REMOTE}/ai-edu/backups/"
    rclone copy "${GITEA_FILE}.sha256" "${BACKUP_RCLONE_REMOTE}/ai-edu/backups/"
  fi
fi

# 保留策略
find "$BACKUP_DIR" -maxdepth 1 -name 'ai_edu_*.dump*' -mtime +"$RETAIN_DAYS" -delete
find "$BACKUP_DIR" -maxdepth 1 -name 'gitea_*.dump*' -mtime +"$RETAIN_DAYS" -delete

END_TS=$(date +%s)
DURATION=$((END_TS - START_TS))
SIZE_BYTES=$(wc -c < "$FILE")

# 输出 Prometheus textfile 指标（由 node-exporter textfile collector 采集，供 BackupStale 告警使用）
TMP_METRIC="$(mktemp "${METRICS_DIR}/.backup.prom.XXXXXX")"
cat > "$TMP_METRIC" <<EOF
# HELP backup_last_success_timestamp_seconds 最近一次备份成功的时间戳
# TYPE backup_last_success_timestamp_seconds gauge
backup_last_success_timestamp_seconds ${END_TS}
# HELP backup_duration_seconds 备份耗时（秒）
# TYPE backup_duration_seconds gauge
backup_duration_seconds ${DURATION}
# HELP backup_size_bytes 最新备份文件大小
# TYPE backup_size_bytes gauge
backup_size_bytes ${SIZE_BYTES}
backup_gitea_size_bytes ${GITEA_SIZE_BYTES}
# HELP backup_encrypted 最新备份是否启用 age 加密（1=是，0=否）
# TYPE backup_encrypted gauge
backup_encrypted $([[ "$ENCRYPTION_MODE" == "age" ]] && echo 1 || echo 0)
EOF
mv "$TMP_METRIC" "${METRICS_DIR}/ai-edu-backup.prom"
# mktemp 默认 600，node-exporter 以 nobody 运行需可读，否则 textfile 采集报 permission denied
chmod 644 "${METRICS_DIR}/ai-edu-backup.prom"

echo "[backup] ok file=$FILE sha256=$CHECKSUM size=${SIZE_BYTES}B gitea_size=${GITEA_SIZE_BYTES}B encrypted=$([[ "$ENCRYPTION_MODE" == "age" ]] && echo true || echo false) duration=${DURATION}s"
