# 适配器隔离与「核心 0 行改动」证据说明

> 对应任务书 3.4「AI_EDU 核心代码改动 0 行（只改适配器）」与主要技术指标 (3)；编写日期：2026-12-23。

## 1. 结论与口径

- 所有 Gitea 相关逻辑（HMAC 验签、push / workflow_run 解析、REST API 回补、Git 日志读取）集中在 `packages/adapters/gitea.py`（348 行），业务核心 `packages/ai_edu/` 的事件、信号、重放、判分等模块不包含 Gitea 业务逻辑。
- **严格口径**：`packages/ai_edu/server.py` 存在 2 行适配器工厂接线（`_adapter()` 内延迟导入 `GiteaAdapter` 并构造，`server.py:264,266`），以及既有 Webhook HTTP 入口调用 `self._adapter().handle_webhook(...)`。因此若把 `server.py` 的集成接线也算作「核心」，则「0 行」应表述为「业务核心 0 行改动，核心仅保留 2 行适配器工厂接线」；论文中建议按此口径如实表述，不夸大为绝对 0 行。
- 本轮（2026-12-23 门户客户化与等保材料）在 Git 分支 `feature/portal-customization` 上完成，`git diff main..HEAD -- packages/ai_edu packages/adapters` 为空，**未改动核心与适配器任何一行**。

## 2. Git 仓库与分支（2026-12-23 补建）

- 仓库位置：项目根目录 `ai-edu-platform/`，主分支 `main`，工作分支 `feature/portal-customization`。
- 说明：项目原始开发阶段未初始化 Git（历史缺口如实保留）。2026-12-23 使用当日 01:10 客户化改造前备份快照重建 `main` 基线提交，并以当前版本在 `feature/portal-customization` 提交本轮变更；历史不是逐日真实提交，仅用于从此后的分支开发与 `git diff` 留证。
- 提交摘要：

```text
41bf061 (main) chore: 基线快照（由 2026-12-23 01:10 客户化改造前备份重建）
a708b99 feat: 门户客户化与任务书第四轮补齐（R2/R8 书面说明、AI 使用记录、数据合规、周报、Grafana 截图）
380dc6b docs: 补充适配器隔离与核心 0 行改动证据说明
db4257c (HEAD -> feature/portal-customization) docs: 同步 Git 仓库与核心 0 行证据状态
```

- 分支差异：`git diff --stat main..HEAD` 共 24 个文件（前端 `frontend/`、部署 Compose 端口、`docs/`、`reports/security-evidence/`、`README.md`），其中 `packages/ai_edu/`、`packages/adapters/` 差异为 **0 行**。
- 跟踪范围：`git ls-files` 共 156 个文件；`.env`、`data/`、`backups/`、`reports/generated/` 由 `.gitignore` 排除；未跟踪真实密钥（`git grep` 比对实际口令 0 命中）。

## 3. 代码层证据

### 3.1 核心对适配器的引用

```text
$ git grep -n -E "adapters\.gitea|GiteaAdapter|from packages\.adapters|import packages\.adapters" -- packages/ai_edu
packages/ai_edu/server.py:264:            from packages.adapters.gitea import GiteaAdapter
packages/ai_edu/server.py:266:            self.server.adapter_factory = lambda db: GiteaAdapter(db)
```

- 仅 `server.py` 的 `_adapter()` 工厂接线 2 行；`events.py`、`signals.py`、`replay.py`、`grading.py`、`db.py`、`service.py`、`auth.py`、`authz.py`、`metrics.py`、`config.py` 均无任何 `adapters`/`Gitea` 引用。
- 数据流方向为单向：适配器依赖核心公开接口（`packages.ai_edu.db.Database`、`events.ingest_event`、`signals.materialize`、`metrics`），核心不依赖适配器实现；替换适配器（如换回本地 git 日志或接其他平台）不影响核心模型与判分逻辑。

### 3.2 文件摘要（SHA-256 前 16 位，2026-12-23）

| 文件 | 行数 | sha256 前 16 位 |
| --- | --- | --- |
| `packages/ai_edu/events.py` | 90 | `dacc84910222fc1d` |
| `packages/ai_edu/signals.py` | 183 | `a981643a991ab566` |
| `packages/ai_edu/replay.py` | 90 | `78e04908eacf6b51` |
| `packages/ai_edu/grading.py` | 111 | `ff515e44cfae5123` |
| `packages/ai_edu/db.py` | 316 | `0429f76c3e190daf` |
| `packages/ai_edu/service.py` | 709 | `5ccb2790bd3edc8f` |
| `packages/ai_edu/server.py` | 881 | `babf878223c7f85c` |
| `packages/adapters/gitea.py` | 348 | `7b9f8f668baf5280` |

### 3.3 测试证据

- `tests/test_adapter_gitea.py`：HMAC 验签、重复投递幂等、未实名邮箱跳过等适配器行为；
- `tests/test_events_signals.py`、`tests/test_replay.py`、`tests/test_grading.py`：核心事件/信号/重放/三态判分不依赖 Gitea 实现；
- 全量 `python -m pytest`：**35 passed**（`docs/verification.md`）。

## 4. 原始历史缺口与后续做法

- 原适配器由「读本地 git 日志」切换为「Gitea API + Webhook」发生在无 Git 历史阶段，**无法事后生成当时前后对比的 `git diff`**；本文件仅提供结构隔离、引用扫描、摘要清单与测试证据，不伪造历史提交。
- 从 2026-12-23 起按 `main` + 功能分支方式提交；后续涉及核心的改动应先建分支并在合并前用 `git diff main...HEAD -- packages/ai_edu` 留档，以补齐过程证据。
- 若答辩要求严格「0 行」证据，建议在论文中明确表述为「业务核心模块 0 行改动（`packages/ai_edu/` 业务模块无 Gitea 引用）；`server.py` 保留 2 行适配器工厂接线」。
