# 任务书逐条对照清单（2026-12-22 核对）

> 依据：《福建理工大学本科毕业设计（论文）任务书》——教学智能体平台的代码托管、持续集成与容器化运维系统设计与实现（2026-10-11，指导教师 郑积仕）。
> 状态口径：**✅** 已实现且有实测/文件证据；**🟡** 部分实现或代码/清单就绪但缺实测/配置/证据；**❌** 未实现或未达标；**⏳** 过程性或另交材料（论文、视频等）。
> 本清单只陈述仓库与实测报告里能查到的证据；标「仓库中未见」的事项需另行补齐材料，不代替结论。

## 一、设计任务（任务书（二）设计任务 1–7）

### 1. 代码托管

| # | 任务书要求 | 现状与证据 | 状态 | 缺口 / 优化 |
| --- | --- | --- | --- | --- |
| 1.1 | 部署 Gitea（PostgreSQL 后端） | `deploy/compose/docker-compose.yml`（gitea 1.22.3 + postgres 16.3），WSL2 全栈 13 容器实测运行；`deploy/k3s/manifests/{postgres,gitea}.yaml`（Gitea 改用 `gitea/gitea:1.22.3-rootless`，WSL k3s 实测 Pod `1/1 Running`、`/api/healthz` 200、已连 PostgreSQL 并生成 app.ini） | ✅ | — |
| 1.2 | 按项目建组织 | `scripts/bootstrap_gitea.py` 创建组织 `class-2301` 并上传模板仓库 `template-python` / `template-cpp`（`template: true`）；WSL 已建 | ✅ | — |
| 1.3 | Python 与 C++ 两类仓库模板（目录规范、pre-commit 钩子、单元测试样例、CI 配置） | Python：`src/`、`tests/`、`pyproject.toml`、`.pre-commit-config.yaml`、`.gitea/workflows/ci.yml`、README；C++：`src/`、`tests/`、`CMakeLists.txt`、`Makefile`、`.clang-format`、`.gitea/workflows/ci.yml`、README；本轮补齐 C++ 的 `.pre-commit-config.yaml`（local clang-format hook）、`.gitignore` | ✅（补丁待重传模板验证） | C++ 钩子与邮箱提示本轮新增，需重新运行 `bootstrap_gitea.py` 更新 Gitea 模板仓库后重跑一次 CI |
| 1.4 | 账号与学号实名绑定 | `identities(email, account, student_no, display_name)`；`seed_users.py` 从 `identities` 同步学生门户账号（角色 student、带学号）；RBAC `users` 表含 `student_no`/`account` | ✅ | 试点后 `identities` 55 条（5 演示 + 50 试点，`scripts/seed_pilot.py` 写入，门户与 Gitea 同步 50 个实名账号）；明细见 `reports/pilot/README.md` |
| 1.5 | 提交邮箱须与账号一致，不一致时 CI 给出提示 | Python CI 已含 `Identity notice` 步骤（对比 `git log -1 --format=%ae` 与仓库 Secret `STUDENT_EMAIL`，`::warning::` 不阻断）；本轮补齐 C++ CI 同款步骤 | ✅（C++ 待重传） | 各仓库需配置 `STUDENT_EMAIL` Secret，否则提示步骤为空转 |
| 1.6 | 为适配器「映射不到就跳过」提供可靠身份来源 | 适配器只按 `identities` 邮箱映射；未映射写入 `identity_skips`，不猜测；`tests/test_adapter_gitea.py` 覆盖 | ✅ | — |

### 2. 持续集成与编程作业自动测评

| # | 任务书要求 | 现状与证据 | 状态 | 缺口 / 优化 |
| --- | --- | --- | --- | --- |
| 2.1 | Gitea Actions 运行器（CPU 必做，GPU 选做） | `deploy/compose/gitea-runner/config.yaml`（act_runner，`ai-edu_backend` 网络），WSL 实跑 CI：首轮 10 次（3 仓库，`reports/generated/ci-metrics-20261218.json`）+ 试点 15 次（5 仓库全部成功，`reports/pilot/pilot-20261223.json`） | ✅（CPU）；GPU 选做未做 | GPU 运行器属选做，可在论文说明不做原因 |
| 2.2 | CI 模板：代码规范检查、单元测试、覆盖率、构建产物 | 规范检查：Python `ruff`、C++ `clang-format --dry-run --Werror` ✅；单元测试：`pytest`、`make test` ✅；覆盖率：Python `pytest --cov=src --cov-fail-under=70` ✅（实测 100%），C++ 无覆盖率；构建产物：C++ `make test` 生成 `build/test_calculator`（本轮在 CI 日志打印路径），Python 无打包步骤，两者都**不上传制品** | 🟡 | 补 Python 打包（`python -m build` 出 wheel）与产物归档（或说明纯库/二进制形态）；C++ 可加 `--coverage`；文档说明 Gitea 1.22.3/国内网络下不引入上传 Action 的取舍 |
| 2.3 | 自动测评流水线：容器沙箱隔离、超时与资源限制、确定性判分 | 已打通端到端：`packages/grader/runner.py`（`DockerRunner` + 纯 Python Engine API 的 `EngineRunner`，隔离参数一致：`--network none`、256m、1 CPU、`--pids-limit 64`、`--read-only`、`/tmp` noexec、`/work` 可写编译目录、`--cap-drop ALL`、`--user 65534:65534`、只读挂载、`timeout -s KILL`）→ `packages/grader/service.py` 判分服务（`POST /grade`：拉取 Gitea 归档→安全解包→识别 Python pytest / C++ make test→两次沙箱判分）；平台 `packages/ai_edu/auto_assess.py` 在收到 CI `workflow_run` Webhook 后后台线程触发并幂等入库（`assessment_id=ci-<owner>-<repo>-<sha12>`），`GRADER_SERVICE_URL` 未配置时为空操作；compose 新增仅 backend 的 `grader` 服务、`deploy/Dockerfile.grader`；本地真实试点仓库 `stu230106/project-a@70e7f959` 端到端 PASS（两轮各 ~590ms），单测 `tests/test_grading.py`、`tests/test_grader_runner.py`、`tests/test_grader_service.py`、`tests/test_auto_assess.py`；WSL 栈内实测（2026-12-23 14:04–14:08）：`deploy_grader.sh` 构建 `ai-edu/grader-python:3.12`、起 `grader` 服务（`/healthz` backend=engine），engine 沙箱自测 4/4 一致，`verify_auto_assessment.py --repo stu230106/project-a` 输出 `verdict=PASS`（两轮各 516ms/534ms），门户入库 `ci-stu230106-project-a-70e7f9591047` + 审计 `assessment.auto` | ✅ | — |
| 2.4 | 环境故障、超时抖动、flaky 必须判「未判定」并转人工，不得记失败 | `grading.py`：两次通过→PASS；两次同断言失败→FAIL；环境故障/超时/一次过一次次/失败签名不一致→UNDETERMINED + `manual_review=true`；判分服务拉取失败/解包失败/内部异常、平台调用 grader 不可达/超时/非法响应同样落 UNDETERMINED（`environment_fault`），平台不盲信服务端结论而是用 `runs` 重新 `judge()`；自测 local 5/5、Docker CLI 后端 4/4、Engine 沙箱后端 4/4 一致；`reports/generated/grader-selftest-{docker,engine,local}.json`、`tests/test_auto_assess.py` | ✅ | — |

