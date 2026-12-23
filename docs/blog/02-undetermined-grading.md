# 判不了 ≠ 判错：编程作业自动测评中的「未判定」判定模型与故障注入测试

> 技术博客 02 · AI_EDU 教学智能体平台实践

自动测评最怕的不是「测不出来」，而是「测不出来还判学生错」。容器拉不起来、评测机磁盘满了、
测试用例偶发失败（flaky）、学生代码刚好卡在超时边缘——这些情况下系统如果直接给 `FAIL`，
学生申诉、教师复核、数据失真会一起找上门。

我们的原则来自 AI_EDU 铁律 3：**判不了 ≠ 判错**。所有不确定的情况统一判为 `UNDETERMINED` 并转人工复核。

## 1. 三态模型

```python
PASSED       = "PASS"          # 两次一致通过
FAILED       = "FAIL"          # 两次一致地失败在同一个可复现断言上
UNDETERMINED = "UNDETERMINED"  # 环境故障 / 超时 / 两次不一致 → 人工复核，不计失败
```

判定函数 `judge(runs, env_ok, env_reason)` 不看单次结果，只接受至少两次重复运行的结果，
并按下面顺序决策：

| 条件 | 结论 | reason |
| --- | --- | --- |
| 首次与末次状态不同 | `UNDETERMINED` | `flaky_result_mismatch` |
| `env_ok=False` 或状态为 `infra_error` | `UNDETERMINED` | `environment_fault` |
| 状态为 `timeout` | `UNDETERMINED` | `timeout` |
| 两次均为 `passed` | `PASS` | — |
| 两次均 `failed` 但失败签名不同 | `UNDETERMINED` | `flaky_failure_mismatch` |
| 两次均 `failed` 且签名相同 | `FAIL` | `deterministic_assertion_failure` |

**为什么失败要看签名？** 两次都失败不代表结果稳定：第一次挂在 `test_add`，第二次挂在 `test_divide`，
说明测试本身或环境不稳定，不能算学生稳定错在同一处。我们取输出里的 `FAIL:` / `AssertionError` 首行做签名比对。

## 2. 环境故障的识别

执行器把自身问题直接标成 `infra_error`：Docker 连不上、镜像拉取失败、容器启动返回 125/126。
但有些故障是「以测试失败的形式」冒出来的，比如测试输出里出现 `No space left on device`、
`Cannot connect to the docker daemon`、`temporarily unavailable`。`classify_outcome()` 会按特征词把这类
「失败」重新归类为 `infra_error`，从而进入 `UNDETERMINED` 分支。

```python
if status == RUN_FAILED:
    text = (outcome.output_tail or "").lower()
    if any(p in text for p in INFRA_ERROR_PATTERNS):
        return RUN_INFRA_ERROR
```

宁可把少数真实失败误判成「未判定」交人工，也不把环境问题算到学生头上。

## 3. 沙箱隔离

生产后端 `DockerRunner` 给每个作业套上这些限制：

```
docker run --rm --network none --memory 256m --memory-swap 256m --cpus 1.0 \
  --pids-limit 64 --read-only --tmpfs /tmp:rw,size=64m,noexec \
  --cap-drop ALL --security-opt no-new-privileges:true --user 65534:65534 \
  -v <workspace>:/workspace:ro -w /workspace <image> sh -c "timeout -s KILL 30s <cmd>"
```

无网络防止作业代码外联；只读工作目录防止篡改测试；非 root + 丢弃全部 capability 防止提权；
`timeout -s KILL` 兜底死循环。容器退出码 124/137 映射为超时（`UNDETERMINED`），125/126 映射为基础设施错误。

## 4. 故障注入自测

判定逻辑写对不难，难的是证明它真的按预期工作。`scripts/grader_selftest.py` 用 5 类样例做一致性自测：

| 样例 | 构造方式 | 期望 | 实测 |
| --- | --- | --- | --- |
| `known_good` | 直接 `exit 0` | `PASS` | `PASS` |
| `known_bad` | 打印 `FAIL: test_add` 并退出 1 | `FAIL` | `FAIL` |
| `timeout` | `sleep 5`，`timeout_s=1` | `UNDETERMINED(timeout)` | 一致 |
| `flaky` | 用计数文件让两次运行一过一挂 | `UNDETERMINED(flaky_result_mismatch)` | 一致 |
| `env_fault` | 注入 `GRADER_FAULT_INJECT=infra_error` | `UNDETERMINED(environment_fault)` | 一致 |

本机运行结果：`consistency=100.0% (5/5)`。每类样例都在临时目录里用真实子进程跑两次，
不是对 `judge()` 的单元测试桩；同时 `tests/test_grading.py` 用 8 个用例覆盖了「环境标记为不 ok 时即使两次失败也必须是未判定」等边界。

## 5. 从测评结果到教学系统

测评结果通过 `POST /api/v1/assessments` 上报核心：

- 同一 `assessment_id` 幂等，重复上报返回首次结论；
- 写入 `grade_results` 并自增指标 `ai_edu_assessments_total{verdict}`；
- Grafana 大盘展示「测评未判定占比」，超过阈值提示教师关注评测机健康度；
- `UNDETERMINED` 的记录带 `manual_review=true` 和原因，不进入学生失败统计。

## 6. 局限与后续

- 超时全部转人工会带来教师负担，后续可以引入基线耗时（同一作业历史 P95）来区分「确定性死循环」与「机器抖动」，
  目前选择保守策略，理由是误判成本不对称；
- flaky 检测目前固定重复两次，对低概率抖动（<50%）检出率有限，可配置 `repeats=3` 并在 CI 中记录历史 flaky 用例；
- Docker 后端的真实故障注入（停 Docker 服务、占满磁盘）还需要在虚拟机里补测，并记录到演练报告。

把「说不准」明确地表达出来，本身就是自动测评系统可信度的一部分。
