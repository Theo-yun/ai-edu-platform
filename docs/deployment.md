# 部署手册

> 所有命令中的密码、Token 请替换为真实值，且不要写入仓库。生产变更请登记到 `docs/change-log.md`。

## 1. 虚拟机准备（Ubuntu 22.04/24.04）

建议规格：4 vCPU / 8 GB 内存 / 80 GB 磁盘；在线考试压测与监控同机时可临时升到 8C16G。

```bash
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 make git curl openssl postgresql-client rclone
sudo usermod -aG docker "$USER" && newgrp docker
sudo sysctl -w vm.max_map_count=262144   # 可选：k3s/ES 类负载需要
```

## 2. Docker Compose 单机全栈

```bash
cd deploy/compose
cp .env.example .env
vim .env                                  # 必改：POSTGRES_PASSWORD、AI_EDU_DB_URL 中密码、各类密钥
bash ../../scripts/gen-selfsigned.sh "$(pwd)/nginx/certs"
mkdir -p data/backup-metrics
docker compose up -d --build
docker compose ps
```

健康检查：

```bash
curl -fsS http://127.0.0.1:3000/api/healthz        # Gitea
curl -fsS http://127.0.0.1:8080/healthz            # 仅容器网络内；宿主机访问走 Nginx
curl -fsS http://127.0.0.1:9090/-/healthy          # Prometheus
curl -fsS http://127.0.0.1:9093/-/healthy          # Alertmanager
curl -fsS http://127.0.0.1:3001/api/health         # Grafana
curl -fsS http://127.0.0.1:3100/ready              # Loki
curl -kfsS https://127.0.0.1/healthz               # Nginx → AI_EDU
curl -kfsS https://127.0.0.1/vlab/                 # Nginx → optics-vlab
```

> 容器内 `ai-edu` 的端口未映射到宿主机，只经 Nginx 暴露 HTTPS；`/metrics` 在 Nginx 层直接 403。

### 2.0 数据库隔离（真实试点必须确认）

新版 `.env.example` 默认创建两个独立逻辑库与角色：

- AI_EDU：`POSTGRES_DB=ai_edu`，账号 `POSTGRES_USER=ai_edu`；
- Gitea：`GITEA_DB_NAME=gitea`，账号 `GITEA_DB_USER=gitea`。

`deploy/compose/postgres/init-gitea-db.sh` 只在 PostgreSQL **首次初始化空数据卷**时执行，自动创建 Gitea 角色与库。
旧演示环境未设置 `GITEA_DB_*` 时，Compose 自动回退到原共享库模式，不会破坏已有数据。

真实试点建议使用全新数据卷和全新 `.env`，不要复用演示库。升级已有共享库属于数据迁移，应先加密备份，再在维护窗口执行并验证 Gitea 登录、仓库和 Actions。

### 2.1 初始化 Gitea

```bash
set -a; source .env; set +a
# 必须以容器内 git 用户执行；root 运行 gitea CLI 会被拒绝（Gitea is not supposed to be run as root）
docker compose exec -u git gitea gitea admin user create --admin \
  --username "$GITEA_ADMIN_USER" --password "$GITEA_ADMIN_PASSWORD" \
  --email "$GITEA_ADMIN_EMAIL" --must-change-password=false

# 浏览器登录 Gitea → 设置 → 应用 → 生成令牌（权限：write:organization write:repository admin:user）
export GITEA_TOKEN=<上一步生成的令牌>
python3 ../../scripts/bootstrap_gitea.py \
  --base-url http://127.0.0.1:3000 --token "$GITEA_TOKEN" \
  --org class-2301 --users ../../scripts/users.example.json
```

创建 Webhook（每个学生仓库或组织级均可）：
- 目标地址（Gitea 容器内直连，推荐）：`http://ai-edu:8080/webhooks/gitea`；经 Nginx 对外则为 `https://<域名>/webhooks/gitea`。
- 内容类型 `application/json`，密钥 = `.env` 的 `AI_EDU_WEBHOOK_SECRET`，事件勾选 **Push**。
- Gitea 1.22.3 没有 `workflow_run` Webhook 事件，CI 完成结果由流水线 `report-ci-result` 作业主动 HMAC 上报（见 `docs/ci-grading.md` §1）；
  每个需要产生 `build_test` 信号的仓库还要配置 Actions Secret `AI_EDU_WEBHOOK_SECRET`（新建仓库不会继承）：

