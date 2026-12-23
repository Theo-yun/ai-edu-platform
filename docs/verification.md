# 任务书指标对照与验证状态

> 诚实报告原则：标明每项指标的「实现位置」「验证方式」「当前状态」。
> 无 Docker 依赖的单元测试在 Windows 本机完成；全栈、沙箱、备份、k3s、压测等已在实际 WSL2 环境实测；仅依赖长期运营的项标注「待…」，实测前不填数字。
> 任务书设计任务 / 可展示成果 / 基本要求 / 技术路线的逐条对照（含缺口与优先级）见 `docs/taskbook-checklist.md`。

| # | 任务书指标 | 实现位置 | 验证方式 | 当前状态 |
| --- | --- | --- | --- | --- |
| 1 | 托管试点班级全部在研项目仓库（≥5 个），实名绑定账号 ≥50 个 | Gitea + PostgreSQL（compose/k3s）、`scripts/bootstrap_gitea.py`、`scripts/users.example.json` | Gitea API 统计仓库数；`identities` 表计数 | 代码就绪，数量待虚拟机运营后统计 |
| 2 | 项目仓库 CI 覆盖率 100%，流水线排队时间 P95 ≤2 分钟 | `ci_templates/{python,cpp}/.gitea/workflows/ci.yml`、Runner 配置、`scripts/ci_metrics.py` | Gitea Actions 运行记录导出统计（`python scripts/ci_metrics.py ...`） | **已实测（演示样本 n=10）**：已接入 CI 仓库 3/3（2 模板 + `alice/project-a`）；排队时间 2.2~37.3s（均值 15.1s，保守 P95=**37.3s** ≤120s）；Python 测试覆盖率 **100%**（alice 6 passed / 模板 3 passed，`pytest-cov` 门槛 70%）；明细 `reports/generated/ci-metrics-20261218.json`。长期运营样本需继续累积 |
| 3 | 自动测评已知正确/错误样例判定一致率 100%；故障注入环境故障 100% 判「未判定」 | `packages/grader/`、`packages/ai_edu/grading.py`、`scripts/grader_selftest.py` | `make grader-selftest`（local 后端 5 样例）；`python scripts/grader_selftest.py --backend docker`（生产沙箱 4 样例） | **均已实测 100%**：local 后端 5/5（含 flaky）；生产 Docker 沙箱 4/4（known_good→PASS、known_bad→FAIL、timeout→UNDETERMINED(timeout)、env_fault→UNDETERMINED(environment_fault)；flaky 因每次独立容器跳过）；结果见 `reports/generated/grader-selftest-docker.json` |
| 4 | Webhook 事件到信号入库延迟 ≤1 分钟 | `packages/adapters/gitea.py`、`materialize()` 同步物化 | 对比 Gitea Webhook 响应时间戳与 `signals.occurred_at`/事件 `ingested_at`；`ai_edu_last_ingest_timestamp_seconds` | **已实测（WSL2 全栈）**：alice 实名 push 返回到 `/api/v1/signals` 可见 `code_commit` 用时 2.9s（≤60s） |
| 5 | 重复投递不产生重复信号 | `events.idempotency_key` 内容指纹 + `ON CONFLICT DO NOTHING`；`signals` 按 `signal_id` 去重 | `tests/test_adapter_gitea.py`、`tests/test_events_signals.py` | **已实测通过** |
| 6 | AI_EDU 核心代码改动 0 行，只改适配器；`make check` 通过 | `packages/adapters/gitea.py` 独立于 `packages/ai_edu/`；ruff + compileall | `make check` + `git diff` 核对核心目录变更 | **`make check` 通过**；接入前后 diff 需在虚拟机仓库留证 |
| 7 | SQLite 迁移 PostgreSQL 后 `make replay` 全班结果一致 | `packages/ai_edu/replay.py`（`--against` 跨库比对）、`scripts/migrate_verify.sh`、`docs/deployment.md` §4 | `bash scripts/migrate_verify.sh`（临时 PG 库迁移 + 与 SQLite 基线比对派生摘要） | **已实测一致**：SQLite 基线迁移到临时 PG 库 `ai_edu_migcheck` 后，跨库派生摘要完全一致（digest `25203f33…ba1e8d`，events=13、signals=12、skips=1，`ok=true`），临时库用后即删；结果见 `reports/generated/migration-verify-20261218T005555Z.json` |
| 8 | 学期内服务可用率 ≥99.5% | 双副本/HPA/PDB、健康探针、Prometheus `up` | Grafana 大盘「服务可用率（近 30 天）」；PromQL 导出 | 待长期运行观测 |
| 9 | RPO ≤24h、RTO ≤30 分钟，恢复演练实测 ≥2 次 | `deploy/backup/{backup,restore,drill}.sh`、systemd timer、`BackupStale` 告警 | `drill.sh` 输出 `reports/generated/restore-drill-*.json` | **已实测达标（3 次）**：本地 2 次 RTO **7s/7s**、RPO **7s/8s**（events 35/35、signals 16/16、identities 5/5）；**异地副本 1 次（OneDrive 取回，sha256 一致）RTO 9s、RPO 87s**（events 37/37、signals 18/18、identities 5/5，`rows_match=true`、`replay_consistent=true`，`restore-drill-20261222150551.json`）；报告见 `reports/generated/restore-drill-report-20261218.md` |
| 10 | 滚动更新零停机，回滚 ≤5 分钟 | Helm `maxUnavailable: 0`、readiness、PDB、`rollout undo`；`deploy/k3s/README.md` | `deploy/k3s/drill.sh`：持续探测 `/readyz`，执行 `set image` 与 `rollout undo` 并记录状态码与耗时 | **已实测达标（k3s 单节点）**：滚动更新 **12.37s**（129 次探活 0 失败）、回滚 **15.32s**（156 次探活 0 失败，≤300s），回滚后副本 2/2、镜像恢复 `1.0.0`；报告见 `reports/generated/k3s-rollout-drill-report-20261218.md` |
| 11 | 在线考试 200 并发，提交接口 P95 ≤500ms、错误率 <0.1% | `packages/ai_edu/server.py`、`loadtest/exam.js`、`deploy/compose/nginx/ai-edu.conf` | `k6 run`，记录 summary JSON 到 `reports/generated/` | **已实测达标**：复测 200 VU/5m，P95=**24.82ms**、错误率 **0.00%**（0/23505）、checks 100%（47009/47009）、吞吐 77.76 req/s；首轮 45.18% 503 为 Nginx 单 IP 限流，已整改并复测通过；详见 `docs/capacity-plan.md` §5 |
| 12 | 等保二级技术自查清单逐条结论与证据，整改项闭环 | `docs/security-baseline.md`（含整改台账 R1–R8）、`reports/security-evidence/README.md`、`scripts/collect_security_evidence.sh` | 执行采集脚本输出到 `reports/security-evidence/<时间>/` 并逐条补截图 | 清单与采集脚本已建立；**WSL 实测闭环 R1（ufw）/R3（管理员安全配置四张截图：Gitea 登录页无注册、Gitea 管理后台 6 账号、Grafana 仅 admin、门户 5 次 401 后第 6 次 429+Retry-After）/R4（trivy 两轮扫描：HIGH 64→53、CRITICAL 0，基础镜像固定 digest）/R5（timer+OneDrive 异地恢复）/R6（审计只追加触发器）/R7（NetworkPolicy+钉钉告警实推）**；剩余 R2/R8 书面说明（见 `docs/taskbook-checklist.md` 第九节） |
| 13 | 交付：论文、Runbook、基础设施代码仓库、演示视频、技术博客 2 篇 | `docs/runbook.md`、本仓库、`docs/blog/01…`、`docs/blog/02…`；论文与视频另交 | — | Runbook/代码/博客已就绪；论文与视频待完成 |

