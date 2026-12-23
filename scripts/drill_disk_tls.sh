#!/usr/bin/env bash
# 磁盘写满 + 证书过期 两场景告警演练（注入 -> 告警 firing -> 钉钉 -> 恢复 -> resolved）
#
# 用法（WSL，仓库根目录）：
#   bash scripts/drill_disk_tls.sh          # 磁盘 + 证书 两个场景一起演练
#   bash scripts/drill_disk_tls.sh tls      # 仅证书场景（磁盘场景已单独留档时用，约 12 分钟）
#
# 演练方式与边界（如实记录，写进演练报告）：
#  - 磁盘写满：不实际占满 WSL 根分区（写满虚拟盘会拖垮宿主机与数据库，风险不可接受）。
#    临时把 deploy/compose/prometheus/alerts.yml 中 DiskSpaceLow 的可用空间阈值由 <0.15
#    抬高到高于当前可用比例，等效模拟“根分区可用空间跌破阈值”；
#    告警注解仍为原规则的“低于 15%”。同时执行 Runbook §2.1 的只读定位命令，不执行破坏性清理。
#  - 证书过期：用 CERT_DAYS=3 重新生成自签证书并热加载 Nginx，触发 TLSCertExpiringSoon（for 10m）；
#    演练结束恢复原证书（原有效期）并热加载。
#  - 结束时自动恢复 alerts.yml 与证书（含 Ctrl-C / 异常退出），并校验目标告警恢复。
#  - 关键节点会暂停等待回车，便于在钉钉里截图 firing / resolved 消息。
set -euo pipefail

MODE="${1:-all}"
case "$MODE" in
  all|tls) ;;
  *) echo "用法: bash scripts/drill_disk_tls.sh [all|tls]"; exit 2 ;;
esac
NEED_DISK=1
[[ "$MODE" == "tls" ]] && NEED_DISK=0

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

COMPOSE=(docker compose -f deploy/compose/docker-compose.yml)
PROM="http://127.0.0.1:9090"
ALERTS="$ROOT/deploy/compose/prometheus/alerts.yml"
CERT_DIR="$ROOT/deploy/compose/nginx/certs"
TS="$(date +%Y%m%dT%H%M%S)"
BK="/tmp/ai-edu-drill-$TS"
OUT_DIR="$ROOT/reports/generated"
OUT_JSON="$OUT_DIR/drill-disk-tls-$TS.json"
OUT_LOG="$OUT_DIR/drill-disk-tls-$TS.log"
EVENTS="$BK/events.tsv"
DIAG="$BK/diagnostics.txt"
mkdir -p "$BK" "$OUT_DIR"
: > "$EVENTS"

DRILL_CLEANED=0
log_event() {
  printf '%s\t%s\t%s\n' "$(date '+%F %T')" "$1" "${2:-}" >> "$EVENTS"
  printf '[%s] %s %s\n' "$(date '+%T')" "$1" "${2:-}"
}

prom_alerts() {
  curl -fsS --max-time 5 "$PROM/api/v1/alerts" 2>/dev/null | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin).get("data", {}).get("alerts", [])
except Exception:
    data = []
names = {"DiskSpaceLow", "TLSCertExpiringSoon"}
for a in data:
    n = a.get("labels", {}).get("alertname", "")
    if n in names:
        print(n, a.get("state", ""), "severity=" + a.get("labels", {}).get("severity", ""), "activeAt=" + a.get("activeAt", ""))
' 2>/dev/null || true
}

restore_all() {
  if [[ "$DRILL_CLEANED" == "1" ]]; then
    return 0
  fi
  DRILL_CLEANED=1
  if [[ -f "$BK/alerts.yml" ]]; then
    cat "$BK/alerts.yml" > "$ALERTS"
  fi
  if [[ -f "$BK/fullchain.pem" && -f "$BK/privkey.pem" ]]; then
    cat "$BK/fullchain.pem" > "$CERT_DIR/fullchain.pem"
    cat "$BK/privkey.pem" > "$CERT_DIR/privkey.pem"
    chmod 600 "$CERT_DIR/privkey.pem"
  fi
  "${COMPOSE[@]}" exec -T nginx nginx -t >/dev/null 2>&1 && "${COMPOSE[@]}" exec -T nginx nginx -s reload >/dev/null 2>&1 || true
  curl -fsS -X POST "$PROM/-/reload" >/dev/null 2>&1 || true

  log_event "restored" "alerts.yml 与原始证书已恢复，Prometheus/Nginx 已重载"
}
trap 'restore_all' EXIT INT TERM

echo "================ 演练开始 $(date '+%F %T')（模式：$MODE）================"
echo "备份目录：$BK"

