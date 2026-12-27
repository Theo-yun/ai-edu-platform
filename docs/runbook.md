# 运维手册与故障处置预案（Runbook）

> 适用环境：Docker Compose 单机部署与 k3s Helm 部署。所有生产操作前先看第 0 节。
> 演练时保留命令输出与时间戳，填入 `docs/backup-restore-drill.md` 或 `reports/`。

## 0. 变更纪律与通用排查入口

- 在线考试期间（考试开始前 30 分钟至结束后 15 分钟）禁止一切生产变更。
- 变更前记录到 `docs/change-log.md`：时间、操作人、目标、命令、预期影响、回滚方式。
- 通用排查顺序：**告警 → 大盘 → 探针 → 日志 → 容器/ Pod 状态 → 最近变更**。

```bash
# Compose
docker compose ps
docker compose logs --tail=100 ai-edu
curl -fsS http://127.0.0.1:8080/healthz || true
# k3s
kubectl -n ai-edu get pods,svc,ingress,hpa,pdb
kubectl -n ai-edu describe pod -l app.kubernetes.io/name=ai-edu
kubectl -n ai-edu logs deploy/ai-edu --tail=200 --since=10m
kubectl -n ai-edu rollout history deploy/ai-edu
```

对应告警：`ServiceDown`、`HttpProbeFailed`、`GiteaProbeFailed`、`GraderProbeFailed`、`MonitoringTargetDown`、`ExamSubmitP95High`、`Http5xxRateHigh`、`HostCPUSaturation`、`HostMemoryPressure`、
`DiskSpaceLow/Critical`、`ContainerMemoryHigh`、`ContainerDown`、`BackupStale`、`BackupMetricMissing`、`TLSCertExpiringSoon`（Compose 定义在 `deploy/compose/prometheus/alerts.yml`；Helm 提供 AI_EDU 专用子集）。

---

## 1. 服务宕机

**触发告警**：`ServiceDown`（`up == 0` 持续 1m）、`HttpProbeFailed`。**目标**：5 分钟内恢复或回滚，可用率 ≥99.5%。

### 1.1 单实例 AI_EDU 故障（k3s）

```bash
kubectl -n ai-edu get pods -l app.kubernetes.io/name=ai-edu -o wide
kubectl -n ai-edu describe pod <pod>        # 看 Events：CrashLoopBackOff / OOMKilled / ImagePullBackOff
kubectl -n ai-edu logs <pod> --previous --tail=100
# 若是新版本引入 → 一键回滚（≤5 分钟）
kubectl -n ai-edu rollout undo deploy/ai-edu
kubectl -n ai-edu rollout status deploy/ai-edu --timeout=120s
```

HPA 最少 2 副本 + PDB `minAvailable: 1`，单实例故障不应造成接口不可用；若全部实例不可用，优先检查数据库连接（见 1.3）。

### 1.2 Compose 部署服务退出

```bash
docker compose ps
docker compose logs --tail=100 ai-edu
docker compose restart ai-edu
# 若仍失败：回滚到上一镜像标签
docker compose up -d --no-deps ai-edu
```

### 1.3 依赖故障：PostgreSQL

```bash
docker compose exec postgres pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"
docker compose logs --tail=100 postgres
docker compose restart postgres
# 磁盘满导致 PG 无法写入 → 转第 2 节清理后重启
```

### 1.4 冒烟验证（恢复判据）

```bash
set -a; . deploy/compose/.env; set +a    # 取 AI_EDU_DEMO_USER / AI_EDU_DEMO_PASSWORD（勿在屏幕打印）
curl -fsS https://<host>/healthz
# 受保护接口需登录：换取会话 Cookie（未登录访问 /api/v1/* 返回 401）
curl -fsS -c /tmp/ai_edu.cookies -H 'Content-Type: application/json' \
  -d "{\"username\":\"$AI_EDU_DEMO_USER\",\"password\":\"$AI_EDU_DEMO_PASSWORD\"}" \
  https://<host>/api/v1/auth/login -o /dev/null
curl -fsS -b /tmp/ai_edu.cookies https://<host>/api/v1/exams/midterm-2026/questions -o /dev/null -w '%{http_code}\n'
# 确认告警恢复通知已发出，记录起止时间到演练记录
```

---

## 2. 磁盘写满

**触发告警**：`DiskSpaceLow`（<15%，warning）、`DiskSpaceCritical`（<5%，critical）。**影响**：PostgreSQL 写失败、容器无法写日志、备份失败。