### 3. 信号接入

| # | 任务书要求 | 现状与证据 | 状态 | 缺口 / 优化 |
| --- | --- | --- | --- | --- |
| 3.1 | gitea 适配器从读本地 git 日志改为 Gitea API + Webhook 实时采集 | `packages/adapters/gitea.py`：`handle_webhook`（HMAC-SHA256 验签、push / workflow_run 解析）、`GiteaClient` + `backfill`（REST API 回补 commits / action runs）；WSL 实测 push 到信号可见 2.9s | ✅ | Gitea 1.22.3 无 `workflow_run` Webhook，CI 用 `report-ci-result` 作业主动 HMAC 上报（`docs/ci-grading.md`），需在论文中说明这一适配 |
| 3.2 | 产出 `code_commit`、`build_test` 两类标准信号 | `packages/ai_edu/signals.py`；演示库 12 条信号（code_commit 4 / build_test 8），WSL 实测 `alice/project-a` 两类信号落库 | ✅ | — |
| 3.3 | 采集幂等、可重放 | `events` 内容指纹 `idempotency_key` + `ON CONFLICT DO NOTHING`；`signals` 按 `signal_id` 去重；`make replay` 摘要一致；单测覆盖重复投递 | ✅ | — |
| 3.4 | AI_EDU 核心代码改动 0 行（只改适配器）、`make check` 通过 | `packages/adapters/gitea.py` 独立（348 行）；`packages/ai_edu/` 业务模块无 Gitea/adapters 引用，仅 `server.py` 有 2 行适配器工厂接线；`ruff check` + `compileall` 通过；2026-12-23 补建 Git 仓库与 `feature/portal-customization` 分支，`git diff main..HEAD -- packages/ai_edu packages/adapters` 为 0 行 | 🟡（结构/摘要/测试证据齐全；原始适配器切换无历史 diff，已在 `docs/adapter-isolation-evidence.md` 如实说明口径） | 若答辩要求严格 0 行，按 `docs/adapter-isolation-evidence.md` 表述「业务核心 0 行改动，server.py 2 行工厂接线」 |

### 4. 容器化与编排

| # | 任务书要求 | 现状与证据 | 状态 | 缺口 / 优化 |
| --- | --- | --- | --- | --- |
| 4.1 | 校内服务器搭建 k3s | WSL2 实测 k3s v1.37.4+k3s1（含镜像加速排障记录、`deploy/k3s/README.md`） | ✅（WSL 演练环境） | 校内服务器实际安装/长期运行另需现场证据 |
| 4.2 | 用 Helm 或 Kustomize 部署 AI_EDU、optics-vlab 与 Gitea | AI_EDU：`deploy/helm/ai-edu` 实测安装/滚动/回滚；Gitea 与 optics-vlab：`deploy/k3s` Kustomize 清单（namespace、postgres、gitea、optics-vlab、networkpolicy），WSL 实测两者均 `1/1 Running`，`/api/healthz` 与 `/healthz` 均 200 | ✅ | — |
| 4.3 | 完善仓库中已有的 Dockerfile 与 k8s 清单 | `deploy/Dockerfile.{ai-edu,optics-vlab,alert-relay}`；Helm 模板含 Deployment/Service/Ingress/HPA/PDB/ServiceAccount/ServiceMonitor/PrometheusRule；Pod Security `restricted`、非 root、只读根 | ✅ | — |
| 4.4 | 滚动更新与一键回滚 | `deploy/k3s/drill.sh` 实测：滚动更新 1.0.0→1.0.1 **12.37s**（129 次探活 0 失败）；`rollout undo` **15.32s**（156 次探活 0 失败，≤5 分钟）；报告 `reports/generated/k3s-rollout-drill-report-20261218.md` | ✅ | — |
| 4.5 | SQLite 迁移 PostgreSQL，用 `make replay` 验证迁移前后全班事件流重算结果一致 | `scripts/migrate_verify.sh` 真实 PG 临时库 ⊆ SQLite 基线，跨库派生摘要一致（`ok=true`、events=13/signals=12/skips=1）；`reports/generated/migration-verify-*.json` | ✅ | — |

### 5. 可观测性与可靠性

| # | 任务书要求 | 现状与证据 | 状态 | 缺口 / 优化 |
| --- | --- | --- | --- | --- |
| 5.1 | Prometheus + Grafana 监控主机、容器、接口延迟与错误率 | 主机：node-exporter；接口延迟/错误率：`ai_edu_http_request_duration_seconds` / `ai_edu_http_requests_total` + Grafana 面板；探活：blackbox（HTTP + TLS 证书有效期）；cAdvisor 服务（`ghcr.m.daocloud.io/google/cadvisor:v0.61.1`）、Prometheus `cadvisor` job、Grafana `ai-edu-containers` 面板已在 WSL 实测：`up{job="cadvisor"}=1`、`container_last_seen` 发现 15 个容器、Prometheus 9 个 target 全部 up。2026-12-23 演练时修复两处探活配置：`blackbox-tls` 目标由 `https://nginx:443` 改为 `nginx:443`（TCP 探测器要求 `host:port`，原写法 `probe_success=0` 且无证书指标）；HTTP 探活目标由登录后返回 401 的考试题目接口改为 `https://nginx/ai-edu/readyz`，修复后 `HttpProbeFailed` 解除、4 个探测全部 success | ✅ | 已归档 Grafana 平台总览 + 容器资源监控两张截图 `reports/security-evidence/grafana-dashboard-20261223/`（容器数 15、CPU 0.009 核、内存 44.0 MiB 及各容器 CPU/内存/网络/磁盘曲线）；2026-12-23 补充磁盘写满、证书过期两场景告警演练留档 `reports/security-evidence/drill-disk-tls-20261223/` |
| 5.2 | Loki 集中收集日志 | `loki` + `promtail`（抓 Docker 容器日志，标签 service=ai-edu/optics-vlab/gitea/nginx），Grafana logs 面板；保留期 7 天 | ✅ | — |
| 5.3 | 告警推送到企业微信、钉钉或邮件 | Alertmanager → `alert-relay:9095`（支持 wecom / dingtalk markdown、`ALERT_WEBHOOK_URL`）；Prometheus 告警规则覆盖服务宕机、5xx、P95、Webhook 验签失败、磁盘、备份过期、证书将过期、容器异常。**WSL 实测已接通钉钉自定义群机器人**（`.env`：`ALERT_MODE=dingtalk` + Webhook 地址，不入库）：停 `optics-vlab` 后收到 `AI_EDU 告警 [firing] 共 1 条`（`ServiceDown`、critical、`optics-vlab:8090`），恢复后收到 `[resolved]`，截图归档 `reports/security-evidence/drill-service-down-20261222/` | ✅ | 可选：学校若开放企业微信自定义机器人可切换 `ALERT_MODE=wecom`；后续可加邮件通道 |
| 5.4 | 数据库每日自动备份并异地保存一份 | `deploy/backup/backup.sh`：`pg_dump -Fc` + sha256 + `pg_restore --list` + 清理 + `rclone` 异地 + textfile 指标；`restore.sh`、`drill.sh`；**WSL 已安装 systemd `ai-edu-backup.service` + `ai-edu-backup.timer`（每日 02:15、Persistent）**，首次手动运行 `status=0/SUCCESS` 生成 `/var/backups/ai-edu/ai_edu_20261222T150433Z.dump`（1.2M）+ `.sha256`；`/etc/default/ai-edu-backup` 配置 `BACKUP_RCLONE_REMOTE=ai-edu-onedrive:.../OneDrive/ai-edu-offsite`，异地副本同文件已同步，`systemctl list-timers` 显示下次触发 | ✅ | 已用 `systemctl start` 手动验证；次日 02:15 自动触发后可再 `journalctl -u ai-edu-backup.service` 复核一次 |
| 5.5 | 每月做一次恢复演练并记录用时 | **3 次演练**：本地 2 次（2026-12-17/18 UTC）RTO **7s / 7s**、RPO **7s / 8s**，events 35/35、signals 16/16、identities 5/5；**异地副本 1 次（2026-12-22）**：从 OneDrive 取回备份校验 sha256 一致，RTO **9s**、RPO **87s**，events 37/37、signals 18/18、identities 5/5，`rows_match=true`、`replay_consistent=true`（`restore-drill-20261222150551.json`）；`docs/backup-restore-drill.md`、`reports/generated/restore-drill-report-20261218.md` | ✅ | 3 次演练为集中实测；后续按月演练并留记录（可配 `0 3 1 * *` drill） |
| 5.6 | k6 在线考试压测并与 `docs/capacity-plan.md` 实测结论对照 | 首轮 200VU/5m 因 Nginx 限流 45.18% 503（已如实记录并定位）；调 `/api/v1/exams/` 独立限流后复测：P95 **24.82ms**、错误率 **0.00%**、checks 100%（47009/47009）、k6 exit 0；`docs/capacity-plan.md` §5、`reports/generated/loadtest-report-20261218.md`、`k6-summary-*.json` | ✅ | 已补 WSL 实测主机规格（Intel i9-14900HX、`nproc=32`、15GiB+Swap 4GiB、Ubuntu 24.04.5，`docs/capacity-plan.md` §2.1）与 k6 v2.4.0 版本；实测环境高于 4C8G 假设，4C8G 目标机型仍需复测；Docker Engine 版本以现场 `docker version` 输出为准 |