# ---------- 0. 前置检查 ----------
echo "[0/6] 前置检查（Prometheus/Alertmanager/Nginx/证书/基线告警）..."
curl -fsS "$PROM/-/ready" >/dev/null || { echo "Prometheus 不可达：$PROM"; exit 1; }
curl -fsS "http://127.0.0.1:9093/-/ready" >/dev/null || { echo "Alertmanager 不可达"; exit 1; }
running() { docker ps --format '{{.Names}}' | grep -qx "ai-edu-$1-1"; }
running nginx || { echo "nginx 容器未运行"; exit 1; }
running alert-relay || { echo "alert-relay 容器未运行"; exit 1; }
[[ -d "$CERT_DIR" && -f "$CERT_DIR/fullchain.pem" && -f "$CERT_DIR/privkey.pem" ]] || { echo "证书目录不完整：$CERT_DIR"; exit 1; }
openssl x509 -in "$CERT_DIR/fullchain.pem" -noout -checkend 1209600 >/dev/null || { echo "当前证书已不足 14 天，无法作为基线（请先更换正式证书）"; exit 1; }

BASE="$(prom_alerts)"
if [[ -n "$BASE" ]]; then
  echo "已存在未恢复的同名告警，终止演练："
  echo "$BASE"
  exit 1
fi

RATIO=""
TH=""
if (( NEED_DISK )); then
  RATIO="$(curl -fsS --get "$PROM/api/v1/query" --data-urlencode 'query=node_filesystem_avail_bytes{mountpoint="/",fstype!~"tmpfs|overlay"} / node_filesystem_size_bytes{mountpoint="/",fstype!~"tmpfs|overlay"}' | python3 -c '
import json, sys
r = json.load(sys.stdin)["data"]["result"]
print(r[0]["value"][1] if r else "")
')"
  [[ -n "$RATIO" ]] || { echo "未查询到根分区可用比例（node-exporter 指标缺失）"; exit 1; }
  TH="$(python3 -c 'import sys; r=float(sys.argv[1]); print(f"{min(0.99, max(0.90, r + 0.05)):.2f}")' "$RATIO")"
  echo "  根分区当前可用比例：$RATIO（阈值注入为 < $TH，原阈值 < 0.15）"
else
  echo "  仅证书场景：跳过磁盘阈值注入与 DiskSpaceLow 等待"
fi

# ---------- 1. 备份 ----------
echo "[1/6] 备份 alerts.yml 与证书..."
cp "$ALERTS" "$BK/alerts.yml"
cp "$CERT_DIR/fullchain.pem" "$BK/fullchain.pem"
cp "$CERT_DIR/privkey.pem" "$BK/privkey.pem"
chmod 600 "$BK/privkey.pem"
log_event "backup" "alerts.yml 与证书已备份到 $BK"

# 只读诊断信息（Runbook §2.1 定位占用 + 证书/抓取状态）
{
  echo "===== $(date -Is) 基线 ====="
  echo "-- df -h / --"; df -h / || true
  echo "-- docker system df --"; docker system df || true
  echo "-- 根分区可用比例 -- $RATIO"
  echo "-- 证书有效期（演练前）--"; openssl x509 -in "$CERT_DIR/fullchain.pem" -noout -dates -subject || true
  echo "-- Prometheus targets --"
  curl -fsS "$PROM/api/v1/targets" | python3 -c '
import json, sys
for t in json.load(sys.stdin)["data"]["activeTargets"]:
    print(" ", t["labels"].get("job"), t["labels"].get("instance"), t["health"])
' || true
} > "$DIAG" 2>&1
log_event "baseline" "模式=$MODE；可用比例=${RATIO:-未采集}；阈值注入目标=${TH:-未执行}"

# ---------- 2. 注入 ----------
if (( NEED_DISK )); then
  echo "[2/6] 注入：磁盘阈值抬高 + 3 天有效期证书..."
  python3 - "$ALERTS" "$TH" <<'PY'
import sys
p, th = sys.argv[1], sys.argv[2]
s = open(p, encoding="utf-8").read()
old = "< 0.15"
assert s.count(old) == 1, f"alerts.yml 中 '< 0.15' 出现 {s.count(old)} 次，无法安全替换"
s2 = s.replace(old, f"< {th}", 1)
with open(p, "r+", encoding="utf-8") as f:
    f.write(s2)
    f.truncate()
print(f"alerts.yml: DiskSpaceLow 阈值 0.15 -> {th}（原地写入，保持 bind-mount inode）")
PY
  log_event "inject_disk" "DiskSpaceLow 阈值 0.15 -> $TH（阈值注入模拟，未真实写满磁盘）"
