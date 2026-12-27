# AI_EDU 教学智能体平台：代码托管、持续集成与容器化运维系统

毕业设计课题（福建理工大学 网络工程 2023 级，指导教师：郑积仕）的可运行工程实现。
面向项目制教学：把学生项目代码收进校内 Gitea，用 Gitea Actions 跑持续集成与编程作业自动测评，
用标准事件信号喂给教学智能体，并在 k3s / Docker Compose 上以可观测、可备份、可回滚的方式运维。

> 所有凭据均来自环境变量或 K8s Secret，仓库内不含任何真实密码与内网地址。

## 能力总览

| 任务书要求 | 本仓库实现 |
| --- | --- |
| 代码托管 Gitea + PostgreSQL，Python/C++ 仓库模板 | `deploy/compose`（Gitea + PostgreSQL + Runner）、`ci_templates/{python,cpp}`、`scripts/bootstrap_gitea.py` |
| CI 与自动测评：持久任务队列、重试、沙箱隔离、确定性判分、「未判定」机制 | `packages/grader/`（`DockerRunner`/`EngineRunner`/`LocalRunner` + `/grade` 判分服务）、`packages/ai_edu/{grading,auto_assess}.py`（CI `workflow_run` → `assessment_jobs` 持久队列 → worker 判分/退避重试 → 幂等入库）、`deploy/Dockerfile.grader`、`scripts/{grader_selftest.py,deploy_grader.sh,verify_auto_assessment.py}`（判定一致率 100%） |
| 编程作业派发 | `assignments` 作业定义；教师/管理员发布标题、目标仓库名、语言、截止时间和要求，查看分配/提交/测评/通过统计；学生首次点“提交代码”时门户自动从语言模板准备缺失仓库，并自动安装 push Webhook、`AI_EDU_WEBHOOK_SECRET`、`STUDENT_EMAIL`；“准备学生仓库”仅作教师排障入口 |
| 信号接入：适配器改为 Gitea API + Webhook，幂等可重放，Gitea 逻辑与核心隔离 | `packages/adapters/gitea.py`、`packages/ai_edu/{events,signals,replay}.py`；115 个自动化测试（另含备份脚本 Shell 回归）；实时增量物化，重复投递可补齐中断派生；网页提交 noreply 邮箱经 Gitea 管理员 API 反查真实邮箱；“0 行”的证据边界见 `docs/adapter-isolation-evidence.md` |
| 正式在线考试 | `packages/ai_edu/exams.py` + `frontend/assets/exam.js`：考试窗口、限次、服务端草稿、截止自动交卷、幂等提交、成绩公布策略、文本/单选/多选/代码题型、教师发布编题、统计与 CSV 导出 | `exams` / `exam_attempts` / `exam_submissions`，前后端与浏览器端到端验证 |
| 学习工程平台前端（门户）与 RBAC | `frontend/` 零依赖 SPA（11 个页面：总览、学习信号、事件流、代码与 CI、自动测评、在线考试、学习账号、运维与监控、用户与权限、审计日志、架构与验收；另含仓库详情 `#/repo/<owner>/<name>` 与账号详情 `#/account/<account>` 下钻页）；总览 KPI/柱状图/环图/动态项可点击下钻，下钻页支持面包屑、返回、筛选 chip 与 URL 参数同步（可刷新/分享）；SVG 趋势/占比/得分环、深浅主题、`Ctrl+K` 命令面板、详情抽屉 + JSON 高亮、CSV 导出、答题草稿与逐题判分、自动刷新；登录页 + 会话 Cookie + CSRF Token + 角色权限（学生 / 教师 / 管理员），按权限过滤导航与按钮，学生数据范围强制限定本人，管理员可管理用户与查看审计日志；经 Nginx `/portal/` 提供，调用同源 `/api/v1/*` |
| 容器化与编排：k3s + Helm/Kustomize，滚动更新与一键回滚，SQLite→PostgreSQL 校验 | `deploy/helm/ai-edu`、`deploy/k3s`（含 Gitea/PostgreSQL/optics-vlab 清单与 NetworkPolicy）、`make replay --against` |
| 可观测性与可靠性：Prometheus/Grafana/Loki、cAdvisor 容器监控、告警、定时备份、k6 压测 | `deploy/compose/{prometheus,loki,grafana,promtail,alertmanager}`（平台总览含测评活动队列/积压年龄/队列事件面板）、`deploy/backup/`（含 systemd timer、可选 `age` 公钥加密）、`loadtest/exam.js` |
| 安全基线：HTTPS、登录会话 + CSRF + RBAC、最小权限、密钥不入库 | `deploy/compose/nginx/ai-edu.conf`、容器 `read_only`/`cap_drop`/非 root、`packages/ai_edu/{auth,authz}.py`、`docs/security-baseline.md` |
| Runbook 与演练 | `docs/runbook.md`、`docs/backup-restore-drill.md`、`deploy/backup/drill.sh` |
| 真实试点数据治理 | Compose 新部署分离 Gitea/AI_EDU 数据库与账号；`scripts/export_pilot_dataset.py` 输出 HMAC 假名化 CSV、SHA-256 manifest；流程见 `docs/pilot-data-guide.md` |