### 6. 安全基线

| # | 任务书要求 | 现状与证据 | 状态 | 缺口 / 优化 |
| --- | --- | --- | --- | --- |
| 6.1 | 对照 GB/T 22239-2019 二级要求（身份鉴别、访问控制、安全审计、入侵防范、数据备份恢复等）完成技术自查与整改，为虚拟仿真实验等保测评准备技术材料 | `docs/security-baseline.md` 已按控制点逐条列结论；证据采集脚本 `scripts/collect_security_evidence.sh` 与 `reports/security-evidence/<时间>/` 已落地。**本轮闭环：R1 ufw active（放行 22/80/443）、R3 管理员安全配置四张截图（Gitea 登录页无注册、Gitea 管理后台 6 账号、Grafana 仅 admin、门户 5 次失败后 429+Retry-After）、R4 trivy 两轮扫描与基础镜像固定 digest（HIGH 64→53、CRITICAL 0）、R5 timer+OneDrive 异地备份与异地恢复演练（RTO 9s/RPO 87s）、R6 PostgreSQL 审计只追加触发器、R7 3 条 NetworkPolicy + 钉钉告警实推**（最新摘要 R1/R6/R7 `[OK]`、R5 已人工验证、告警已配置）；R2 已提交同宿主隔离说明与多机 TLS 方案（`R2-intranet-isolation.md`），R8 已提交可信计算环境说明（`R8-trust-computing.md`） | ✅（8/8：R1/R3/R4/R5/R6/R7 已整改，R2 已整改+说明，R8 已书面说明） | 上线环境复核：重建容器后确认管理端口仅回环；机房提供 Secure Boot/vTPM 后复核 R8 |
| 6.2 | 全站 HTTPS | Nginx TLS 1.2+、HTTPS 跳转、自签/校内证书脚本 `scripts/gen-selfsigned.sh`；Compose 所有入口经 Nginx 443（Prometheus 等仅内网） | ✅ | 生产换正式证书；把 `openssl s_client` 输出留作等保证据 |
| 6.3 | 最小权限 | 容器非 root（10001/10002/10003）、`read_only`、`cap_drop: ALL`、`no-new-privileges`；k3s `restricted` Pod Security；测评沙箱非 root + 只读 + 无网络；RBAC 三角色 + 最小权限 + 学生数据范围隔离 | ✅ | — |
| 6.4 | 密钥不进代码仓库 | `.gitignore` 忽略 `.env`、`data/`、`reports/generated/`；Compose 从环境变量取值；Helm `existingSecret`、K8s Secret；仓库扫描未见真实密钥（示例均为 `change-me` 占位）；`users.example.json` 为演示口令 | ✅ | `users.example.json` 的示例密码建议注明「仅演示，必须首登改密/替换」；`reports/generated/k3s-*.json` 含 WSL 内网 IP，已被 ignore，公开仓库不要提交 |

### 7. 运维手册

| # | 任务书要求 | 现状与证据 | 状态 | 缺口 / 优化 |
| --- | --- | --- | --- | --- |
| 7.1 | 编写运维手册与故障处置预案（Runbook），至少覆盖服务宕机、磁盘写满、数据库损坏恢复、证书过期 | `docs/runbook.md` §0 变更纪律、§1 服务宕机、§2 磁盘写满、§3 数据库损坏恢复、§4 证书过期、§5 性能劣化、§6 告警链路自检 | ✅ | — |
| 7.2 | 逐一实际演练 | 已有记录：备份恢复 ×3（本地 2 次 + 异地副本 1 次，`restore-drill-*.json`）、k3s 滚动/回滚（`k3s-rollout-drill-*.json`）、**服务宕机告警演练 1 次（2026-12-22：停 `optics-vlab` → 钉钉收到 `ServiceDown [firing]` → 恢复 → 收到 `[resolved]`，`reports/security-evidence/drill-service-down-20261222/`）**；**磁盘写满告警演练（2026-12-23 10:29–10:44：阈值注入 0.15→0.99 模拟根分区可用比例跌破阈值，10:34:15 `DiskSpaceLow` firing → 钉钉收到 firing/resolved，同时执行 §2.1 只读定位；未真实写满磁盘，局限已如实记录）**；**证书过期演练（2026-12-23 10:53–11:07：3 天有效期自签证书热加载，11:03:30 `TLSCertExpiringSoon` firing → 钉钉收到 firing/resolved → 恢复原证书 11:07:09 → 11:07:14 解除）**；两场景留档 `reports/security-evidence/drill-disk-tls-20261223/`、报告 `reports/generated/drill-disk-tls-20261223T{102906,105318}.json`，脚本 `scripts/drill_disk_tls.sh`（可重跑） | ✅（四类场景均有演练记录；磁盘场景为阈值注入，未实测写满后次生故障） | 磁盘场景未实测写满后的次生影响（PostgreSQL 写失败、日志无法写入）与 §2.2 清理步骤；生产换正式 CA 证书后按 Runbook §4.2 方式 A 复核 |