else
  echo "[2/6] 注入：3 天有效期证书（仅证书场景）..."
fi

CERT_DAYS=3 bash scripts/gen-selfsigned.sh "$CERT_DIR"
"${COMPOSE[@]}" exec -T nginx nginx -t >/dev/null
"${COMPOSE[@]}" exec -T nginx nginx -s reload >/dev/null
log_event "inject_tls" "已生成并热加载 3 天有效期自签证书"

curl -fsS -X POST "$PROM/-/reload" >/dev/null
log_event "reload" "Prometheus 规则与 Nginx 已重载，等待规则评估"
sleep 5
echo "  注入后即时告警状态："
prom_alerts | sed 's/^/    /' || true

# ---------- 3. 等待 firing ----------
echo "[3/6] 等待告警 firing（DiskSpaceLow for 5m，TLSCertExpiringSoon for 10m，最长 15 分钟）..."
DISK_FIRED=0
TLS_FIRED=0
deadline=$((SECONDS + 900))
while (( SECONDS < deadline )); do
  cur="$(prom_alerts)"
  if (( ! DISK_FIRED )) && grep -q '^DiskSpaceLow firing' <<<"$cur"; then
    DISK_FIRED=1
    log_event "fired_disk" "DiskSpaceLow 进入 firing；钉钉约 20s 内送达，可先截图"
    echo "  ★ 磁盘告警已 firing，请留意钉钉消息并截图（DiskSpaceLow / warning）"
  fi
  if (( ! TLS_FIRED )) && grep -q '^TLSCertExpiringSoon firing' <<<"$cur"; then
    TLS_FIRED=1
    log_event "fired_tls" "TLSCertExpiringSoon 进入 firing；钉钉约 20s 内送达"
    echo "  ★ 证书告警已 firing，请留意钉钉消息并截图（TLSCertExpiringSoon / warning）"
  fi
  if (( TLS_FIRED )) && { (( ! NEED_DISK )) || (( DISK_FIRED )); }; then
    break
  fi
  sleep 5
done
prom_alerts > "$BK/alerts-firing.txt" || true
echo "  firing 状态快照："
sed 's/^/    /' "$BK/alerts-firing.txt" || true

DRILL_OK=0
if (( TLS_FIRED )) && { (( ! NEED_DISK )) || (( DISK_FIRED )); }; then
  DRILL_OK=1
  log_event "wait_delivery" "目标告警均 firing，等待 30s 让 Alertmanager 分组推送"
  sleep 30
  echo
  echo ">>> 请到钉钉群核对并截图 firing 消息（ServiceDown 等其它告警不用管）："
  if (( NEED_DISK )); then
    echo "    1) DiskSpaceLow（warning，主机根分区可用空间低于 15%）"
    echo "    2) TLSCertExpiringSoon（warning，HTTPS 证书将在 14 天内过期）"
  else
    echo "    1) TLSCertExpiringSoon（warning，HTTPS 证书将在 14 天内过期）"
  fi
  read -r -p ">>> 截图完成后按 Enter 开始恢复（若消息未到可先等待再按）... " _ || true
else
  echo "  [WARN] 15 分钟内未收到目标 firing：DISK_FIRED=$DISK_FIRED TLS_FIRED=$TLS_FIRED NEED_DISK=$NEED_DISK"
  log_event "firing_timeout" "DISK_FIRED=$DISK_FIRED TLS_FIRED=$TLS_FIRED NEED_DISK=$NEED_DISK"
fi

# 等待期间补充一次只读定位输出，作为 §2.1 演练痕迹
{
  echo "===== $(date -Is) 告警期间（Runbook §2.1 只读定位） ====="
  echo "-- df -h --"; df -h || true
  echo "-- du /var/lib/docker/volumes --"; du -xh --max-depth=1 /var/lib/docker/volumes 2>/dev/null | sort -h | tail -10 || true
  echo "-- du /var/backups /var/log --"; du -xh --max-depth=1 /var/backups /var/log 2>/dev/null | sort -h | tail -10 || true
  echo "-- docker system df -v（节选）--"; docker system df -v 2>/dev/null | head -40 || true
  echo "-- 证书有效期（注入后）--"; openssl x509 -in "$CERT_DIR/fullchain.pem" -noout -dates || true
} >> "$DIAG" 2>&1

# ---------- 4. 恢复 ----------
echo "[4/6] 恢复：还原 alerts.yml 与原始证书..."
T_RESTORE="$(date '+%F %T')"
restore_all
log_event "restore_begin" "开始等待告警恢复（$T_RESTORE）"