```bash
# 以班级模板仓库为例；$GITEA_TOKEN 需有仓库管理权限
curl -X PUT -H "Authorization: token $GITEA_TOKEN" -H "Content-Type: application/json" \
  -d "{\"data\":\"$AI_EDU_WEBHOOK_SECRET\"}" \
  "http://127.0.0.1:3000/api/v1/repos/class-2301/template-python/actions/secrets/AI_EDU_WEBHOOK_SECRET"
curl -X POST -H "Authorization: token $GITEA_TOKEN" -H "Content-Type: application/json" \
  -d "{\"type\":\"gitea\",\"active\":true,\"events\":[\"push\"],\"config\":{\"url\":\"http://ai-edu:8080/webhooks/gitea\",\"content_type\":\"json\",\"secret\":\"$AI_EDU_WEBHOOK_SECRET\"}}" \
  "http://127.0.0.1:3000/api/v1/repos/class-2301/template-python/hooks"
```

> 坑位记录：`bootstrap_gitea.py` 上传模板前请确认 `ci_templates/` 下没有 `.ruff_cache`、`.pytest_cache`、`__pycache__` 等本地缓存目录（Python 模板已补 `.gitignore`），否则会被当成模板文件提交并触发多余 CI。

创建 Runner 注册令牌（Gitea 管理后台 → 操作 → Actions → Runner → 创建令牌），写入 `.env` 的 `GITEA_RUNNER_TOKEN` 后
`docker compose up -d gitea-runner`。Runner 会以 Docker 容器执行 CI 作业。

### 2.2 身份实名绑定与演示数据

```bash
# 在宿主机向 AI_EDU 的 PostgreSQL 写入实名映射与题库
docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -c "INSERT INTO identities(email, account, student_no, display_name) VALUES ('alice@stu.edu.cn','alice','2328921001','林晓') ON CONFLICT DO NOTHING"
```

或直接运行 `AI_EDU_DB_URL=postgresql://... python3 scripts/seed_demo.py`。

### 2.3 自动备份

```bash
# 宿主机 crontab -e
15 2 * * * cd /opt/ai-edu/ai-edu-platform && DATABASE_URL='postgresql://ai_edu:<密码>@127.0.0.1:5432/ai_edu' GITEA_DATABASE_URL='postgresql://gitea:<密码>@127.0.0.1:5432/gitea' BACKUP_RCLONE_REMOTE='<rclone远端>:ai-edu-backups' deploy/backup/backup.sh >> /var/log/ai-edu-backup.log 2>&1

0 3 1 * * cd /opt/ai-edu/ai-edu-platform && DATABASE_URL='postgresql://ai_edu:<密码>@127.0.0.1:5432/ai_edu' BACKUP_DIR=/var/backups/ai-edu deploy/backup/drill.sh >> /var/log/ai-edu-drill.log 2>&1
```

也可改用 systemd timer（与 crontab 二选一）：`deploy/backup/ai-edu-backup.service` 每日 02:15 触发，变量放 `/etc/default/ai-edu-backup`（参考 `ai-edu-backup.env.example`）：

```bash
sudo install -m 600 deploy/backup/ai-edu-backup.env.example /etc/default/ai-edu-backup   # 修改 DATABASE_URL / GITEA_DATABASE_URL / BACKUP_RCLONE_REMOTE
sudo cp deploy/backup/ai-edu-backup.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now ai-edu-backup.timer
systemctl list-timers ai-edu-backup.timer
```

Compose 的 `postgres` 已通过 `127.0.0.1:5432:5432` 仅对宿主机回环暴露端口，供 systemd timer/crontab 里的 `pg_dump`/`psql` 直连（`docker compose up -d postgres` 后生效）；若未映射，可将备份脚本放进一次性容器执行：

```bash
docker compose run --rm -v /var/backups/ai-edu:/var/backups/ai-edu -v /var/lib/ai-edu-backup:/var/lib/ai-edu-backup \
  --entrypoint bash ai-edu -c 'apt-get update -qq && apt-get install -y -qq postgresql-client >/dev/null && bash /app/deploy/backup/backup.sh'
```

> 生产建议直接使用宿主机安装的 PostgreSQL 客户端或 `postgres:16` 镜像，并把 `/var/lib/ai-edu-backup` 挂到 node-exporter 的 textfile 目录（compose 已配置 `./data/backup-metrics`）。