## 二、可展示成果（任务书（四）①–⑦）

| 成果 | 现状 | 状态 |
| --- | --- | --- |
| ① 基础设施代码仓库（Helm/k8s 清单、CI 模板、监控面板配置，敏感信息抽离） | 本目录即交付物：`deploy/helm`、`deploy/k3s`、`ci_templates`、`deploy/compose/grafana/dashboards`、`deploy/compose/prometheus`；凭据均占位/Secret | ✅（但**无 git 仓库**，还不是真正「仓库」形态，见基本要求 2） |
| ② Grafana 监控大盘与告警演练记录 | 大盘 JSON 有（`ai-edu-overview.json`、`ai-edu-containers.json`），数据源自动配置；**告警演练记录已有**（钉钉 firing/resolved 截图 + 时间线：服务宕机 `drill-service-down-20261222/`；磁盘写满与证书过期 `drill-disk-tls-20261223/`）；已归档 Grafana 平台总览与容器资源监控两张大盘截图 `reports/security-evidence/grafana-dashboard-20261223/`（总览：服务可用率 99.87%、HTTP/请求延迟/主机/Loki 日志；容器：15 个容器数量/CPU/内存/网络/磁盘） | ✅ |
| ③ 恢复演练报告（RTO、RPO 实测值） | `reports/generated/restore-drill-report-20261218.md` + `docs/backup-restore-drill.md` | ✅ |
| ④ 压测报告 | `reports/generated/loadtest-report-20261218.md` + `docs/capacity-plan.md` §5 | ✅ |
| ⑤ Runbook | `docs/runbook.md` | ✅ |
| ⑥ 平台真实运营数据（服务人数、托管仓库数、CI 运行次数、可用率） | 试点造数（演示环境按真实流程生成）：55 实名身份、8 个 Gitea 仓库（2 模板 + 6 项目仓库）、Gitea Actions 累计 57 条运行记录（其中试点 15 次全部成功）、200VU 压测；Grafana 近 7 天服务可用率 99.87%；**无真实班级长期运营数据** | 🟡（试点规模已造数，长期运营数据待真实上线观测） |
| ⑦ 技术博客 2 篇 | `docs/blog/01-gitea-webhook-event-stream.md`、`docs/blog/02-undetermined-grading.md` | ✅ |

## 三、基本要求（任务书（五）1–5）

| # | 要求 | 现状 | 状态 |
| --- | --- | --- | --- |
| 1 | 生产环境变更须留变更记录 | `docs/change-log.md` 记录 2026-12-18 至 12-22 的部署/迁移/压测/限流/前端升级/RBAC 等变更（含时间、操作人、命令、影响、回滚） | ✅ |
| 1 | 任何操作不得影响在线考试期间的服务 | `CLAUDE.md`、`docs/runbook.md` §0、`docs/change-log.md` 均有「考试期间禁止变更」规定；无自动冻结提示（制度靠人） | ✅（制度） |
| 1 | 公开仓库中不得出现密钥、内网地址 | 源码/配置/文档未见真实密钥或真实内网地址（`127.0.0.1`/示例域名/`change-me` 占位）；`reports/generated/` 里有 WSL 内网 IP，但目录已 `.gitignore` | ✅ |
| 1 | 答辩现场演示一次故障演练（停服务→告警→定位→恢复） | `docs/demo-guide.md`、`docs/runbook.md` §6 有步骤；**无演练截图/录像证据** | 🟡 |
| 2 | 在 AI_EDU 仓库内以独立分支开发 | 2026-12-23 补建 Git 仓库：`main` 基线提交（由 01:10 修改前备份快照重建）+ 功能分支 `feature/portal-customization` 提交本轮全部变更（含 2 个提交，155+ 文件） | ✅（补建；历史非逐日原始提交，已在 `docs/adapter-isolation-evidence.md` 说明） |
| 2 | 遵守 CLAUDE.md 七条铁律与开发规范 | `CLAUDE.md` 完整列出七条铁律及落地位置（`docs/architecture.md` §4 对应到代码）；2026-12-23 起具备 Git 分支与提交记录，后续按规范提交 | ✅（铁律）/ 🟡（历史缺失，后续持续） |
| 2 | `make check`、`make test` 必须通过 | 本机 `pytest` **34 passed**、`ruff check` 全部通过；WSL 因 `python` 不存在曾报错，本轮已修 Makefile 自动回退 `python3`（`make docker-seed-users` 同步新增） | ✅ |
| 2 | 新增功能必须附自动化测试 | 34 个测试覆盖事件/信号/重放/判分/适配器/执行器/HTTP/RBAC/用户/审计/OAuth | ✅ |
| 2 | 每周一提交周报（本周完成、指标变化、问题、下周计划） | 已补录 `docs/weekly-reports/2026-12-21.md`、`2026-12-23.md`（含本周完成、指标变化、问题、下周计划），后续按周持续补充 | ✅（补录） |
| 2 | 每两周与指导教师当面检查一次可运行版本 | 过程性，无记录文件 | ⏳ |
| 3 | 在开发日志中记录 AI 工具用途 | 已补 `docs/ai-usage-log.md`（工具、使用场景、人工核验、数据安全约束、未使用 AI 的部分） | ✅ |
| 3 | 答辩能解释所提交代码并现场完成小改动 | 个人准备 | ⏳ |
| 4 | 数据合规（知情同意、脱敏或保密协议；公开数据虚构/公开） | 已补 `docs/data-compliance.md`：说明当前数据均为虚构、字段最小化、权限/审计/备份措施，以及真实试点前知情同意、脱敏、备份加密、账号回收流程 | ✅（演示环境）/ 🟡（真实试点前按文档执行） |
| 5 | 诚实报告（测试规模与条件、未达标如实报告、不报最好一次） | `docs/verification.md` 区分实测/待观测，记录了首轮压测 45.18% 503 的失败与整改后复测；判分自测含失败/未判定样例 | ✅（个别项的测试条件待补，如主机 `nproc/free`） |

## 四、主要技术指标（任务书「2. 主要技术指标」）

