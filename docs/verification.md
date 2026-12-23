# 任务书指标对照与验证状态

> 诚实报告原则：标明每项指标的「实现位置」「验证方式」「当前状态」。
> 无 Docker 依赖的单元测试在 Windows 本机完成；全栈、沙箱、备份、k3s、压测等已在实际 WSL2 环境实测；仅依赖长期运营的项标注「待…」，实测前不填数字。
> 任务书设计任务 / 可展示成果 / 基本要求 / 技术路线的逐条对照（含缺口与优先级）见 `docs/taskbook-checklist.md`。

| # | 任务书指标 | 实现位置 | 验证方式 | 当前状态 |
| --- | --- | --- | --- | --- |
| 1 | 托管试点班级全部在研项目仓库（≥5 个），实名绑定账号 ≥50 个 | Gitea + PostgreSQL（compose/k3s）、`scripts/bootstrap_gitea.py`、`scripts/users.example.json`、`scripts/seed_pilot.py` | Gitea API / `repository` 表统计仓库数；`identities`、`users`、`"user"` 表计数 | **已实测（2026-12-23 试点造数，演示环境按真实流程生成）**：在研项目仓库 **6** 个（`stu230106..stu230110` 的 `project-a`..`project-e` + `alice/project-a`，共 8 个 Gitea 仓库含 2 模板）；实名绑定账号 **55** 条 `identities`（5 演示 + 50 试点 `stu230106..stu230155`，学号 2328921006..2328921055）、门户学生 55、Gitea 新建实名账号 50；抽检 `stu230106` 登录 200；明细 `reports/pilot/README.md`、`pilot-20261223.json`。注：账号为虚构数据，真实班级长期运营数据待上线观测 |
| 2 | 项目仓库 CI 覆盖率 100%，流水线排队时间 P95 ≤2 分钟 | `ci_templates/{python,cpp}/.gitea/workflows/ci.yml`、Runner 配置、`scripts/ci_metrics.py`、`scripts/seed_pilot.py --steps collect` | Gitea `action_run` 表 + Actions 作业日志导出统计 | **已实测（试点复测 n=19，2026-12-23）**：项目仓库 CI 覆盖率 **6/6=100%**（5 个试点仓库 15/15 运行成功 + `alice/project-a` 3 成功 1 历史失败）；排队时间（`action_run.started−created`，nearest-rank）均值 10.6s、**P95=60s**（最大 60s，≤120s；`project-c` 同批 3 仓库并发等待 runner 空槽 60s/55s/60s）；Python 覆盖率 **100%**（试点 4 passed / alice 6 passed，门槛 70%）；首轮 n=10 旧口径（提交→首个作业日志）2.2~37.3s、保守 P95 37.3s 仍有效（`reports/generated/ci-metrics-20261218.json`）；试点明细 `reports/pilot/{README.md,pilot-20261223.json}`。单次运行平均 97.5s、最长 140s（4 作业串行 + `force_pull`）。试点第 3 轮配置 Webhook/Secret 后 5 名学生各上报 `code_commit` + `build_test` 1 条（平台 signals 18→28、events 37→47）。长期运营样本待真实班级累积 |
| 3 | 自动测评已知正确/错误样例判定一致率 100%；故障注入环境故障 100% 判「未判定」 | `packages/grader/`、`packages/ai_edu/grading.py`、`scripts/grader_selftest.py` | `make grader-selftest`（local 后端 5 样例）；`python scripts/grader_selftest.py --backend docker`（生产沙箱 4 样例） | **均已实测 100%**：local 后端 5/5（含 flaky）；生产 Docker 沙箱 4/4（known_good→PASS、known_bad→FAIL、timeout→UNDETERMINED(timeout)、env_fault→UNDETERMINED(environment_fault)；flaky 因每次独立容器跳过）；结果见 `reports/generated/grader-selftest-docker.json`。**端到端已打通（2026-12-23）**：判分服务 `POST /grade` + 平台 `workflow_run` 异步触发 → 幂等 `grade_results`；真实试点仓库 `stu230106/project-a@70e7f959` 本机端到端判 PASS（两轮 pytest 各约 590ms，`reports/generated/auto-assess-e2e-local-20261223.json`）；新增 `EngineRunner`（纯 Python Docker Engine API）参数与 DockerRunner 一致；**WSL 栈内实测（2026-12-23 14:04–14:08）**：`deploy_grader.sh` 构建 `ai-edu/grader-python:3.12` 并启动 `grader` 服务，`/healthz` backend=engine，engine 沙箱自测 4/4 一致，`verify_auto_assessment.py --repo stu230106/project-a` 判 `PASS`（516ms/534ms）并入库 `ci-stu230106-project-a-70e7f9591047`，见 `reports/generated/auto-assess-e2e-docker-20261223.json`、`reports/generated/grader-selftest-engine.json` |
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
- **剩余（截至第三轮）**：R2/R8 书面说明；任务书试点规模、Git 仓库与核心 0 行改动证据、磁盘写满/证书过期演练、论文/视频/周报。（R2/R8、Git 仓库与核心 0 行证据、周报已在 2026-12-23 补齐；磁盘写满/证书过期演练见下节；试点规模见「试点规模造数与 CI 复测」节；剩余论文/视频与真实长期运营数据。）