启用分库并配置 `GITEA_DATABASE_URL` 后，备份脚本会同时处理 `ai_edu_<时间>` 与 `gitea_<时间>` 两个归档，分别做
`pg_restore --list` 与 SHA-256 校验，并一起复制到异地。默认 `BACKUP_ENCRYPTION=none` 保持旧部署兼容；真实数据必须按 `docs/backup-restore-drill.md` §2.1 设置 `BACKUP_ENCRYPTION=age`，把恢复私钥与备份分开保管。

## 3. k3s + Helm 部署

完整步骤见 `deploy/k3s/README.md`。要点：

```bash
kubectl apply -k deploy/k3s           # 命名空间、Postgres、Gitea、占位 Secret
helm upgrade --install ai-edu deploy/helm/ai-edu -n ai-edu -f deploy/helm/ai-edu/values-prod.yaml --wait
kubectl -n ai-edu rollout status deploy/ai-edu
```

滚动更新与回滚：

```bash
kubectl -n ai-edu set image deploy/ai-edu ai-edu=registry.class2301.edu.cn/ai-edu/platform:1.0.1
kubectl -n ai-edu rollout status deploy/ai-edu --timeout=120s
# 回滚
kubectl -n ai-edu rollout undo deploy/ai-edu
```

零停机要点：`maxUnavailable: 0`、`maxSurge: 1`、readiness 探针 `/readyz`、preStop 5s、`terminationGracePeriodSeconds: 30`、PDB `minAvailable: 1`、HPA 最少 2 副本。

## 4. SQLite → PostgreSQL 迁移与 `make replay` 校验

SQLite 的适用范围仅限本地开发与单测；生产与验收使用 PostgreSQL。

```bash
# 1) 迁移前：旧 SQLite 库重放校验
AI_EDU_DB_URL=sqlite:///./data/ai_edu.db make replay

# 2) 导出事件、实名、题库到新 PostgreSQL（结构由 AI_EDU 启动时自动创建）
python3 - <<'PY'
import os, json
from packages.ai_edu.db import Database
src = Database("sqlite:///./data/ai_edu.db")
dst = Database(os.environ["AI_EDU_DB_URL"]); dst.init_schema()
for r in src.query("SELECT * FROM events ORDER BY seq"):
    r.pop("seq", None)
    dst.insert_ignore("events", r, ["idempotency_key"])
for r in src.query("SELECT * FROM identities"):
    dst.insert_ignore("identities", r, ["email"])
for r in src.query("SELECT * FROM exam_questions"):
    dst.insert_ignore("exam_questions", r, ["question_id"])
print("copied", dst.query_one("SELECT count(*) AS c FROM events"))
PY

# 3) 迁移后：派生表重算 + 与 SQLite 基线比对摘要（必须一致）
python3 -m packages.ai_edu.replay --db "$AI_EDU_DB_URL" --against sqlite:///./data/ai_edu.db
# 4) 对新 PostgreSQL 库再做一次重放校验
AI_EDU_DB_URL="$AI_EDU_DB_URL" python3 -m packages.ai_edu.replay
```

> 验收标准：两次输出 `"ok": true`，且 summary 中 signals / skips / code_commit / build_test 计数一致。把输出粘贴到 `reports/` 留存。

## 5. 监控与告警

- Prometheus 抓取：`ai-edu:8080/metrics`、`optics-vlab:8090/metrics`、node-exporter、blackbox（HTTP 探测与证书有效期）。
- 告警路由：Prometheus → Alertmanager → `alert-relay:9095` → 企业微信/钉钉机器人（`.env` 中 `ALERT_WEBHOOK_URL` 留空时只打印日志）。
- Grafana 已自动配置数据源与「AI_EDU 平台总览」大盘（`deploy/compose/grafana/dashboards/ai-edu-overview.json`）。
- 验证告警链路：`docker compose stop ai-edu` → 1 分钟后应收到 `ServiceDown`（同时触发可用率下降），`docker compose start ai-edu` 恢复后会收到 resolved。

## 6. 压测

```bash
# 安装 k6（https://k6.io/docs/get-started/installation/）后
k6 run -e BASE_URL=https://127.0.0.1:8080 -e EXAM_ID=midterm-2026 loadtest/exam.js --insecure-skip-tls-verify
# 或针对 Nginx HTTPS
k6 run -e BASE_URL=https://<域名> loadtest/exam.js
```