## 本机快速开始（Windows / Linux 均可，零第三方依赖）

```bash
python -m pip install -r requirements-dev.txt   # pytest / ruff / pyyaml
make check            # 编译检查 + ruff 规范检查
make test             # 115 个单元/接口测试
make seed             # 写入演示身份、考试题、Gitea 事件流
make seed-users       # 初始化门户用户：admin / teacher / 各学生账号（随机口令只打印一次）
make replay           # 重放派生信号并校验摘要一致
make grader-selftest  # 判分一致性自测：PASS / FAIL / UNDETERMINED 全对
make run              # 启动 HTTP 服务：门户 http://127.0.0.1:8080/portal/ ，API http://127.0.0.1:8080/api/v1/
```

想固定演示口令，可在初始化时通过环境变量（或直接给脚本传参）指定，未提供的账号口令会随机生成且只在输出中打印一次：

```bash
AI_EDU_ADMIN_PASSWORD='Admin@2026edu' AI_EDU_TEACHER_PASSWORD='Teach@2026edu' \
AI_EDU_STUDENT_PASSWORD='Alice@2026pass' make seed-users
# 等价：python scripts/seed_users.py --admin-password '...' --teacher-password '...' --student-password '...'
```

随后打开门户 `http://127.0.0.1:8080/portal/`，使用 `admin`（管理员）/ `teacher`（教师）/ `alice`（学生，同步自 `identities`）登录（以上仅为演示示例口令，真实部署务必替换）。已有数据库升级后同样需要执行一次 `seed_users.py`，否则没有可登录用户。

`/healthz`、`/metrics`、`/webhooks/gitea`、`/api/v1/auth/*` 可匿名访问；其余 `/api/v1/*` 需要登录会话 Cookie，写请求还需携带登录响应返回的 `X-CSRF-Token`（门户前端自动处理）。命令行体验：

```bash
curl http://127.0.0.1:8080/healthz
curl http://127.0.0.1:8080/metrics
# 登录：保存会话 Cookie；返回 JSON 中的 csrf_token 用于写请求的 X-CSRF-Token 头
curl -c /tmp/ai_edu.cookies -H 'Content-Type: application/json' \
  -d '{"username":"teacher","password":"Teach@2026edu"}' \
  http://127.0.0.1:8080/api/v1/auth/login
curl -b /tmp/ai_edu.cookies http://127.0.0.1:8080/api/v1/exams/midterm-2026/questions
curl -b /tmp/ai_edu.cookies 'http://127.0.0.1:8080/api/v1/signals?type=code_commit&repo=alice/project-a'
curl -b /tmp/ai_edu.cookies http://127.0.0.1:8080/api/v1/accounts
curl -b /tmp/ai_edu.cookies http://127.0.0.1:8080/api/v1/repos/alice/project-a
```

没有 `make` 的 Windows 环境（Git Bash）可直接运行等价命令，见文末「Windows 说明」。

