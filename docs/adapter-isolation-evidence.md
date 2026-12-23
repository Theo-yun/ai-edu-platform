# 适配器隔离与“核心 0 行”口径说明

> 对应任务书设计任务 3“AI_EDU 核心代码改动 0 行（只改适配器）”及主要技术指标 (3)。
> 本说明只陈述可以验证的事实，不伪造缺失的历史提交。

## 1. 可以确认的结构事实

- Gitea 专属逻辑集中在 `packages/adapters/gitea.py`：Webhook HMAC 验签、push/CI 载荷解析、Gitea REST API 回补。
- `packages/ai_edu/` 的事件、信号、重放与判分模型不依赖 Gitea 协议。核心只通过统一 `Event`、`Database` 和标准信号工作。
- 扫描核心目录中的 Gitea 引用，仅发现 `server.py` 的适配器工厂接线：

```text
packages/ai_edu/server.py: from packages.adapters.gitea import GiteaAdapter
packages/ai_edu/server.py: self.server.adapter_factory = lambda db: GiteaAdapter(db)
```

- `tests/test_adapter_gitea.py` 验证 Gitea 适配；`test_events_signals.py`、`test_replay.py`、`test_grading.py` 用标准事件测试核心，不启动 Gitea。

因此，**“Gitea 接入业务通过适配器隔离，替换接入平台不需要改事件/信号/重放模型”有代码与测试依据。**

## 2. 为什么不能继续声称整分支绝对 0 行

项目最初开发时没有初始化 Git，后来用已有快照补建 `main`，无法还原“适配器从本地 git 日志切换为 Gitea API + Webhook”前后真实 diff。

此外，后续满足任务书其他要求时确实修改了 `packages/ai_edu/`：

- 自动测评 Webhook 触发与异步接线；
- 判分必须至少两次、全量一致性校验；
- CI 信号提交作者优先与身份冲突拒绝归属。

最终工作树相对补建的 `main` 分支，`packages/ai_edu` 的差异为 6 个文件、约 +247/-16 行；这不是只有适配器改动。把整个分支写成“0 行”会被 `git diff` 直接推翻。

## 3. 推荐表述

论文与答辩建议使用下面这句准确表述：

> Gitea 协议接入、验签、载荷标准化与 API 回补全部隔离在 `packages/adapters/gitea.py`，事件、信号、重放与判分核心通过统一模型解耦，不包含 Gitea 业务逻辑。由于原始代码未使用 Git 管理，无法提供适配器迁移前后的历史 diff；后续自动测评与判分正确性增强另行修改了核心编排层，因此不将整分支宣称为绝对 0 行改动。

如果评审只接受可审计的 `git diff` 为 0，则该项应标记为“历史证据不足”，不能用补建的基线或摘要列表冒充原始迁移证据。

## 4. 后续开发纪律

- 任何涉及 `packages/ai_edu/` 的变更单独提交并在提交信息中说明目的；
- 平台适配协议只放 `packages/adapters/`；
- 新功能优先通过适配器事件、独立判分服务和部署配置实现，避免让 Gitea 类型泄漏进核心模型。