## 门户客户化改造验证（2026-12-23，WSL2 全栈）

- **变更前备份**：Windows 源码 `backups/ai-edu-platform-pre-role-ui-20261223-0110.tar.gz`（880,118 B）、WSL 源码 `backups/ai-edu-platform-wsl-pre-role-ui-20261223-0110.tar.gz`（948,663 B，并另存 `~/ai-edu-platform-pre-role-ui-20261223-0110.tar.gz`）、运行库 `backups/ai_edu-runtime-20261223-0110.dump`（1,180,764 B，sha256 `d4ff9793…dfa9`，与 WSL 定时备份一致）。
- **角色页面收窄**：`frontend/assets/app.js` 的 `ROUTES` 增加 `allowedRoles`，导航与 `Ctrl+K` 快捷搜索按角色过滤，直接访问无权页面（如学生访问 `#/ops`、教师访问 `#/users`、管理员访问 `#/events`）自动跳转 `#/overview`；删除「事件流」「架构与验收」两个页面及对应视图函数。
  - 学生导航 5 项：首页 / 学习记录 / 代码与作业 / 测评结果 / 在线考试；
  - 教师导航 5 项：首页 / 学习记录 / 学生账号 / 代码与作业 / 测评结果（含仓库详情、学生详情）；
  - 管理员导航 4 项：首页 / 系统状态 / 用户管理 / 操作日志（2026-12-23 下午已扩展为全部 9 个页面，见「管理员全页面与布局优化」节）。
- **首页按角色展示**：管理员工作台（用户统计 + 快捷入口）、教师班级概况（学生账号/学习记录/14 天提交/自动检查/测评 + 活跃学生）、学生个人概览（本人学习记录、提交、测评、考试与本人账号）；状态条显示「学习平台 / 数据库 / 实验服务」。
- **界面术语客户化**：`core.js` / `charts.js` / `views.js` / `app.js` / `index.html` 将「学习信号」改「学习记录」、「派生」改「生成」、「下钻」改「查看详情」、「三态判分」改「自动测评」、结论改「通过 / 未通过 / 待确认」、`CI` 改「自动检查」、`Gitea` 改「代码托管平台」、`幂等 / 只追加 / 载荷 / 原始 JSON / RBAC / CSRF / RTO / RPO / P95 / Actions / STEP` 等改为客户可读中文；详情抽屉不再展示原始 JSON；权限矩阵仅显示中文功能名与角色，不显示权限编码；角色下拉不显示英文角色码。
- **验证记录**：`node --check` 4 个 JS 文件均通过；前端 6 个文件已同步 WSL 并逐字节核对；`curl -sk https://localhost/portal/` 返回新版页面（标题「首页 · AI_EDU 学习平台」），`app.js` 含 `routeAllowed`；用无头 Chrome（CDP）分别以 `admin`、`teacher`、`alice` 登录回归：三角色导航与预期一致、首页三分支正常渲染、受限地址均自动回到 `#/overview`；逐页访问管理员（首页/用户管理/操作日志/系统状态）、教师（首页/学习记录/学生账号/学生详情/代码与作业/仓库详情/测评结果）、学生（首页/学习记录/代码与作业/仓库详情/测评结果/在线考试）均无 JS 异常；抽取页面文本复查，已无「信号 / 派生 / 下钻 / 三态 / PASS / FAIL / Gitea / CI / JSON / RTO / RPO / P95 / Actions」等残留术语（代码托管平台登录页仍由 Gitea 提供，不在门户内展示产品名）。

