# 答辩演示手册（Demo Guide）

> 目标：8 分钟内让评委看到「代码托管 → CI → 事件溯源信号 → 三态判分 → 监控告警 → 备份/高可用/性能」的完整闭环，且每个结论都有留档证据。
> 适用环境：WSL2 中 `~/ai-edu-platform`，Docker Compose 全栈已启动（`deploy/compose/docker-compose.yml`）。

## 0. 演示前 10 分钟检查清单

1. 在 WSL 仓库根目录执行自检（只读，不打印密码）：

   ```bash
   cd ~/ai-edu-platform
   bash scripts/demo_check.sh
   ```

   出现「演示环境就绪」再继续；有 `[FAIL]` 按提示处理（常见：容器没起 → `docker compose -f deploy/compose/docker-compose.yml up -d`，等 30 秒再自检）。

2. 浏览器提前打开并接受自签证书（每个入口首次访问都要点「高级 → 继续前往」）：

   - 平台前端：<https://localhost/portal/>（**需先登录**：`deploy/compose/.env` 中已配置 `AI_EDU_ADMIN_PASSWORD` / `AI_EDU_TEACHER_PASSWORD` / `AI_EDU_DEMO_PASSWORD`，且部署后已执行过 `scripts/seed_users.py`；答辩时用 `admin` 展示「用户与权限」「审计日志」，用 `alice` 展示学生个人范围与考试学号绑定。门户按角色展示页面：学生可见「首页 / 学习记录 / 代码与作业 / 测评结果 / 在线考试」，教师可见「首页 / 学习记录 / 学生账号 / 代码与作业 / 测评结果」，管理员可见全部 9 个页面「首页 / 学习记录 / 学生账号 / 代码与作业 / 测评结果 / 在线考试 / 系统状态 / 用户管理 / 操作日志」；首页随角色显示个人学习概况、班级概况或管理员工作台（平台学习概览、测评分布与全部功能入口）。学习记录支持检索与导出 CSV，测评结果支持按结论筛选，在线考试即时出分；右上角可切换深浅主题、开启 15s 自动刷新，`Ctrl+K` 打开快捷搜索）
   - Gitea：<https://localhost/>（右上角登录演示账号 `alice`，密码见答辩前准备；管理员账号不用于演示）
   - Grafana：<https://localhost/monitor/>（提前登录，密码在 `deploy/compose/.env` 的 `GRAFANA_ADMIN_PASSWORD`，**不要投屏输入**）
   - Prometheus：<http://localhost:9090/alerts> 与 <http://localhost:9090/targets>
   - Alertmanager：<http://localhost:9093>
   - 门户监控摘要：管理员登录后进入“系统状态”，可直接看到抓取目标、告警规则、活动告警、最近备份与主机 CPU/内存/磁盘；完整趋势仍点击“打开 Grafana”。

3. 准备两个终端窗口：
   - 终端 A：`cd ~/ai-edu-platform`，用于跑判分自测、curl 查询；
   - 终端 B：用于可选的故障注入（`docker compose stop/start optics-vlab`）。

4. 关闭微信/QQ/系统通知；确认终端和浏览器标签页不暴露 `.env`、密码或 token；提前准备离线兜底报告目录 `reports/generated/`。

## 1. 主线演示脚本（约 8 分钟）

### 第 1 幕 开场与架构（约 30 秒）

- 画面：打开平台前端 <https://localhost/portal/> 的首页（先展示首页的关键指标、近 14 天学习活动柱状图与测评结论分布，再结合 `docs/architecture.md` 口头说明四层架构）。
- 查看详情演示（可选 30 秒）：首页点 KPI「学习记录」→ 带筛选条件的学习记录列表 → 点某条记录「查看」打开详情抽屉 → 从抽屉进入仓库/学生详情页，顶部面包屑与「返回」可逐级回到首页；点趋势柱可查看当日记录，点测评结果分布可筛出「通过 / 未通过 / 待确认」。
- 台词示例：「系统分四层：Gitea 负责代码托管与 Actions CI；AI_EDU 用事件溯源把 push、CI、判分等事实以只追加事件入库，再纯函数派生学习信号；独立判分服务在 Docker 沙箱里做三态判定；运维层用 Compose/k3s + Prometheus/Grafana/Loki + 备份演练保障。这是统一门户，下面按一条学生提交的主线演示。」

