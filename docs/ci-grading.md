# CI 模板与编程作业自动测评

## 0. 端到端链路

```
学生 push → Gitea Actions（act_runner，CPU）
  ├─ lint / test / build_test 作业（ruff、pytest+覆盖率、clang-format、make test）
  └─ report-ci-result 作业（if: always()）→ HMAC 签名上报 workflow_run 到平台 /webhooks/gitea
        → 平台验签、事件入库、派生 build_test 信号
        → 平台后台线程 POST 判分服务 /grade（GRADER_SERVICE_URL，X-Grader-Token）
              → 判分服务按 repo/ref 从 Gitea API 下载 tar.gz 归档，安全解包
              → 自动识别语言（Python → pytest；C++ → make test）
              → 一次性容器沙箱中重复运行两次（Docker Engine API，无网络/限资源/只读）
              → judge() 判定 PASS / FAIL / UNDETERMINED
        → 平台 record_assessment() 幂等写入 grade_results（assessment_id = ci-<owner>-<repo>-<sha12>）
        → 门户「测评结果」页面展示；UNDETERMINED 显示为「待确认」并转人工复核
```

判分服务不可达、归档拉取失败、解包失败、判分器内部异常时，平台/判分服务一律落 `UNDETERMINED`
（`environment_fault`，`manual_review=true`），**不记为学生失败**（铁律「判不了 ≠ 判错」）。

## 1. 仓库模板与 CI 模板

`ci_templates/python` 与 `ci_templates/cpp` 会被 `scripts/bootstrap_gitea.py` 上传为组织模板仓库
（`template-python`、`template-cpp`，并设置 `template: true`），学生从模板新建自己的项目仓库。

Python 模板流水线（`.gitea/workflows/ci.yml`）：

1. `lint`：ruff 规范检查；附带「提交邮箱与实名邮箱一致性提示」步骤（不一致输出 warning，不阻断构建）。
2. `test`：pytest + coverage（门槛 70%，日志输出覆盖率报告）。
3. `assess`：自动测评预检，连续运行两次测试并产出 `report-run1.xml` / `report-run2.xml`（仅确认测试可重复运行；
   正式结论不取自这里，而由平台收到 CI 完成事件后调用判分服务在沙箱中判分）。
4. `report`：`if: always()` 汇总 `needs.*.result` 得出 `success` / `failure`，用 `AI_EDU_WEBHOOK_SECRET` 计算 HMAC-SHA256 签名后 POST 到
   `http://ai-edu:8080/webhooks/gitea`（`X-Gitea-Event: workflow_run`），payload 与 Gitea `workflow_run` 事件结构对齐，
   由服务端派生 `build_test` 信号。提交邮箱取自 `git log -1 --format=%ae`，保证信号归属到实名学生。

> 流水线只使用 `checkout` 一个远程 Action，其余步骤直接使用 runner 镜像自带的 Python 3，pip 源设为阿里云 PyPI 镜像
> （清华 TUNA 镜像在 2026-12 实测返回 `403 Forbidden`，故切换），避免 `setup-python` 从 GitHub 下载解释器导致国内网络超时；
> 制品不再上传，评估结果以日志与 junit 文件为准。

> **为什么由 CI 主动上报**：Gitea 1.22.3 的 Webhook 事件枚举中不存在 `workflow_run` / `workflow_job`（创建/更新 Hook 时会被服务端回落到仅 `push`），
> 且该版本尚无 `/repos/{owner}/{repo}/actions/runs` REST API，因此改用「CI 收尾作业主动上报 + `workflow_run` 负载」方案；
> 服务端 `packages/adapters/gitea.py` 的 `workflow_run` 解析逻辑保持不变，未来升级 Gitea 后可直接切回原生 Webhook 或 API 回补。
> 每个需要上报的仓库必须配置 Actions Secret `AI_EDU_WEBHOOK_SECRET`（值同服务端 `.env`），否则该步骤打印提示并跳过（`continue-on-error: true`，不影响构建结论）。