## 本机实测记录（2026-12-17，Windows 11，Python 3.13）

- `python -m pytest`：35 passed（事件幂等、实名跳过、信号派生、重放、判分模型、执行器及 docker 命令路径改写、HTTP 接口、前端聚合/逐题结果接口、下钻详情与筛选接口；RBAC：认证/会话/CSRF/登录锁定、角色权限与学生数据范围、用户管理、审计日志、Gitea OAuth 流程；审计日志只追加触发器）
- `python -m ruff check`：All checks passed
- `python scripts/seed_demo.py --reset`：events=13，signals=12（code_commit=4，build_test=8），identity_skips=1
- `python -m packages.ai_edu.replay`：ok=true，摘要 `25203f3339b63f84fbd8e6870701ed43c2a1981ef504ab8624fe44fd36ba1e8d` 前后一致
- `python scripts/grader_selftest.py`：consistency=100.0%（5/5）

## WSL2 全栈实测记录（2026-12-18，Ubuntu 24.04 + Docker Compose）

- 全栈 13 个容器运行；Gitea 1.22.3 + act_runner 在线；`class-2301/template-python`（commit e16a561）与 `template-cpp`（commit 8c27811）CI 全绿。
- Webhook 与 CI 上报打通：模板仓库与 `alice/project-a` 均配置 `http://ai-edu:8080/webhooks/gitea` + `AI_EDU_WEBHOOK_SECRET`；
  因 Gitea 1.22.3 不支持 `workflow_run` Webhook，模板新增 `report-ci-result` 作业做 HMAC 上报（见 `docs/ci-grading.md`）。