## 角色与权限（RBAC）

门户页面与受保护的 `/api/v1/*` 在服务端 HTTP 层依次执行「认证 → CSRF → 角色权限 → 数据范围」校验；前端只根据登录返回的 `permissions` 控制导航与按钮显示，不作为安全边界。

| 角色 | 标识 | 可见范围与能力 |
| --- | --- | --- |
| 学生 | `student` | 总览 / 学习信号 / 事件流 / 仓库与 CI / 自动测评 / 学习账号详情（**仅本人学习账号**，越权查询返回 403）；在线考试与测评写入由服务端强制绑定本人学号，无法代填他人；可查看架构与验收 |
| 教师 | `teacher` | 学生全部能力 + 查看所有学习账号、写入/重跑自动测评结论、查看运维与监控摘要；无用户管理与审计日志权限 |
| 管理员 | `admin` | 全部权限；可查看门户全部页面，并在「用户管理」中“实名开通”三层账号、新建用户、修改角色/资料、停用启用、重置密码；新开通及管理员重置的账号首次登录强制改密 |

- **口令**：PBKDF2-HMAC-SHA256（随机盐、24 万次迭代）；至少 10 位且包含大写字母、小写字母、数字、符号中至少三类；连续失败 5 次锁定 600 秒（HTTP 429 + `Retry-After`）。
- **会话**：随机令牌只保存 SHA-256 摘要；Cookie `ai_edu_session` 为 `HttpOnly; SameSite=Lax`，HTTPS 反代下自动附加 `Secure`，默认 8 小时过期；改密、重置密码、停用或变更角色后旧会话立即失效。
- **CSRF**：所有 POST/PATCH/PUT/DELETE 请求必须带 `X-CSRF-Token`（登录响应返回），缺失或不匹配返回 403。
- **审计**：`audit_log` 只追加，记录登录成功/失败/锁定、退出、改密、用户增改/停用、重置密码、测评写入、考试提交、审计查询；管理员操作同样被记录，`#/audit` 可按动作 / 结果 / 操作者过滤并查看详情。
- **Gitea 单点登录（可选）**：配置 `GITEA_OAUTH_CLIENT_ID/SECRET` 后登录页出现「使用 Gitea 账号登录」，回调地址为 `https://<主机>/api/v1/auth/gitea/callback`；只映射到已有平台用户（`auth_source=gitea` 或 `gitea_login` 匹配），不开放自助注册。
- 权限映射的唯一事实来源是 `packages/ai_edu/authz.py`；前端「架构与验收」与管理员「用户与权限」页会从 `/api/v1/auth/config` 渲染权限矩阵。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `AI_EDU_SESSION_TTL_HOURS` | `8` | 会话有效期（小时） |
| `AI_EDU_COOKIE_SECURE` | `auto` | `auto` 按反代协议自动决定 `Secure`；也可 `true` / `false` |
| `AI_EDU_LOCAL_LOGIN` | `true` | 设为 `false` 关闭本地口令登录，仅允许 Gitea OAuth |
| `AI_EDU_LOGIN_MAX_FAILURES` | `5` | 连续登录失败锁定阈值（最小 2） |
| `AI_EDU_LOGIN_LOCK_SECONDS` | `600` | 锁定时长（秒，最小 30） |
| `GITEA_OAUTH_CLIENT_ID` / `GITEA_OAUTH_CLIENT_SECRET` | 空 | Gitea OAuth2 应用凭据，二者均填写后启用 |
| `GITEA_OAUTH_REDIRECT_URI` | 空（按请求 Host 推断） | 反向代理后外网地址与容器内不一致时显式指定 |

用户初始化/重置：本机 SQLite 用 `make seed-users`（或 `python scripts/seed_users.py ...`，Windows/WSL 上 Makefile 会自动在 `python` / `python3` 间选择）；Docker Compose 部署用 `make docker-seed-users`（在运行中的 `ai-edu` 容器内执行，写入容器使用的 PostgreSQL，口令取自 `deploy/compose/.env`，也可用 `AI_EDU_*_PASSWORD` 环境变量覆盖）。两者都会创建 `admin`、`teacher`，并从 `identities` 表同步全部学生账号（角色 `student`，`account` 同名）；`--reset` 重置已有用户口令，`--skip-students` 跳过学生；脚本只写入口令摘要，未提供的口令随机生成且只打印一次。

