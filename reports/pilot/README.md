# 试点规模数据与 CI 指标复测（2026-12-23）

> 对应任务书主要技术指标 (1) 平台规模（≥5 个在研项目仓库、≥50 个实名绑定账号）与 (2) CI（项目仓库 CI 覆盖率 100%、排队 P95 ≤2 分钟）。
> 环境：WSL2 全栈（Gitea 1.22.3 + act_runner 0.2.11（capacity 2）+ PostgreSQL 16.3 + Nginx），2026-12-23 11:25–11:45（CST）。
> 原始数据：`reports/pilot/pilot-20261223.json`（由 `scripts/seed_pilot.py --steps collect` 生成）。

## 1. 账号（≥50 实名绑定）

`scripts/seed_pilot.py --steps accounts` 生成 50 名试点学生并写入三处：

- 平台 `identities`：`stu230106..stu230155`，学号 `2328921006..2328921055`，姓名/邮箱（`stu23xxxx@stu.edu.cn`，姓名为虚构姓名池组合）；
- 门户 `users`：50 个 `student` 角色账号（含 `student_no`、`account`，统一初始口令仅存 PBKDF2 哈希，明文写入被 gitignore 的 `reports/generated/pilot-credentials-*.json`）；
- Gitea：50 个同名账号（`must_change_password=true`，与门户账号一一对应，用于提交邮箱实名提示）。

| 项 | 试点前 | 试点后 |
| --- | --- | --- |
| `identities` 实名身份 | 5 | **55** |
| 门户学生账号（`users` role=student） | 5 | **55** |
| Gitea 用户（含 `gitadmin`、组织 `class-2301`） | 7 | 57（其中用户 56） |

抽检：以 `stu230106` + 初始口令登录门户 `POST /api/v1/auth/login` 返回 200，角色 `student`、学号 `2328921006`、权限为学生会话权限集。

## 2. 在研项目仓库（≥5）

5 名试点学生（`stu230106`..`stu230110`）在 Gitea 从 `class-2301/template-python`（模板仓库，含 `.gitea/workflows/ci.yml`）生成 5 个在研项目仓库：

- `stu230106/project-a`、`stu230107/project-b`、`stu230108/project-c`、`stu230109/project-d`、`stu230110/project-e`
- 加上已有 `alice/project-a`，纳入统计的项目仓库共 **6 个**（另有 2 个模板仓库 `template-python`/`template-cpp`）；
- 每个试点仓库分 3 轮追加提交（第 1 轮 `test: 补充负数相加单元测试`、第 2 轮 `docs: 补充试点记录说明`、第 3 轮 `docs: 验证 CI 结果上报平台`），按每批最多 3 个仓库并发推送（模拟小组集中提交，推送后 Gitea 以学生姓名/邮箱为作者记录）；
- 第 3 轮前为 5 个试点仓库配置平台 Webhook（`push` → `http://ai-edu:8080/webhooks/gitea`，HMAC 密钥 `AI_EDU_WEBHOOK_SECRET`）与 Actions Secret（`AI_EDU_WEBHOOK_SECRET`、`STUDENT_EMAIL`），验证「提交事件 → 平台信号」与「CI 结果 → 自动测评」在本批学生仓库上也成立。

## 3. CI 运行结果（action_run 表 + 作业日志）

### 3.1 试点仓库（15 次运行，全部成功）

| 仓库 | run | 提交 | 状态 | 排队(s) | 运行时长(s) | 覆盖率 | 通过用例 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| stu230106/project-a | 1 | test: 补充负数相加单元测试 | success | 1 | 137 | 100.0% | 4 |
| stu230106/project-a | 2 | docs: 补充试点记录说明 | success | 0 | 123 | 100.0% | 4 |
| stu230106/project-a | 3 | docs: 验证 CI 结果上报平台 | success | 1 | 127 | 100.0% | 4 |
| stu230107/project-b | 1 | test: 补充负数相加单元测试 | success | 3 | 140 | 100.0% | 4 |
| stu230107/project-b | 2 | docs: 补充试点记录说明 | success | 2 | 133 | 100.0% | 4 |
| stu230107/project-b | 3 | docs: 验证 CI 结果上报平台 | success | 3 | 138 | 100.0% | 4 |
| stu230108/project-c | 1 | test: 补充负数相加单元测试 | success | 60 | 106 | 100.0% | 4 |
| stu230108/project-c | 2 | docs: 补充试点记录说明 | success | 55 | 107 | 100.0% | 4 |
| stu230108/project-c | 3 | docs: 验证 CI 结果上报平台 | success | 60 | 107 | 100.0% | 4 |
| stu230109/project-d | 1 | test: 补充负数相加单元测试 | success | 0 | 109 | 100.0% | 4 |
| stu230109/project-d | 2 | docs: 补充试点记录说明 | success | 2 | 114 | 100.0% | 4 |
| stu230109/project-d | 3 | docs: 验证 CI 结果上报平台 | success | 2 | 85 | 100.0% | 4 |
| stu230110/project-e | 1 | test: 补充负数相加单元测试 | success | 2 | 109 | 100.0% | 4 |
| stu230110/project-e | 2 | docs: 补充试点记录说明 | success | 4 | 114 | 100.0% | 4 |
| stu230110/project-e | 3 | docs: 验证 CI 结果上报平台 | success | 3 | 85 | 100.0% | 4 |

> `project-c` 三次排队 60s / 55s / 60s：同一批 3 个仓库同时推送时 runner capacity=2，第 3 个作业等待空槽所致，为本次最大排队值。