- 端到端（alice 实名账号 `alice@stu.edu.cn`，commit `22cc8cd`）：
  - `git push` 返回后 2.9s 在 `/api/v1/signals?account=alice&type=code_commit` 查到 `code_commit` 信号；
  - Gitea Actions run #2：`lint` 12s、`test` 7s、`assess` 6s、`report-ci-result` 3s 全部 success；
  - `/api/v1/signals?account=alice` 出现 `build_test`（repo=`alice/project-a`，run_id=40，conclusion=success）；
  - 取数时 Prometheus：`ai_edu_webhook_deliveries_total{result="accepted"}=20`、`ai_edu_signals_ingested_total{event_type="commit.pushed"}=16`、`{event_type="ci.completed"}=4`。
- k6 v2.4.0 首轮 200 VU 压测（5m）：P95=46.99ms、吞吐 77.74 req/s、错误率 45.18%（全部为 Nginx 503 限流，AI_EDU 侧 0 个 500）；
  新增 `/api/v1/exams/` 限流区并 reload 后复测（5m02s）：**P95=24.82ms、错误率 0.00%、checks 100%（47009/47009）、吞吐 77.76 req/s，k6 exit 0**；
  结果与根因见 `docs/capacity-plan.md` §5、`reports/generated/k6-summary-20261218*.json` 与 `reports/generated/loadtest-report-20261218.md`。
- 备份与恢复演练（2 次，`deploy/backup/backup.sh` + `drill.sh`）：RTO 7s/7s、RPO 7s/8s，
  恢复库与源库行数一致（events 35、signals 16、identities 5），`replay_consistent=true`；
  首次因 WSL 主机缺 `psycopg` 将回放误记为 false，已给 `drill.sh` 增加容器回退（`replay_backend=container:ai-edu`）；
  原始 JSON 见 `reports/generated/restore-drill-20261217165559.json`、`restore-drill-20261217165608.json`，报告见 `restore-drill-report-20261218.md`。
- k3s / Helm 滚动更新与回滚演练（`deploy/k3s/drill.sh`，k3s v1.37.4+k3s1 + Helm v3.16.2，2 副本、`maxUnavailable: 0`、NodePort 探活）：
  滚动更新 1.0.0→1.0.1 **12.37s / 129 次探活 0 失败**；`rollout undo` 回滚 **15.32s / 156 次探活 0 失败**；
  回滚后 `current_image=ai-edu/platform:1.0.0`、副本 2/2（rev 3），`meets_target=true`；
  排障：k3s 内置 containerd 需单独配 `/etc/rancher/k3s/registries.yaml` 镜像加速，`prometheusrule.yaml` 中 Prometheus 占位符需 Helm 转义；
  原始 JSON 见 `reports/generated/k3s-rollout-drill-20261217T171506Z.json`，报告见 `k3s-rollout-drill-report-20261218.md`。
