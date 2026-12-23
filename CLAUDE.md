# CLAUDE.md — AI_EDU 项目开发约束

本仓库是「教学智能体平台」的研发与运维基础设施，同时包含 AI_EDU 核心最小实现。
任何自动化助手或协作者在修改代码前必须阅读本文件。

## 七条架构铁律（不得违反）

1. **事件只追加，不改写。** 所有外部事实以事件（`events` 表）追加入库，禁止 UPDATE/DELETE 已写入事件；修正只能追补新事件。
2. **实名映射，宁缺毋滥。** 账号必须与学号/实名邮箱绑定；提交邮箱映射不到账号时**跳过并记录**到 `identity_skips`，绝不猜测、不按用户名模糊匹配、不记到别人头上。
3. **判不了 ≠ 判错。** 环境故障、超时抖动、偶发失败（flaky）一律判 `UNDETERMINED` 并转人工复核，不得记为学生失败。
4. **适配器只采集，核心不改。** 接入/更换代码托管平台只改 `packages/adapters/`，`packages/ai_edu/` 核心代码改动应为 0 行。
5. **一切可重放。** `signals` 与 `identity_skips` 是派生数据，必须能由 `events` 完整重算；`make replay` 前后摘要一致，SQLite→PostgreSQL 迁移前后摘要一致。
6. **密钥不进仓库。** 密码、Token、Webhook 密钥、私有地址全部来自环境变量或 K8s Secret；`.env` 已忽略；日志与报错不得打印凭据。
7. **变更可回滚，数据可恢复。** 生产变更须有记录；滚动更新零停机，回滚 ≤5 分钟；每日备份 + 每月恢复演练并实测 RTO/RPO。

## 开发规范

- 分支：`feat/<主题>`、`fix/<主题>`，不直接在 `main` 上开发。
- 提交信息：`<type>: <摘要>`（feat/fix/docs/chore/test/refactor/ops）。
- 任何功能改动必须附带自动化测试；合并前 `make check`、`make test` 必须通过。
- 生产环境操作（部署、迁移、重启）须记录到 `docs/change-log.md`，在线考试期间禁止变更。
- 数据合规：公开展示、报告、博客只使用虚构或已脱敏数据。

## 目录约定

| 路径 | 说明 |
| --- | --- |
| `packages/ai_edu/` | 核心：事件、信号派生、重放、判分模型、考试 API、指标 |
| `packages/adapters/gitea.py` | Gitea 适配器（Webhook + API 回补），唯一允许改动的接入层 |
| `packages/grader/` | 沙箱执行器与测评编排 |
| `ci_templates/` | 发给学生的 Python / C++ 仓库模板与 CI 工作流 |
| `deploy/` | compose 全栈、Helm Chart、k3s 清单、备份、监控、反向代理 |
| `loadtest/` | k6 压测脚本 |
| `scripts/` | 初始化、演示数据、判分自测、证书脚本 |
| `docs/` | 部署手册、容量规划、Runbook、等保自查、演练与评测报告 |
| `reports/` | 实测报告（模板在 `reports/templates/`，生成的 JSON 在 `reports/generated/`） |

常用命令：`make check` / `make test` / `make seed` / `make replay` / `make run` / `make grader-selftest`。