## 等保 R2/R8 书面说明与证据补充验证（2026-12-23 上午）

- **R2 同宿主隔离**：`deploy/compose/docker-compose.yml` 将 Gitea `3000/SSH`、Prometheus `9090`、Alertmanager `9093`、Grafana `3001` 宿主机端口绑定改为 `127.0.0.1`（PostgreSQL 原已仅 `127.0.0.1:5432`）；书面说明与多机部署内网 TLS 方案见 `reports/security-evidence/R2-intranet-isolation.md`，`docs/security-baseline.md` 2.3/R2 已更新为「符合（同宿主隔离，已整改）」。**已复核（2026-12-23 10:0x）**：WSL 执行 `docker compose -f deploy/compose/docker-compose.yml up -d --force-recreate gitea prometheus alertmanager grafana cadvisor`，`ss -lntp` 显示 9093/9090/2222/3001/3000 均只监听 `127.0.0.1`。
- **R8 可信计算**：新增 `reports/security-evidence/R8-trust-computing.md`（WSL2 无 vTPM/可信根 → 暂不符合，列明补偿措施与机房 Secure Boot/vTPM 整改要求、风险接受理由）；`docs/security-baseline.md` 4.6.1/R8 已更新为「暂不符合（依赖机房，已书面说明）」。等保台账 R1–R8 全部闭环或书面说明（8/8）。
- **Grafana 大盘截图**：以管理员 `admin` 登录 `https://localhost/monitor/`，无头 Chrome 截取 `ai-edu-overview` 近 7 天大盘（服务可用率 99.87%、在库事件数 2、HTTP 请求速率与 5xx、接口延迟 P50/P95/P99、主机 CPU/内存/磁盘、Loki 日志），归档 `reports/security-evidence/grafana-dashboard-20261223/grafana-ai-edu-overview-20261223.png`（193,285 B）。
- **cAdvisor 核验（已闭环，2026-12-23 10:0x 更新）**：重建 `prometheus`/`cadvisor` 后 target `cadvisor` 显示 up，但 `container_last_seen` 只有 `id="/"` 一条；查看日志发现 `Registration of the docker container factory failed: client version 1.41 is too old. Minimum supported API version is 1.44`（宿主机 Docker 较新，v0.49.1 内置客户端过旧）。升级为 `ghcr.m.daocloud.io/google/cadvisor:v0.61.1`（`gcr.m.daocloud.io` 上 v0.61.1 不存在；`gcr.io` 最新只到 v0.55.1），补充 `privileged: true`、`/var/run` 读写、`/sys/fs/cgroup:ro` 与 `--docker=unix:///var/run/docker.sock`；重建后 `up{job="cadvisor"}=1`、`container_last_seen` 发现 15 个容器、Prometheus 9 个 target 全部 up；已补截 `ai-edu-containers` 近 15 分钟大盘（15 个容器、CPU 0.009 核、内存 44.0 MiB、已运行 9.66 小时）并归档 `reports/security-evidence/grafana-dashboard-20261223/grafana-ai-edu-containers-20261223.png`。重建 grafana 后 Nginx 缓存旧容器 IP 导致 `/monitor/` 404，执行 `docker compose -f deploy/compose/docker-compose.yml restart nginx` 后恢复。
- **主机规格补齐**：从 WSL `/proc` 与 `reports/security-evidence/20261222T150148Z/00-system.txt` 补全：Intel i9-14900HX、`nproc=32`、内存 15GiB + Swap 4GiB、Ubuntu 24.04.5、内核 `6.18.58.1-microsoft-standard-WSL2`；`docs/capacity-plan.md` 新增 §2.1 说明实测环境高于 4C8G 假设及版本信息（k6 v2.4.0）。
- **新增文档**：`docs/ai-usage-log.md`（AI 工具使用记录）、`docs/data-compliance.md`（数据合规与隐私保护说明）、`docs/weekly-reports/{README,2026-12-21,2026-12-23}.md`（周报补录）；`README.md` 补充端口回环/备份工具偏离说明与 `users.example.json` 演示口令警示；`docs/taskbook-checklist.md` 更新各条状态并新增「第十节 第四轮补齐记录」。
- **Git 仓库与核心 0 行证据**：2026-12-23 在项目根目录补建 Git：`main` 基线提交 `41bf061`（由 01:10 客户化改造前备份快照重建），功能分支 `feature/portal-customization` 提交 `a708b99`（本轮门户客户化/等保材料，24 文件）与 `380dc6b`（适配器隔离说明）；`git diff main..HEAD -- packages/ai_edu packages/adapters` 为 0 行；`git grep` 显示核心仅 `server.py` 2 行适配器工厂接线；新增 `docs/adapter-isolation-evidence.md`；`.env`/`data/`/`reports/generated/` 未跟踪、实际密钥 0 命中；WSL 已同步 `.git`。