- CI 指标采集（`scripts/ci_metrics.py`，采集 `alice/project-a`、`template-python`、`template-cpp` 共 10 次运行）：
  排队时间（提交时间 → runner 收到任务）2.2~37.3s，均值 15.1s、保守 P95 37.3s（≤120s）；
  Python 仓库测试覆盖率 100%（alice 6 passed / 模板 3 passed），C++ 模板为编译+断言测试无覆盖率概念；
  明细见 `reports/generated/ci-metrics-20261218.json`。
- 判分一致性（`python scripts/grader_selftest.py --backend docker --json-out reports/generated/grader-selftest-docker.json`）：
  生产沙箱 4/4 一致（100%），`known_good` PASS、`known_bad` FAIL(deterministic_assertion_failure)、
  `timeout` UNDETERMINED(timeout)、`env_fault` UNDETERMINED(environment_fault)；`flaky` 因 docker 每次独立容器跳过；
  首轮 2/4 的根因是 `DockerRunner` 未把宿主机绝对路径改写为容器挂载点 `/workspace`，已修复并补单测。
- 真实 PostgreSQL 迁移跨库校验（`bash scripts/migrate_verify.sh`）：SQLite 基线（events=13、signals=12、skips=1）
  迁入临时 PG 库 `ai_edu_migcheck` 后，与 SQLite 基线派生摘要完全一致（digest `25203f3339b63f84fbd8e6870701ed43c2a1981ef504ab8624fe44fd36ba1e8d`，`ok=true`），
  临时库用后即删；容器启用只读根文件系统导致 `docker cp` 失败，已改为 stdin 写入容器 `/tmp` tmpfs；
  结果见 `reports/generated/migration-verify-20261218T005555Z.json`。

## 门户下钻与布局优化验证（2026-12-22，本机预览）

- 后端新增只读下钻接口：`GET /api/v1/repos/{owner}/{name}`、`GET /api/v1/accounts`、`GET /api/v1/accounts/{account}`；`/api/v1/signals` 增加 `repo/date/event` 过滤，`/api/v1/events` 增加 `repo/event`，`/api/v1/assessments` 增加 `repo` 过滤，非法日期返回 400，未知仓库/账号返回 404。
- 前端新增「学习账号」页、仓库详情页与账号详情页；总览 KPI、趋势柱、结论环图、动态项可下钻；信号/事件/测评筛选条件同步到 URL hash，支持刷新与分享；详情抽屉内可继续下钻到账号/仓库/来源事件。
- 本机 `python -m pytest` **30 passed**、`ruff check` 通过、`node --check` 4 个 JS 文件通过；用临时 SQLite 预览库与无头 Chrome 验证总览/账号列表/账号详情/仓库详情/信号筛选/事件流/自动测评/运维页布局与下钻链接。

## 角色权限（RBAC）验证（2026-12-22，本机预览）