## 虚拟机 / 服务器部署（Docker Compose 单机全栈）

在 Ubuntu 22.04/24.04 虚拟机（建议 ≥4C8G，磁盘 ≥80G）中执行：

```bash
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 make git curl
git clone <本仓库地址> ai-edu-platform && cd ai-edu-platform/deploy/compose
cp .env.example .env && vim .env          # 修改所有 change-me 密码与密钥
bash ../../scripts/gen-selfsigned.sh "$(pwd)/nginx/certs"
mkdir -p data/backup-metrics
docker compose up -d --build
docker compose ps
```

随后初始化 Gitea 管理员与模板仓库：

```bash
docker compose exec -u git gitea gitea admin user create --admin \
  --username gitadmin --password "$GITEA_ADMIN_PASSWORD" --email "$GITEA_ADMIN_EMAIL" --must-change-password=false
# 在 Gitea 后台生成 admin token 后：
GITEA_TOKEN=<token> python3 ../../scripts/bootstrap_gitea.py \
  --base-url http://127.0.0.1:3000 --token "$GITEA_TOKEN" --users ../../scripts/users.example.json
```

初始化门户登录用户（`.env` 中已预置 `AI_EDU_ADMIN_PASSWORD`、`AI_EDU_TEACHER_PASSWORD`、`AI_EDU_STUDENT_PASSWORD`，部署前请改为自己的强口令）：

```bash
set -a; . ./.env; set +a       # 将 .env 变量载入当前 shell
docker compose exec ai-edu python scripts/seed_users.py \
  --admin-password "$AI_EDU_ADMIN_PASSWORD" \
  --teacher-password "$AI_EDU_TEACHER_PASSWORD" \
  --student-password "$AI_EDU_STUDENT_PASSWORD"
```

`seed_users.py` 会创建 `admin`、`teacher` 并从 `identities` 表同步学生账号；之后 `scripts/demo_check.sh` 与 `scripts/smoke_rounds.py` 会用 `.env` 中的 `AI_EDU_DEMO_USER` / `AI_EDU_DEMO_PASSWORD` 登录后校验受保护接口。

访问入口（自签证书浏览器需信任）：学习工程平台 **`https://<主机>/portal/`**（需登录）、Gitea `https://<主机>/`、考试/信号 API `https://<主机>/api/`、
Grafana `https://<主机>/monitor/`（admin / `.env` 中密码）、Prometheus 仅内网 `:9090`、Alertmanager `:9093`。

> **端口与备份说明**：PostgreSQL `5432`、Gitea `3000/SSH`、Prometheus `9090`、Alertmanager `9093`、Grafana `3001` 均只绑定 `127.0.0.1`（同宿主隔离，见 `reports/security-evidence/R2-intranet-isolation.md`），对外统一经 Nginx `443` HTTPS 访问。备份采用 `pg_dump -Fc` + `pg_restore` + sha256 + `rclone` 异地；真实试点可设置 `BACKUP_ENCRYPTION=age` 输出 `.dump.age`（任务书技术路线提到 restic/pgBackRest 为候选工具，本项目选用 PostgreSQL 原生逻辑备份实现等价恢复能力，若需物理备份/增量备份可后续接入 pgBackRest）。
若从旧版本升级：仓库根目录执行 `docker compose -f deploy/compose/docker-compose.yml up -d --build ai-edu nginx`（重建后端镜像并让 Nginx 挂载 `frontend/`），再执行一次上面的 `seed_users.py` 初始化 RBAC 用户。

更详细的步骤、k3s 部署、SQLite→PostgreSQL 迁移与故障演练见 `docs/`：

