# 教师反馈落实台账（2026-12-28）

> 依据：郑积仕老师 2026-12-28 邮件  
> 仓库：<https://github.com/Theo-yun/ai-edu-platform>  
> 分支：`refactor/runtime-polish`  
> 说明：只记录可核验的完成状态；尚未完成的外部演练明确标记为待执行，不把设计或脚本测试写成真实演练。

## 1. CI 构建制品口径

**状态：已确定。**

最终采用方案 B：**“构建验证 + SHA-256 校验和”替代持久化制品上传**。

理由：

- 当前模板在作业容器内真实执行 Python wheel 构建、安装导入校验及 C++ 测试程序/覆盖率报告打包；
- 对最终产物计算 SHA-256，构建失败会直接阻断流水线；
- 外部 `gitea.com/actions/upload-artifact` 在运行中出现 TLS 握手超时，曾阻断学生提交；
- 当前优先目标是保证全班提交与自动测评稳定，不把外网 Action 放在关键链路；
- 历史 run 68/69 的制品上传成功证据仍保留，但不作为当前稳定模板能力宣称。

论文写法：

> 为避免外部 Action 网络抖动阻断学生提交，当前流水线采用内网拉取与本地构建验证，产出 wheel、C++ 测试程序及覆盖率报告并记录 SHA-256。受控部署环境不依赖外部制品托管服务，因此不提供跨作业持久化制品下载。历史运行已验证 Gitea 制品上传可行，正式生产如部署内网制品库可恢复该能力。

## 2. 真实试点与长期数据口径

**状态：口径已固定。**

- 55 个账号、6 个项目仓库是按真实流程生成的演示数据；
- `theo` 为真实账号端到端验证案例；
- 不将演示数据称为真实班级长期运营数据；
- 不将短期监控结果外推为“学期可用率 ≥99.5%”；
- 论文中的容量和可用率必须同时写明测试时长、样本数量和硬件环境。

## 3. 生产环境与 `age` 恢复

**部署边界：已明确；真实 age 演练与恢复库重放：已闭环（2026-12-31 UTC）。**

- 当前部署形态为 WSL2 单机 Docker Compose；
- k3s 为单节点工程演练，不等同校内正式生产环境；
- 当前 HTTPS 使用自签证书，正式上线必须替换为学校或域名 CA 证书；
- 备份脚本、加密模式、恢复脚本和自动演练路径已有自动化回归；
- 真实 `age` v1.2.1 已从官方 release 下载并安装到 WSL 用户目录；
- 使用临时离线密钥执行真实加密备份与恢复演练，密钥和归档在演练后清理且未进入 Git；
- 2026-12-30 首次真实 age 报告 `reports/security-evidence/age-restore-20261230/restore-drill.json` 的 `replay_consistent=false` 已查明不是数据派生不一致：旧脚本从缺少运行 `.env` 的交付目录调用 Compose，配置插值失败返回 1，重放未执行；旧逻辑又把任意退出码 1 写成 false。
- 已修复容器定位、URI 组件编码、退出码分类、异常输出保留和逐记录差异报告。只有程序正常输出 JSON、退出码 1 且 `ok=false` 才写 `"false"`；连接/执行异常写 `"skipped"` 并保留 `replay_exit_code` 与 `replay_error`。
- 2026-12-31 UTC 重新以一次性离线密钥执行真实 `.dump.age` 备份、SHA-256、解密、临时库恢复、重放和清理：`encrypted=true`，RTO 8 秒、RPO 9 秒，events 287/287、signals 235/235、identities 56/56、identity_skips 52/52，`rows_match=true`，`replay_consistent="true"`、`replay_exit_code=0`、`replay_error=null`，重放前后摘要同为 `67c1688a8964ab06166be93b0c5942ec9fd38dc469dcdf03505b34dc485d419c`，缺失/额外/字段变更均为 0。证据：`reports/security-evidence/age-restore-20261231/`。
- RTO 当前只计 `CREATE DATABASE` 到 `pg_restore` 完成的整秒，不含校验、解密、恢复后验证、清理和真实切换；RPO 当前是测量时刻减去归档 mtime，不是最后一次业务提交时间。8 秒/9 秒只适用于本次约 1.39 MB 的演示库，不能外推到生产。