## 磁盘写满与证书过期演练（2026-12-23 上午，WSL2 全栈）

- **脚本**：新增 `scripts/drill_disk_tls.sh`（`bash scripts/drill_disk_tls.sh` 跑两场景；`bash scripts/drill_disk_tls.sh tls` 仅证书场景；结束/异常退出自动恢复 `alerts.yml` 与证书并重载 Prometheus/Nginx）。
- **磁盘写满（阈值注入）**：备份后将 `DiskSpaceLow` 可用比例阈值原地 `0.15→0.99`（基线根分区 `/dev/sdd` 1007G、可用 946G，可用比例 0.939），10:29:09 重载 Prometheus → 10:34:15 `DiskSpaceLow` firing（for 5m，activeAt `02:29:12Z`）→ 钉钉收到 `AI_EDU 告警 [firing] 共 1 条`（warning，实例 `node-exporter:9100`，主机根分区可用空间低于 15%）→ 10:44:15 还原 → 10:44:30 告警解除 → 钉钉收到 `[resolved]`；告警期间执行 Runbook §2.1 只读定位（`df -h`、`docker system df -v`、`du /var/backups /var/log`）。**局限**：未真实写满根分区（风险不可接受），未实测写满后 PostgreSQL 写失败/日志无法写入等次生影响，也未执行 §2.2 清理。
- **证书过期**：`CERT_DAYS=3` 重签自签证书（`notAfter=2026-12-26 02:29 UTC`）并 `nginx -s reload` 热加载；10:53:21 注入 → 10:53:28 规则 pending → 11:03:30 `TLSCertExpiringSoon` firing（for 10m，实例 `nginx:443`）→ 钉钉 firing → 11:07:09 恢复原 365 天证书（2027-12-17 到期）→ 11:07:14 解除 → 钉钉 `[resolved]`；恢复后 `healthz {"status":"ok"}`、探测全部 up。
- **排查并修复两处探活缺陷**（`deploy/compose/prometheus/prometheus.yml`）：① `blackbox-tls` 目标原为 `https://nginx:443`，TCP 探测器要求 `host:port`，导致 `probe_success=0`、从未产出 `probe_ssl_earliest_cert_expiry`，`TLSCertExpiringSoon` 永远不会触发；改为 `nginx:443` 后 `probe_success=1`、证书指标出现。② 排查时发现 `HttpProbeFailed`（critical）自 09:49 起持续 firing，原因是探测目标 `/api/v1/exams/midterm-2026/questions` 在 RBAC 后返回 401；改为匿名可用的 `https://nginx/ai-edu/readyz`（200）后解除。修复后 4 个探测目标（3×blackbox-http + 1×blackbox-tls）全部 `probe_success=1`，告警列表清空。
- **留档**：`reports/security-evidence/drill-disk-tls-20261223/`（`README.md` + `01-dingtalk-disk-firing-resolved.png`、`02-dingtalk-tls-firing-resolved.png`）、`reports/generated/drill-disk-tls-20261223T102906.{json,log}`（第一轮，磁盘场景通过、证书场景因上述缺陷未触发超时恢复）、`reports/generated/drill-disk-tls-20261223T105318.{json,log}`（第二轮 `tls` 模式，证书场景通过）；`docs/runbook.md` §2/§4 已补演练记录与排查要点。
- **结论**：任务书 7.2 要求的四类场景（服务宕机、磁盘写满、数据库损坏恢复、证书过期）均已有演练记录；磁盘场景为阈值注入（已如实说明边界）。

