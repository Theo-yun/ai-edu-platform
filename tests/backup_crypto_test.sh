#!/usr/bin/env bash
# 备份脚本回归：用可控 stub 验证 age 加密、校验和移植、恢复、演练与失败清理。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
WORK_DIR="$(mktemp -d)"
cleanup() {
  rm -rf "$WORK_DIR"
}
trap cleanup EXIT

STUB_DIR="${WORK_DIR}/bin"
mkdir -p "$STUB_DIR"

cat > "${STUB_DIR}/pg_dump" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
out=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -f) out="$2"; shift 2 ;;
    *) shift ;;
  esac
done
[[ -n "$out" ]] || exit 2
if [[ "${FAKE_PG_DUMP_FAIL:-0}" == "1" ]]; then
  echo "simulated pg_dump failure" >&2
  exit 1
fi
printf 'FAKE-PG-DUMP:%s\n' "${PGDATABASE:-unknown}" > "$out"
EOF

cat > "${STUB_DIR}/pg_restore" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == "--list" ]]; then
  [[ -s "${2:-}" ]] || exit 1
  echo "fake archive listing"
  exit 0
fi
target=""
file=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -d) target="$2"; shift 2 ;;
    --no-owner|--no-privileges|--exit-on-error) shift ;;
    *) file="$1"; shift ;;
  esac
done
[[ -n "$target" && -s "$file" ]] || exit 1
content="$(cat "$file")"
[[ "$content" == FAKE-PG-DUMP:* ]] || exit 1
printf '%s -> %s\n' "$target" "$content" >> "${FAKE_PG_RESTORE_LOG:?}"
EOF

cat > "${STUB_DIR}/psql" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
query=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -c) query="$2"; shift 2 ;;
    *) shift ;;
  esac
done
case "$query" in
  *"SELECT count(*) FROM events;"*) echo 3 ;;
  *"SELECT count(*) FROM signals;"*) echo 2 ;;
  *"SELECT count(*) FROM identities;"*) echo 1 ;;
  *"SELECT 1"*) exit 0 ;;
  *) exit 0 ;;
esac
EOF

cat > "${STUB_DIR}/age" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
decrypt=0
recipient=""
identity=""
output=""
input=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -d|--decrypt) decrypt=1; shift ;;
    -r|--recipient) recipient="$2"; shift 2 ;;
    -i|--identity) identity="$2"; shift 2 ;;
    -o|--output) output="$2"; shift 2 ;;
    *) input="$1"; shift ;;
  esac
done
[[ -n "$output" && -s "$input" ]] || exit 2
if [[ "$decrypt" == "0" ]]; then
  [[ -n "$recipient" ]] || exit 2
  {
    printf 'FAKEAGE-V1\n'
    base64 -w0 "$input"
    printf '\n'
  } > "$output"
else
  [[ -n "$identity" && -r "$identity" ]] || exit 2
  [[ "$(sed -n '1p' "$input")" == "FAKEAGE-V1" ]] || exit 2
  sed -n '2p' "$input" | base64 -d > "$output"
fi
EOF

cat > "${STUB_DIR}/python3" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == "-c" && "${2:-}" == "import psycopg" ]]; then
  exit 2
fi
exec /usr/bin/python3 "$@"
EOF

cat > "${STUB_DIR}/docker" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == "ps" ]]; then
  echo "fake-ai-edu-container"
  exit 0
fi
if [[ "${1:-}" == "exec" ]]; then
  for argument in "$@"; do
    if [[ "$argument" == "-T" ]]; then
      echo "docker exec does not accept Compose's -T option" >&2
      exit 125
    fi
  done
  case "${FAKE_DOCKER_MODE:-error}" in
    success)
      printf '%s\n' '{"mode":"replay","ok":true}'
      exit 0
      ;;
    inconsistent)
      printf '%s\n' '{"mode":"replay","ok":false}'
      exit 1
      ;;
    invalid_output)
      echo "not-json"
      exit 1
      ;;
    *)
      echo "simulated docker exec failure" >&2
      exit 2
      ;;
  esac
fi
exit 2
EOF
chmod +x "${STUB_DIR}/pg_dump" "${STUB_DIR}/pg_restore" "${STUB_DIR}/psql" \
  "${STUB_DIR}/age" "${STUB_DIR}/python3" "${STUB_DIR}/docker"

IDENTITY_FILE="${WORK_DIR}/age-identity.txt"
printf 'AGE-SECRET-KEY-TEST-ONLY\n' > "$IDENTITY_FILE"
chmod 600 "$IDENTITY_FILE"
TMP_ROOT="${WORK_DIR}/tmp"
mkdir -p "$TMP_ROOT"
BASE_PATH="${STUB_DIR}:${PATH}"