- 后端新增：`packages/ai_edu/authz.py`（角色/权限唯一事实来源）、`auth.py`（PBKDF2-HMAC-SHA256 口令、`auth_sessions`/`auth_lockouts`/`oauth_states`/`audit_log`、用户管理、Gitea OAuth2）、`scripts/seed_users.py`（初始化 admin/teacher/学生账号）；`server.py` 在 HTTP 层统一执行「认证 401 → CSRF 403 → 角色权限 403 → 数据范围（学生强制本人，越权 403）」，新增 `/api/v1/auth/*`、`/api/v1/users*`、`/api/v1/audit`。
- 自动化测试：`python -m pytest` **35 passed**（较上轮 +5，含审计日志只追加触发器用例），其中 `tests/test_api.py` 10 个用例覆盖未登录 401、登录/登出/会话、CSRF 缺失或错误 403、连续失败 429 锁定、角色权限矩阵、学生数据范围与伪造学号被拒、管理员用户增改/重置密码/最后一个管理员保护、审计查询、Gitea OAuth 回调流程与开放重定向防护；`ruff check packages tests scripts` 全部通过，`node --check` 4 个 JS 文件通过。
- 前端验证（临时 SQLite 库 `seed_demo.py` + `seed_users.py`，无头 Chrome 1440×1000 实测，无 JS 异常/控制台错误）：
  - 登录页（浅色/深色主题）：品牌介绍 + 登录表单 + 显示/隐藏密码 + 主题切换 + 会话有效期提示；
  - 管理员 `admin`：导航 11 项，用户与权限页展示 7 个用户/角色筛选/权限矩阵（13 项权限 × 3 角色），新建用户弹窗、重置密码/停用（当前登录账号禁用停用）；审计日志页展示登录与用户创建记录、统计卡、动作/结果/操作者过滤；架构页新增 RBAC 权限矩阵；
  - 教师 `teacher`：导航 9 项（无「用户与权限」「审计日志」），直接访问 `#/users` 显示「无权访问」页；自动测评页可写入/重跑演示（`assessments.write`）；
  - 学生 `alice`：导航 7 项（无「学习账号」列表、运维、用户、审计），`#/accounts` 显示无权访问；总览切换为个人范围（仅展示本人事件/信号/测评，KPI 第 3 张改为「本人账号」）；自动测评页隐藏写入演示并显示只读说明；在线考试页学号只读并预填 `2328921001`（提示「已按登录身份绑定学号」，服务端仍会拒绝伪造学号）。
- 脚本适配登录：`loadtest/exam.js` 先登录再取题/提交并附带 `X-CSRF-Token`；`scripts/demo_check.sh` 与 `scripts/smoke_rounds.py` 读取 `.env`/环境变量中的演示账号登录后校验受保护接口，并检查未登录访问返回 401；本机已验证登录 200、未登录 401、`smoke_rounds.py` 登录成功（本地预览缺少 `/ai-edu/readyz` 与 `/vlab/healthz`，失败项均为这两个未启动的服务）。
- 待 WSL 重建 `ai-edu` 镜像并重建 `nginx` 后，按「部署 → seed_users.py → demo_check.sh / 各角色页面」回归；旧库首次升级必须先执行 `seed_users.py` 创建门户用户。

## 等保整改与监控补齐（2026-12-22 第二轮，本机配置校验）

- 审计日志只追加：`packages/ai_edu/db.py` 新增 SQLite 触发器 `audit_log_no_update/no_delete` 与 PostgreSQL 触发器 `audit_log_no_update_delete/no_truncate`；`tests/test_api.py::test_audit_log_append_only_triggers` 验证 UPDATE/DELETE 被拒且记录不变；本机 `pytest` **35 passed**、`ruff check` 通过。
- 等保证据采集：新增 `scripts/collect_security_evidence.sh`（只读采集主机/防火墙/监听端口/容器安全上下文/镜像摘要/TLS/PostgreSQL SSL 与审计触发器/k3s NetworkPolicy/备份与定时器/告警配置，输出 `reports/security-evidence/<时间>/` + `summary.txt`），`bash -n` 通过并在本机空环境试跑；`reports/security-evidence/README.md` 给出 R1–R8 与手动截图清单；`docs/security-baseline.md` 结论与台账已同步。
- k3s 补齐：新增 `deploy/k3s/manifests/optics-vlab.yaml`（1 副本 Deployment+Service，restricted 安全上下文、只读根文件系统）与 `manifests/networkpolicy.yaml`（默认拒绝入站 + 命名空间内互访 + kube-system 入站），已纳入 `kustomization.yaml`；YAML 解析通过。
- 容器监控：Compose 新增 `cadvisor`（仅 backend 网络、不发布端口）、Prometheus 新增 `cadvisor` 抓取任务、新增 Grafana 面板 `ai-edu-containers.json`（容器 CPU/内存/网络/磁盘 + 4 个统计卡）、告警规则新增 `ContainerMemoryHigh` 与 `ContainerDown`；YAML/JSON 解析通过。
- 定时备份：新增 `deploy/backup/ai-edu-backup.{service,timer}` 与 `ai-edu-backup.env.example`（每日 02:15、Persistent），`docs/deployment.md` §2.3 补充安装命令；`scripts/demo_check.sh` 容器清单加入 cadvisor。
- 待 WSL 实测：`docker compose up -d` 拉起 cadvisor（默认镜像 `gcr.m.daocloud.io/cadvisor/cadvisor:v0.49.1`，日志显示 gcr.io 直连超时故改用镜像源；海外可用 `CADVISOR_IMAGE=gcr.io/cadvisor/cadvisor:v0.49.1` 覆盖）、`kubectl apply -k deploy/k3s` 验证 optics-vlab/NetworkPolicy、`collect_security_evidence.sh` 采集真实输出、`ufw`/trivy/异地备份按台账补齐。