## 试点规模造数与 CI 复测（2026-12-23 11:25–11:45，WSL2 全栈实测）

- 新增 `scripts/seed_pilot.py`（幂等，`accounts`/`repos`/`push`/`collect` 四步；`--student-password` 未给时随机生成、明文仅写 gitignored `reports/generated/pilot-credentials-*.json`）。由 Windows 本机经 WSL 转发端口直连 Gitea（`127.0.0.1:3000`）与 PostgreSQL（`127.0.0.1:5432`，安装 `requirements.txt` 中的 `psycopg[binary]`）执行。
- **账号**：生成 50 名试点学生 `stu230106..stu230155`（学号 2328921006..2328921055，姓名/邮箱为虚构姓名池组合），写入 `identities`、门户 `users`（student，含 `student_no`/`account`，PBKDF2 哈希）与 Gitea 同名账号（`must_change_password=true`）；合计 `identities` 55、门户学生 55、Gitea 用户 56（另 1 组织）。抽检 `stu230106` 经门户 `POST /api/v1/auth/login` 返回 200（角色 student、学号 2328921006）。
- **仓库与提交**：`stu230106..stu230110` 从 `class-2301/template-python` 生成 `project-a`..`project-e`（生成模板仓库本身不触发 Actions）；每仓库追加 3 次提交（`test: 补充负数相加单元测试`、`docs: 补充试点记录说明`、`docs: 验证 CI 结果上报平台`，作者为试点学生），按每批 3 个仓库并发推送；第 3 轮前为 5 个仓库配置 Webhook（push → `http://ai-edu:8080/webhooks/gitea`）与 `AI_EDU_WEBHOOK_SECRET`/`STUDENT_EMAIL` Secret。
- **CI 结果**：试点 5 仓库 15/15 运行成功，覆盖率均 100%（4 passed）；`alice/project-a` 4 次运行 3 成功 1 历史失败（`ci: use aliyun pypi mirror`，9s 失败无覆盖率）。排队（`started−created`）样本 n=19（试点 15 + alice 4）：0,0,0,1,1,1,1,2,2,2,2,2,3,3,3,4,55,60,60 s，均值 10.6s、P95（nearest-rank，第 19 个）=60s、最大 60s；试点 n=15 P95 亦 60s；运行时长试点 85–140s（均值 97.5s，4 作业串行 + `force_pull`）。
- **留档**：`reports/pilot/README.md`（范围、明细表、口径、局限）、`reports/pilot/pilot-20261223.json`（与 `reports/generated/pilot-20261223.json` 相同）；`docs/taskbook-checklist.md` 更新指标 (1)(2)、⑧ 平台运营数据、第六节与新增第十二节；`docs/change-log.md`、周报同步。试点前 `identities`/`users` 快照存于 `backups/ai_edu-pilot-pre-identities-users-20261223.json`（项目外 backups 目录）。
- **平台侧联动**：第 3 轮完成后平台收到 5 条 `code_commit` 与 5 条 `build_test`（account `stu230106..stu230110`，occurred_at 2026-12-23T03:39–03:43Z），`events` 37→47（`commit.pushed` 28、`ci.completed` 19）、`signals` 18→28（`code_commit` 12、`build_test` 16），无 `identity_skips`。
- **局限**：账号/仓库/提交为演示环境按真实流程生成的数据（虚构姓名），非真实班级长期运营；排队样本为「每批 3 个并发」轻负载（n=19），全班同时集中提交时 runner capacity=2 排队会显著变长，生产需按 `docs/capacity-plan.md` 扩容 runner；长期可用率与真实服务人数仍缺。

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
# 7) 试点造数与 CI 指标复测（需能直连 Gitea 与 PostgreSQL；幂等，可只跑 collect 重新出报告）
python3 scripts/seed_pilot.py --gitea-url http://127.0.0.1:3000 --gitea-user gitadmin --gitea-password "$GITEA_ADMIN_PASSWORD" \
  --db "postgresql://ai_edu:$POSTGRES_PASSWORD@127.0.0.1:5432/ai_edu" \
  --webhook-secret "$AI_EDU_WEBHOOK_SECRET" --steps collect --out reports/generated/pilot-$(date +%Y%m%d).json