> 演练记录（2026-12-23）：脚本 `scripts/drill_disk_tls.sh` 以阈值注入（临时将 `DiskSpaceLow` 阈值 0.15→0.99，未真实写满根分区）验证「firing → 钉钉 → 恢复 → resolved」全链路，并执行 §2.1 只读定位；时间线、诊断输出与局限见 `reports/security-evidence/drill-disk-tls-20261223/README.md`。

### 2.1 定位占用

```bash
df -h
du -xh --max-depth=1 /var/lib/docker/volumes 2>/dev/null | sort -h | tail -15
du -xh --max-depth=1 /var/backups /var/log 2>/dev/null | sort -h | tail -15
docker system df -v
```

### 2.2 安全清理（按优先级，不删除数据库卷与最新备份）

```bash
# 1) 清理已退出的容器/悬空镜像/构建缓存
docker container prune -f && docker image prune -f && docker builder prune -f
# 2) 清理过期备份（保留最近 7 天与最近一次成功备份；异地已有副本）
ls -lt /var/backups/ai-edu/ai_edu_*.dump* | tail -n +8 | awk '{print $9}' | xargs -r rm -f --
# 3) 轮转系统日志
sudo journalctl --vacuum-size=500M
sudo truncate -s 0 /var/log/ai-edu-backup.log
# 4) 清理 Loki 旧日志（缩短 retention 后重启）
#    deploy/compose/loki/loki-config.yaml: retention_period 由 168h 调为 72h，docker compose restart loki
# 5) 清理 Runner 缓存镜像（确认无正在运行的作业）
docker image prune -a -f
```

### 2.3 恢复与验证

```bash
df -h /
docker compose ps
curl -fsS https://<host>/healthz
# PostgreSQL 若因写满崩溃，先完成清理再重启：docker compose restart postgres ai-edu
```

### 2.4 预防

- Prometheus 规则提前 15% 预警；备份脚本保留策略 14 天；Loki 保留 7 天。
- 压测前后检查磁盘，避免镜像/日志突增。

---

## 3. 数据库损坏恢复

**触发场景**：PostgreSQL 数据目录损坏、误删表/数据、磁盘故障后重建。**目标**：RPO ≤24 小时，RTO ≤30 分钟。
**告警**：`BackupStale`（超过 26 小时无成功备份）或 `BackupMetricMissing`（最近备份成功指标完全缺失）。

### 3.1 确认损坏范围

```bash
docker compose logs --tail=100 postgres
docker compose exec postgres pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"
# 确认最新可用备份及其校验
ls -lt /var/backups/ai-edu/ | head
cd /var/backups/ai-edu
sha256sum -c ai_edu_<时间戳>.dump.sha256       # 明文兼容归档
sha256sum -c ai_edu_<时间戳>.dump.age.sha256   # age 加密归档
```

### 3.2 恢复步骤（先恢复到临时库验证，再切换）

```bash
export PGHOST=127.0.0.1 PGPORT=5432 PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD" PGDATABASE="$POSTGRES_DB"

# 1) 停写：先停 AI_EDU 避免恢复期间继续写入
docker compose stop ai-edu

# 2) 先恢复到临时库并校验（不清空原库）
psql -d postgres -c 'DROP DATABASE IF EXISTS ai_edu_restore;'
psql -d postgres -c 'CREATE DATABASE ai_edu_restore OWNER ai_edu;'
pg_restore -d ai_edu_restore --no-owner --exit-on-error /var/backups/ai-edu/ai_edu_<时间戳>.dump
psql -d ai_edu_restore -c "SELECT count(*) FROM events; SELECT count(*) FROM signals;"

# 3) 生成新事件库后重放校验（铁律 5）
AI_EDU_DB_URL="postgresql://$PGUSER:$PGPASSWORD@127.0.0.1:5432/ai_edu_restore" make replay

# 4) 切换：重建正式库并从备份恢复（或直接改 AI_EDU_DB_URL 指向 ai_edu_restore）
psql -d postgres -c 'DROP DATABASE ai_edu;'
psql -d postgres -c 'CREATE DATABASE ai_edu OWNER ai_edu;'
pg_restore -d ai_edu --no-owner --exit-on-error /var/backups/ai-edu/ai_edu_<时间戳>.dump

# 5) 启动并冒烟（门户接口需登录，先用 .env 中 AI_EDU_DEMO_USER / AI_EDU_DEMO_PASSWORD 换取会话 Cookie）
docker compose start ai-edu
curl -fsS https://<host>/healthz
curl -fsS -c /tmp/ai_edu.cookies -H 'Content-Type: application/json' \
  -d "{\"username\":\"$AI_EDU_DEMO_USER\",\"password\":\"$AI_EDU_DEMO_PASSWORD\"}" \
  https://<host>/api/v1/auth/login -o /dev/null
curl -fsS -b /tmp/ai_edu.cookies 'https://<host>/api/v1/signals?type=code_commit&limit=1'
```