C++ 模板流水线：clang-format 检查（apt 源已切换 USTC 镜像）→ `make test`（g++ `-Wall -Wextra -Werror`）→ 同样的 `report-ci-result` 作业。

## 2. 沙箱执行器

`packages/grader/runner.py` 提供三种互斥后端（`make_runner(backend, image)`）：

| 后端 | 场景 | 实现 |
| --- | --- | --- |
| `docker` | 宿主机 / 自测脚本（有 docker CLI） | `docker run` 拉起一次性容器，镜像 `ai-edu/grader-python:3.12` |
| `engine` | 判分服务容器内（**无 docker CLI**，只挂载 `docker.sock`） | 纯标准库经 unix socket 调 Docker Engine API（`/containers/create`、`start`、`wait`、`logs`、`delete`） |
| `local` | 单元测试 / 无 Docker 环境验证判分逻辑 | 子进程 + 超时，**无强隔离**，不用于生产判分 |

`docker` 与 `engine` 的隔离参数保持一致：

| 维度 | 参数 |
| --- | --- |
| 网络 | `--network none`（`HostConfig.NetworkMode=none`，`NetworkDisabled=true`） |
| 内存 / CPU | `256m`（含 swap 同额）/ `1.0` CPU（`NanoCpus=1e9`） |
| 进程数 | `--pids-limit 64` |
| 文件系统 | 根文件系统只读；工作目录只读挂载 `/workspace:ro`；`/tmp` 为 64m tmpfs 且 `noexec`；`/work` 为 128m 可写可执行 tmpfs（`rw,exec`，供 C++ 编译） |
| 权限 | `--user 65534:65534`（nobody）、`--cap-drop ALL`、`no-new-privileges:true` |
| 超时 | 容器内 `timeout -s KILL <timeout_s>s <cmd>` 硬超时；宿主侧 `wait` 最长 `timeout_s+15s`，超时强制 `kill` 后删除容器 |

执行器自身异常（无法连 Docker、镜像不存在、容器启动失败、磁盘满、OOM 等）统一归类为 `infra_error` →
`UNDETERMINED`。`GRADER_FAULT_INJECT=infra_error` 可注入故障用于验证。

## 3. 判分服务（grader）

`packages/grader/service.py`，由 compose 的 `grader` 服务运行（`python -m packages.grader.service`），
**仅 `backend` 网络可达、不接 `edge`、不发布宿主端口**；`read_only` 根文件系统、`tmpfs /tmp`，挂载 `docker.sock` 与判分工作目录。

### 3.1 接口

- `GET /healthz` → `{"status":"ok","backend":"engine","image":"ai-edu/grader-python:3.12"}`
- `POST /grade`，请求头 `X-Grader-Token`（当配置 `GRADER_SERVICE_TOKEN` 时校验，`hmac.compare_digest`）；

```json
{
  "assessment_id": "ci-stu230106-project-a-70e7f9591047",
  "repo": "stu230106/project-a",
  "ref": "70e7f9591047335bdcc8463a86e29b645d6a15aa",
  "timeout_s": 30,
  "language": "auto"
}
```

- `repo` 必须匹配 `owner/name`，`ref` 只允许 `[A-Za-z0-9._-]{1,64}`（防路径穿越）；`timeout_s` 限制在 5–120 秒。
- 响应包含 `verdict / reasons / manual_review / env_ok / env_reason / runs[] / detail`；`runs[]` 含两次运行的
  `status/exit_code/duration_ms/failure_signature/output_tail`，平台据此重新执行 `judge()` 入库（平台不盲信结论字段）。

### 3.2 归档拉取与解包

- 通过 Gitea API `GET {GITEA_BASE_URL}/api/v1/repos/{repo}/archive/{ref}.tar.gz` 下载（`Authorization: token <GITEA_TOKEN>`，
  私有仓库需要 `read:repository` 作用域；归档大小上限 50MB）。