| 指标 | 要求 | 现状 | 状态 |
| --- | --- | --- | --- |
| (1) 平台规模 | 试点班级全部在研项目仓库 ≥5，实名绑定账号 ≥50 | **2026-12-23 试点造数实测**：项目仓库 6 个（`stu230106`..`stu230110` 的 `project-a`..`project-e` + `alice/project-a`，均由模板生成）；实名身份 55 条（5 演示 + 50 试点 `stu230106..stu230155`，学号 2328921006..2328921055），门户学生账号 55、Gitea 实名账号 50；证据 `reports/pilot/{README.md,pilot-20261223.json}`；账号为虚构数据（见 `docs/data-compliance.md`） | ✅（演示试点规模；真实班级长期运营数据待补） |
| (2) CI | 项目仓库 CI 覆盖率 100%；排队 P95 ≤2 分钟；自动测评一致率 100%；故障注入环境故障 100% 判未判定 | **试点复测（2026-12-23，n=19）**：项目仓库 CI 覆盖率 6/6=100%（试点 5 仓库 15/15 运行成功）；排队时间（`action_run.started−created`）均值 10.6s、**P95 60s**（最大 60s，≤120s；`project-c` 同批 3 仓库并发时等待 runner 空槽 60s/55s/60s）；Python 测试覆盖率 100%（试点 4 passed / alice 6 passed）；试点 Webhook/Secret 配置后 5 名学生各上报 1 条 `code_commit` + 1 条 `build_test`（平台 signals 18→28、events 37→47）；判分 local 5/5、Docker 4/4 一致、环境故障→UNDETERMINED；首轮 n=10 旧口径 P95 37.3s 仍有效；证据 `reports/pilot/` | ✅ |
| (3) 信号 | Webhook→信号入库 ≤1 分钟；重复投递不产生重复信号；核心改动 0 行、`make check` 通过 | 实测 2.9s；幂等单测；`make check` 通过；**0 行改动无 git diff 证据** | ✅ / 🟡 |
| (4) 迁移 | SQLite→PostgreSQL 后 `make replay` 全班结果一致 | 真实 PG 临时库跨库校验一致（digest 一致，ok=true） | ✅ |
| (5) 可靠性 | 学期可用率 ≥99.5%；RPO ≤24h、RTO ≤30min（演练 ≥2 次）；滚动更新零停机、回滚 ≤5min | 演练 2 次：RTO 7s、RPO 7–8s；滚动 12.37s、回滚 15.32s 零失败；**可用率无长期运行数据** | 🟡（恢复与滚动达标；可用率待长期观测） |
| (6) 性能 | 200 并发，提交接口 P95 ≤500ms、错误率 <0.1% | k6 200VU/5m：P95 24.82ms、错误率 0.00% | ✅ |
| (7) 安全 | 等保二级技术类自查清单逐条结论与证据，整改项闭环 | 清单有，证据与整改未闭环（见 6.1） | ❌ |
| (8) 交付 | 论文一篇、Runbook、基础设施代码仓库、演示视频、技术博客 2 篇 | Runbook ✅、代码仓库 ✅（无 git）、博客 2 篇 ✅；**论文、演示视频未见**（在仓库外/待交） | ⏳ |

## 五、技术路线与工具（任务书（三））

| 工具 | 是否采用 | 说明 |
| --- | --- | --- |
| Linux / Docker / k3s / Helm / Gitea + Gitea Actions / PostgreSQL / Prometheus / Grafana / Loki / Nginx / k6 / Shell 与 Python 脚本 | ✅ | 全部落地（k3s 在 WSL2 实测；Compose 为日常运行栈） |
| restic 或 pgBackRest | ❌ 未采用 | 实际使用 `pg_dump -Fc` + `pg_restore` + sha256 + `rclone` 异地（功能等价且已在 WSL 实测恢复）；README「端口与备份说明」已注明偏离原因与后续接入 pgBackRest 的条件 |

## 六、优先补齐顺序（建议）

**P0（直接对应硬性指标/成果，答辩前必须补）**
1. **等保证据与整改闭环**：R1–R8 已全部闭环或书面说明（2026-12-23，R2 同宿主隔离 + 多机 TLS 方案、R8 机房依赖说明）；上线环境按说明复核。
2. **四场景演练留痕**：服务宕机已演练（钉钉 firing/resolved）；剩余磁盘写满、证书过期两场景，数据库恢复已有 3 次演练。
3. **试点规模与运营数据**：~~Gitea 建 ≥5 个在研项目仓库、≥50 个实名账号，重新导出 CI 覆盖率与排队 P95 报告~~ 已完成（2026-12-23 11:25–11:45，`scripts/seed_pilot.py`：55 实名身份、6 项目仓库、试点 15 次 CI 全部成功，P95 60s、覆盖率 100%，见 `reports/pilot/`）；长期运营数据（真实班级持续使用、学期可用率）仍需上线后观测，论文如实说明本次试点为演示环境按真实流程生成的数据。
4. **Git 仓库与「核心 0 行改动」证据**：已补建 Git 仓库（`main` + `feature/portal-customization`）并提交分支 diff；新增 `docs/adapter-isolation-evidence.md`（核心 0 引用、server.py 2 行工厂接线、摘要清单、测试证据与历史缺口说明）。
5. **每日备份 + 异地保存 + 告警真实推送**：~~配置并验证全链路（异地副本恢复、钉钉收到告警与恢复通知）~~ 已完成（2026-12-22）。
6. **论文、演示视频**：另交材料；周报、AI 使用记录、数据合规说明已补录在 `docs/weekly-reports/`、`docs/ai-usage-log.md`、`docs/data-compliance.md`。

**P1（技术完善）**
7. k3s 补 `optics-vlab` 的 Helm/Kustomize 清单并部署；实测 k3s 内 Gitea。
8. 新增 cAdvisor 容器监控并补 Grafana 面板（容器 CPU/内存/网络/重启）。
9. CI 模板补构建产物（Python wheel 构建与产物归档；C++ 可选覆盖率）；C++ 模板本轮新增的 pre-commit 与邮箱提示记得重传 Gitea 验证。
10. ~~补 `docs/capacity-plan.md` 主机规格（`nproc`/`free -h`）与版本信息~~ 已补（2026-12-23，见 §2.1；4C8G 目标机型仍需复测）。

**P2（细节一致）**
11. ~~`users.example.json` 示例口令标注/替换；README 的「restic/pgBackRest」偏离说明；`docs/verification.md` 与 `docs/taskbook-checklist.md` 状态随整改同步更新~~ 已完成（2026-12-23）。

## 七、本轮顺带完成的小修

- `Makefile`：`PYTHON` 自动探测 `python` / `python3`，修复 WSL 上 `python: not found`；新增 `make docker-seed-users`（容器内执行 `seed_users.py`，写 PostgreSQL）。
- C++ 模板补齐 `.pre-commit-config.yaml`（clang-format 本地钩子）、`.gitignore`（忽略 `build/`）；CI 增加「提交邮箱一致性提示」步骤，并在 `Build and test` 日志打印构建产物路径；README 同步说明。**需重新运行 `bootstrap_gitea.py` 把模板更新到 Gitea 并重跑一次 CI 验证。**


## 八、第二轮补齐记录（2026-12-22 晚，随 RBAC 之后）

