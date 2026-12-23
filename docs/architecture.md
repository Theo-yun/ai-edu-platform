# 架构与数据流

## 1. 总览

```
 学生 / 教师                    校内服务器（VM 或 k3s 集群）
┌──────────┐   git push   ┌──────────────┐  webhook   ┌───────────────────────────┐
│ 浏览器/CLI │ ───────────▶ │ Gitea        │ ─────────▶ │ Nginx (HTTPS 入口)         │
└──────────┘              │ + Postgres   │            │  ├─ /api/, /webhooks/ → AI_EDU │
                          │ + act_runner │            │  ├─ /vlab/  → optics-vlab      │
                          └──────┬───────┘            │  ├─ /monitor/ → Grafana        │
                                 │ CI 作业             │  └─ /        → Gitea           │
                                 ▼                    └───────────────┬───────────────┘
                          ┌──────────────┐                             │
                          │ 自动测评      │ ── POST /api/v1/assessments ─┤
                          │ 沙箱执行器    │                             ▼
                          └──────────────┘            ┌───────────────────────────┐
                                                      │ AI_EDU 核心（本仓库）       │
                          ┌──────────────┐            │  adapter.gitea (验签/幂等)  │
                          │ Prometheus   │◀─ /metrics ─│  events → signals (派生)   │
                          │ Alertmanager │            │  replay / grading / exam   │
                          │ Grafana/Loki │            │  PostgreSQL（事件+派生+答卷）│
                          └──────────────┘            └───────────────────────────┘
                                 ▲                              │
                                 │ textfile 指标                 ▼
                          ┌──────────────┐            ┌───────────────────────────┐
                          │ pg_dump 备份  │ ──rclone──▶ │ 异地备份（另一台机器/对象存储）│
                          └──────────────┘            └───────────────────────────┘
```

## 2. 核心数据模型

| 表 | 性质 | 说明 |
| --- | --- | --- |
| `events` | 追加写事实表 | `event_type`（`commit.pushed` / `ci.completed`）、`idempotency_key` 唯一、原始 `payload` |
| `identities` | 主数据 | 实名邮箱 ↔ 账号 ↔ 学号 |
| `signals` | 派生表 | 标准信号 `code_commit` / `build_test`，由 `events` 重算 |
| `identity_skips` | 派生审计表 | 映射不到实名邮箱的提交/CI 记录，宁缺毋滥 |
| `grade_results` | 业务结果 | 自动测评结论 `PASS` / `FAIL` / `UNDETERMINED` 与原因 |
| `exams` / `exam_attempts` | 考试状态 | 考试窗口、限次、服务端草稿、截止交卷与成绩公布策略 |
| `exam_questions` / `exam_submissions` | 业务数据 | 题库、历史提交兼容与压测对象；正式 attempt 提交后同步写入 |

## 3. 关键流程

### 3.1 提交 → 信号

1. 学生 `git push` → Gitea 发 `push` Webhook（`X-Gitea-Signature` HMAC-SHA256）。
2. 适配器验签 → 解析提交列表 → 生成 `commit.pushed` 事件；幂等键 = 内容指纹（与 delivery id 无关）。
3. `ingest` 写入 `events`（`ON CONFLICT DO NOTHING`）；随后 `materialize()` 按实名映射派生 `code_commit` 信号。
4. 未映射邮箱不会成为信号，只写入 `identity_skips` 供教师排查。
5. 延迟口径：`events.ingested_at - occurred_at` 或 Webhook 到达至指标 `ai_edu_last_ingest_timestamp_seconds`。

### 3.2 CI 完成 → 信号

Gitea 1.22.3 无原生 `workflow_run` Webhook 事件，故由 CI 流水线末尾的 `report-ci-result` 作业（`if: always()`）聚合 `needs.*.result`，
携带 `X-Gitea-Event: workflow_run` 与 `X-Gitea-Signature`（HMAC-SHA256，密钥为仓库 Secret `AI_EDU_WEBHOOK_SECRET`）上报到 `/webhooks/gitea`。
适配器按与原生 `workflow_run` 相同的结构解析为 `ci.completed` 事件 → `build_test` 信号（结论、耗时、测试数、覆盖率）；
`actor_email` / `commit_author_email` 取自 `git log -1 --format=%ae`，仍走实名映射，未映射则进入 `identity_skips`。
待 Gitea 升级支持 Actions Webhook 或 runs API 后，可直接切回原生事件 / `backfill` 回补，服务端解析与派生逻辑无需改动。

### 3.3 自动测评

CI 收尾作业以 `workflow_run` 负载上报（见 3.2）→ 平台验签落库后，把任务幂等写入 `assessment_jobs`，
由可恢复 worker 调用内网判分服务
（`grader`，仅 `backend` 网络可达，不暴露到门户入口）的 `POST /grade`：
判分服务按 `repo/ref` 从 Gitea API 拉取归档、安全解包、自动识别语言（Python pytest / C++ make test），
经纯标准库 Docker Engine API 在一次性容器沙箱中（`--network none`、256m/1 CPU/pids 64、只读根与非 root、
工作目录只读挂载、硬超时）重复运行两次 → 核心 `grading.judge()` 判定：

- 两次通过 → `PASS`
- 两次同一断言失败 → `FAIL`
- 环境故障 / 超时 / 两次不一致（flaky）/ 失败签名不一致 → `UNDETERMINED`（转人工，不计失败）

结论由平台 `record_assessment()` 按 `assessment_id = ci-<owner>-<repo>-<sha12>` 幂等写入 `grade_results`；
瞬时不可达会按指数退避重试，worker 重启后可回收超出租约的 `running` 任务；重试耗尽仍不可达时落
`UNDETERMINED`（`environment_fault`），正常返回的 flaky 结论不会自动重试。详见 `docs/ci-grading.md`。

### 3.4 重放与迁移

`events` + `identities` 是唯一事实源；`signals`、`identity_skips` 随时可丢弃重算。
`make replay` 比对「重放前摘要 = 重放后摘要 = 由事件直接推导的期望摘要」；
`python -m packages.ai_edu.replay --db postgresql://... --against sqlite:///...` 比对迁移前后两个库的事件推导摘要。

## 4. 铁律的落地位置

| 铁律 | 代码/配置证据 |
| --- | --- |
| 1 事件只追加 | `packages/ai_edu/events.py`、`db.insert_ignore` |
| 2 实名映射宁缺毋滥 | `packages/ai_edu/signals.py` 的 `derive()` 与 `identity_skips` |
| 3 判不了≠判错 | `packages/ai_edu/grading.py::judge`、`tests/test_grading.py` |
| 4 适配器只采集 | 所有平台差异集中在 `packages/adapters/gitea.py` |
| 5 一切可重放 | `packages/ai_edu/replay.py`、`tests/test_replay.py` |
| 6 密钥不入库 | `.gitignore`、compose `.env`、Helm `existingSecret`、K8s Secret |
| 7 可回滚可恢复 | Helm 滚动策略、`rollout undo`、`deploy/backup/*` |
