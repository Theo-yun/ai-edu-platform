# 任务书最终对照清单

> 依据：《福建理工大学本科毕业设计（论文）任务书》——教学智能体平台的代码托管、持续集成与容器化运维系统设计与实现（2026-10-11）。
>
> 本文件是最终验收口径：只记录当前有效状态；历史变更见 `change-log.md`，原始数据见 `reports/`。

状态说明：✅ 已完成并有代码/实测证据；🟡 已有实现或演练，但存在必须如实说明的边界；⏳ 为论文、视频、真实长期运营等非代码交付。

**当前结论：工程功能、核心指标和实验证据已达到毕业设计可交付状态，并已补齐真实试点所需的持久测评队列、分库初始化和假名化导出工具。剩余主要是论文、演示视频、现场答辩准备，以及只能由真实长期运行或校内硬件环境产生的外部证据。**

## 1. 设计任务逐项核对

| # | 任务书要求 | 当前证据 | 状态与边界 |
| --- | --- | --- | --- |
| 1.1 | Gitea + PostgreSQL | Compose、k3s 清单；WSL 全栈运行；新部署默认创建独立 Gitea 库/账号，旧卷自动兼容共享模式 | ✅ |
| 1.2 | 按项目建组织 | `scripts/bootstrap_gitea.py` 创建 `class-2301` 及模板仓库 | ✅ |
| 1.3 | Python/C++ 模板：目录、pre-commit、单测、CI | `ci_templates/{python,cpp}`；Python wheel 与 C++ 可执行文件/覆盖率报告已在真实 Actions 上传为制品 | ✅ 实证：`reports/pilot/ci-artifacts-final.json` |
| 1.4 | 账号与学号实名绑定 | `identities`、门户 `users`、Gitea 账号统一实名；55 条演示实名身份 | ✅ 规模为仿真试点数据 |
| 1.5 | 提交邮箱与账号不一致时 CI 提示 | Python/C++ 模板均有 `Identity notice`，读取 `STUDENT_EMAIL` Secret | ✅ |
| 1.6 | 映射不到时跳过并留痕 | `signals.py` 实名精确映射；未映射或身份冲突写入 `identity_skips`，不猜测 | ✅ |
| 2.1 | Gitea Actions CPU Runner（GPU 选做） | act_runner 0.2.11，试点仓库与模板流水线实跑成功 | ✅ GPU 明确属于选做，不实施 |
| 2.2 | CI：规范、单测、覆盖率、构建产物 | Python：ruff、pytest+cov、wheel 上传；C++：clang-format、gcovr 行覆盖率、二进制与报告上传 | ✅ 模板 run 68/69 实跑成功 |
| 2.3 | 自动测评：沙箱、超时、资源限制、确定性判分 | `DockerRunner`/`EngineRunner`；Gitea 归档→判分服务→两次隔离运行→幂等入库；任务写入 `assessment_jobs` 持久队列，worker 可恢复、指数退避重试并暴露积压指标 | ✅ |
| 2.4 | 环境故障、超时、flaky 判“未判定” | `judge()` 强制至少两次且比较全部运行；local/Docker/Engine 自测均 5/5；支持 `infra_error` 与 `flaky_once` 注入 | ✅ 证据：`reports/generated/grader-selftest-{local,docker,engine}.json` |
| 3.1 | 适配器改为 Gitea API + Webhook | `packages/adapters/gitea.py` 支持 HMAC 验签、push/CI 上报、REST API 回补 | ✅ |
| 3.2 | 产出 `code_commit`、`build_test` | `packages/ai_edu/signals.py`；事件到信号、重复投递幂等均有单测与全栈实证 | ✅ |
| 3.3 | 采集幂等、可重放 | 内容指纹 + 冲突忽略；`make replay` 摘要前后一致；重复投递不产生重复信号 | ✅ |
| 3.4 | AI_EDU 核心代码改动 0 行，只改适配器 | Gitea 协议、验签、载荷标准化均隔离在适配器；事件/信号/重放模型不依赖 Gitea | 🟡 原始开发无 Git 历史，无法还原“切换前后”的真实 diff；后续自动测评接线又改了 `packages/ai_edu`。应如实表述为“Gitea 业务逻辑适配器隔离”，不能宣称整分支绝对 0 行 |
| 4.1 | 校内服务器搭建 k3s | k3s 单节点、2 副本、Helm 滚动/回滚已在 WSL2 实测 | 🟡 工程演练完成；真正校内服务器长期运行依赖机房资源，不在本机证据范围内 |
| 4.2 | Helm/Kustomize 部署 AI_EDU、optics-vlab、Gitea | Helm Chart 与 Kustomize 清单齐全，三类工作负载均运行验证 | ✅ |
| 4.3 | 完善 Dockerfile 与 k8s 清单 | 非 root、只读根、cap-drop、探针、PDB、HPA、ServiceMonitor、NetworkPolicy | ✅ |
| 4.4 | 滚动更新与一键回滚 | 更新 12.37s、回滚 15.32s，持续探活 285 次全部 200 | ✅ |
| 4.5 | SQLite→PostgreSQL，`make replay` 全班一致 | 临时 PostgreSQL 恢复/迁移后跨库派生摘要完全一致 | ✅ 证据：`reports/generated/migration-verify-*.json` |
| 5.1 | Prometheus + Grafana 监控主机/容器/接口 | node-exporter、cAdvisor、HTTP 延迟/错误指标及 Grafana 大盘均已实测 | ✅ |
| 5.2 | Loki 集中日志 | Loki + Promtail + Grafana 日志面板 | ✅ |
| 5.3 | 告警推送到企业微信、钉钉或邮件 | Alertmanager → alert-relay → 钉钉；服务宕机/恢复、磁盘、证书告警均有实推记录 | ✅ 三选一即可，不需要全通道实现 |
| 5.4 | 数据库每日自动备份并异地保存 | systemd timer 每日备份、sha256、`rclone` 到 OneDrive、保留和失败告警；配置 `GITEA_DATABASE_URL` 后同时备份独立 Gitea 库 | ✅ 生产需复核云同步任务与凭据权限 |
| 5.5 | 每月恢复演练并记录用时 | 本地恢复 2 次、异地副本恢复 1 次；RTO 7s/7s/9s，RPO 7s/8s/87s | ✅ 已满足“实测≥2次”；长期按月执行属于运营纪律 |
| 5.6 | k6 在线考试压测并对照容量方案 | 200 VU：P95 24.82ms、错误率 0%、吞吐 77.76 req/s；保留首轮失败与整改过程 | ✅ 实测环境高于 4C8G 假设，论文须写明测试硬件，不可冒称 4C8G |
| 6.1 | 等保二级技术自查与整改证据 | R1–R8 台账、截图、扫描与补偿说明齐全 | ✅ 作为技术自查材料；R8 为平台限制说明和补偿控制，不等于取得等保测评结论 |
| 6.2 | 全站 HTTPS | Nginx TLS 1.2/1.3、HTTP 跳转、自签/正式证书脚本 | ✅ 演示用自签，生产必须换正式 CA 证书 |
| 6.3 | 最小权限 | 容器非 root/只读/cap-drop；判分容器无网络、只读、限资源；门户 RBAC | ✅ `grader` 持有 Docker socket 是高权限信任边界，只能留在 backend 内网 |
| 6.4 | 密钥不进仓库 | `.env`/runtime dump/凭据输出忽略；Compose 环境变量、K8s Secret；真实密钥未入库 | ✅ |
| 7.1 | Runbook 覆盖宕机、磁盘、数据库、证书 | `docs/runbook.md` 四类场景、定位、恢复、回滚齐全 | ✅ |
| 7.2 | 四类场景逐一实际演练 | 服务宕机、数据库恢复、短有效期证书均实际演练并报警 | 🟡 磁盘场景采用阈值注入，验证了告警/定位/恢复流程，但未真实写满生产根分区；论文须明确该边界 |