- 安全解包：拒绝绝对路径、`..` 穿越、符号/硬链接、设备与 FIFO；Python 3.12+ 同时启用 `tarfile` 的 `filter="data"`；
  解包后归一化权限（目录 755，文件 644/755）以便沙箱内 nobody 只读访问；每次请求结束清理工作目录。
- 拉取失败 → `UNDETERMINED / source_fetch_failed`；解包失败 → `UNDETERMINED / source_extract_failed`。

### 3.3 语言识别与判分命令

| 语言 | 识别规则（仓库根目录） | 判分命令（工作目录 `/workspace`，两次运行） |
| --- | --- | --- |
| Python | 存在 `pyproject.toml`，或 `tests/` 下存在 `*.py` | `python3 -m pytest -q -p no:cacheprovider --tb=short -o pythonpath=src` |
| C++ | 存在 `Makefile` 且存在 `*.cpp` / `*.cc` | `sh -c "cp -a /workspace/. /work/ && cd /work && make test"` |

> `-p no:cacheprovider` 避免 pytest 往只读的 `/workspace` 写缓存；C++ 在可写 tmpfs `/work` 中编译并运行测试可执行文件。

### 3.4 可以测什么代码 / 不能测什么

**可以测**：标准 Python 项目——函数/算法实现、纯 `assert` 风格或 `unittest.TestCase` 风格测试（pytest 均能发现运行）、
命令行小工具、任意确定性输出（退出码 0 通过、非 0 且断言签名稳定失败）；C++ 模板风格项目（`Makefile` 的 `test` 目标，g++17 编译并运行测试）。

**受限 / 不能测**：

- 需要访问网络（pip 运行期安装依赖、调用外部 API）、数据库/Redis 等外部服务：`--network none`，容器内无网络；
- 需要 GPU：判分只有 CPU 运行器（GPU 选做，未部署）；
- 单次运行超过 `timeout_s`（默认 30s，最大 120s）或内存超过 256m、进程数超过 64；
- 需要在仓库目录写入文件（工作目录只读）：应写入 `/tmp` 或把构建产物放入 `/work`；
- 判分镜像只预装 pytest/pytest-cov、g++/make 与 Python 标准库，第三方库（numpy 等）需在 `deploy/Dockerfile.grader` 中补装；
- 交互式输入、图形界面、超大归档（>50MB）。

## 4. 平台自动触发

`packages/ai_edu/auto_assess.py`，在 `server.py::handle_gitea_webhook` 验签并落事件/信号成功后调用：

1. 仅当配置 `GRADER_SERVICE_URL` 且事件为 `X-Gitea-Event: workflow_run`、`action=completed`、`status=completed`、
   `repo`/`head_sha` 合法时触发；后台守护线程执行，不阻塞 Webhook 的 202 响应。
2. `assessment_id = ci-<owner>-<repo>-<sha 前 12 位>`；已存在则直接返回（同一提交重复投递不会重复判分/重复入库）。
3. 账号按 `sender.email` → `head_commit.author.email` 顺序查 `identities` 实名映射；未映射记 `account=null`，不猜测。
4. 调用 `POST {GRADER_SERVICE_URL}/grade`（请求头 `X-Grader-Token`；HTTP 超时 = `2×assessment_timeout_s + 45s`）。
5. 结果交给 `record_assessment()`：平台用响应中的 `runs/env_ok/env_reason` 再跑一遍 `judge()` 后幂等写入 `grade_results`，
   同时 `ASSESSMENT_VERDICTS{verdict}` 指标自增，并写审计日志 `assessment.auto`（`actor=system`）。
6. 判分服务不可达/超时/返回非法 JSON → 落 `UNDETERMINED`（`environment_fault`，`manual_review=true`），不记失败。

## 5. 判定规则（铁律：判不了 ≠ 判错）

`packages/ai_edu/grading.py::judge()` 对每个作业至少运行两次：