deadline=$((SECONDS + 240))
RESOLVED=0
while (( SECONDS < deadline )); do
  cur="$(prom_alerts)"
  if [[ -z "$cur" ]]; then
    RESOLVED=1
    break
  fi
  sleep 5
done
if (( RESOLVED )); then
  log_event "resolved_prometheus" "Prometheus 中两条告警均已解除"
else
  echo "  [WARN] 4 分钟内告警未完全解除，当前状态："
  prom_alerts | sed 's/^/    /' || true
  log_event "resolved_timeout" "告警未在 4 分钟内解除"
fi

# 恢复后校验
{
  echo "===== $(date -Is) 恢复后 ====="
  df -h / || true
  echo "-- 证书有效期（恢复后）--"; openssl x509 -in "$CERT_DIR/fullchain.pem" -noout -dates -subject || true
  echo "-- healthz --"; curl -fsS -k https://localhost/healthz || true; echo
  echo "-- Prometheus targets --"
  curl -fsS "$PROM/api/v1/targets" | python3 -c '
import json, sys
for t in json.load(sys.stdin)["data"]["activeTargets"]:
    print(" ", t["labels"].get("job"), t["labels"].get("instance"), t["health"])
' || true
} >> "$DIAG" 2>&1

echo "[5/6] 等待 resolved 通知送达（约 1–2 分钟）..."
sleep 60
echo
echo ">>> 请在钉钉群核对并截图 resolved 消息（AI_EDU 告警 [resolved]），截图完成后按 Enter 结束..."
read -r -p ">>> 按 Enter 生成演练报告... " _ || true

# ---------- 5. 生成报告 ----------
echo "[6/6] 生成演练报告..."
python3 - "$OUT_JSON" "$EVENTS" "$OUT_LOG" "$BK" "$RATIO" "$TH" "$DISK_FIRED" "$TLS_FIRED" "$RESOLVED" "$MODE" <<'PY'
import datetime, json, os, platform, subprocess, sys
out_json, events_path, out_log, bk, ratio, th, df, tf, rs, mode = sys.argv[1:11]

events = []
for line in open(events_path, encoding="utf-8"):
    parts = line.rstrip("\n").split("\t")
    while len(parts) < 3:
        parts.append("")
    events.append({"time": parts[0], "event": parts[1], "detail": parts[2]})

def sh(cmd):
    try:
        return subprocess.check_output(cmd, shell=True, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""

report = {
    "drill": "disk-full-and-tls-cert-expiry",
    "mode": mode,
    "started_at": events[0]["time"] if events else "",
    "finished_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    "disk": {
        "simulation": "threshold-injection (未真实写满磁盘；临时抬高 DiskSpaceLow 可用空间阈值)" if mode == "all" else "not run in tls-only mode（磁盘场景见同目录较早的一份演练报告）",
        "original_threshold": 0.15 if mode == "all" else None,
        "avail_ratio_before": float(ratio) if ratio else None,
        "threshold_injected": float(th) if th else None,
        "fired": bool(int(df)),
    },
    "tls": {
        "simulation": "short-lived self-signed cert (CERT_DAYS=3) + nginx reload",
        "fired": bool(int(tf)),
    },
    "resolved_in_prometheus": bool(int(rs)),
    "host": {
        "kernel": platform.release(),
        "cpus": os.cpu_count(),
        "os": sh("grep -h PRETTY_NAME /etc/os-release | cut -d= -f2- | tr -d '\"'"),
        "docker": sh("docker version --format '{{.Server.Version}}'"),
        "compose_project": "ai-edu",
    },
    "events": events,
}
with open(out_json, "w", encoding="utf-8") as f:
    json.dump(report, f, ensure_ascii=False, indent=2)
    f.write("\n")

with open(out_log, "w", encoding="utf-8") as f:
    f.write("===== 演练时间线 =====\n")
    for e in events:
        f.write(f"{e['time']}\t{e['event']}\t{e['detail']}\n")
    for name in ("alerts-firing.txt", "diagnostics.txt"):
        p = os.path.join(bk, name)
        if os.path.exists(p):
            f.write(f"\n===== {name} =====\n")
            f.write(open(p, encoding="utf-8", errors="replace").read())
print(f"报告：{out_json}")
print(f"日志：{out_log}")
print(f"结果：mode={mode} disk_fired={bool(int(df))} tls_fired={bool(int(tf))} resolved={bool(int(rs))} threshold={th or '-'} ratio_before={ratio or '-'}")
PY

echo "================ 演练结束 $(date '+%F %T') ================"
echo "请把 $OUT_JSON 末尾的 结果 行、时间线、以及钉钉截图交给助手归档。"
