# 最终验证与证据索引

> 本文件是最终验收摘要；性能原始结果在 `reports/`，历史过程见 `docs/change-log.md`。
> 规则：实测数字必须同时保留测试规模、硬件条件与失败边界；不把仿真数据写成真实班级长期运营。

## 1. 自动化与静态检查

最终版本执行结果：

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| Python 语法 | `python -m compileall -q packages tests scripts services` | 通过 |
| Ruff | `python -m ruff check packages tests scripts services` | 全部通过 |
| 自动化测试 | `python -m pytest` | **129 passed** |
| 备份脚本回归 | `wsl bash tests/backup_crypto_test.sh` 或 Linux `make backup-scripts-test` | 通过（age 加密/恢复/演练、明文兼容、失败清理） |
| 前端核心回归 | `node tests/frontend_core_test.js` | 通过（草稿隔离、CSV 注入防护、网络错误转换、考试路由 fail-closed、仓库外链走门户校验） |
| 部署/工作流解析 | YAML 解析 + `helm template` + `kubectl kustomize` | 通过 |
| 前端语法 | `node --check` 4 个 JS 文件 | 通过 |

测试覆盖事件追加与幂等、信号派生与重放、适配器验签与仓库可用性三态、仓库安全跳转、三态判分、沙箱参数与故障注入、自动测评身份归属与幂等、持久队列抢占/重试/租约回收、假名化导出、HTTP、RBAC、CSRF、审计触发器、OAuth 回调等。

## 2. 自动测评判定一致性

`judge()` 最终规则：

- 少于两次运行：`UNDETERMINED / insufficient_runs`；
- 环境或基础设施故障：`UNDETERMINED / environment_fault`；
- 全部超时：`UNDETERMINED / timeout`；
- 全部状态一致通过：`PASS`；
- 全部失败且签名一致且非空：`FAIL`；
- 任意多次运行状态不一致、失败签名不一致、失败签名为空：`UNDETERMINED`。

三种后端均执行 `known_good / known_bad / timeout / flaky / env_fault` 五类样例：

| 后端 | 方式 | 结果 | 原始证据 |
| --- | --- | --- | --- |
| local | 真实子进程；flaky 用跨运行计数文件制造一次通过、一次失败 | **5/5** | `reports/generated/grader-selftest-local.json` |
| docker | 一次性容器；flaky 用 `GRADER_FAULT_INJECT=flaky_once` 在第二轮受控失败 | **5/5** | `reports/generated/grader-selftest-docker.json` |
| engine | Docker Engine API 一次性容器；同样执行受控 flaky 注入 | **5/5** | `reports/generated/grader-selftest-engine.json` |

故障注入不绕过真实沙箱：`known_good` 等仍然实际启动容器；`flaky_once` 保留首次真实结果并在第二轮注入确定性失败，验证 `evaluate_assignment → judge` 整条链不会把偶发不一致记成 `FAIL`。

说明：隔离容器之间不能共享 `counter.txt`，因此生产后端不能使用“同一状态文件在两次容器内轮换”来制造 flaky；受控注入是更可重复、可审计的验证方式。

## 3. 关键指标实测

| 指标 | 实测条件 | 结果 | 证据 |
| --- | --- | --- | --- |
| 平台规模 | 仿真试点，账号/仓库由脚本按真实 API 流程生成 | 55 实名身份、55 门户学生、6 项目仓库、8 Gitea 仓库 | `reports/pilot/pilot-20261223.json` |
| CI 覆盖 | 6 个项目仓库；试点 5 仓库各 3 次 push | 6/6 有成功 CI，试点 15/15 成功 | `reports/pilot/pilot-20261223.json` |
| CI 排队 | `action_run.started - created`，n=19，nearest-rank | P95 60s（目标≤120s） | `reports/pilot/pilot-20261223.json` |
| CI 构建制品 | 真实 Gitea Actions，更新后的 Python/C++ 模板 | run 68/69 全部作业成功；wheel、覆盖率报告、C++ 二进制均已入制品表 | `reports/pilot/ci-artifacts-final.json` |
| Webhook→信号 | WSL2 全栈，实名 push | 约 2.9s（目标≤60s） | `docs/ci-grading.md`、平台 signal 记录 |
| 迁移重放 | SQLite 基线→真实 PostgreSQL 临时库 | 摘要一致、`ok=true` | `reports/generated/migration-verify-*.json` |
| 备份恢复 | 同机 2 次 + OneDrive 副本 1 次 | RTO 7s/7s/9s，RPO 7s/8s/87s | `reports/generated/restore-drill-report-*.md`、`restore-drill-*.json` |
| k3s 滚动/回滚 | WSL2 k3s 单节点、2 副本、持续 `/readyz` 探活 | 更新 12.37s、回滚 15.32s；285 次探活零失败 | `reports/generated/k3s-rollout-drill-report-20261218.md` |
| 在线考试压测 | k6 200 VU/5m；32 逻辑核/15GiB WSL2；单 AI_EDU | P95 24.82ms、错误率 0%、吞吐 77.76 req/s | `reports/generated/loadtest-report-20261218.md` |
| 自动告警与恢复 | 停 optics-vlab、磁盘阈值注入、3 天证书 | 钉钉 firing/resolved；定位与恢复流程留档 | `reports/security-evidence/drill-*` |
| 镜像安全扫描 | Trivy 两轮，固定基础镜像 digest | CRITICAL 0；HIGH 64→53，余项为上游未修复 | `reports/security-evidence/r4-trivy/` |