记录摘要中的 `http_req_duration{name:exam_submit}` P95、`http_req_failed`、迭代次数与主机规格，填入 `docs/capacity-plan.md` 实测栏。

## 7. 常见问题

- **Gitea 启动报数据库连接失败**：检查 `.env` 中 `AI_EDU_DB_URL` 密码与 `POSTGRES_PASSWORD` 是否一致，`docker compose logs postgres gitea`。
- **Runner 不接单 / 作业日志报 `Could not resolve host: gitea`**：确认 `GITEA_RUNNER_TOKEN` 是 Runner 注册令牌而非 API Token；`docker compose logs gitea-runner` 确认已注册；确认 Runner 标签与工作流 `runs-on` 匹配（`ubuntu-latest`）。若 Checkout 步骤报 `Could not resolve host: gitea`，是 `gitea-runner/config.yaml` 中 `container.network` 仍为默认 `bridge`，作业容器加入默认 bridge 后无法解析 compose 服务名：compose 顶层 `name: ai-edu`，backend 网络名为 `ai-edu_backend`，把 `container.network` 改为 `ai-edu_backend` 后 `docker compose restart gitea-runner`。不确定网络名时执行 `docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}' $(docker compose ps -q gitea-runner)` 查看。
- **Webhook 401**：Gitea 中配置的密钥与 `AI_EDU_WEBHOOK_SECRET` 不一致；可在 Prometheus 观察 `ai_edu_webhook_deliveries_total{result="bad_signature"}`。
- **Compose 报 `path / is mounted on / but it is not a shared or slave mount`**：WSL2 / 部分容器化环境根挂载点非 shared，`node-exporter` 的 `/:/host:ro,rslave` 会被拒绝；仓库默认已改为 `/:/host:ro`（物理机如需递归传播可 `sudo mount --make-rshared /` 后自行加回 `rslave`）。
- **Grafana 报 `ERR_TOO_MANY_REDIRECTS`**：`GF_SERVER_ROOT_URL` 带 `/monitor/` 子路径时必须同时设置 `GF_SERVER_SERVE_FROM_SUB_PATH=true`（compose 已配置）；访问 `http://localhost:3001` 会自动跳到 `/monitor/login`，经 Nginx 则用 `https://localhost/monitor/`。
- **Actions 克隆 Action 时报 `lookup gitea.com on 127.0.0.1:53: no such host`（或卡在 `cloning https://gitea.com/actions/...`）**：WSL2 启用 systemd 后 `/etc/resolv.conf` 指向 systemd-resolved 的 `127.0.0.53`，Docker 容器的 DNS 转发到回环地址失败。在 `/etc/docker/daemon.json` 中增加 `"dns": ["223.5.5.5", "119.29.29.29"]` 后 `sudo systemctl restart docker`（容器为 `restart: unless-stopped` 会自动拉起，未起全则 `docker compose up -d`）；验证：`docker compose exec ai-edu python -c "import socket; print(socket.gethostbyname('gitea.com'))"`，能返回 IP 即可重跑 workflow。
- **Actions 拉取 GitHub 超时（`Get "https://github.com/actions/...": i/o timeout`）**：Gitea 1.20+ 的 `[actions] DEFAULT_ACTIONS_URL` 只接受 `github` 或 `self`，填自定义 URL 会报不支持并回退 GitHub。本仓库 CI 模板已改为显式完整地址（`uses: https://gitea.com/actions/checkout@v4`），可从 `gitea.com`（国内可直连）拉取；已有仓库需同步更新 `.gitea/workflows/ci.yml`（可重跑 `bootstrap_gitea.py` 幂等更新模板文件）后再重新运行 workflow。`setup-python` 会从 `github.com/actions/python-versions` 下载解释器（国内超时），模板已移除该 Action，改用 runner 镜像自带 `python3`、pip 指向清华 TUNA、apt 指向 USTC 镜像，并且不再上传制品（仅保留 `checkout` 一个远程 Action）。act_runner 首次从 gitea.com 克隆 Action 采用完整克隆，可能耗时数分钟（日志停在 `cloning https://gitea.com/actions/...` 属正常，耐心等待即可；缓存位于 runner 容器 `/root/.cache/act`，之后复用；不要随意 `--force-recreate` runner）。C++ 模板的 `clang-format` 检查按 Ubuntu 自带 clang-format 21 格式化。
- **Nginx 502**：检查目标服务是否 healthy；`/metrics` 返回 403 属于预期安全策略。