## 2. 任务书主要技术指标

| 指标 | 目标 | 最终结果 | 判定 |
| --- | --- | --- | --- |
| 平台规模 | ≥5 在研仓库、≥50 实名账号 | 6 个项目仓库；55 条实名身份、50 个新增 Gitea 实名账号 | ✅ 仿真试点数据 |
| CI 覆盖率 | 项目仓库 100% | 6/6 有成功 CI，试点 15/15 成功 | ✅ |
| CI 排队 P95 | ≤120s | 60s（n=19）；轻负载并发 | ✅ |
| 自动测评 | 已知样例 100%，环境故障 100% 未判定 | local/Docker/Engine 均 5/5；包含 flaky 与故障注入 | ✅ |
| 信号延迟 | ≤60s | 实测 2.9s | ✅ |
| 重复投递 | 不产生重复信号 | 自动化测试 + 演练通过 | ✅ |
| 核心改动 | 0 行 | Gitea 逻辑隔离在适配器；无原始迁移 diff，后续自动测评接线改动核心 | 🟡 见设计任务 3.4，需如实说明口径 |
| 数据库迁移重放 | 前后完全一致 | PostgreSQL 与 SQLite 跨库摘要一致 | ✅ |
| 学期可用率 | ≥99.5% | 短期仪表盘可用率约 99.87%，无完整学期样本 | ⏳ 不能由短期数据外推为学期结论 |
| RPO/RTO | ≤24h / ≤30min，演练≥2次 | 3 次演练；最差 RPO 87s、RTO 9s | ✅ |
| 滚动/回滚 | 零停机，回滚≤5min | 更新/回滚零失败；回滚 15.32s | ✅ |
| 在线考试性能 | 200 并发，P95≤500ms，错误率<0.1% | P95 24.82ms，错误率 0% | ✅ 测试主机为 32 逻辑核/15GiB，高于规划假设 |
| 安全自查 | 清单、结论、证据、整改闭环 | 自查台账与证据归档；R2/R8 写明环境边界 | ✅ 技术自查口径 |