## 4. 最终版修复与验证

1. `judge()` 不再接受单次自动判分，也不再只比较首尾；新增 `通过→失败→通过` 与空失败签名测试。
2. 信号与自动测评均改为提交作者优先；作者与操作者冲突或无法实名映射时拒绝归属。
3. Docker CLI 与 Docker Engine 自测补齐受控 flaky 注入，三个后端统一为 5/5。
4. Python CI 模板构建 wheel；C++ CI 模板执行 gcovr 覆盖率并打包二进制和覆盖率 XML。为消除外网 Action 依赖，当前模板改为在作业内校验产物并输出 SHA-256 日志，不再调用 `gitea.com/actions/*`。
5. Nginx 保留 `/api/actions_pipeline/` 到 Gitea 的路由兼容历史制品路径；当前学生作业流程不依赖该接口。
6. Gitea 模板仓库已同步最终工作流；Python、C++ 模板分别在 run 77、78 全部作业成功。
7. 最终代码同步并重建 WSL2 演示栈的 AI_EDU/判分镜像：`grader` engine 自测 5/5、自动测评接口返回 `PASS`、`demo_check.sh` **37/37** 通过、Nginx 配置校验通过、Helm 模板与 Kustomize 渲染通过。
8. 自动测评新增 `assessment_jobs`：Webhook 先持久化再确认；worker 条件抢占、租约回收、指数退避重试和队列指标均已实现。真实 PostgreSQL 临时库验证：首次瞬时失败后任务为 `pending`，重试后 `done`、`attempts=2`、结论 `PASS`。
9. Compose 新部署支持独立 `gitea` 数据库/角色，旧 `.env` 未设置时自动回退；一次性 PostgreSQL 数据卷已实测成功创建并登录独立 `gitea` 库。
10. `scripts/export_pilot_dataset.py` 已完成假名化导出与 manifest 校验；自动化测试确认输出不含姓名、邮箱、原仓库名、提交正文与考试答案。真实 PostgreSQL 演示库已成功生成导出快照，`in_roster` 可区分正式名单与历史压测随机学号。
11. Nginx 改为 Docker DNS 动态解析上游。强制重建 AI_EDU 后未手工 reload，等待健康与 TTL 即恢复 `https://localhost/healthz` 200；`ContainerDown` 告警按容器名取最新 `max(container_last_seen)`，消除旧容器 ID 造成的替换误报。最终 `demo_check.sh` 37/37，证据见 `reports/pilot/pilot-ready-validation.json`。
12. 前端真实使用加固：考试草稿键按 `examId + username` 隔离并在主动退出时清理；CSV 单元格对 `= + - @ Tab CR` 开头内容加前缀，防公式注入；运营页移除写死的过期实测数字和不可达的 9090/9093 链接，改为实时显示 `assessment_jobs` 队列；通用弹窗/抽屉增加标题关联、Tab 焦点陷阱与关闭后焦点恢复；网络故障不再被误判成未登录；刷新按钮按真实结果提示成功/失败。Node 核心回归和无头 Chrome 实测通过，浏览器控制台无 JS 异常。
13. 在线考试升级为正式状态机：`exams` 定义考试窗口、时长、次数、结果策略与乱序；`exam_attempts` 绑定用户、学号、开始/截止时间、服务端草稿和提交状态。支持开始幂等恢复、版本化防重、截止自动交卷、15 秒网络宽限、重复提交返回首次成绩、成绩延迟公布。旧随机提交入口仅保留给教师/管理员压测练习，学生不能再绕过 attempt。真实浏览器实测 5 题作答→自动保存→离开恢复→100 分提交→刷新后仍为已提交且无输入框，0 JS 异常；学生二次开始被服务端拒绝。
14. 教师考试管理与题型扩展：`exam_questions` 自动迁移新增 `question_type/options`，支持文本、单选、多选、代码题；教师/管理员新增考试管理页，可在浏览器创建/编辑考试与题目、设置窗口/次数/乱序/成绩策略；已有作答记录后锁定考试配置保护历史。成绩分析提供提交人数、平均/最高/最低分、及格率、分数分布、逐题正确率和学生记录，并支持安全 CSV 导出。真实浏览器实测教师发布 3 种题型→学生作答 50/50→教师查看统计并启用导出，0 JS 异常。
15. 运行期事件物化优化：`signals.materialize_events()` 只派生本次入库事件，采用 `INSERT ... ON CONFLICT DO NOTHING`；Webhook 与 API 回补在重复投递时也会尝试补齐，因此“事件已落库但派生写入中断”可自愈。`make replay` 仍使用全量重建作为最终一致性基准，且不会删除增量路径之外的缓存外历史行；自动化测试覆盖幂等、自愈与不清空已有行。
16. 真实试点备份加密：新增 `BACKUP_ENCRYPTION=age` 可选模式，最终生成 `ai_edu_*.dump.age` / `gitea_*.dump.age`；先在明文归档执行 `pg_restore --list`，再加密、原子发布并只记录最终文件的 basename SHA-256。`restore.sh`、`drill.sh` 自动识别 `.age` 并清理明文临时文件；默认 `none` 保持旧部署兼容。备份脚本回归覆盖加密发布、跨目录校验、恢复、演练 JSON、明文兼容与失败清理。
17. 前端瘦身：删除 `views.js` 中已不再注册、实际不会执行的旧 `legacyExamView`（285 行、约 14 KB）；正式页面只由 `exam.js` 注册。前端回归先验证通用视图不再暗藏考试路由，再验证 `exam.js` 注册成功，避免正式脚本加载失败时静默回退旧实现。
18. 可观测性补口：Grafana「AI_EDU 平台总览」新增测评活动队列（pending/running/failed）、最早待处理任务等待秒数与 5 分钟队列事件面板；自动化契约测试校验指标表达式和面板 ID 唯一性。
19. 仓库外链修复：实测门户当前 9 个仓库中，6 个真实托管仓库返回 302 并正常打开；`class-2301/project-a/b/c` 只在门户留有历史学习记录，Gitea 中已经删除或改名，原外链因此裸 404。新增 `GET /api/v1/repo-open/<owner>/<name>`：校验仓库在当前用户门户范围内、通过 Gitea API 区分“存在/确实不存在/临时未知”，仅允许跳往仓库、Actions 或提交页；不存在时返回中文说明页并引导回门户详情，校验故障时保持原直达兼容。真实 WSL 栈验证结果为 6 个正常跳转、3 个说明页、0 个异常；重建 AI_EDU 后 `demo_check.sh` **37/37**，证据见 `reports/pilot/repo-open-validation-20261223.json`。
20. 弹窗定位修复：考试管理弹窗使用 `fixed + left:50% + translateX(-50%)` 居中，但通用 `fadeUp` 入场动画会覆盖 `transform`，导致弹窗左边缘落在屏幕中线、右半部分超出视口。新增专用 `modalIn` 动画，在起始和结束帧都保留 `translate(-50%, …)`；前端核心回归增加样式契约，WSL 实际返回的 `app.css` 已确认包含居中关键帧。
21. 判分归档解压限额：判分服务保留压缩包 50 MB 上限，并新增解压后总大小 200 MB、成员数 10,000 上限；归档成员边读取边计数，超限立即停止，同时拒绝重复路径、链接和设备文件。超限或损坏统一归为 `UNDETERMINED / source_extract_failed`，不会记学生失败。专项测试覆盖总量超限、成员数超限、重复成员和 HTTP 判分兜底；WSL 备份到 `backups/opt01-grader-archive-20261225T120922Z` 后重建 grader，健康检查正常，主机侧 Engine 自测 5/5。
22. 事件表只追加保护：除应用层只 INSERT 外，SQLite 新增 `events_no_update` / `events_no_delete` 触发器；PostgreSQL 新增 UPDATE/DELETE 行级触发器与 TRUNCATE 语句级触发器。测试实际尝试篡改 SQLite 事件，数据库返回 `events is append-only` 且行数、字段保持不变；原有依赖 UPDATE 造实时样本的测试已改为合法追加事件。WSL 先备份运行文件与 `pg_dump` 到 `backups/opt02-events-append-only-20261225T121200Z`，重建 AI_EDU 后真实 PostgreSQL 中 UPDATE、DELETE、TRUNCATE 均被拒绝，事件数保持 70→70；重建后 `demo_check.sh` 37/37。
23. 关键监控补口：blackbox-http 新增 Gitea `/api/healthz` 与 grader `/healthz` 探测，新增 `GiteaProbeFailed`、`GraderProbeFailed`；`ContainerDown` 扩大到 AI_EDU、Nginx、PostgreSQL、Gitea、Runner、grader、Prometheus、Alertmanager、Grafana、optics-vlab；新增自动测评队列超过 20 条、最早等待超过 5 分钟、失败死信存在三项告警。WSL 先备份配置到 `backups/opt03-monitoring-alerts-20261225T121448Z`，`promtool` 校验 16 条规则通过，热加载后两个新探测均为 1，当前活动告警为空。
24. 真实账号统一开通：新增 `/api/v1/onboarding/accounts` 与管理员“实名开通”弹窗，一次校验并写入 `identities` 与门户 `users`，同一事务避免半成品；服务端生成满足策略的一次性初始密码，配置独立 `GITEA_ADMIN_TOKEN` 时同步创建同名 Gitea 账号，未配置或失败时明确返回待处理状态且重试幂等。门户 `users` 新增 `must_change_password`，新开通和管理员重置账号登录后服务端只允许 me/logout/改密，其它接口返回 403；前端强制显示不可误关的改密弹窗，改密后当前会话恢复。对“先用普通新建、再实名开通”的已有本地上户，明确填写新的指定初始密码后会更新门户密码、恢复强制改密并补建 Gitea。测试覆盖统一开通、幂等重试、Gitea 创建载荷、实名冲突、教师越权、首次登录拦截和改密恢复。WSL 部署前备份源码与数据库到 `backups/opt04-real-account-onboarding-20261227T062717Z`，并在运行 `.env` 中配置独立开户令牌；真实栈临时账号验证 `portal=created / identity=created / gitea=created`、Gitea 查询成功、改密前 403、改密后 200、标志清除；补丁另备份到 `backups/opt04b-onboarding-existing-user-20261227T065407Z`，验证已有账号 `portal=existing / password_updated=true / gitea=created`、旧密码 401、新密码强制改密，随后临时门户/Gitea 记录全部清理，`demo_check.sh` 37/37。
25. 教师作业派发：新增 `assignments` 表与 `GET/POST /api/v1/assignments`，教师/管理员可创建/编辑标题、说明、目标仓库名、Python/C++、截止时间和发布状态；学生只看到 `published=1` 作业，目标仓库按 `本人学习账号/仓库名` 生成。教师统计按有效学生名单计算分配人数、发布时间后有代码提交的去重人数、有测评记录人数及 PASS 人数；已有提交后锁定目标仓库名，草稿仅教师可见。`#/repos` 在教师/管理员侧显示“作业派发”，学生侧显示“我的作业”，不再共用同一视图。专项测试覆盖角色越权、草稿隔离、提交状态、测评状态、统计口径和仓库名锁定。WSL 部署前备份源码/前端与 PostgreSQL 到 `backups/opt05-teacher-assignments-20261227T071106Z`；真实栈教师发布/草稿均 200、教师可见 2 条、学生仅见 1 条且目标仓库为 `本人账号/project-a`、初始状态 `not_submitted`；临时作业和学生已清理，`demo_check.sh` 37/37。
26. 作业目标仓库可打开与准备：`repo-open` 对学生的可见仓库集合加入已发布作业的 `target_repo`，解决首次提交前因暂无学习信号而返回 `repo not found` 的问题。教师新增 `POST /api/v1/assignments/{id}/repos` 与“准备学生仓库”弹窗，可按指定账号或全部在读学生检查目标仓库，缺少时从 `class-2301/template-python|cpp` 生成，已有仓库跳过并返回 created/existing/skipped/failed 汇总。测试覆盖作业目标外链 302、模板生成请求载荷、教师准备仓库、学生越权、已有仓库不改写。WSL 备份到 `backups/opt05b-assignment-repos-20261227T072248Z` 后部署；真实临时学生验证 `prepare_http=200 / created=1`、作业目标仓库正确、首次提交前 `repo-open=302`、Gitea 仓库页 200；临时仓库/Gitea 用户/门户账号均清理为 absent/0。
27. 作业仓库自动准备：学生首次点击已发布作业的“提交代码”时，`repo-open` 发现 Gitea 仓库不存在会自动调用模板生成，成功后直接 302 进入 Gitea，无需教师事先点“准备学生仓库”；自动生成结果写入 `assignment.repo.auto` 审计。若学生 Gitea 账号未开通或令牌无仓库权限，则显示中文说明页“作业目标仓库暂未准备好”，不再返回裸 JSON。教师手动“准备学生仓库”仍保留为批量/排障入口。专项测试覆盖自动创建成功跳转、创建失败说明页及审计目标。WSL 备份 `backups/opt05c-auto-assignment-repo-20261227T073325Z` 后部署；真实临时学生未手动准备，首次 `repo-open=302` 并自动生成目标仓库，Gitea 页面 200，`assignment.repo.auto` 审计存在；临时仓库和账号已清理。
28. 自动仓库联动配置：仓库存在或新建后统一幂等检查并安装 `push` Webhook（`http://ai-edu:8080/webhooks/gitea`）、Actions Secret `AI_EDU_WEBHOOK_SECRET` 与 `STUDENT_EMAIL`；缺失即补、已存在跳过。学生首次点击和教师“准备学生仓库”都会执行自愈，避免“Gitea 仓库有提交但门户无信号、状态不变”。测试覆盖 C++ 模板选择、Webhook/两个 Secret 的调用与载荷；已有仓库可重新点击补齐配置。WSL 已对 `theo/project-a` 执行自愈，确认 Hook 和两个 Secret 均存在。
29. PostgreSQL 增量物化兼容：修复 `_ConnectionProxy.executemany()` 错误调用 psycopg Connection 的问题，改为在 cursor 上执行；测试 fake 明确移除 Connection.executemany，防止只通过 SQLite 的行为掩盖 PostgreSQL 缺陷。
30. Gitea 网页提交实名映射：Gitea 网页编辑生成的 `login@noreply.<已配置域名>` 邮箱由适配器调用 Gitea 管理员 API 反查该用户真实邮箱，再交给核心按 `identities.email` 精确映射；非当前 Gitea 域名的 noreply 邮箱不会反查，防伪造。历史已入库 noreply 事件不可改写，回补时追加新的纠正事件及幂等键，核心仍按同一 `signal_id` 生成 `code_commit`。WSL 回补 `theo/project-a` 后 `inserted=3`，生成 3 条归属 `theo` 的 `code_commit`；作业统计为 submitted=1 / graded=1；测评因两次 exit code 5 且无失败签名按规则为 `UNDETERMINED` 人工复核。
31. 作业 CI 内网化与门户状态联动：Python/C++ 模板仓库拉取改为直接访问内网 `http://gitea:3000`，构建产物改为本地校验与 SHA-256 记录，并用契约测试禁止任何 `http(s)://` 外部 Action。上报步骤优先读取仓库已配置的 `STUDENT_EMAIL` Secret，避免平台为修复流水线产生的管理员提交把判分结果归到空账号。交付备份 `backups/opt10-ci-artifacts-20261227-160019.tar.gz`、`backups/opt11-ci-report-identity-20261227-160222.tar.gz`；WSL 在线工作流备份到 `backups/opt10-ci-artifacts-20261227T080035Z`、`backups/opt11-ci-report-identity-20261227T080230Z`。真实运行 run 82 全部成功，新 `build_test` 归属 `theo`，自动判分 `ci-theo-project-a-f576f2737d15` 为 `PASS`；`hw-f7a6fa8f1c` 统计为 assigned=56 / submitted=1 / graded=1 / passed=1。
32. 作业派发对象精确化：门户用户增加 `class_name`，新增 `GET /api/v1/assignments/audience` 返回在读班级和学生；作业支持“全体在读学生 / 按班级 / 指定学生多选”三种派发方式，`assignment_targets` 固化实际派发名单。学生只看到派给自己的已发布作业；教师提交、测评、通过人数均只统计派发名单；准备仓库默认也只处理该名单。旧作业升级时按原全体学生补齐，不改变历史口径。WSL 部署前备份源码和 PostgreSQL 到 `backups/opt12-assignment-audience-20261227T081855Z`；现有 55 个演示学生归入 `2301班`，`theo` 保留为 `未分班`。运行态实测班级派发 assigned=55，指定 `theo` 后 assigned=1、target_accounts=`["theo"]`；临时验证作业已清理，部署后 `demo_check.sh` **37/37**。
33. 用户班级归属选择器：用户管理接口返回带人数的现有班级；新建用户、编辑用户、实名开通统一改为“未分班 / 选择已有班级 / 新增班级”控件，新增班级时才显示名称输入框，避免手工输入造成班级名称分裂。静态资源增加 `20261227-class-picker` 查询版本，部署后浏览器无需依赖旧缓存。运行态已确认门户首页返回新版本标识且 `views.js` 包含班级选择器和新增班级输入；专项接口、Node 前端回归、Ruff 通过。
34. 监控判定逻辑加固：blackbox HTTP 探针只接受 200，实测访问不存在路径的 `probe_success=0`；通用 `HttpProbeFailed` 排除 Gitea/grader，由专属规则负责，消除重复告警；`ContainerMemoryHigh` 在设置限额时按 90% 判断，未设限额时按单容器占用主机内存 25% 兜底；新增主机内存/CPU 饱和、监控目标离线和备份指标缺失四项规则；`ContainerDown` 覆盖 alert-relay/Loki/Promtail，并仅在 cAdvisor 正常时判断，避免 cAdvisor 故障造成连带误报；Grafana 可用率改为汇总 metrics 与 probe 目标，事件面板改称“本次启动新入库事件数”。WSL 备份到 `backups/opt14-monitoring-logic-20261227T163730Z`；`promtool` 与 blackbox 配置自检通过，热加载后 11/11 抓取目标正常、20/20 规则健康、0 条活动告警。
35. 门户“系统状态”接入监控摘要：新增 `GET /api/v1/ops/monitoring`，由后端并行读取 Prometheus targets/rules/alerts/备份与主机指标以及 Alertmanager 就绪状态，映射为前端安全结构；所有调用 2 秒超时且 fail-open，单个数据源故障不影响门户。前端新增“监控健康摘要”卡片组、活动告警表、Grafana 入口及降级提示，管理员页面不再只显示数据库侧队列。静态资源版本更新为 `20261227-monitor-summary`。WSL 备份 `backups/opt15-frontend-monitor-20261227T164720Z`；真实接口返回 HTTP 200、targets=11/11、rules=20/20、firing=0、Alertmanager 正常，备份与 CPU/内存/磁盘指标均可用。
36. 在线考试可靠性加固：① 新增独立 `ExamAutoSubmitWorker`，默认每 5 秒扫描并服务端结算过期答卷，不再依赖学生浏览器保持打开；② 考试支持全体、按班级、指定学生多选，学生只看到派给本人的考试；③ 旧 `/exams/{id}/questions` 仅教师/管理员可用，学生必须通过本人 attempt 获取题目；④ `exam_attempts` 增加 revision，草稿与提交使用乐观锁，冲突返回 HTTP 409；⑤ 教师统计排除教师练习、按学生去重并以每人最近一次正式提交计算汇总，逐题“作答”只统计真实非空答案。WSL 备份源码和 PostgreSQL 到 `backups/opt17-exam-hardening-20261227T172435Z`；迁移后原 `midterm-2026` 自动补齐 56 人名单，后台 worker 启动后结算 1 条历史过期答卷，真实统计返回 assigned=56 / participants=3 / not_started=53，逐题空答案不再计入作答人数。
37. 在线考试第二批：① 教师可对 `never` 策略考试统一发布成绩并写入审计，成绩发布状态持久化；② 考试可配置及格百分比及首次/最近/最高成绩策略；③ 新增一键复制考试草稿，复制配置和题目但不复制作答；④ 草稿保存失败按 1/2/4/8/10 秒自动重试，网络恢复自动补传，未保存离开提醒，倒计时改用单调时钟并每 30 秒校准服务端；⑤ 题目支持 JSON 批量导入与当前题目导出；⑥ 新增正式答卷活动/过期/自动交卷/草稿冲突指标及 `ExamOverdueBacklog` 告警。WSL 备份源码和 PostgreSQL 到 `backups/opt18-exam-release-20261227T173315Z`；部署后字段迁移成功、Prometheus 21 条规则有效、11/11 目标正常，前端返回 `20261227-exam-release` 资源版本。
38. 测评教师人工复核：`grade_results` 新增 `auto_verdict` 与 `review_verdict/review_note/reviewed_by/reviewed_at`，保留自动结论和原始判分证据；新增 `POST /api/v1/assessments/{id}/review`，仅教师/管理员可把 `UNDETERMINED` 确认为 `PASS` 或 `FAIL`，复核说明必填并写 `assessment.review` 审计。确认后有效 `verdict` 更新，门户、作业状态和统计使用确认结论；API 仍返回原自动结论及复核信息。前端测评列表显示“复核”按钮，详情抽屉展示人工确认入口、原自动结论、复核人、时间和说明。WSL 备份源码与 PostgreSQL 到 `backups/opt19-assessment-review-20261227T174015Z`；真实迁移后历史记录 `auto_verdict` 已回填，原 `UNDETERMINED` 证据未被改写，前端返回 `20261227-assessment-review`。
39. 教师反馈落实台账：新增 `docs/teacher-feedback-action-20261228.md`，将 CI 制品最终口径确定为“构建验证 + SHA-256 校验和”，同步修正 `docs/ci-grading.md` 中已过时的上传 Action 描述；明确真实试点/长期数据边界、WSL2 与自签证书生产边界、外部心跳 Watchdog 设计、逐条监控演练、四场景 UI 验收、30 人 Runner 压测和班级限制论文表述。真实 `age` 演练仍未完成：2026-12-29 执行环境中 Ubuntu apt 与 GitHub release 下载均超时，未安装真实 `age`，该项继续保留为待执行，不写成已实测。
40. 真实 `age` 加密恢复演练：通过 Windows 网络下载官方 `age` v1.2.1 并安装到 WSL `~/.local/bin`；使用临时离线密钥对执行交付仓库 `backup.sh` → `*.dump.age` → SHA-256 → `drill.sh` 解密恢复临时 PostgreSQL。原始报告 `reports/generated/restore-drill-20261230110445.json`，Git 跟踪脱敏证据 `reports/security-evidence/age-restore-20261230/`；结果为 `encrypted=true`、`meets_target=true`、RTO 8 秒、RPO 8 秒、rows_match=true，events 97/97、signals 47/47、identities 56/56。临时密钥、明文和加密归档在演练后清理。报告中的 `replay_consistent=false` 如实保留；同刻对源库运行 replay 为 `ok=true`、digest 前后一致，恢复自动重放仍需继续排查，不将本次演练写成全项通过。
41. Runner 30 人并发压测首次尝试：新增可复现脚本 `scripts/runner_load_test.py`，备份 PostgreSQL 后为 30 名学生建立临时仓库并完成 30 次同刻 push，Gitea 实际创建 30 条 `action_run`。但当前 WSL Runner 在分配 2 个 lint task 后未创建任何 Actions 作业容器，0 条运行进入终态，且此前一轮遭遇 WSL 环境重启；该轮判为 `invalid_infrastructure_interruption`，不计算 P50/P95、不宣称完成 30 人容量验证。30 个临时仓库已清理，证据 `reports/pilot/runner-load-30-20261230-attempt.json`，后续需先验证单次模板运行正常再重跑。
42. Runner 30 人并发压测有效完成：修复跨 WSL 实例重启 Runner 问题，新增 `--restart-runner` 同实例执行；用 13 个离线 Linux wheels 构建 `ai-edu/runner-python:local`，`--network=none` 验证 Ruff/pytest/coverage/build/setuptools 可用；Runner labels 切换本地镜像并设 `force_pull=false`；Python 模板 wheel 构建改为 `--no-isolation`。单次验证排队 3 秒、运行 13 秒、success。正式 30 人 barrier 压测：push 30/30 接受、action_run 30 条、终态 30 条、成功 30/30、失败 0/取消 0；排队 P50=27s、P95=54s、最大55s，运行 P95=176s、最大176s。报告 `reports/pilot/runner-load-30-20261230.json` 与 `runner-smoke-20261230.json`；临时仓库已清理。此前无效尝试证据保留为基础设施问题排查记录，不混入容量统计。
43. 六条核心告警逐条演练：`HostMemoryPressure`、`HostCPUSaturation`、`ContainerMemoryHigh`、`MonitoringTargetDown`、`BackupMetricMissing`、`ExamOverdueBacklog` 均完成真实 firing → 钉钉送达 → 恢复 inactive → 钉钉 resolved。前五类中的资源规则使用阈值注入，目标离线实际停止 node-exporter，备份缺失实际移走 textfile 指标；演练后全部规则恢复原值，Prometheus 活动告警为 0。每条第 4 张截图，共 24 张，证据 `reports/security-evidence/monitor-drills-20261230/`。
44. 门户监控摘要四场景视觉验收：管理员真实登录 `#/ops`，完成宽屏浅色 2554×1405、宽屏深色 2521×1422、窄屏浅色 646×1297、窄屏深色 813×1335 四场景截图；检查目标/规则/告警卡片、备份与主机资源、换行、横向溢出和深色对比度。证据 `reports/security-evidence/portal-monitor-ui-20261230/`。
45. 恢复重放闭环与真实 age 复核：定位旧演练 `replay_consistent=false` 是 Compose 在缺少运行 `.env` 时返回 1、旧脚本将执行异常误归类为派生不一致；修复为重放直接定位运行容器、容器内只替换库名、主机 DSN 组件编码、捕获重放输出、区分退出码 0/1/2，并在不一致时列出缺失/额外/字段变更记录。真实 age v1.2.1 重跑结果：RTO 8 秒、RPO 9 秒，287/287 events、235/235 signals、56/56 identities、52/52 skips，摘要一致，`replay_consistent="true"`、`replay_exit_code=0`、`replay_error=null`；证据 `reports/security-evidence/age-restore-20261231/`。RTO 仅含建库与 `pg_restore`，RPO 是归档 mtime 到测量时刻的代理量，数值只适用于本次约 1.39 MB 演示库。