# 8) 自动测评端到端：重建判分镜像与 grader/ai-edu 服务，再模拟 CI 上报真实试点仓库
bash scripts/deploy_grader.sh
cd deploy/compose && docker compose exec -T ai-edu python scripts/verify_auto_assessment.py --repo stu230106/project-a
python3 scripts/grader_selftest.py --backend engine --json-out reports/generated/grader-selftest-engine.json
```

## 管理员全页面与布局优化（2026-12-23 下午，WSL2 全栈）

- **管理员可见全部页面**：`frontend/assets/app.js` 的 `routeAllowed` 对 `role === 'admin'` 跳过 `allowedRoles` 角色限制（`permission` 仍按权限校验，管理员拥有 13 项全部权限），侧边栏、Ctrl+K 命令面板、详情页（`#/account/<account>`、`#/repo/<owner>/<name>`）均对管理员开放；管理员导航 9 项：首页 / 学习记录 / 学生账号 / 代码与作业 / 测评结果 / 在线考试 / 系统状态 / 用户管理 / 操作日志。
- **管理员首页布局**：重写为「工作台总览」：Hero（管理员工作台 + 3 个快捷按钮）→ 6 列 KPI（用户总数及角色构成、已启用账号、实名学生、学习记录、活跃仓库、测评次数）→ 近 14 天学习活动柱状图 + 测评结果分布环图 → 「全部功能」卡片（学习页面 5 项 + 管理页面 3 项，共 8 个入口磁贴）。在线考试页对非学生身份显示「管理员视角」提示条。
- **全局布局优化**（`frontend/assets/app.css`）：主内容区 `max-width: 1480px` 居中、左右留白随视口自适应（`clamp(20px, 2.6vw, 36px)`）；顶栏加底部分隔线并统一吸顶留白；侧边栏品牌/导航间距收紧以容纳 9 项导航；页面区块间距 18px、卡片头部允许换行；图表卡片纵向拉伸并让环图在卡片内垂直居中；新增 `.kpi-grid.cols-6` 与 `.entry-grid`（5 列 / 3 列磁贴）及 1400 / 1100 / 900 / 640px 四档响应式收口。
- **验证记录**：`node --check assets/app.js assets/views.js` 通过；3 个前端文件同步 WSL 并逐字节核对；无头 Chrome（CDP，1600×1100 与 390×844 两档）以 `admin` 登录截取首页并逐页访问 11 个地址（首页、学习记录、学生账号、代码与作业、测评结果、在线考试、系统状态、用户管理、操作日志、`#/account/alice`、`#/repo/alice/project-a`），全部正常渲染、无 JS 异常/控制台错误、无「页面加载失败」；以 `teacher` 回归导航 5 项、`alice` 回归导航 5 项，越权地址（教师访问 `#/users`/`#/ops`/`#/audit`/`#/exam`，学生访问 `#/accounts` 等）仍自动跳回 `#/overview`，无 JS 异常。