## WSL2 第三轮实测（2026-12-22 深夜：等保 R1/R5/R6/R7 与告警推送闭环）

- **k3s 部署验收**：`optics-vlab` 导入镜像后 `1/1 Running`，`/healthz` 返回 `{"status":"ok"}`；`gitea` 由 root 版换为 `gitea/gitea:1.22.3-rootless`（`workingDir` 方案无效，根因是 `s6-svscan` 在 scandir `/etc/s6` 创建 `.s6-svscan/lock`）并修正 local-path 卷属主后 `1/1 Running`、0 重启，`port-forward` 访问 `gitea http=200`，`/api/healthz` 返回 `status=pass`（`cache:ping`、`database:ping` 均 pass）；`ai-edu`×2、`postgres-0`、`gitea`、`optics-vlab` 共 5 个 Pod 全部 Running。
- **R1 主机防火墙**：WSL 安装并启用 `ufw`（default deny incoming / allow outgoing，放行 22/80/443），重采证据摘要变为 `[OK] R1`。
- **R5 定时备份 + 异地**：安装 `deploy/backup/ai-edu-backup.{service,timer}` 到 `/etc/systemd/system/`，`/etc/default/ai-edu-backup` 配置 PostgreSQL 连接、备份目录与 rclone 远端（OneDrive 同步目录 `C:\Users\闫雲箫\OneDrive\ai-edu-offsite`）；手动运行 `ai-edu-backup.service` 返回 `status=0/SUCCESS`，生成 `ai_edu_20261222T150433Z.dump`（1,180,764 B）+ `.sha256` 并同步到 OneDrive；`systemctl list-timers` 下次执行 `2026-12-23 02:15:26 CST`。
- **异地副本恢复演练**：从 OneDrive 拉回备份到 `/tmp/offsite-restore`，`offsite_sha256_match=yes`；`drill.sh` 建临时库恢复后校验：RTO **9s**、RPO **87s**、events 37/37、signals 18/18、identities 5/5、`rows_match=true`、`replay_consistent=true`（`replay_backend=container:ai-edu`），报告 `reports/generated/restore-drill-20261222150551.json`。
- **R6 审计只追加**：WSL PostgreSQL 证据采集确认 `audit_log_no_update_delete` / `audit_log_no_truncate` 触发器存在（摘要 `[OK] R6`）。
- **R7 NetworkPolicy + 告警实推**：k3s 中存在 `default-deny-ingress`、`allow-intra-namespace`、`allow-ingress-controller` 3 条 NetworkPolicy（摘要 `[OK] R7`）；`alert-relay` 切换 `ALERT_MODE=dingtalk` 并接入钉钉自定义群机器人（关键词「告警」），停 `optics-vlab` 约 100s 后钉钉收到 `AI_EDU 告警 [firing] 共 1 条`（`ServiceDown` critical `optics-vlab:8090`），恢复后收到 `[resolved]`；截图归档 `reports/security-evidence/drill-service-down-20261222/`。
- **证据脚本修正**：镜像摘要改为优先 `docker compose config --images` 并过滤 `#/$` 回显行，消除 WARN 误报；cAdvisor 默认镜像走 `gcr.m.daocloud.io` 镜像源；`sudo -n ufw status` 在 sudo 缓存过期后会失败，脚本新增读取 `/etc/ufw/ufw.conf`（`ENABLED=yes`）与 `systemctl is-active/enabled ufw` 作为 R1 判定依据，并在 `10-backup-and-schedule.txt` 同时检出 `ai-edu-backup.timer` 与 rclone remote 时把 R5 判为 `[OK]`（需在 WSL 以普通用户执行一次 `rclone config create ai-edu-onedrive local`，使 `rclone listremotes` 在非 root 下可见）。
- **R4 漏洞扫描（2026-12-23）**：以容器方式运行 `aquasec/trivy:0.58.2`（漏洞库经 DaoCloud 镜像 `ghcr.m.daocloud.io/aquasecurity/trivy-db`）扫描 `ai-edu/platform:1.0.0`（Debian 13.8 基础镜像）：首轮 **HIGH 64 / CRITICAL 0**（去重 21 个 CVE）；`docker pull python:3.12-slim`（新 digest `sha256:d34834…e7eb70c14`）重建镜像后复扫 **HIGH 53 / CRITICAL 0**（去重 16 个 CVE），消除 5 个 `fixed` 项（openssl/libssl 2 项、libzstd1、glibc、shadow），剩余全部为 `affected/fix_deferred`（上游 Debian 13 尚无修复）；应用层 Python 包两轮均无 HIGH/CRITICAL；三个 Dockerfile 基础镜像已固定该 digest；记录与处置/复扫计划见 `reports/security-evidence/r4-trivy/`。
- **R3 管理员安全配置（2026-12-23）**：归档四张截图——`R3-gitea-login.png`（登录页无注册入口，`DISABLE_REGISTRATION=true`）、`R3-gitea-admin-users.png`（管理后台 6 个账号，`gitadmin` 为管理员；经 localhost 访问时的 ROOT_URL 提示属正常）、`R3-grafana-users.png`（仅 `admin`，`GF_USERS_ALLOW_SIGN_UP=false`）、`R3-portal-lockout-429.png`（已存在账号 `teacher` 前 5 次 `HTTP 401`、第 6 次 `HTTP/2 429` + `retry-after: 600` + 「登录失败次数过多，请 10 分钟后再试」；不存在的用户名不计数以防枚举/恶意锁定；验证后已清理锁定记录 `DELETE 1`）。Gitea 无内置失败锁定，以关闭公开注册 + 管理员建号 + 强口令控制，如实记录。
- **剩余**：R2/R8 书面说明；任务书试点规模、Git 仓库与核心 0 行改动证据、磁盘写满/证书过期演练、论文/视频/周报。