BACKUP_DIR="${WORK_DIR}/backup-encrypted"
METRICS_DIR="${WORK_DIR}/metrics-encrypted"
env PATH="$BASE_PATH" \
  DATABASE_URL="postgresql://ai_edu:test@127.0.0.1:5432/ai_edu" \
  GITEA_DATABASE_URL="postgresql://gitea:test@127.0.0.1:5432/gitea" \
  BACKUP_DIR="$BACKUP_DIR" \
  METRICS_DIR="$METRICS_DIR" \
  BACKUP_ENCRYPTION=age \
  BACKUP_AGE_RECIPIENT="age1testrecipient" \
  bash "${ROOT_DIR}/deploy/backup/backup.sh" > "${WORK_DIR}/backup.log"

AI_ARCHIVE="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'ai_edu_*.dump.age' -print -quit)"
GITEA_ARCHIVE="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'gitea_*.dump.age' -print -quit)"
[[ -n "$AI_ARCHIVE" && -n "$GITEA_ARCHIVE" ]]
[[ -f "${AI_ARCHIVE}.sha256" && -f "${GITEA_ARCHIVE}.sha256" ]]
[[ -z "$(find "$BACKUP_DIR" -maxdepth 1 -type f -name '*.dump' -print -quit)" ]]
! grep -q 'FAKE-PG-DUMP' "$AI_ARCHIVE"
grep -q '  ai_edu_.*\.dump\.age$' "${AI_ARCHIVE}.sha256"
grep -q '^backup_encrypted 1$' "${METRICS_DIR}/ai-edu-backup.prom"

OFFSITE_DIR="${WORK_DIR}/offsite"
mkdir -p "$OFFSITE_DIR"
cp "$AI_ARCHIVE" "${AI_ARCHIVE}.sha256" "$OFFSITE_DIR/"
(cd "$OFFSITE_DIR" && sha256sum -c "$(basename "${AI_ARCHIVE}.sha256")")

RESTORE_LOG="${WORK_DIR}/restore.log"
env PATH="$BASE_PATH" \
  BACKUP_DIR="$OFFSITE_DIR" \
  BACKUP_AGE_IDENTITY_FILE="$IDENTITY_FILE" \
  PGHOST=127.0.0.1 PGUSER=ai_edu PGPASSWORD=test \
  TMPDIR="$TMP_ROOT" \
  FAKE_PG_RESTORE_LOG="$RESTORE_LOG" \
  bash "${ROOT_DIR}/deploy/backup/restore.sh" --target-db restore_test > "${WORK_DIR}/restore.out"
grep -q 'RESTORE_TARGET_DB=restore_test' "${WORK_DIR}/restore.out"
grep -q '^restore_test -> FAKE-PG-DUMP:ai_edu$' "$RESTORE_LOG"
[[ -z "$(find "$TMP_ROOT" -type f -print -quit)" ]]

REPORT_DIR="${WORK_DIR}/reports"
env PATH="$BASE_PATH" \
  BACKUP_DIR="$OFFSITE_DIR" \
  BACKUP_AGE_IDENTITY_FILE="$IDENTITY_FILE" \
  PGHOST=127.0.0.1 PGUSER=ai_edu PGPASSWORD=test \
  TMPDIR="$TMP_ROOT" \
  FAKE_PG_RESTORE_LOG="$RESTORE_LOG" \
  bash "${ROOT_DIR}/deploy/backup/drill.sh" --report-dir "$REPORT_DIR" > "${WORK_DIR}/drill.out"
REPORT_FILE="$(find "$REPORT_DIR" -maxdepth 1 -type f -name 'restore-drill-*.json' ! -name '*-replay.stdout.json' -print -quit)"
[[ -n "$REPORT_FILE" ]]
grep -q '"encrypted": true' "$REPORT_FILE"
grep -q '"rows_match": true' "$REPORT_FILE"
grep -q '"replay_consistent": "skipped"' "$REPORT_FILE"
grep -q '"replay_exit_code": 2' "$REPORT_FILE"
grep -q '"replay_error": "exit_code_2"' "$REPORT_FILE"
[[ -z "$(find "$TMP_ROOT" -type f -print -quit)" ]]

# 容器内重放成功、真实不一致、异常输出三种状态不能混写。
REPORT_DIR_OK="${WORK_DIR}/reports-ok"
env PATH="$BASE_PATH" \
  BACKUP_DIR="$OFFSITE_DIR" \
  BACKUP_AGE_IDENTITY_FILE="$IDENTITY_FILE" \
  PGHOST=127.0.0.1 PGUSER=ai_edu PGPASSWORD=test \
  TMPDIR="$TMP_ROOT" FAKE_PG_RESTORE_LOG="$RESTORE_LOG" FAKE_DOCKER_MODE=success \
  bash "${ROOT_DIR}/deploy/backup/drill.sh" --report-dir "$REPORT_DIR_OK" > "${WORK_DIR}/drill-ok.out"