### 3.2 已有演示仓库 `alice/project-a`（4 次运行，3 成功 1 历史失败）

| run | 提交 | 状态 | 排队(s) | 运行时长(s) | 覆盖率 | 通过用例 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | ci: use aliyun pypi mirror | failure（历史配置提交，9s 失败，无覆盖率） | 2 | 9 | — | — |
| 2 | feat: 增加乘法与幂运算及单元测试 | success | 1 | 36 | 100.0% | 6 |
| 3 | docs: 补充乘法与幂函数说明 | success | 0 | 39 | 100.0% | 6 |
| 4 | docs: 演示提交 | success | 1 | 34 | 100.0% | 6 |

## 4. 指标结论

| 指标 | 要求 | 实测 | 结论 |
| --- | --- | --- | --- |
| 平台规模：在研项目仓库 | ≥5 | 6（5 试点 + alice） | ✅ |
| 平台规模：实名绑定账号 | ≥50 | 55 实名身份 / 55 门户学生 / 50 新 Gitea 实名账号 | ✅ |
| 项目仓库 CI 覆盖率 | 100% | 6/6 仓库有成功 CI 运行（试点 15/15 成功） | ✅ |
| 流水线排队 P95 | ≤2 分钟（120s） | **60s**（n=19：15 试点 + 4 alice；均值 10.6s，最大 60s；试点内 n=15 P95 亦为 60s） | ✅ |
| 测试覆盖率 | （CI 门槛 70%） | 5 个试点仓库与 alice 最新运行均 **100%**（4 / 6 passed） | ✅ |

**口径**：

- 排队时间 = `action_run.started − action_run.created`（Gitea 收到 push 建 run → runner 开始执行），按秒计；P95 用 nearest-rank（升序第 `ceil(0.95·n)` 个样本）。
- 旧脚本 `scripts/ci_metrics.py` 的口径为「提交时间 → 第 1 个作业日志首行」，其中包含 run 启动后第一个作业的调度/执行时间（实测约 10–15s），偏保守（2026-12-18 报告 P95=37.3s）。本次以数据库 `action_run` 时间戳为准，两个口径都满足 ≤120s。
- 覆盖率取自 `pytest-cov` 的 `Total coverage: xx.xx%`（`--cov-fail-under=70`）。

**平台侧联动（第 3 轮验证）**：配置 Webhook 与 Secret 后，5 名试点学生各产生 1 条 `code_commit` 与 1 条 `build_test` 信号（`stu230106..stu230110`，`occurred_at` 2026-12-23T03:39–03:43Z），平台 `events` 37→47 条（`commit.pushed` 28、`ci.completed` 19）、`signals` 18→28 条（`code_commit` 12、`build_test` 16），无 `identity_skips`；门户「学习账号」列出 55 个实名账号。

**运行时长说明**：单次运行平均 97.5s、最长 140s（试点仓库 85–140s），包含 `lint`/`test`/`assess`/`report-ci-result` 四个作业串行执行；`act_runner` 配置 `force_pull: true`，每个作业都要拉取 `gitea/runner-images:ubuntu-latest` 镜像，这是主要耗时。运行时长不是任务书指标，仅如实记录。

## 5. 局限（如实说明）

- 50 名试点账号、5 个试点仓库与提交均为演示环境按真实流程生成的数据（姓名/邮箱为虚构，见 `docs/data-compliance.md`），**不是真实班级的长期运营数据**；长期可用率（≥99.5%）与真实服务人数仍需上线后持续观测。
- 排队样本来自「每批最多 3 个仓库同时推送」的轻负载（n=19，含 1 次历史失败运行）；若全班 50 人同一时刻集中提交，runner capacity=2 时排队会明显长于本次实测，生产环境需按 `docs/capacity-plan.md` 评估扩容 runner。
- 生成仓库（模板 clone）本身不产生 Actions 运行，Gitea 也不复制模板仓库的 Webhook/Secret；每个试点仓库的 3 次运行均由后续 push 触发，Webhook 与 Secret 在第 3 轮前单独配置（`scripts/seed_pilot.py --webhook-secret`）。
- 可重跑：`python scripts/seed_pilot.py --gitea-password ... --db ... --steps collect --out reports/generated/pilot-<日期>.json`（已存在的账号/仓库/提交会跳过，幂等）。

## 6. 截图证据（`reports/pilot/screenshots/`）

| 文件 | 内容 |
| --- | --- |
| `01-gitea-explore-repos.png` | Gitea 仓库列表：5 个试点项目仓库（`stu230106`..`stu230110` 的 `project-a`..`project-e`，描述含学生姓名）+ `alice/project-a` + 2 个模板仓库，共 8 个仓库 |
| `02-gitea-admin-users-56.png` | Gitea 管理后台「用户帐户管理（总计 56）」：`gitadmin` + 5 个演示学生 + 50 个试点账号 `stu230106`..`stu230155`（顶部黄色提示为经 `https://localhost` 访问而 ROOT_URL 为 `https://git.class2301.edu.cn/` 的已知提示，非故障） |
| `03-gitea-project-c-actions.png` | `stu230108/project-c` 的 Actions 运行记录：3 次 push 运行（#1/#2/#3）全部成功，单次约 1m45s–1m47s |

> 截图为 2026-12-23 11:46–11:48 使用无头 Chrome（`--ignore-certificate-errors`、1600px 宽）经 `https://localhost` 访问 Gitea 截取；`stu230108/project-c` 在同批 3 个并发推送时排队 60s/55s/60s，即 `03` 截图中最近的 3 次运行。