## 5. 明确未覆盖或不可外推的边界

- **真实班级长期运营**：当前账号/仓库/提交为仿真试点；没有完整学期的真实运营数据。
- **本轮运行打磨为部分部署**：增量物化及其依赖、仓库外链修复已同步到 WSL、重建 `ai-edu` 并复验，`demo_check.sh` 为 37/37；备份加密、旧考试页删除和 Grafana 队列面板仍只在 Windows 交付分支完成代码/脚本验证，尚未同步运行栈。最终交付前仍需对这三项做实际部署复验。
- **真实 `age` 恢复边界**：2026-12-31（UTC）已用真实 `age` v1.2.1 完成 `.dump.age` 加密、校验、解密、临时库恢复和恢复库重放；RTO 8 秒、RPO 9 秒，关键表行数一致，`replay_consistent="true"`。当前 RTO 不含校验、解密、重放、清理和真实切换，RPO 按归档 mtime 代理计算，且只针对本次约 1.39 MB 演示库。一次性私钥已清理，生产仍需使用正式离线密钥重新演练与保管。
- **真实试点工具已准备但未见真实数据**：分库、队列、备份扩展与导出脚本均已验证；真实班级执行后仍需按 `docs/pilot-data-guide.md` 归档授权与最终样本口径。
- **学期可用率 ≥99.5%**：短期仪表盘数字只能证明监控有效，不能替代完整学期观测。
- **校内服务器实际落地**：k3s 演练在 WSL2 单节点完成；校内物理/虚拟机长期运行需现场部署。
- **核心绝对 0 行 diff**：原始开发没有 Git 历史，无法追溯适配器切换前后 diff；后续自动测评接线确实修改了核心编排。应表述为“Gitea 业务逻辑通过适配器隔离”，不要宣称整分支绝对 0 行。
- **磁盘真实写满**：采用阈值注入验证告警和定位，没有冒险写满宿主机根文件系统，因此未测 PostgreSQL 写失败等次生故障。
- **R8 可信计算**：WSL 无 vTPM/Secure Boot，采用补偿控制与书面风险说明，不等于正式等保测评通过。
- **4C8G 性能**：200 VU 在高于 4C8G 的主机完成，不能把该结果标成 4C8G 实测。
- **论文与演示视频**：属于仓库外的最终提交材料，需学生本人完成与现场演练。

## 6. 一键复验

本机：

```bash
python -m pip install -r requirements-dev.txt
python -m compileall -q packages tests scripts services
python -m ruff check packages tests scripts services
python -m pytest
make backup-scripts-test
python scripts/grader_selftest.py --backend local --json-out reports/generated/grader-selftest-local.json
```

WSL2（Docker 可用且 `ai-edu/grader-python:3.12` 镜像存在）：

```bash
PYTHONPATH=. python3 scripts/grader_selftest.py --backend docker --json-out reports/generated/grader-selftest-docker.json
PYTHONPATH=. python3 scripts/grader_selftest.py --backend engine --json-out reports/generated/grader-selftest-engine.json
```
