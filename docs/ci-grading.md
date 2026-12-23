# CI 模板与编程作业自动测评

## 1. 仓库模板

`ci_templates/python` 与 `ci_templates/cpp` 会被 `scripts/bootstrap_gitea.py` 上传为组织模板仓库
（`template-python`、`template-cpp`，并设置 `template: true`），学生从模板新建自己的项目仓库。

Python 模板流水线（`.gitea/workflows/ci.yml`）：

1. `lint`：ruff 规范检查；附带「提交邮箱与实名邮箱一致性提示」步骤（不一致输出 warning，不阻断构建）。
2. `test`：pytest + coverage（门槛 70%，日志输出覆盖率报告）。
3. `assess`：自动测评预检，连续运行两次测试并产出 `report-run1.xml` / `report-run2.xml`，连同退出码上报自动测评服务。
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

## 2. 自动测评执行器

`packages/grader/runner.py`：

- `DockerRunner`（生产）：`--network none`、`--memory 256m`、`--cpus 1.0`、`--pids-limit 64`、
  `--read-only`、`--tmpfs /tmp`、`--cap-drop ALL`、`no-new-privileges`、`--user 65534:65534`、
  工作目录只读挂载 `/workspace:ro`、`timeout -s KILL` 硬超时。
- `LocalRunner`（开发/测试）：子进程 + 超时，用于无 Docker 环境验证判分逻辑。

执行器自身异常（无法连 Docker、镜像拉取失败、磁盘满、OOM）统一归类为 `infra_error`。

## 3. 判定规则（铁律 3：判不了 ≠ 判错）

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

## 4. 判定一致性自测

```bash
make grader-selftest
```

输出 5 个样例的预期/实际结论与一致率；本机实测：

```
[OK ] known_good   expected=PASS         actual=PASS         reasons=
[OK ] known_bad    expected=FAIL         actual=FAIL         reasons=deterministic_assertion_failure
[OK ] timeout      expected=UNDETERMINED actual=UNDETERMINED reasons=timeout
[OK ] flaky        expected=UNDETERMINED actual=UNDETERMINED reasons=flaky_result_mismatch
[OK ] env_fault    expected=UNDETERMINED actual=UNDETERMINED reasons=environment_fault
consistency=100.0% (5/5)
```

测试条件：Windows 11，Python 3.13，`LocalRunner` 后端（子进程 + 超时），`repeats=2`，超时样例 `timeout_s=1`。

生产 `DockerRunner` 后端复测（隔离参数：`--network none`、256m 内存、1 CPU、只读根文件系统、只读挂载工作目录、`--user 65534:65534`、`--cap-drop ALL`、无特权提升）：

```bash
# 判分镜像只需一个含 python3 的只读运行环境（项目用 python:3.12-slim）
docker tag python:3.12-slim ai-edu/grader-python:3.12
python3 scripts/grader_selftest.py --backend docker --json-out reports/generated/grader-selftest-docker.json
```

> 说明：docker 后端每次运行在一次性容器中，`flaky` 样例依赖两次运行间共享 `counter.txt`，因此只在 local 后端验证；docker 后端验证 `known_good / known_bad / timeout / env_fault` 4 个用例（一致率 100%）。故障注入（`GRADER_FAULT_INJECT=infra_error`）在两种后端下均由预检阶段识别为 `infra_error` → 判 `UNDETERMINED`。

CI 指标采集（覆盖率与排队时间，写入 `reports/generated/ci-metrics-<日期>.json`）：

```bash
python scripts/ci_metrics.py --base-url http://127.0.0.1:3000 --user gitadmin \
  --password "$GITEA_ADMIN_PASSWORD" --repo alice/project-a \
  --repo class-2301/template-python --repo class-2301/template-cpp \
  --out reports/generated/ci-metrics-$(date +%Y%m%d).json
```

## 5. 结论落库接口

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