| 缺口 | 本轮改动 | 当前状态 | 仍需在 WSL/线上完成 |
| --- | --- | --- | --- |
| 5.1 容器维度监控（原 P1-8） | Compose 新增 `cadvisor` 服务（仅 backend 网络，不发布端口；镜像默认走 `ghcr.m.daocloud.io/google/cadvisor:v0.61.1`，可用 `CADVISOR_IMAGE` 覆盖；`privileged` + `/sys/fs/cgroup:ro`），Prometheus 新增 `cadvisor` job，新增 Grafana 面板 `deploy/compose/grafana/dashboards/ai-edu-containers.json`（各容器 CPU/内存/网络/磁盘 + 4 个统计卡），告警规则 `ContainerMemoryHigh` / `ContainerDown` | WSL 实测 `up{job="cadvisor"}=1`、发现 15 个容器；`docker compose up -d --force-recreate` 后 targets 全部 up（旧版 v0.49.1 因 Docker API <1.44 需升级） | ✅ 截图已归档 `reports/security-evidence/grafana-dashboard-20261223/grafana-ai-edu-containers-20261223.png` |
| 7.1 k3s 缺 optics-vlab（原 P1-7） | 新增 `deploy/k3s/manifests/optics-vlab.yaml`（Deployment+Service，restricted 合规模板），纳入 kustomization | 清单已补，WSL 实测 Pod `1/1 Running`、`/healthz` 200 | 归档截图 |
| 6.1 等保 R7 NetworkPolicy | 新增 `deploy/k3s/manifests/networkpolicy.yaml`（default-deny-ingress + 命名空间内互访 + kube-system Ingress） | 清单已补；WSL 证据采集摘要 `[OK] R7`（3 条 NetworkPolicy 存在） | 归档 `kubectl get networkpolicy` 截图 |
| 6.1 等保 R6 审计只追加 | `packages/ai_edu/db.py` 增加 SQLite/PostgreSQL 审计表 UPDATE/DELETE/TRUNCATE 触发器；新增单测 | 本机 `pytest` 35 passed、ruff 通过；WSL 证据采集摘要 `[OK] R6`（PostgreSQL 触发器存在） | 已闭环 |
| 6.1 等保证据目录 | 新增 `scripts/collect_security_evidence.sh`（只读采集 12 类证据 + `summary.txt`）与 `reports/security-evidence/README.md`（R1–R8 与演练截图清单）；同步 `docs/security-baseline.md` 结论和台账 | 脚本 `bash -n` 通过，本机空环境试跑正常 | 在 WSL 执行一次生成 `<时间>/` 证据包，按 `[MISSING]` 逐项改（ufw、trivy、真实异地备份、Gitea/Grafana 截图） |
| 6.1 等保 R5/4.5.1 定时备份 | 新增 `deploy/backup/ai-edu-backup.{service,timer}` 与 `ai-edu-backup.env.example`，`docs/deployment.md` §2.3 补安装步骤 | 单元与说明已备 | 配置 `/etc/default/ai-edu-backup`、安装 timer、`crontab`/timer 留档，并配置真实 rclone 远端做一次异地恢复 |
| 测试与规范 | 新增审计触发器用例后本机 `pytest` **35 passed**、`ruff check packages tests scripts` 全过、`node --check` 通过、`bash -n` 通过 | ✅ | — |

> 原第六节优先级列表中的 6.1、7.1、5.1 仍按表格中「仍需完成」执行；其余项（R1 ufw、R3 截图、R4 trivy、R5 异地、试点规模、git 历史、论文/视频/周报等）未在本轮变更。

## 九、第三轮补齐记录（2026-12-22 深夜，WSL2 实测）

| 缺口 | 本轮完成 | 证据 / 留档 | 状态 |
| --- | --- | --- | --- |
| 等保 R1 主机防火墙 | WSL 安装并启用 `ufw`：`default deny incoming`、`default allow outgoing`，仅放行 22/80/443 | 证据采集摘要 `[OK] R1`（`reports/security-evidence/20261222T150148Z/01-firewall.txt`） | ✅ |
| 5.4 / R5 每日定时备份 + 异地保存 | 安装 `ai-edu-backup.service` + `ai-edu-backup.timer`（每日 02:15）；`/etc/default/ai-edu-backup` 写入 `DATABASE_URL`、`BACKUP_DIR=/var/backups/ai-edu`、`BACKUP_RCLONE_REMOTE`（OneDrive 同步目录，`rclone local` 远端）；首次手动运行成功生成 `ai_edu_20261222T150433Z.dump`（1,180,764 B）+ `.sha256` 并复制到 OneDrive | `systemctl status`/`journalctl` 退出码 `0/SUCCESS`；`/var/backups/ai-edu` 与 `rclone ls` 看到同名副本；`systemctl list-timers` 下次 2026-12-23 02:15 | ✅ |
| 5.5 / R5 异地副本恢复演练 | 从 OneDrive 取回备份到 `/tmp/offsite-restore`，`offsite_sha256_match=yes`；按临时库恢复演练 | `reports/generated/restore-drill-20261222150551.json`：RTO 9s、RPO 87s、events 37/37、signals 18/18、identities 5/5、`rows_match=true`、`replay_consistent=true`（`container:ai-edu`） | ✅ |
| 5.3 / R7 告警真实推送 | 钉钉自定义群机器人接入（`ALERT_MODE=dingtalk`，关键词「告警」，Webhook 仅存本机 `.env`）；停 `optics-vlab` 约 100s 收到 `ServiceDown [firing]`，恢复后收到 `[resolved]` | `reports/security-evidence/drill-service-down-20261222/`（`01-dingtalk-firing.png`、`02-dingtalk-resolved.png`、`README.md`）；证据脚本告警项由 `[MISSING]` 变为已配置 | ✅ |
| k3s Gitea 排障闭环 | root 版 `gitea/gitea:1.22.3` 在 restricted 下 `s6-svscan` 写 `/etc/s6/.s6-svscan/lock` 失败；改用 `gitea/gitea:1.22.3-rootless`（`GITEA_WORK_DIR=/data/gitea`，SSH 2222，Service 22→2222），`kubectl apply -k deploy/k3s` 后 `gitea` 1/1 Running、0 重启，`/api/healthz` 返回 `status=pass`、`gitea http=200` | `deploy/k3s/manifests/gitea.yaml`、`deploy/k3s/README.md`、`docs/change-log.md` 2026-12-22 22:55/22:58 | ✅ |
| R3 管理员安全配置截图 | 归档 4 张截图：`R3-gitea-login.png`（登录页无注册入口）、`R3-gitea-admin-users.png`（管理后台 6 账号，`gitadmin` 管理员）、`R3-grafana-users.png`（仅 `admin`，关闭注册）、`R3-portal-lockout-429.png`（真实存在账号 `teacher` 前 5 次 401、第 6 次 `HTTP/2 429` + `retry-after: 600`；不存在的用户名不计数以防枚举）；验证后已解锁 `teacher`（`DELETE 1`） | `reports/security-evidence/R3-*.png`、`docs/security-baseline.md` 4.1.1/4.1.2/R3 | ✅ |
| R4 复扫与固定 digest | 复扫 `python:3.12-slim` 并重建 `ai-edu` 镜像（新基础镜像 digest `sha256:d34834…e7eb70c14`），trivy 复扫：HIGH **64→53**、CRITICAL **0**、去重 CVE 21→16，消除 5 个 `fixed` 项（openssl/libssl 2 项、libzstd1、glibc、shadow），剩余 16 个全部 `affected/fix_deferred`；三个 Dockerfile 的 `FROM` 固定为该 digest 并注明升级步骤 | `reports/security-evidence/r4-trivy/R4-trivy-ai-edu-platform-20261223-after-base-update.txt`、`r4-trivy/README.md`、`deploy/Dockerfile.{ai-edu,optics-vlab,alert-relay}` | ✅ |
| 证据采集收尾 | 修复镜像摘要 WARN 误报（过滤命令行回显 `#/$` 行、优先 `docker compose config --images`）；cAdvisor 镜像改走 DaoCloud 镜像源；修复 `sudo -n ufw` 缓存过期导致 R1 误报（改为同时读 `/etc/ufw/ufw.conf` + `systemctl` 状态判定）；R5 在检出 timer + rclone remote 时自动判 `[OK]` | 最新摘要 R1/R5/R6/R7/告警均为 `[OK]`，仅镜像 digest 为 `[INFO]` | ✅ |