## 常用验证命令（WSL2 仓库根目录）

```bash
# 1) 全栈拉起
cd deploy/compose && docker compose up -d --build
# 2) 单测 + 自测（在仓库根目录）
python3 -m pip install -r requirements-dev.txt && make check && make test && make replay && make grader-selftest
# 2.1) 初始化门户 RBAC 用户（compose 环境；首次部署或旧库升级后必须执行）
cd deploy/compose && set -a && . ./.env && set +a && cd ../..
docker compose -f deploy/compose/docker-compose.yml exec ai-edu python scripts/seed_users.py \
  --admin-password "$AI_EDU_ADMIN_PASSWORD" --teacher-password "$AI_EDU_TEACHER_PASSWORD" \
  --student-password "$AI_EDU_STUDENT_PASSWORD"
# 2.2) 演示自检与只读冒烟（读取 .env 的 AI_EDU_DEMO_USER / AI_EDU_DEMO_PASSWORD 登录）
bash scripts/demo_check.sh
python3 scripts/smoke_rounds.py --base https://localhost --rounds 3 --requests 60
python3 scripts/grader_selftest.py --backend docker --json-out reports/generated/grader-selftest-docker.json
# 3) 真实 PG 临时库迁移与跨库比对
bash scripts/migrate_verify.sh
# 4) 备份与演练
deploy/backup/backup.sh && deploy/backup/drill.sh
# 5) 压测（需登录账号；教师账号可保留随机学号负载；需传入 X-CSRF-Token，脚本已自动处理）
k6 run -e BASE_URL=https://<host> -e EXAM_USERNAME=teacher -e EXAM_PASSWORD='<teacher 口令>' loadtest/exam.js
# 6) 故障演练（答辩演示）
docker compose stop optics-vlab   # 观察告警；再 start 观察恢复
```