## 3. 可展示成果与交付物

| 成果 | 位置 | 状态 |
| --- | --- | --- |
| 基础设施代码仓库 | `deploy/`、`ci_templates/`、Grafana/Prometheus 配置 | ✅ |
| Grafana 大盘与告警演练 | `reports/security-evidence/grafana-dashboard-20261223/`、`drill-*` | ✅ |
| 恢复演练报告（RTO/RPO） | `reports/generated/restore-drill-report-*.md` | ✅ |
| 压测报告 | `reports/generated/loadtest-report-20261218.md` | ✅ |
| Runbook | `docs/runbook.md` | ✅ |
| 平台运营数据 | 55 身份、6 项目仓库、CI/信号/测评数据、短期可用率 | 🟡 仿真试点数据完整；真实班级长期数据待上线 |
| 技术博客 2 篇 | `docs/blog/01-*.md`、`02-*.md` | ✅ |
| 毕业论文 | 另交材料 | ⏳ 仓库不作为论文正文载体 |
| 演示视频 | 另交材料 | ⏳ 建议按 `docs/demo-guide.md` 录制 |

## 4. 基本要求

| 要求 | 状态 |
| --- | --- |
| 生产变更留记录、考试期间不变更 | ✅ `docs/change-log.md` 与 `docs/runbook.md` |
| 独立分支、`make check`/`make test` 通过、新功能带测试 | ✅ |
| 周报、AI 使用记录、数据合规说明 | ✅ 对应 `docs/weekly-reports/`、`ai-usage-log.md`、`data-compliance.md` |
| 答辩现场故障演练：停服务→告警→定位→恢复 | ⏳ 流程与录屏步骤已备，需本人提前背熟并现场完成 |
| 能解释代码并现场小改 | ⏳ 个人答辩准备 |
| 公开展示只用虚构/公开数据 | ✅ 账号姓名、邮箱、仓库均为虚构 |
| 诚实报告测试规模与限制 | ✅ 本清单保留未完成项与条件差异，不报最好一次代替全部 |

## 5. 最终不再投入的方向

- GPU Runner、额外编程语言判分、AI 自动出题或 LLM 判分；
- 同时接入企业微信、钉钉和邮件三个告警渠道；
- 为形式统一把 `pg_dump` 替换成 restic/pgBackRest；
- 继续增加演示账号、虚构仓库或 UI 页面；
- 在 WSL 上模拟 vTPM/Secure Boot 或伪造学期可用率；
- 没有真实 4C8G 硬件时继续微调程序；只需论文准确披露硬件条件。

## 6. 真实试点就绪能力

| 能力 | 实现 | 验证 |
| --- | --- | --- |
| 测评任务重启恢复 | `assessment_jobs` 持久表、租约回收、条件 UPDATE 抢占、最多 3 次指数退避 | SQLite 自动化测试 + 真实 PostgreSQL 临时库重试成功 |
| 数据库职责隔离 | 空数据卷自动创建 Gitea 独立库/角色；旧 `.env` 保持兼容 | 一次性 PostgreSQL 数据卷实测 `gitea|gitea` 可独立登录 |
| 双库与加密备份 | `GITEA_DATABASE_URL` 存在时同时导出、校验、异地复制；`BACKUP_ENCRYPTION=age` 输出 `.dump.age`，恢复/演练自动识别并清理明文临时文件 | `make backup-scripts-test` 覆盖加密、恢复、演练、明文兼容和失败清理；真实试点上线前需安装 `age` 并用真实离线私钥完成一次 `.dump.age` 恢复演练 |
| 真实数据假名化导出 | `scripts/export_pilot_dataset.py` 输出 6 类 CSV + SHA-256 manifest | 单测验证不含姓名/邮箱/仓库名/提交正文/答案；真实 PostgreSQL 演示库导出成功 |
| 合规与操作流程 | `docs/pilot-data-guide.md` 覆盖授权、上线闸门、周快照、指标口径和撤销/销毁 | 文档清单 |

## 7. 最终验收命令

```bash
python -m pip install -r requirements-dev.txt
python -m compileall -q packages tests scripts services
python -m ruff check packages tests scripts services
python -m pytest
python scripts/grader_selftest.py --backend local
python scripts/grader_selftest.py --backend docker
python scripts/grader_selftest.py --backend engine
```

验收原始证据索引见 `docs/verification.md`，生产操作与答辩流程见 `docs/runbook.md`、`docs/demo-guide.md`。