真实演练完成标准：

1. 安装官方 `age` 与 `age-keygen`；
2. 生成公钥和离线私钥，私钥不进入 Git、WSL 备份目录或容器环境文件；
3. 执行 `BACKUP_ENCRYPTION=age` 生成 `ai_edu_*.dump.age`；
4. 校验 `.dump.age.sha256`；
5. 使用离线私钥恢复到临时 PostgreSQL 数据库；
6. 核对 events、signals、identities 等关键表行数；
7. 保存 RTO、RPO、备份耗时、恢复耗时与 `encrypted=true` 报告。

## 4. 监控外部心跳设计

**状态：设计已明确，外部部署待完成。**

Prometheus 与 Alertmanager 同时停机时无法依赖本机规则告警，需要独立于该主机的监控端。

推荐设计：

```text
外部巡检器（另一台机器 / 独立定时任务 / 云监控）
  每 60 秒请求：
  1. https://门户/healthz
  2. http://主监控机:9090/-/ready
  3. http://主监控机:9093/-/ready
  连续 3 次失败
  → 独立告警通道（钉钉/企业微信/邮件/短信）
```

补充主监控侧 Watchdog：

```yaml
- alert: Watchdog
  expr: vector(1)
```

Watchdog 始终 firing，经 Alertmanager 发送到外部心跳平台；外部平台在 5 分钟内未收到心跳即告警。这样可区分：

- 单个业务服务故障：本机 Prometheus 规则告警；
- 主监控系统整体停机：外部心跳方告警。

## 5. 监控规则逐条演练

**状态：已完成（2026-12-30）。**

需要逐条完成 `firing → 钉钉送达 → 恢复 → resolved` 并保存截图：

| 规则 | 注入方式 | 结果 |
| --- | --- | --- |
| `HostMemoryPressure` | 阈值 0.9 → 0.01 后恢复 | firing、钉钉、inactive、resolved 完成 |
| `HostCPUSaturation` | 阈值 0.9 → 0.0001 后恢复 | firing、钉钉、inactive、resolved 完成 |
| `ContainerMemoryHigh` | 无限制分支 0.25 → 0.0001 后恢复 | firing、钉钉、inactive、resolved 完成 |
| `MonitoringTargetDown` | 真实停止 node-exporter 后恢复 | firing、钉钉、inactive、resolved 完成 |
| `BackupMetricMissing` | 移走 backup textfile 后恢复 | firing、钉钉、inactive、resolved 完成 |
| `ExamOverdueBacklog` | `> 0` → `>= 0` 后恢复 | firing、钉钉、inactive、resolved 完成 |

证据：`reports/security-evidence/monitor-drills-20261230/`，每条规则 4 张真实截图，共 24 张；演练结束规则全部恢复，Prometheus 活动告警为 0。

已有历史演练证据：

- `ServiceDown`：`reports/security-evidence/drill-service-down-20261222/`
- `DiskSpaceLow`、`TLSCertExpiringSoon`：`reports/security-evidence/drill-disk-tls-20261223/`

## 6. 门户监控摘要人工视觉验收

**状态：已完成（2026-12-30）。**

使用管理员账号在以下四种组合检查和截图：

| 场景 | 宽度 | 主题 | 状态 |
| --- | --- | --- | --- |
| 宽屏浅色 | 1920px | light | 待检查 |
| 宽屏深色 | 1920px | dark | 待检查 |
| 窄屏浅色 | 390px | light | 待检查 |
| 窄屏深色 | 390px | dark | 待检查 |

检查重点：卡片换行、活动告警表格、Grafana 按钮、不可达降级提示、文字对比度。

四个场景均已截图并通过视觉检查：宽屏浅色 2554×1405、宽屏深色 2521×1422、窄屏浅色 646×1297、窄屏深色 813×1335。证据：`reports/security-evidence/portal-monitor-ui-20261230/`。