- `docs/deployment.md` 部署手册（compose + k3s + Helm 发布/回滚）
- `docs/architecture.md` 架构与数据流
- `docs/ci-grading.md` CI 模板与自动测评端到端（判分服务 `/grade`、沙箱隔离、语言识别、可测代码范围、部署与验证）
- `docs/capacity-plan.md` 容量规划（初始假设 + 实测填写位）
- `docs/runbook.md` 运维手册与四类故障处置预案
- `docs/backup-restore-drill.md` 备份恢复与演练记录模板
- `docs/pilot-data-guide.md` 真实班级试点上线、周快照与假名化数据导出指南
- `docs/security-baseline.md` 等保二级技术自查清单（GB/T 22239-2019）
- `docs/verification.md` 任务书指标 ↔ 实现 ↔ 实测证据对照
- `docs/demo-guide.md` 答辩演示手册（8 分钟主线 / 3 分钟精简 / 追问应答 / 兜底）
- `docs/blog/` 两篇技术博客
- `docs/change-log.md` 生产变更记录（模板）
- `docs/adapter-isolation-evidence.md` 适配器隔离事实与“核心 0 行”证据边界
- `docs/ai-usage-log.md` AI 工具使用记录
- `docs/data-compliance.md` 数据合规与隐私保护说明
- `docs/weekly-reports/` 周报（补录）
- `reports/security-evidence/` 等保二级证据（含 R2 内网隔离与 R8 可信计算书面说明）

## 仓库结构

```
frontend/               学习工程平台前端（index.html + assets/{app.css,core.js,charts.js,views.js,app.js}，零依赖；含登录页/RBAC）
packages/ai_edu/        核心：配置、数据库、认证 auth、权限矩阵 authz、事件、信号、重放、判分、考试服务、HTTP、指标
packages/adapters/      gitea.py（Webhook 验签 + 幂等入库 + REST API 回补）
packages/grader/        沙箱执行器（docker CLI / Docker Engine API / local）、测评编排与判分服务（service.py）
services/               optics-vlab、alert-relay 最小可运行服务
ci_templates/           发给学生的 Python / C++ 仓库模板与 CI 工作流
deploy/                 Dockerfile、compose、Helm Chart、k3s、备份、监控、Nginx
loadtest/exam.js        k6 在线考试压测脚本（登录会话 + CSRF）
scripts/                演示数据、门户用户初始化 seed_users.py、判分自测、Gitea 初始化、自签证书、演示自检、冒烟
tests/                  pytest 用例
docs/  reports/         文档、演练与评测报告
```

## Windows 说明

本机没有 `make` 时等价命令（Git Bash，在仓库根目录执行）：

```bash
export PYTHONPATH=. PYTHONUTF8=1
python -m compileall -q packages tests scripts && python -m ruff check packages tests scripts
python -m pytest
python scripts/seed_demo.py --reset
python scripts/seed_users.py --admin-password 'Admin@2026edu' --teacher-password 'Teach@2026edu' --student-password 'Alice@2026pass'
python -m packages.ai_edu.replay
python scripts/grader_selftest.py
python -m packages.ai_edu
```

初始化后打开 <http://127.0.0.1:8080/portal/> 登录即可体验（`admin` / `teacher` / `alice`；口令仅为演示示例，正式环境必须替换；`scripts/users.example.json` 中的 `ChangeMe-*` 仅用于演示导入，首登后应改密或删除该文件）。Windows 下没有 `make`，`make seed-users` 等价于上面的 `python scripts/seed_users.py ...`。

## 实测边界说明（诚实报告）

- 本机已验证：全部 Python 单元/接口测试、事件幂等、实名映射跳过、信号派生、重放一致、判分四类结论、HTTP 接口。
- 依赖虚拟机/服务器才能得到的指标（可用率、P95、RTO/RPO、CI 排队时间、滚动更新零停机、等保整改证据）
  在 `docs/verification.md` 中逐项标注测量方法与填写位置，**未实测前不填数字**。
- 原始任务书见上级目录 `任务书-AI_EDU-04-代码托管持续集成与运维系统-郑积仕_.pdf`。