REPORT_OK="$(find "$REPORT_DIR_OK" -maxdepth 1 -type f -name 'restore-drill-*.json' ! -name '*-replay.stdout.json' -print -quit)"
grep -q '"replay_consistent": "true"' "$REPORT_OK"
grep -q '"replay_exit_code": 0' "$REPORT_OK"
grep -q '"replay_error": null' "$REPORT_OK"
grep -q '"ok":true' "$(find "$REPORT_DIR_OK" -maxdepth 1 -type f -name '*-replay.stdout.json' -print -quit)"

REPORT_DIR_BAD="${WORK_DIR}/reports-bad"
env PATH="$BASE_PATH" \
  BACKUP_DIR="$OFFSITE_DIR" \
  BACKUP_AGE_IDENTITY_FILE="$IDENTITY_FILE" \
  PGHOST=127.0.0.1 PGUSER=ai_edu PGPASSWORD=test \
  TMPDIR="$TMP_ROOT" FAKE_PG_RESTORE_LOG="$RESTORE_LOG" FAKE_DOCKER_MODE=inconsistent \
  bash "${ROOT_DIR}/deploy/backup/drill.sh" --report-dir "$REPORT_DIR_BAD" > "${WORK_DIR}/drill-bad.out"
REPORT_BAD="$(find "$REPORT_DIR_BAD" -maxdepth 1 -type f -name 'restore-drill-*.json' ! -name '*-replay.stdout.json' -print -quit)"
grep -q '"replay_consistent": "false"' "$REPORT_BAD"
grep -q '"replay_exit_code": 1' "$REPORT_BAD"
grep -q '"replay_error": null' "$REPORT_BAD"

REPORT_DIR_INVALID="${WORK_DIR}/reports-invalid"
env PATH="$BASE_PATH" \
  BACKUP_DIR="$OFFSITE_DIR" \
  BACKUP_AGE_IDENTITY_FILE="$IDENTITY_FILE" \
  PGHOST=127.0.0.1 PGUSER=ai_edu PGPASSWORD=test \
  TMPDIR="$TMP_ROOT" FAKE_PG_RESTORE_LOG="$RESTORE_LOG" FAKE_DOCKER_MODE=invalid_output \
  bash "${ROOT_DIR}/deploy/backup/drill.sh" --report-dir "$REPORT_DIR_INVALID" > "${WORK_DIR}/drill-invalid.out"
REPORT_INVALID="$(find "$REPORT_DIR_INVALID" -maxdepth 1 -type f -name 'restore-drill-*.json' ! -name '*-replay.stdout.json' -print -quit)"
grep -q '"replay_consistent": "skipped"' "$REPORT_INVALID"
grep -q '"replay_exit_code": 1' "$REPORT_INVALID"
grep -q '"replay_error": "invalid_replay_output"' "$REPORT_INVALID"

# 默认 none 仍生成原有明文 .dump，确保旧部署无需修改即可升级。
PLAIN_BACKUP_DIR="${WORK_DIR}/backup-plain"
PLAIN_METRICS_DIR="${WORK_DIR}/metrics-plain"
env PATH="$BASE_PATH" \
  DATABASE_URL="postgresql://ai_edu:test@127.0.0.1:5432/ai_edu" \
  BACKUP_DIR="$PLAIN_BACKUP_DIR" \
  METRICS_DIR="$PLAIN_METRICS_DIR" \
  bash "${ROOT_DIR}/deploy/backup/backup.sh" > "${WORK_DIR}/backup-plain.log"
[[ -n "$(find "$PLAIN_BACKUP_DIR" -maxdepth 1 -type f -name 'ai_edu_*.dump' -print -quit)" ]]
[[ -z "$(find "$PLAIN_BACKUP_DIR" -maxdepth 1 -type f -name '*.dump.age' -print -quit)" ]]
grep -q '^backup_encrypted 0$' "${PLAIN_METRICS_DIR}/ai-edu-backup.prom"

# 任一数据库导出失败时不能留下看似可恢复的正式文件或明文临时文件。
FAIL_BACKUP_DIR="${WORK_DIR}/backup-fail"
FAIL_METRICS_DIR="${WORK_DIR}/metrics-fail"
if env PATH="$BASE_PATH" \
  DATABASE_URL="postgresql://ai_edu:test@127.0.0.1:5432/ai_edu" \
  BACKUP_DIR="$FAIL_BACKUP_DIR" \
  METRICS_DIR="$FAIL_METRICS_DIR" \
  BACKUP_ENCRYPTION=age \
  BACKUP_AGE_RECIPIENT="age1testrecipient" \
  FAKE_PG_DUMP_FAIL=1 \
  bash "${ROOT_DIR}/deploy/backup/backup.sh" > "${WORK_DIR}/backup-fail.log" 2>&1; then
  echo "模拟导出失败时 backup.sh 不应返回成功" >&2
  exit 1
fi
[[ -z "$(find "$FAIL_BACKUP_DIR" -maxdepth 1 -type f -print -quit)" ]]
[[ ! -f "${FAIL_METRICS_DIR}/ai-edu-backup.prom" ]]

echo "backup_crypto_test: ok"
