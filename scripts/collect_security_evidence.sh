#!/usr/bin/env bash
# 等保二级技术证据采集（只读为主）：在 WSL/部署机仓库根目录执行
#   bash scripts/collect_security_evidence.sh            # 输出到 reports/security-evidence/<UTC时间>/
#   bash scripts/collect_security_evidence.sh --trivy    # 同时执行镜像漏洞扫描（需已安装 trivy）
# 脚本不会打印任何口令/密钥值；采集结果仅落盘到本地证据目录，不提交到公开仓库。
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
OUT=""
WITH_TRIVY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --out)
      OUT="${2:?--out 需要目录参数}"
      shift 2
      ;;
    --trivy)
      WITH_TRIVY=1
      shift
      ;;
    -h | --help)
      sed -n '2,6p' "$0"
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 2
      ;;
  esac
done
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="${OUT:-$ROOT_DIR/reports/security-evidence/$STAMP}"
mkdir -p "$OUT"

COMPOSE_FILE="deploy/compose/docker-compose.yml"
ENV_FILE="deploy/compose/.env"
env_val() { # key default
  local key="$1" default="${2:-}" val
  val="${!key:-}"
  if [[ -z "$val" && -f "$ENV_FILE" ]]; then
    val="$(grep -E "^${key}=" "$ENV_FILE" | tail -n1 | cut -d= -f2- || true)"
  fi
  printf '%s' "${val:-$default}"
}
PGUSER_VAL="$(env_val POSTGRES_USER ai_edu)"
PGDB_VAL="$(env_val POSTGRES_DB ai_edu)"

capture() { # file title command...
  local file="$1" title="$2"
  shift 2
  {
    echo "# ${title}"
    echo "# host=$(hostname 2>/dev/null || echo unknown) time=$(date -Is)"
    echo "\$ $*"
  } >"$OUT/$file"
  "$@" >>"$OUT/$file" 2>&1
  echo "# exit=$?" >>"$OUT/$file"
}

echo "[evidence] 输出目录: $OUT"

capture 00-system.txt "主机与系统信息" bash -c \
  'uname -a; (cat /etc/os-release 2>/dev/null || true) | head -4; echo "nproc=$(nproc 2>/dev/null || echo unknown)"; free -h 2>/dev/null || true; df -h / 2>/dev/null || true'

capture 01-firewall.txt "主机防火墙与入站规则" bash -c \
  'if command -v ufw >/dev/null 2>&1; then
     echo "--- sudo -n ufw status verbose ---";
     sudo -n ufw status verbose 2>&1 || echo "(sudo 无缓存，无法读取完整 ufw status；以下读取配置与 systemd 状态)";
     echo "--- /etc/ufw/ufw.conf ---"; cat /etc/ufw/ufw.conf 2>&1 || true;
     echo "--- systemctl ufw ---"; systemctl is-active ufw 2>&1 || true; systemctl is-enabled ufw 2>&1 || true;
   else echo "ufw 未安装"; fi;
   echo "--- iptables (前 60 行) ---";
   if command -v iptables >/dev/null 2>&1; then sudo -n iptables -S 2>&1 | head -60 || echo "需要 sudo 权限查看 iptables"; else echo "iptables 不可用"; fi'

capture 02-listen-ports.txt "主机监听端口" bash -c \
  'ss -lntup 2>/dev/null | head -80 || netstat -lntup 2>/dev/null | head -80 || echo "ss/netstat 不可用"'

capture 03-compose-ps.txt "Compose 服务与健康状态" bash -c \
  "docker compose -f ${COMPOSE_FILE} ps 2>&1"

capture 04-container-security.txt "容器安全上下文（非 root/只读/能力/特权）" bash -c \
  'docker ps --format "{{.Names}}" 2>/dev/null | while read -r c; do docker inspect --format "{{.Name}} user={{.Config.User}} readonly={{.HostConfig.ReadonlyRootfs}} privileged={{.HostConfig.Privileged}} capdrop={{.HostConfig.CapDrop}} capadd={{.HostConfig.CapAdd}} secopt={{.HostConfig.SecurityOpt}}" "$c"; done'

capture 05-image-digests.txt "镜像标签与摘要（RepoTags/RepoDigests/ImageID）" bash -c \
  'imgs="$(cd deploy/compose && docker compose config --images 2>/dev/null | sort -u)"; [ -n "$imgs" ] || imgs="ai-edu/platform:1.0.0 ai-edu/optics-vlab:1.0.0 ai-edu/alert-relay:1.0.0 gitea/gitea:1.22.3 gitea/act_runner:0.2.11 postgres:16.3-alpine nginx:1.27-alpine prom/prometheus:v2.54.1 prom/alertmanager:v0.27.0 prom/blackbox-exporter:v0.25.0 prom/node-exporter:v1.8.2 grafana/grafana:11.2.0 grafana/loki:3.1.1 grafana/promtail:3.1.1 gcr.m.daocloud.io/cadvisor/cadvisor:v0.49.1"; for img in $imgs; do docker image inspect --format "{{.RepoTags}} {{.RepoDigests}} {{.Id}}" "$img" 2>/dev/null || echo "$img: not found"; done'