## 自动测评端到端打通（2026-12-23 下午，本机单测 + 真实仓库本地判分）

- **判分引擎**：`packages/grader/runner.py` 新增 `EngineRunner`（纯标准库通过 unix socket 调 Docker Engine API：`/version`、`/containers/create`、`start`、`wait`、`logs`（8 字节多路复用解帧）、`delete`），与 `DockerRunner` 隔离参数一致；两者均新增 `/work:rw,size=128m` 可写 tmpfs（C++ 作业在 `/work` 编译运行），`/tmp` 保持 `noexec`。`tests/test_grader_runner.py` 校验 CLI 参数与 Engine API HostConfig 逐项一致（无网络、256m、1 CPU、pids 64、只读根、cap-drop ALL、no-new-privileges、nobody、只读挂载、硬超时），并验证不可用 socket → `infra_error`、故障注入 → `UNDETERMINED`、日志解帧。
- **判分服务**：`packages/grader/service.py`（`GET /healthz`、`POST /grade`、`X-Grader-Token` 鉴权）：Gitea 归档下载（`GITEA_TOKEN`，50MB 上限）→ 安全解包（拒绝 `..`/绝对路径/符号链接/设备/FIFO，`filter="data"`）→ 识别 Python（`pytest -q -p no:cacheprovider --tb=short -o pythonpath=src`）或 C++（`cp -a /workspace/. /work/ && cd /work && make test`）→ `evaluate_assignment()` 两次沙箱判分 → 返回 verdict + 两次 runs 明细；拉取/解包/内部异常一律 `UNDETERMINED`（`source_fetch_failed` / `source_extract_failed` / `grader_internal_error`）。`tests/test_grader_service.py` 12 项覆盖上述分支与 HTTP 鉴权。
- **平台接线**：新增 `packages/ai_edu/auto_assess.py`，`server.py::handle_gitea_webhook` 在验签成功且 `status=accepted` 后调用 `schedule_assessment`：仅 `X-Gitea-Event: workflow_run` + `action/status=completed` 且 `repo/ref` 合法、配置了 `GRADER_SERVICE_URL` 时起后台线程；`assessment_id=ci-<owner>-<repo>-<sha12>`，已存在则跳过；账号只按 `identities` 实名映射（未映射 `account=null`）；调用判分服务 `POST /grade`（超时 `2×assessment_timeout_s+45s`）；判分服务不可达/超时/非法响应落 `UNDETERMINED`（`environment_fault`、`manual_review=true`）；返回的 `runs/env_ok/env_reason` 交给 `record_assessment()` 重新 `judge()` 后幂等写入 `grade_results`，并写审计 `assessment.auto`。`tests/test_auto_assess.py` 12 项覆盖解析、幂等、不可达、flaky 复核、未映射账号、真实 HTTP 平台+假 grader 联调。
- **部署配置**：新增 `deploy/Dockerfile.grader`（python:3.12-slim 固定 digest + g++/make + pytest/pytest-cov）、compose `grader` 服务（仅 backend、`read_only`、挂 `docker.sock` 与同路径 `GRADER_WORK_ROOT`、`GRADER_BACKEND=engine`、`X-Grader-Token`）、`scripts/deploy_grader.sh`、`scripts/verify_auto_assessment.py`；WSL `.env` 已补 `GRADER_SERVICE_URL`/`GRADER_SERVICE_TOKEN`/`GRADER_WORK_ROOT`/`GITEA_TOKEN`（新建 Gitea 令牌 `ai-edu-grader-20261223`，scope `read:repository`）。
- **本地端到端验证**（Windows 本机，pub mimic：平台服务 + 判分服务 LocalRunner 后端 + 真实 Gitea 归档）：对真实试点仓库 `stu230106/project-a@70e7f9591047335bdcc8463a86e29b645d6a15aa` 发送签名 `workflow_run completed` Webhook → 平台 202 accepted（事件 `ci.completed`、信号 `build_test` 落库）→ 判分服务真实下载归档（3.9KB tar.gz）并解包运行 pytest 两轮（各约 590ms，4 passed）→ 平台记录 `verdict=PASS`、account `stu230106`、两轮 `status=passed`、审计 `assessment.auto`；重复投递不重复调用判分/入库。结果留档 `reports/generated/auto-assess-e2e-local-20261223.json`。
- **WSL 栈内 Docker 沙箱实测（2026-12-23 14:04–14:08）**：`bash scripts/deploy_grader.sh` 构建 `ai-edu/grader-python:3.12`（`python:3.12-slim` digest 固定 + g++/make + pytest/pytest-cov，pip 走阿里云镜像、apt 走中科大镜像），重建并启动 `ai-edu`/`grader`；`/healthz` 返回 `{"status": "ok", "backend": "engine", "image": "ai-edu/grader-python:3.12"}`；engine 沙箱自测 4/4 一致（known_good→PASS、known_bad→FAIL、timeout→UNDETERMINED(timeout)、env_fault→UNDETERMINED(environment_fault)，flaky 因独立容器跳过），`reports/generated/grader-selftest-engine.json`；`docker compose exec -T ai-edu python scripts/verify_auto_assessment.py --repo stu230106/project-a` 输出 `verdict=PASS reasons=[]`（两轮 516ms/534ms，`env=ok`），门户 `GET /api/v1/assessments` 新增 `ci-stu230106-project-a-70e7f9591047`（account `stu230106`），审计 `assessment.auto` actor=`system`、result=`ok`、seq=108；证据留档 `reports/generated/auto-assess-e2e-docker-20261223.json`、`reports/generated/grader-selftest-engine.json`。
- **真实 push → CI → 自动判分全流程实测（2026-12-23 14:12–14:13）**：以 `stu230106` 身份（管理员代推、作者/提交者邮箱 `stu230106@stu.edu.cn`）向试点仓库 `stu230106/project-a` 新增 `tests/test_auto_assess_flow.py`（提交 `26bcd0742abb4f86e9a3447bcb30ca56cfb061c3`）→ 平台收到 `commit.pushed`（14:12:45Z，`code_commit`）→ Gitea Actions 4 作业 CI 完成（14:13:49Z，上报 `workflow_run completed`，`build_test` 入库）→ 平台 Webhook 验签后 3 秒内触发判分服务 → 沙箱两轮 pytest（568ms/594ms，5 passed）→ `grade_results` 写入 `ci-stu230106-project-a-26bcd0742abb`（`assignment=ci`、`verdict=PASS`、`reasons=[]`、`manual_review=false`）、审计 `assessment.auto` seq=113（actor=`system`），门户测评记录 2→3 条；证据 `reports/generated/auto-assess-ci-flow-20261223.json`。
- **说明**：本地端到端（`LocalRunner`）验证业务链路，WSL 实测验证 Docker 沙箱与 compose 内 `grader` 服务；`flaky` 样例因每次运行使用独立容器无法跨运行共享状态，仅在 local 后端覆盖（规则本身由 `tests/test_grading.py` 单测覆盖）。CI 模板构建产物（任务书 2.2 的制品上传/覆盖率）仍为已知 🟡 项。
- **已知本地环境差异**：Windows 上 `LocalRunner` 仅透传最小环境变量，`pytest` 启动依赖用户站点路径（如 `pygments`）时会缺依赖；这不影响 Linux 容器沙箱（pytest 为系统 site-packages），本地验证使用完整环境变量的 `LocalRunner` 完成。