- 角色与权限演示（可选约 40 秒）：退出当前账号，改用学生 `alice` 登录（口令 `.env` 的 `AI_EDU_STUDENT_PASSWORD`）→ 侧边栏只保留学生页面，首页展示本人学习概况；直接访问 `#/accounts`、`#/users` 或 `#/ops` 会自动回到首页；「测评结果」为只读；「在线考试」学号输入框已锁定为 `2328921001`。再用 `teacher` 登录 → 首页显示班级概况与学生账号入口。再用 `admin` 登录 → 「用户管理」展示 3 类角色权限说明及用户新建/停用/重置密码，「操作日志」按动作/结果/操作者过滤并查看详情，说明登录失败锁定与关键操作留痕。

### 第 2 幕 代码托管与 CI 自动化（约 2 分钟）

0. 教师派发作业（可选）：管理员可先在「用户管理」的新建、编辑或实名开通用“选择已有班级 / 新增班级”设置学生归属；再用 `teacher` 登录 →「代码与作业」→「派发新作业」，填写标题、学生仓库名（如 `project-a`）、Python/C++、截止时间与要求；派发对象可选“全体在读学生 / 按班级 / 指定学生（多选）”。指定一名学生时卡片应显示 `0/1 已提交`，不会再用全班人数作分母。切到学生 `alice` 后「我的作业」只显示派给她的作业、目标仓库 `alice/project-a` 和待提交状态；学生首次点「提交代码」时系统会自动从模板准备缺失仓库并跳转 Gitea。教师卡片上的「准备学生仓库」仅用于派发名单内的批量准备或排障。
1. Gitea 打开仓库：<https://localhost/alice/project-a>。
2. 点 `README.md` → 编辑（铅笔图标）→ 末尾加一行 `演示提交 2026-12-18` → 填写提交说明 `demo: 演示提交` → 提交。
3. 打开 Actions：<https://localhost/alice/project-a/actions>，点最新一次运行，展示 4 个作业全绿：
   - `lint`（ruff / 静态检查）
   - `test`（pytest，覆盖率门槛 70%）
   - `assess`（测试可重复性预检；正式结论由平台在 CI 上报后调用沙箱判分服务异步生成）
   - `report-ci-result`（`if: always()` 汇总结果并 HMAC 签名上报 AI_EDU；因为 Gitea 1.22 没有 `workflow_run` Webhook）
4. 切到终端 A 验证信号（秒级入库；接口需登录，先换取会话 Cookie）：

   ```bash
   set -a; . deploy/compose/.env; set +a    # 仅当前终端；不在屏幕上回显口令
   curl -sk -c /tmp/ai_edu.cookies -H 'Content-Type: application/json' \
     -d "{\"username\":\"$AI_EDU_DEMO_USER\",\"password\":\"$AI_EDU_DEMO_PASSWORD\"}" \
     https://localhost/api/v1/auth/login > /dev/null
   curl -sk -b /tmp/ai_edu.cookies "https://localhost/api/v1/signals?account=alice&type=code_commit" | python3 -m json.tool | head -40
   ```

   预期：最上面出现刚才 commit 的 `code_commit` 信号；等 CI 完成后同一账号下还会出现 `build_test` 信号。未登录直接访问该接口会返回 `401`（答辩时可顺带说明权限校验生效）。

- 一句话点：事件按内容指纹幂等，重复投递不会产生重复信号；Gitea 的验签、协议解析与回填逻辑隔离在 `packages/adapters/gitea.py`，事件/信号/重放模型不依赖 Gitea。不要宣称整个分支绝对 0 行，准确口径见 `docs/adapter-isolation-evidence.md`。
- 兜底：现场推送来不及触发或网络抖动时，直接展示已有的 Actions 运行页和历史信号查询结果，不要久等。

### 第 3 幕 自动判分三态（约 1.5 分钟）

终端 A 执行：

```bash
python3 scripts/grader_selftest.py --backend docker
```

预期输出（离线留档见 `reports/generated/grader-selftest-docker.json`）：

- `known_good → PASS`
- `known_bad → FAIL`（`deterministic_assertion_failure`，两次失败签名一致才判错）
- `timeout → UNDETERMINED`（`timeout`，可能是机器抖动，不自动判错）
- `flaky → UNDETERMINED`（生产后端在第二轮受控注入失败，验证偶发不一致不记学生失败）
- `env_fault → UNDETERMINED`（`environment_fault`，注入 Docker 不可用故障）
- `consistency=100.0% (5/5)`；local、Docker CLI、Docker Engine 三种后端一致。