if [[ "$WITH_TRIVY" == "1" ]] && command -v trivy >/dev/null 2>&1; then
  capture 06-trivy-scan.txt "trivy 镜像漏洞扫描（HIGH/CRITICAL）" bash -c \
    'trivy image --severity HIGH,CRITICAL --no-progress --scanners vuln ai-edu/platform:1.0.0 2>&1'
else
  {
    echo "# trivy 镜像漏洞扫描（HIGH/CRITICAL）"
    echo "# time=$(date -Is)"
    echo "未执行：安装 trivy 后使用 --trivy 参数运行（apt install trivy 或使用官方镜像）。"
  } >"$OUT/06-trivy-scan.txt"
fi

capture 07-tls-cert.txt "对外 HTTPS 证书有效期" bash -c \
  'echo | openssl s_client -connect 127.0.0.1:443 -servername localhost 2>/dev/null | openssl x509 -noout -subject -issuer -dates 2>&1 || echo "openssl 连接失败"'

capture 08-postgres-audit.txt "PostgreSQL SSL 与审计日志只追加触发器" bash -c \
  "docker compose -f ${COMPOSE_FILE} exec -T postgres psql -U ${PGUSER_VAL} -d ${PGDB_VAL} -At \
    -c 'SHOW ssl;' \
    -c \"SELECT tgname FROM pg_trigger WHERE tgrelid = 'audit_log'::regclass AND NOT tgisinternal ORDER BY tgname;\" \
    -c 'SELECT count(*) AS audit_rows FROM audit_log;' 2>&1"

capture 09-k3s-networkpolicy.txt "k3s 工作负载与 NetworkPolicy" bash -c \
  'if ! command -v kubectl >/dev/null 2>&1; then echo "kubectl 未安装（未启用 k3s 可忽略）"; exit 0; fi;
   kubectl get nodes 2>&1;
   kubectl -n ai-edu get pods,svc,deploy,statefulset,networkpolicy 2>&1'

capture 10-backup-and-schedule.txt "备份文件、定时任务与异地配置" bash -c \
  'echo "--- crontab ---"; crontab -l 2>&1 | grep -iE "backup|drill|ai-edu" || echo "无相关 crontab";
   echo "--- systemd timers ---"; systemctl list-timers --all 2>/dev/null | grep -iE "ai-edu|NEXT" || echo "无 ai-edu timer";
   echo "--- backup files ---"; ls -lh /var/backups/ai-edu "${HOME}/ai-edu-backups" 2>&1 | head -20;
   echo "--- rclone remotes（仅名称） ---"; rclone listremotes 2>&1 || echo "rclone 未安装";
   echo "--- backup metrics ---"; cat deploy/compose/data/backup-metrics/ai-edu-backup.prom 2>/dev/null || echo "无备份指标文件"'

capture 11-rbac-and-alert-config.txt "AI_EDU 认证参数与外部通知配置（仅输出是否配置）" bash -c \
  'grep -E "^(AI_EDU_SESSION_TTL_HOURS|AI_EDU_LOCAL_LOGIN|AI_EDU_LOGIN_MAX_FAILURES|AI_EDU_LOGIN_LOCK_SECONDS|AI_EDU_COOKIE_SECURE|ALERT_MODE)=" deploy/compose/.env 2>/dev/null || echo "AI_EDU_* 会话/锁定参数使用默认值（8h / true / 5 次 / 600s / auto）";
   for k in GITEA_OAUTH_CLIENT_ID GITEA_OAUTH_CLIENT_SECRET ALERT_WEBHOOK_URL; do
     v="$(grep -E "^${k}=" deploy/compose/.env 2>/dev/null | tail -1 | cut -d= -f2-)";
     [ -n "$v" ] && echo "${k}=<set>" || echo "${k}=<empty>";
   done'

capture 12-gitea-security-env.txt "Gitea 安全相关环境变量" bash -c \
  "docker compose -f ${COMPOSE_FILE} exec -T gitea sh -c 'env | grep -E \"^GITEA__(security|service|actions)__\" | sort' 2>&1"