若最新文件是 `ai_edu_<时间戳>.dump.age`，不要直接执行 `pg_restore`：设置 `BACKUP_AGE_IDENTITY_FILE` 指向与备份分离保管的离线私钥，优先使用 `deploy/backup/restore.sh --file ... --target-db ai_edu_restore` 自动解密和校验；演练使用 `deploy/backup/drill.sh`。脚本会在退出时清理明文临时文件。

### 3.3 记录与复盘

- 记录：发现时间、恢复完成时间（RTO）、备份时间戳与当前时间差（RPO）、丢失的数据窗口（仅事件流可回补部分：Gitea 侧可用 API 回补）。
- 用 `deploy/backup/drill.sh` 每月演练一次，报告写入 `reports/generated/restore-drill-*.json`；真实加密归档的报告应同时出现 `"encrypted": true`，备份指标应为 `backup_encrypted 1`。

---

## 4. 证书过期

**触发告警**：`TLSCertExpiringSoon`（剩余 <14 天）。**影响**：浏览器拦截、Webhook 投递失败、监控探测失败。

> 演练记录（2026-12-23）：`scripts/drill_disk_tls.sh tls` 用 3 天有效期自签证书 + `nginx -s reload` 触发 `TLSCertExpiringSoon`（11:03:30 firing → 11:07:09 恢复原证书 → 11:07:14 解除，钉钉 firing/resolved 已截图），留档 `reports/security-evidence/drill-disk-tls-20261223/`。排查要点：`blackbox-tls` 目标必须写成 `nginx:443`（TCP 探测器不接受 `https://` scheme），否则探测失败、无 `probe_ssl_earliest_cert_expiry` 指标，规则永不触发。

### 4.1 检查当前证书

```bash
echo | openssl s_client -connect <host>:443 -servername <host> 2>/dev/null | openssl x509 -noout -dates -subject
```

### 4.2 更换证书

**方式 A：校内 CA / 商业证书**

```bash
# 将新证书覆盖到 deploy/compose/nginx/certs/{fullchain.pem,privkey.pem}
sudo cp new/fullchain.pem deploy/compose/nginx/certs/fullchain.pem
sudo cp new/privkey.pem   deploy/compose/nginx/certs/privkey.pem
sudo chmod 600 deploy/compose/nginx/certs/privkey.pem
docker compose exec nginx nginx -t
docker compose exec nginx nginx -s reload      # 热加载，不中断连接
```

**方式 B：自签证书（仅演示/测试）**

```bash
bash scripts/gen-selfsigned.sh "$(pwd)/deploy/compose/nginx/certs"
docker compose exec nginx nginx -t && docker compose exec nginx nginx -s reload
```

**方式 C：k3s + cert-manager**：确认 `Certificate` 资源已自动续期，或 `kubectl -n ai-edu delete certificaterequest --all` 触发重新签发；Ingress 的 TLS Secret 更新后 Traefik 自动热加载。

### 4.3 验证

```bash
echo | openssl s_client -connect <host>:443 -servername <host> 2>/dev/null | openssl x509 -noout -dates
curl -fsS https://<host>/healthz
# 等待 1–2 个抓取周期后确认 TLSCertExpiringSoon 告警恢复
```

---

## 5. 性能劣化（补充场景）

**触发告警**：`ExamSubmitP95High`、`Http5xxRateHigh`。

1. 看 Grafana「AI_EDU 平台总览」：请求速率、P95/P99、5xx、主机 CPU/内存/磁盘、自动测评活动队列/积压年龄/队列事件。
2. `docker stats` / `kubectl -n ai-edu top pods` 找热点；`ai_edu_http_requests_total` 按 path 定位慢接口。
3. 短期：确认 HPA 是否扩容（k3s）；Compose 可临时 `docker compose up -d --scale ai-edu=2`（需去掉固定端口映射）。
4. 数据库：`SELECT pid, state, wait_event_type, query_start, query FROM pg_stat_activity WHERE state <> 'idle';` 查慢查询/锁等待。
5. 若为版本引入，立即 `rollout undo` 回滚；记录到变更日志。

## 6. 告警链路自检（答辩演示脚本）

```bash
# 1) 制造故障：停掉 optics-vlab 或 ai-edu
docker compose stop optics-vlab
# 2) 1 分钟后 Prometheus 进入 firing，Alertmanager 推送，alert-relay 打印/转发企业微信
docker compose logs -f alert-relay
# 3) 恢复
docker compose start optics-vlab
# 4) 演示定位：docker compose ps / logs / 大盘 ServiceDown 面板，最后展示恢复通知
```