| 运行结果 | 结论 | 原因 |
| --- | --- | --- |
| 两次均通过 | `PASS` | — |
| 两次均失败且失败签名一致 | `FAIL` | `deterministic_assertion_failure` |
| 任一环境/基础设施故障，或 `env_ok=false` | `UNDETERMINED` | `environment_fault` |
| 超时（含偶发超时） | `UNDETERMINED` | `timeout` |
| 一次通过一次失败 | `UNDETERMINED` | `flaky_result_mismatch` |
| 两次失败但断言不同 | `UNDETERMINED` | `flaky_failure_mismatch` |

`UNDETERMINED` 一律 `manual_review=true`，不写入学生失败记录，转教师人工复核。

## 6. 判定一致性自测

```bash
make grader-selftest                                        # local 后端（5 样例，含 flaky）
python3 scripts/grader_selftest.py --backend docker --json-out reports/generated/grader-selftest-docker.json
python3 scripts/grader_selftest.py --backend engine --json-out reports/generated/grader-selftest-engine.json
```

local 后端输出（本机实测）：

```
[OK ] known_good   expected=PASS         actual=PASS         reasons=
[OK ] known_bad    expected=FAIL         actual=FAIL         reasons=deterministic_assertion_failure
[OK ] timeout      expected=UNDETERMINED actual=UNDETERMINED reasons=timeout
[OK ] flaky        expected=UNDETERMINED actual=UNDETERMINED reasons=flaky_result_mismatch
[OK ] env_fault    expected=UNDETERMINED actual=UNDETERMINED reasons=environment_fault
consistency=100.0% (5/5)
```

> 说明：docker / engine 后端每次运行在一次性容器中，`flaky` 样例依赖两次运行间共享状态，因此只在 local 后端验证；
> 沙箱后端验证 `known_good / known_bad / timeout / env_fault` 4 个用例（一致率 100%）。
> 故障注入（`GRADER_FAULT_INJECT=infra_error`）在三种后端下均由预检阶段识别为 `infra_error` → 判 `UNDETERMINED`。

## 7. 部署与配置

判分服务需要两个额外配置（`.env`，示例见 `deploy/compose/.env.example`）：

| 变量 | 说明 |
| --- | --- |
| `GRADER_SERVICE_URL` | 平台调用判分服务的内网地址，默认 `http://grader:8081` |
| `GRADER_SERVICE_TOKEN` | 平台与判分服务共享令牌（`X-Grader-Token`）；留空则不校验，仅限 backend 内网 |
| `GRADER_WORK_ROOT` | 判分工作目录，**宿主机绝对路径**，且以相同路径挂载进 grader 容器（`DockerRunner` 传给宿主 docker daemon 的绑定路径才有效），如 `/home/edu/ai-edu-platform/deploy/compose/data/grader-work` |
| `GITEA_TOKEN` | 判分服务读取仓库归档的服务令牌（Gitea 个人访问令牌，scope `read:repository`；公开仓库可为空但仍建议配置） |

创建 Gitea 服务令牌（示例）：

```bash
curl -u "gitadmin:<GITEA_ADMIN_PASSWORD>" -X POST http://127.0.0.1:3000/api/v1/users/gitadmin/tokens \
  -H 'Content-Type: application/json' \
  -d '{"name":"ai-edu-grader","scopes":["read:repository"]}'
# 返回的 sha1 字段写入 deploy/compose/.env 的 GITEA_TOKEN=
```

一键构建与部署（WSL / Linux 仓库根目录）：

```bash
bash scripts/deploy_grader.sh
# 等价于：
# docker build -f deploy/Dockerfile.grader -t ai-edu/grader-python:3.12 .
# cd deploy/compose && docker compose up -d --build ai-edu grader
```

验证端到端自动测评（在运行中的栈内执行；模拟一次 CI 完成上报，真实拉取仓库归档 + 真实沙箱判分 + 真实入库）：

```bash
cd deploy/compose
docker compose exec -T ai-edu python scripts/verify_auto_assessment.py --repo stu230106/project-a
# 预期最后输出：[4/4] 自动测评完成：verdict=PASS reasons=[]，并打印 grade_results 记录
```