# ---- 摘要 ----
{
  echo "等保二级技术证据采集摘要（${STAMP}）"
  echo "目录：${OUT}"
  echo
  if grep -qE '^Status[[:space:]]*:[[:space:]]*active' "$OUT/01-firewall.txt"; then
    echo "[OK]      R1 防火墙已启用（ufw status active，01-firewall.txt）"
  elif grep -qE '^ENABLED=yes' "$OUT/01-firewall.txt" && grep -qE '^(active|enabled)$' "$OUT/01-firewall.txt"; then
    echo "[OK]      R1 防火墙已启用（/etc/ufw/ufw.conf ENABLED=yes + systemd enabled；WSL 下 ufw 无独立服务，完整 status/iptables 需 sudo，见 01-firewall.txt）"
  else
    echo "[MISSING] R1 主机防火墙未启用或无法读取，见 01-firewall.txt / 02-listen-ports.txt"
  fi
  if grep -q "audit_log_no_update_delete" "$OUT/08-postgres-audit.txt" || grep -q "audit_log_no_update" "$OUT/08-postgres-audit.txt"; then
    echo "[OK]      R6 审计日志只追加触发器存在（08-postgres-audit.txt）"
  else
    echo "[MISSING] R6 未检出审计日志触发器（检查 08-postgres-audit.txt）"
  fi
  if grep -qE "networkpolicy\.networking\.k8s\.io|default-deny-ingress|allow-intra-namespace" "$OUT/09-k3s-networkpolicy.txt"; then
    echo "[OK]      R7 k3s NetworkPolicy 已存在（09-k3s-networkpolicy.txt）"
  else
    echo "[MISSING] R7 未检出 k3s NetworkPolicy（未启用 k3s 可忽略）"
  fi
  if grep -qE '^[A-Za-z0-9_.-]+:$' "$OUT/10-backup-and-schedule.txt" && grep -q "ai-edu-backup" "$OUT/10-backup-and-schedule.txt"; then
    echo "[OK]      R5 定时备份与异地 rclone 远端已配置（详见 10-backup-and-schedule.txt）"
  elif grep -q "BACKUP_RCLONE_REMOTE" "$OUT/10-backup-and-schedule.txt" || grep -qE "backup_last_success|ai_edu_.*\.dump" "$OUT/10-backup-and-schedule.txt"; then
    echo "[INFO]    R5 备份/定时任务信息见 10-backup-and-schedule.txt（异地目标需人工确认：以部署机用户执行 rclone config create 后可自动判定）"
  else
    echo "[MISSING] R5 未发现备份文件或定时任务，见 10-backup-and-schedule.txt"
  fi
  if grep -q "ALERT_WEBHOOK_URL=<set>" "$OUT/11-rbac-and-alert-config.txt"; then
    echo "[OK]      告警 Webhook 已配置（11-rbac-and-alert-config.txt）"
  else
    echo "[MISSING] 告警 Webhook 未配置（ALERT_WEBHOOK_URL 为空）"
  fi
  if grep -vE '^[#$]' "$OUT/05-image-digests.txt" | grep -q "not found"; then
    echo "[WARN]    部分镜像未在本地找到，见 05-image-digests.txt"
  else
    echo "[INFO]    镜像摘要见 05-image-digests.txt（R4：确认生产按 digest 部署）"
  fi
} >"$OUT/summary.txt"

cat >"$OUT/README.md" <<EOF
# 等保二级技术证据包（${STAMP}）

- 采集方式：\`bash scripts/collect_security_evidence.sh\`（只读为主，不打印口令/密钥）
- 采集主机：$(hostname 2>/dev/null || echo unknown)
- 对应台账：\`docs/security-baseline.md\` 第六节 R1–R8

| 文件 | 对应条目 | 说明 |
| --- | --- | --- |
| 00-system.txt | 1.x / 基础环境 | 主机与系统版本、CPU、内存、磁盘 |
| 01-firewall.txt | R1、5.1 | ufw 状态与 iptables 入站规则 |
| 02-listen-ports.txt | 3.1、3.2 | 监听端口，确认仅 80/443/SSH 对外 |
| 03-compose-ps.txt | 4.2.1 | 服务运行状态 |
| 04-container-security.txt | 4.2.1 | 非 root、只读根文件系统、cap-drop、no-new-privileges |
| 05-image-digests.txt | 4.4.4 | 镜像标签与 digest 摘要 |
| 06-trivy-scan.txt | R4、4.4.2 | 镜像 HIGH/CRITICAL 漏洞扫描（\`--trivy\`） |
| 07-tls-cert.txt | 2.2、2.3 | HTTPS 证书主体与有效期 |
| 08-postgres-audit.txt | R6、4.3.2 | PostgreSQL SSL 与 audit_log 只追加触发器 |
| 09-k3s-networkpolicy.txt | R7、2.1 | k3s 工作负载与 NetworkPolicy |
| 10-backup-and-schedule.txt | R5、4.5.1–4.5.2 | 备份文件、cron/timer、rclone 远端、备份指标 |
| 11-rbac-and-alert-config.txt | 4.1.1–4.1.2、告警 | 会话/失败锁定参数是否配置、外部通知是否配置 |
| 12-gitea-security-env.txt | 4.1.1–4.1.2 | Gitea 安全相关环境变量 |
| summary.txt | — | 自动检查摘要（[OK]/[MISSING]） |

> 采集结果仅用于本次自查留档；提交公开仓库前请确认不含内网 IP、邮箱、真实域名等敏感信息。
EOF

cat "$OUT/summary.txt"
echo "[evidence] 完成：$OUT"