> 截至本轮，等保台账 R1–R8 已全部闭环或书面说明；任务书层面剩余：试点规模 ≥5 仓库/≥50 实名账号与长期运营数据、磁盘写满/证书过期两场景演练、论文/视频等材料（Git 仓库与核心 0 行证据、cAdvisor 容器监控验证已补）。

## 十、第四轮补齐记录（2026-12-23 上午）

| 缺口 | 本轮完成 | 证据 / 留档 | 状态 |
| --- | --- | --- | --- |
| 6.1 等保 R2 内网隔离 | Compose 将 Gitea 3000/SSH、Prometheus 9090、Alertmanager 9093、Grafana 3001 收紧为 `127.0.0.1` 回环绑定（Postgres 原已仅回环）；撰写同宿主隔离说明，含 Docker bridge 隔离、ufw、NetworkPolicy 与多机部署内网 TLS 方案 | `reports/security-evidence/R2-intranet-isolation.md`、`deploy/compose/docker-compose.yml`、`docs/security-baseline.md` 2.3/R2 | ✅（2026-12-23 10:0x 已重建并经 `ss -lntp` 复核：9093/9090/2222/3001/3000 均仅 `127.0.0.1`） |
| 6.1 等保 R8 可信计算 | 提交书面说明：WSL2 无 vTPM/可信根，暂不符合；列明镜像 digest、trivy、最小权限、restricted、审计等补偿措施，以及机房 Secure Boot/vTPM 整改要求与风险接受理由 | `reports/security-evidence/R8-trust-computing.md`、`docs/security-baseline.md` 4.6.1/R8 | ✅（已说明） |
| 成果② Grafana 大盘截图 | 管理员登录 Grafana，截取「AI_EDU 平台总览」近 7 天大盘（服务可用率 99.87%、HTTP 请求速率与 5xx、接口延迟 P50/P95/P99、主机 CPU/内存/磁盘、Loki 容器日志） | `reports/security-evidence/grafana-dashboard-20261223/` | ✅（平台总览 + 容器资源监控两张均已归档） |
| 5.1 cAdvisor 核验 | 重建 `cadvisor`/`prometheus` 后排查并修复：v0.49.1 因 `client version 1.41 is too old（最低 1.44）` 连不上新版 Docker，升级为 v0.61.1 + `privileged`；`up{job="cadvisor"}=1`、`container_last_seen` 15 个容器 | `deploy/compose/docker-compose.yml`、`reports/security-evidence/grafana-dashboard-20261223/grafana-ai-edu-containers-20261223.png`、`docs/verification.md` | ✅ |
| 5.6 主机规格 | 从 WSL `/proc` 与历史证据补全：Intel i9-14900HX、`nproc=32`、内存 15GiB+Swap 4GiB、Ubuntu 24.04.5、内核 `6.18.58.1-microsoft-standard-WSL2`；注明高于 4C8G 假设、4C8G 需复测；k6 v2.4.0 | `docs/capacity-plan.md` §2.1 | ✅ |
| 基本要求 AI 使用记录 | 新增 `docs/ai-usage-log.md`（工具、阶段用途、人工核验、数据约束、未使用 AI 的部分） | `docs/ai-usage-log.md` | ✅ |
| 基本要求 数据合规 | 新增 `docs/data-compliance.md`（虚构演示数据、字段最小化、权限/审计/备份、真实试点前知情同意与脱敏流程） | `docs/data-compliance.md` | ✅（演示环境） |
| 基本要求 周报 | 补录 `docs/weekly-reports/2026-12-21.md`、`2026-12-23.md` 与索引 | `docs/weekly-reports/` | ✅（补录） |
| 偏离说明 | README 补充端口回环、备份工具（`pg_dump` 替代 restic/pgBackRest）说明与示例口令警示 | `README.md` | ✅ |
| 基本要求 Git/分支与核心 0 行证据 | 2026-12-23 补建 Git 仓库（`main` 基线快照 + `feature/portal-customization` 分支提交门户客户化/等保材料），`git diff main..HEAD -- packages/ai_edu packages/adapters` 为 0 行；新增适配器隔离与核心 0 行证据说明 | `docs/adapter-isolation-evidence.md`、Git 提交 `41bf061`/`a708b99`/`380dc6b` | ✅（补建；历史缺口已如实说明） |

## 十一、第五轮补齐记录（2026-12-23 11:10，WSL2 实测）

| 缺口 | 本轮完成 | 证据 / 留档 | 状态 |
| --- | --- | --- | --- |
| 7.2 磁盘写满场景演练 | 新增演练脚本 `scripts/drill_disk_tls.sh`；磁盘场景采用阈值注入（临时把 `DiskSpaceLow` 可用比例阈值 0.15→0.99，模拟可用空间跌破阈值；不真实写满 1007G 的 WSL 根分区），同时执行 Runbook §2.1 只读定位（`df`/`docker system df`/`du`）。时间线：10:29:08 注入 → 10:34:15 `DiskSpaceLow` firing（for 5m）→ 钉钉收到 firing/resolved（实例 node-exporter:9100）→ 10:44:15 恢复 → 10:44:30 解除 | `reports/security-evidence/drill-disk-tls-20261223/{README.md,01-dingtalk-disk-firing-resolved.png}`、`reports/generated/drill-disk-tls-20261223T102906.{json,log}` | ✅（局限已如实记录：未实测写满后次生故障与 §2.2 清理） |
| 7.2 证书过期场景演练 | 3 天有效期自签证书（`CERT_DAYS=3`）+ `nginx -s reload` 热加载 → 10:53:28 规则 pending → 11:03:30 `TLSCertExpiringSoon` firing（for 10m，实例 nginx:443）→ 钉钉 firing/resolved → 11:07:09 恢复原 365 天证书 → 11:07:14 解除；恢复后 `healthz` 正常、探测全部 up | `reports/security-evidence/drill-disk-tls-20261223/{README.md,02-dingtalk-tls-firing-resolved.png}`、`reports/generated/drill-disk-tls-20261223T105318.{json,log}` | ✅（首轮因下述探测配置缺陷未触发，修复后以 `tls` 模式重跑通过） |
| 5.1 探活配置缺陷修复 | ① `blackbox-tls` 目标 `https://nginx:443` → `nginx:443`：TCP 探测器要求 `host:port`，原写法 `probe_success=0` 且无 `probe_ssl_earliest_cert_expiry`，证书告警规则永远不触发；② HTTP 探活目标 `/api/v1/exams/midterm-2026/questions` 在 RBAC 后返回 401 使 `HttpProbeFailed`（critical）自 09:49 持续 firing，改为匿名可用的 `https://nginx/ai-edu/readyz`（200） | `deploy/compose/prometheus/prometheus.yml`、`docs/change-log.md`、`docs/verification.md` | ✅（修复后 4 个探测全部 success、告警列表清空） |
| 文档同步 | `docs/runbook.md` §2/§4 增加演练记录与排查要点；`docs/security-baseline.md` 4.4.3/R7 补充演练；`reports/security-evidence/README.md` 演练行改为四场景已完成；`docs/weekly-reports/2026-12-23.md` 同步 | 对应文档 | ✅ |