> 实测记录（2026-12-23 14:08，WSL2 Docker 栈）：`deploy_grader.sh` 构建 `ai-edu/grader-python:3.12` 并启动 `grader`（`/healthz` backend=engine），engine 沙箱自测 4/4 一致；`verify_auto_assessment.py --repo stu230106/project-a` 输出 `[4/4] 自动测评完成：verdict=PASS reasons=[]`，`assessment_id=ci-stu230106-project-a-70e7f9591047`，两轮判分各 516ms / 534ms；门户 `GET /api/v1/assessments` 可查到该记录，审计日志 `assessment.auto`（actor=`system`）。证据：`reports/generated/auto-assess-e2e-docker-20261223.json`、`reports/generated/grader-selftest-engine.json`。另已实测真实 push 全流程（14:12–14:13）：推送 `tests/test_auto_assess_flow.py` → CI 完成上报 → 3 秒后自动判分 PASS（`ci-stu230106-project-a-26bcd0742abb`，`assignment=ci`），证据 `reports/generated/auto-assess-ci-flow-20261223.json`。CI 模板的收尾作业会以 `workflow_run completed` 负载（HMAC 签名）上报平台，真实 push 触发 CI 完成后走同一链路自动判分。

也可以直接向试点仓库推一个提交，等待 Gitea Actions 完成后在门户「测评结果」页或
`GET /api/v1/assessments` 查看自动生成的记录。

> 安全说明：grader 服务必须持有 `docker.sock`（等价宿主机 root），因此它**只挂在 `backend` 网络、不发布端口、不接入 nginx**，
> 平台只通过内网主机名 `http://grader:8081` 调用并校验共享令牌；判分本身仍由一次性、无网络、非 root、只读的容器执行，
> 与判分服务进程隔离。若需进一步收敛，可换用只暴露容器接口的 docker-socket-proxy。

CI 指标采集（覆盖率与排队时间，写入 `reports/generated/ci-metrics-<日期>.json`）：

```bash
python scripts/ci_metrics.py --base-url http://127.0.0.1:3000 --user gitadmin \
  --password "$GITEA_ADMIN_PASSWORD" --repo alice/project-a \
  --repo class-2301/template-python --repo class-2301/template-cpp \
  --out reports/generated/ci-metrics-$(date +%Y%m%d).json
```

## 8. 结论落库接口（手工/教师写入）

```
POST /api/v1/assessments
{
  "assessment_id": "lab1-alice-<sha>",
  "account": "alice",
  "assignment": "lab1",
  "repo": "class-2301/project-a",
  "commit_sha": "<sha>",
  "env_ok": true,
  "runs": [
    {"status": "passed", "exit_code": 0, "duration_ms": 812},
    {"status": "passed", "exit_code": 0, "duration_ms": 798}
  ]
}
```

同一 `assessment_id` 重复提交幂等返回首次结论；指标 `ai_edu_assessments_total{verdict}` 供大盘展示。

## 9. 验收证据对应

| 证据 | 位置 |
| --- | --- |
| 判分规则单测（PASS/FAIL/超时/环境故障/flaky/签名不一致） | `tests/test_grading.py` |
| 沙箱参数与执行器单测（docker CLI / engine API 参数一致、路径重写、日志解复用） | `tests/test_grader_runner.py` |
| 判分服务单测（归档解包穿越防护、语言识别、拉取/解包/内部异常判未判定、HTTP 鉴权） | `tests/test_grader_service.py` |
| 平台自动触发单测（Webhook→后台→幂等入库、服务不可达判未判定、flaky 由平台复核、未映射账号不猜测） | `tests/test_auto_assess.py` |
| 判定一致性自测 JSON | `reports/generated/grader-selftest-{docker,engine,local}.json` |
| 真实试点仓库端到端验证记录 | `reports/generated/auto-assess-e2e-local-20261223.json`（本地后端）+ `reports/generated/auto-assess-e2e-docker-20261223.json`（WSL 栈内 Docker 沙箱，含两次 runs 耗时、门户记录与审计） |