一句话点：「判不了 ≠ 判错」：环境故障、超时、两次结果不一致一律转人工；沙箱无网络、只读根文件系统、非 root、限制 CPU/内存/PID、硬超时。
兜底：直接打开 JSON 留档讲解。

### 第 4 幕 监控与告警（约 1.5 分钟）

1. 打开 Grafana 大盘「AI_EDU 平台总览」：<https://localhost/monitor/d/ai-edu-overview>，展示：服务可用率、在库事件数、Webhook 投递结果、考试提交 P95、自动测评结论分布、测评活动队列/积压年龄/队列事件、容器日志（Loki）。
2. 故障演练（可选，**建议在第 2 幕开始前就在终端 B 执行**，让告警计时与前面的讲解重叠）：

   ```bash
   cd ~/ai-edu-platform
   docker compose -f deploy/compose/docker-compose.yml stop optics-vlab
   ```

   约 1 分钟后 `ServiceDown` 由 pending 变 firing，刷新 <http://localhost:9090/alerts> 看到 `ServiceDown`，<http://localhost:9093> 的 Alertmanager 也能看到；恢复：

   ```bash
   docker compose -f deploy/compose/docker-compose.yml start optics-vlab
   ```

   约 1 分钟后恢复 resolved。台词：1 分钟发现、2 分钟黑盒探测（`HttpProbeFailed`），告警经 Alertmanager 路由到中继（企业微信或日志），处置流程见 `docs/runbook.md` §1。
- 兜底：如果时间不够等告警触发，直接打开 `deploy/compose/prometheus/alerts.yml` 讲规则（`ServiceDown`、`HttpProbeFailed`、`ExamSubmitP95High`、`BackupStale` 等）并切回 Grafana，不强行等。

### 第 5 幕 备份恢复与高可用（约 1.5 分钟）

- 打开 `reports/generated/restore-drill-report-20261218.md`：
  - 2 次备份 + 恢复演练：**RTO 7s / 7s**（目标 ≤30 分钟）、**RPO 7~8s**（目标 ≤24 小时）；
  - 恢复库与源库行数一致（events 35、signals 16、identities 5），派生重放 `replay_consistent=true`；
  - 备份带 SHA-256 校验、cron 定时、异地复制（rclone）、`BackupStale` 告警；真实试点可再讲 `BACKUP_ENCRYPTION=age` 的 `.dump.age` 公钥加密和独立私钥恢复。
- 打开 `reports/generated/k3s-rollout-drill-report-20261218.md`：
  - k3s + Helm 2 副本，`maxUnavailable: 0` + readiness + PDB + HPA；
  - 滚动更新 1.0.0→1.0.1 **12.37s**（129 次探活 0 失败）；`rollout undo` 回滚 **15.32s**（156 次探活 0 失败）。
- 可选现场命令（只读）：

   ```bash
   ls -lh ~/ai-edu-backups | tail -5
   ```

- 台词：备份不是"备了就算"，演练脚本会真的恢复到临时库、对行数、跑重放验证再删除临时库，证明备份可用。
- 口径补丁：归档中的 RTO/RPO 是历史明文兼容路径实测；若现场没有用真实 `age` 私钥跑过演练，只展示脚本回归与配置方法，不要口头宣称“真实加密恢复已实测”。

### 第 6 幕 性能与容量（约 1 分钟）

- 打开 `reports/generated/loadtest-report-20261218.md`（或 `docs/capacity-plan.md` §5）：
  - k6 200 并发 / 5 分钟：**P95 = 24.82 ms**（目标 ≤500ms）、**错误率 0.00%**（0/23505）、checks 100%、吞吐 77.76 req/s；
  - 讲一个排查故事：首轮错误率 45.18%（全部 Nginx 503），定位为单 IP 限流 50r/s 低于 200 并发提交需求，新增 `/api/v1/exams/` 限流区 200r/s（burst 400）后复测归零；AI_EDU 与 PostgreSQL 侧无 500。
- 可切 Grafana「考试提交接口 P95 (ms)」面板佐证。
- 兜底：直接展示 JSON 摘要与报告。

### 第 7 幕 总结与后续计划（约 30 秒）