> 截至本轮，任务书 7.2 要求的四类场景（服务宕机、磁盘写满、数据库损坏恢复、证书过期）均已有演练留档；试点规模（≥5 仓库 / ≥50 实名账号）已按真实流程造数并复测 CI（见第十二节）；剩余缺口为真实班级长期运营与可用率数据、4C8G 目标机型复测、论文与演示视频。

## 十二、试点规模造数与 CI 复测（2026-12-23 11:25–11:45，WSL2 实测）

| 缺口 | 本轮完成 | 证据 / 留档 | 状态 |
| --- | --- | --- | --- |
| 平台规模 ≥50 实名账号 | 新增 `scripts/seed_pilot.py`（幂等，`accounts`/`repos`/`push`/`collect` 四步）；生成 50 名试点学生 `stu230106..stu230155`（学号 2328921006..2328921055，虚构姓名/邮箱），写入 `identities`、门户 `users`（student，PBKDF2 统一初始口令，明文仅存 gitignored `reports/generated/pilot-credentials-*.json`）与 Gitea 同名账号（`must_change_password`）；合计 identities 55、门户学生 55、Gitea 用户 56（另 1 组织）；抽检 `stu230106` 登录门户 200（角色 student、学号 2328921006） | `scripts/seed_pilot.py`、`reports/pilot/README.md`、`reports/pilot/pilot-20261223.json` | ✅ |
| 平台规模 ≥5 在研项目仓库 | 5 名试点学生从 `class-2301/template-python` 生成 `stu230106/project-a` … `stu230110/project-e`；含 `alice/project-a` 共 6 个项目仓库（另有 2 个模板仓库）；每仓库 3 次提交（补充单元测试 + 补充试点记录 + 上报验证），每批最多 3 个仓库并发推送触发 CI；第 3 轮前为 5 个仓库配置平台 Webhook（push）与 `AI_EDU_WEBHOOK_SECRET`/`STUDENT_EMAIL` Secret，验证上报链路 | 同上 | ✅ |
| CI 覆盖率与排队 P95 复测 | 试点 5 仓库 15/15 运行成功、覆盖率均 100%（4 passed）；含 `alice/project-a` 共 6/6 仓库有成功 CI（n=19，18 成功 1 历史失败）；排队（`action_run.started−created`）均值 10.6s、P95 60s、最大 60s（`project-c` 并发时等 runner 空槽 60/55/60s），≤120s；单次运行平均 97.5s、最长 140s（4 作业串行 + `force_pull`）；平台侧收到 5 条 `code_commit` + 5 条 `build_test`（signals 18→28、events 37→47） | `reports/generated/pilot-20261223.json`、`reports/pilot/`、`docs/verification.md`、`docs/change-log.md` | ✅（局限：演示造数、轻负载 n=19，已写入报告第 5 节） |

## 十三、自动测评端到端打通（2026-12-23 下午）

| 缺口 | 本轮完成 | 证据 / 留档 | 状态 |
| --- | --- | --- | --- |
| 2.3/2.4 自动测评链路未闭环（原：CI `assess` 仅占位、门户仅 1 条手工 `ui-demo` 记录） | ① 判分服务 `packages/grader/service.py`：`POST /grade`（`X-Grader-Token` 鉴权）按 `repo/ref` 从 Gitea API 拉归档（50MB 上限）→ 安全解包（拒绝 `..`/绝对路径/链接/设备）→ 自动识别 Python（pytest）/C++（`make test`）→ 复用 `evaluate_assignment` 两次沙箱判分；拉取/解包/内部异常一律返回 `UNDETERMINED`；② 新增 `EngineRunner`（纯标准库经 unix socket 调 Docker Engine API），与 `DockerRunner` 隔离参数逐项一致，/tmp 保持 noexec、新增 `/work` 128m 可写 tmpfs 供 C++ 编译；③ 平台 `packages/ai_edu/auto_assess.py`：Webhook `workflow_run completed` 后后台线程调用判分服务，按 `assessment_id=ci-<owner>-<repo>-<sha12>` 幂等入库、账号只走 `identities` 实名映射、审计 `assessment.auto`；判分服务不可达/超时/非法响应落 `UNDETERMINED`（`environment_fault`、`manual_review=true`）；平台用 `runs` 重新 `judge()`，不盲信服务端 verdict；④ `deploy/Dockerfile.grader`（python:3.12-slim 固定 digest + pytest/pytest-cov + g++/make）、compose 新增仅 backend 的 `grader` 服务（read_only、挂 docker.sock、工作目录宿主机=容器同路径、`GRADER_SERVICE_TOKEN`）、`scripts/deploy_grader.sh`、`scripts/verify_auto_assessment.py` | 单测 `tests/test_grader_service.py`（12 项）、`tests/test_auto_assess.py`（12 项）、`tests/test_grader_runner.py` 新增 6 项；本机全量 `pytest` **64 passed**、`ruff check` 通过；本地端到端（真实试点仓库 `stu230106/project-a@70e7f959`，Gitea 真实归档 + 实际 pytest 两轮各约 590ms）判 `PASS` 并入库、`signals` 生成 `build_test`；`reports/generated/auto-assess-e2e-local-20261223.json`；**WSL 栈内 Docker 沙箱实测（14:04–14:08）**：`bash scripts/deploy_grader.sh` 构建镜像并起 `grader` 服务，`/healthz` 返回 `{"status":"ok","backend":"engine","image":"ai-edu/grader-python:3.12"}`，`grader_selftest.py --backend engine` 4/4 一致，`verify_auto_assessment.py --repo stu230106/project-a` 输出 `[4/4] 自动测评完成：verdict=PASS reasons=[]`（两轮 516ms/534ms），门户 `GET /api/v1/assessments` 2 条（含 `ci-stu230106-project-a-70e7f9591047`）、审计 `assessment.auto` actor=system；证据 `reports/generated/auto-assess-e2e-docker-20261223.json`、`reports/generated/grader-selftest-engine.json`；**真实 push 全流程实测（14:12–14:13）**：推送 `stu230106/project-a@26bcd0742abb`（新增 `tests/test_auto_assess_flow.py`）→ CI 4 作业完成上报 `workflow_run`（`build_test`）→ 3 秒后自动判分 `ci-stu230106-project-a-26bcd0742abb`（`assignment=ci`、PASS、两轮 568/594ms、审计 seq=113），证据 `reports/generated/auto-assess-ci-flow-20261223.json`；文档 `docs/ci-grading.md`、`docs/architecture.md` §3.3 | ✅（代码/单测/本地端到端/Docker 沙箱端到端） | 遗留非阻塞项：CI 模板构建产物（2.2）仍为 🟡；`flaky` 样例在容器后端每次独立容器无法跨运行共享状态故仅 local 后端覆盖 |
