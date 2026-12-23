# 判不了 ≠ 判错：编程作业自动测评的三态模型与故障注入

> 技术博客 02 · AI_EDU 教学智能体平台实践

自动测评最危险的情况不是“测不出来”，而是把环境故障、超时或偶发失败记成学生失败。AI_EDU 的原则是：**判不了 ≠ 判错**。所有不确定结果统一为 `UNDETERMINED` 并转人工复核。

## 1. 为什么单次结果不够

只运行一次时，评测机抖动、容器启动失败和学生真实错误无法可靠区分。最终 `judge()` 强制至少两次有效运行，并比较全部运行状态的集合，而不是只比较第一次和最后一次：

| 条件 | 结论 | reason |
| --- | --- | --- |
| 少于两次运行 | `UNDETERMINED` | `insufficient_runs` |
| `env_ok=false` 或任一次基础设施故障 | `UNDETERMINED` | `environment_fault` |
| 全部超时 | `UNDETERMINED` | `timeout` |
| 全部运行状态一致通过 | `PASS` | — |
| 全部失败、签名一致且非空 | `FAIL` | `deterministic_assertion_failure` |
| 任意多次状态不一致 | `UNDETERMINED` | `flaky_result_mismatch` |
| 失败签名不一致 | `UNDETERMINED` | `flaky_failure_mismatch` |
| 失败但无签名 | `UNDETERMINED` | `missing_failure_signature` |

这修正了两个容易漏掉的边界：只有一次结果时绝不允许自动判分；三次结果为“通过→失败→通过”时，也不能因首尾相同而误判通过。

## 2. 沙箱边界

生产判分服务同时支持 Docker CLI 与标准库 Docker Engine API，二者隔离参数一致：

- 无网络、非 root（65534）、capability 全部丢弃、`no-new-privileges`；
- 根文件系统只读，提交目录只读挂载；`/tmp` 为 noexec tmpfs，`/work` 仅用于 C++ 编译；
- 内存 256MB、1 CPU、64 PID、硬超时；
- 每次运行使用独立一次性容器，结束后强制删除。

判分服务自身有 Docker socket 高权限，因此只放 backend 内网、不暴露端口，并由共享令牌保护调用。判分服务不可达、归档拉取失败、解包异常和内部错误也统一返回 `UNDETERMINED`。

## 3. 隔离容器怎样测试 flaky

本机后端可以让两次子进程共享计数文件，真实制造一过一挂。但 Docker/Engine 每次运行都在独立容器内，不能也不应为了测试破坏隔离去共享状态。

最终自测脚本采用可控故障注入：`GRADER_FAULT_INJECT=flaky_once` 保留第一次真实沙箱结果，在第二轮注入确定性失败，再沿正式的 `evaluate_assignment → judge` 链路判定。这不是用单元测试桩替代生产路径，而是验证同一套编排和判定函数确实输出 `UNDETERMINED(flaky_result_mismatch)`、`manual_review=true`。

三种后端最终均为 **5/5**：`known_good`、`known_bad`、`timeout`、`flaky`、`env_fault`。

## 4. 从 CI 到结果落库

真实链路为：学生 push → Gitea Actions 执行规范、单测与覆盖率 → 收尾作业签名上报 `workflow_run` → 平台验签、写事件/信号 → 后台调用判分服务 → 按仓库和提交 SHA 下载归档 → 两次沙箱运行 → 平台用返回的 `runs` 自己再次 `judge()` → 幂等写入 `grade_results`。

账号仍走实名映射；提交作者与操作者冲突时不归属。真实试点提交已经跑通完整链路，并通过 Docker 沙箱判为 `PASS`。

## 5. 边界与后续

- 超时全部转人工会增加教师工作量，这是为降低误判成本采取的保守策略；
- 两次重复对低概率 flaky 检出有限，可按课程需求增加重复次数，同时关注耗时；
- 磁盘真实写满的次生故障未在宿主机上冒险制造，现有演练验证了告警、定位和恢复流程，并明确记录边界；
- 判定结果的可信度不只取决于算法，还取决于是否如实报告测试条件、失败样例与未覆盖场景。

把“不确定”表达出来，比给出一个看似果断的 `PASS/FAIL` 更适合真实教学场景。