## 7. Runner 30 人并发压测

**状态：已完成有效 30 人并发压测（2026-12-30）。**

验收目标：

- 至少 30 个演示学生仓库在同一时间窗口提交；
- 记录每个 run 的创建、开始、结束和排队时间；
- 输出排队 P50、P95、最大值与运行时长 P95；
- 输出成功率和失败原因；
- 与现有轻量 3 并发试点约 60 秒 P95 对比；
- 压测前备份数据库，压测后清理临时仓库并保留脱敏汇总。

2026-12-30 尝试记录：

- 备份 PostgreSQL 到 `backups/runner-loadtest30-20261230T111808Z/ai_edu_before.dump`；
- 为 30 名 `stu2301xx` 演示学生创建临时仓库并配置 Webhook/Secrets；
- 30 次同刻 push 请求全部接受，Gitea 创建 30 条 `action_run`；
- Runner 成功分配了 2 个 lint task，但没有创建任何 Actions 作业容器，0 条运行进入终态；此前一轮还遇到 WSL 重启中断；
- 该样本判为 `invalid_infrastructure_interruption`，不计算排队 P95，不作为容量结论；
- 30 个临时仓库已全部删除，原始备份保留；
- 无效尝试证据：`reports/pilot/runner-load-30-20261230-attempt.json`；
- 重跑前置条件：先确认 Runner 能正常完成一次模板仓库运行，再重新执行同一脚本。

随后按计划执行 1 个仓库的单次恢复验证（`stu230106/runner-smoke-20261230`）：push 接受并创建 1 条 action_run，Runner 分配 1 个 lint task，但 WSL 环境再次重置，仍未创建作业容器、0 条终态。该临时仓库已删除。因此当前阻塞已确认与 30 并发无关，单任务也无法稳定执行，需先修复 WSL/Runner 运行态后再重跑容量测试。

根因修复与最终有效结果：

- 根因一：重启 Runner 与压测脚本在不同 WSL 实例；脚本新增 `--restart-runner`，在同实例内重启 Runner 后执行。
- 根因二：原 Runner 镜像未预装 Ruff、pytest、coverage、build，每作业在线安装且 `force_pull=true`；使用 13 个离线 Linux wheels 构建 `ai-edu/runner-python:local`，在 `--network=none` 下验证依赖可用，Runner 改为本地镜像并关闭强制拉取。
- Python 模板改为 `python3 -m build --wheel --no-isolation`，利用预装 setuptools/wheel，避免隔离构建再次联网。
- 单次验证：1/1 提交成功，排队 3 秒、运行 13 秒、终态 success。
- 正式 30 人并发：30/30 同刻 push 接受，30 条 action_run 全部进入终态，30 成功、0 失败、0 取消。
- 排队 P50=27 秒、P95=54 秒、最大=55 秒；单次运行时长 P95=176 秒、最大=176 秒。运行时长从 run 创建到结束计时，包含各作业之间的等待，以及 `lint`、`test`、`assess`、`report-ci-result` 作业串行执行，不能与纯命令执行耗时混同。排队 P95 低于此前轻量试点约 60 秒，且本次是 30 人同时提交的更严格场景。
- 有效报告：`reports/pilot/runner-load-30-20261230.json`；单次报告：`reports/pilot/runner-smoke-20261230.json`；30 个临时仓库已清理。

## 8. 班级管理限制

**状态：决定不再开发，写入论文不足与展望。**

论文表述：

> 当前班级以用户属性保存，已发布作业和考试使用派发时名单快照。班级后续新增学生不会自动加入既有派发任务，需要教师重新保存名单。后续可引入独立班级实体、组织架构同步和名单版本机制。

## 9. 每日日志与仓库信息

**状态：已执行。**

- 工作日志正文固定包含仓库地址、分支、功能代码提交号或日志归档提交；
- 2026-12-28 日志：`docs/work-log-20261228.md`；
- GitHub 仓库已推送分支 `refactor/runtime-polish`；
- 远程与本地提交保持一致。

