#!/usr/bin/env bash
# 数据库每日自动备份：pg_dump 自定义格式 + 校验 + 可选的异地复制(rclone) + 清理过期备份 + 输出备份指标
# 建议 crontab：15 2 * * * /opt/ai-edu/deploy/backup/backup.sh >> /var/log/ai-edu-backup.log 2>&1
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/var/backups/ai-edu}"
RETAIN_DAYS="${RETAIN_DAYS:-14}"
METRICS_DIR="${METRICS_DIR:-/var/lib/ai-edu-backup}"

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
FILE="$BACKUP_DIR/ai_edu_${STAMP}.dump"
GITEA_FILE=""
START_TS=$(date +%s)

echo "[backup] $(date -u +%FT%TZ) start dump -> $FILE"
pg_dump -Fc --no-owner --no-privileges -f "$FILE"

# 完整性校验：能列出归档目录才算可用
pg_restore --list "$FILE" > /dev/null
sha256sum "$FILE" > "${FILE}.sha256"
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
  GITEA_FILE="$BACKUP_DIR/gitea_${STAMP}.dump"
  echo "[backup] dump isolated Gitea database -> $GITEA_FILE"
  env PGHOST="$gitea_host" PGPORT="$gitea_port" PGDATABASE="$gitea_name" PGUSER="$gitea_user" \
    PGPASSWORD="$gitea_password" pg_dump -Fc --no-owner --no-privileges -f "$GITEA_FILE"
  pg_restore --list "$GITEA_FILE" > /dev/null
  sha256sum "$GITEA_FILE" > "${GITEA_FILE}.sha256"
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
EOF
mv "$TMP_METRIC" "${METRICS_DIR}/ai-edu-backup.prom"
# mktemp 默认 600，node-exporter 以 nobody 运行需可读，否则 textfile 采集报 permission denied
chmod 644 "${METRICS_DIR}/ai-edu-backup.prom"

echo "[backup] ok file=$FILE sha256=$CHECKSUM size=${SIZE_BYTES}B gitea_size=${GITEA_SIZE_BYTES}B duration=${DURATION}s"