- 打开 `docs/verification.md` 与 `docs/taskbook-checklist.md`：设计任务、8 组技术指标和主要可展示成果均已有实现与证据。
- 主动说明待办（不回避）：
  1. 55 个身份、6 个项目仓库是仿真试点，不是实际班级长期运营；学期可用率≥99.5%仍需真实长期观测；
  2. k3s 在 WSL2 单节点完成工程演练，校内服务器长期运行需现场资源；
  3. R8 可信计算受 WSL 无 vTPM/Secure Boot 限制，已给补偿说明，不等同正式等保测评结论；
  4. “核心绝对0行”无法从缺失的原始历史中补造 diff，应表述为“Gitea 业务逻辑通过适配器隔离”；
  5. 论文、演示视频需按学校模板完成，现场演练需本人熟练操作。
- 结尾：「所有数字都有 JSON 原始记录和报告在 `reports/generated/`，过程记录在 `docs/change-log.md`，可以现场查证。」

## 2. 三分钟精简版（时间紧时只演 4 个画面）

1. Gitea `alice/project-a` 的 Actions 全绿页面 + 终端查询信号 JSON；
2. 终端 `python3 scripts/grader_selftest.py --backend docker` 输出 5/5（含受控 flaky）；
3. Grafana「AI_EDU 平台总览」大盘；
4. `docs/verification.md` 指标对照表 + 三份演练报告文件名。

## 3. 老师可能追问与参考回答

- **为什么不用现成 OJ / 直接跑测试？** 判分要处理"判不了"（超时、环境故障、抖动），统一归 UNDETERMINED 转人工，避免把环境问题算成学生错误；同时事件溯源保留完整证据链。
- **沙箱怎么防作弊？** 每次提交一次性容器：`--network none`、只读根文件系统、`--cap-drop ALL`、非 root（65534）、限制 256MB/1CPU/64 PID、硬超时；沙箱自身故障归为环境故障。
- **重复 Webhook 会不会重复计分？** `events.idempotency_key` 内容指纹 + `ON CONFLICT DO NOTHING`，`signals` 按 `signal_id` 幂等。
- **CI 结果为什么可信？** Gitea 1.22 无 `workflow_run` Webhook，流水线内 `report-ci-result` 作业汇总各 job 结果后用共享密钥 HMAC 签名上报，服务端验签。
- **怎么证明迁移数据一致？** 把 SQLite 基线迁到临时 PostgreSQL 库后，两边按事件流重新派生信号，摘要完全一致（`migration-verify-20261218T005555Z.json`）。
- **压测首轮为什么有 45% 失败？** 不是应用问题，而是 Nginx 限流区按 50r/s 配置，200 并发同一 IP 触发 503；单独给考试接口 200r/s 后复测 0 错误。
- **高可用怎么保证？** k3s 2 副本 + PDB + HPA + 探针，`maxUnavailable: 0` 滚动更新和回滚都实测零失败；单机 Compose 是演示/开发形态。

## 4. 现场故障兜底表

| 现象 | 现场处理 |
| --- | --- |
| Gitea 提交后 Actions 不触发 | 看 `docker compose -f deploy/compose/docker-compose.yml ps` 中 `gitea-runner` 是否 running；改展示已有运行页与信号查询 |
| 信号查询没有新记录 | 看 `docker compose -f deploy/compose/docker-compose.yml logs --tail=50 ai-edu`；先展示已有信号，勿现场改配置 |
| Grafana 白屏 / 登录跳转 | 用无痕窗口重新打开 <https://localhost/monitor/>；备选直接看 <http://localhost:9090> |
| 告警一直 pending | 规则需要 1 分钟持续满足；不等，直接讲规则文件和 Runbook §1 |
| 浏览器打不开 localhost | 确认 WSL 已启动、`docker compose ... up -d` 已执行；先跑 `bash scripts/demo_check.sh` 定位 |
| 门户登录失败 / 被锁定 | 用 `.env` 中的 `AI_EDU_DEMO_USER` / `AI_EDU_DEMO_PASSWORD`（或 `AI_EDU_TEACHER_PASSWORD`）登录；连续失败 5 次锁定 600 秒，可等待或用 `admin` 在「用户与权限」重置密码；若提示用户不存在，执行一次 `scripts/seed_users.py` |
| 误停了服务 | `docker compose -f deploy/compose/docker-compose.yml start <服务名>`，再跑自检 |

## 5. 演示纪律

- 不投屏输入密码；演示前已登录；终端不 `cat .env`、不打印 token。
- 演示结束后确认 `optics-vlab` 已恢复，再执行一次 `bash scripts/demo_check.sh`。
- 演示用的提交只改 README，不影响业务数据；演示数据在报告中如实标注来源。
