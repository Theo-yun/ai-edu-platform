# 把 Gitea Webhook 做成可重放的事件流：幂等、实名映射与 0 行核心改动

> 技术博客 01 · AI_EDU 教学智能体平台实践

项目制教学里，教师最想知道两件事：**学生到底写了多少代码、提交得稳不稳**。原先教学智能体只能读本机 git 日志，
换台机器就断档；一旦接入线上 Gitea，又冒出三个工程问题：

1. Webhook 重复投递怎么办？（Gitea 超时会重试，网络抖动也会重发）
2. 学生用私人邮箱提交，算谁的？（宁可少记，不能记错人）
3. 以后要换 GitLab/Gitee，核心判定代码会不会被改得面目全非？

本文记录我们用「事件流 + 内容指纹幂等 + 实名映射跳过 + 纯函数派生」解决这三个问题的做法。

## 1. 事件只追加，派生随时可丢

我们把外部事实（提交、CI 结果）只写入一张 `events` 表，字段包含 `event_type`、`idempotency_key`（唯一）、
`occurred_at`、`payload`。标准信号 `code_commit` / `build_test` 不直接由 Webhook 写入，而是由事件流派生：

```
Webhook/API ──► events（事实，只追加）
                  │  derive(events, identities)  ← 纯函数
                  ▼
           signals（code_commit / build_test） + identity_skips（未映射审计）
```

这样做的好处是：派生表随时可以 `DELETE` 后重算。我们提供 `make replay`：计算重放前后的规范化 SHA-256 摘要，
再和「直接从事件推导的期望摘要」比对，三者一致才算通过。SQLite 迁移 PostgreSQL 时，用 `--against`
比对两个库里同一批事件推导出的摘要，迁移是否等价一目了然。

## 2. 幂等不靠 Delivery ID，而靠内容指纹

很多接入教程用 `X-Gitea-Delivery` 做幂等键。它挡得住「同一次投递重试」，挡不住「人工重发」「队列补发」——
同一次 push 换个 delivery id 就是一条新事件，信号就重复了。

我们的做法是让幂等键由事件类型 + 仓库 + 提交 SHA / 运行 ID 计算：

```python
idempotency_key = sha256("|".join([event_type, source, source_ref]))
# 例：commit.pushed|gitea|class-2301/project-a:push:<after_sha>
#     ci.completed|gitea|class-2301/project-a:run:<run_id>:completed
```

写入使用 `INSERT ... ON CONFLICT (idempotency_key) DO NOTHING`，SQLite 与 PostgreSQL 通用。
重复投递只会让 `duplicates` 计数 +1，不会多出事件或信号。

## 3. 实名映射：映射不到就跳过，并留下审计

学生账号与学号、实名邮箱在 `identities` 表绑定。派生 `code_commit` 时按提交的 `author_email`（统一转小写）查表：

- 查到 → 生成 `code_commit:{repo}:{sha}` 信号；
- 查不到 → **不生成信号**，在 `identity_skips` 写一条 `unmapped_email` 记录。

教师可以在后台看到「哪些提交没算进去、因为哪个邮箱没绑定」，而不是看到一份被猜错归属的统计。
CI 模板里也加了一步「提交邮箱一致性提示」：`git log -1 --format=%ae` 与 `STUDENT_EMAIL` 不一致时输出 warning。

## 4. 适配器只采集：换平台动 0 行核心

`packages/adapters/gitea.py` 负责三件事：HMAC-SHA256 验签、把 `push` / `workflow_run` 载荷翻译成标准事件、
用 REST API 回补历史提交与 Actions 运行记录。核心包不认识「Gitea」这个词——它只处理 `commit.pushed` 与
`ci.completed` 两种事件。

接入层的测试也只测适配器：错误签名 401、删除分支忽略、同载荷多次投递只入库一次、`workflow_run` 非 completed 忽略。
核心的测试则完全不依赖 Gitea。

## 5. 实测结果

在本机（Windows 11 / Python 3.13 / SQLite）上：

- 25 个自动化测试全部通过，其中 Webhook 端到端用例真实起 HTTP 服务、真实签名、真实重复投递；
- `make seed` 写入 13 条事件（含 1 条未实名邮箱提交），派生 12 条信号（4 条 `code_commit`、8 条 `build_test`）
  和 1 条 `identity_skips`；
- `make replay` 摘要前后一致：`25203f33…ba1e8d`。

## 6. 还没做的与下一步

- Webhook 到信号入库的真实延迟（目标 ≤1 分钟）需在虚拟机部署 Gitea 后压测，当前是同步物化，理论上就是一次事务耗时；
- API 回补的分页与断点续传还需要接入真实的 Gitea 1.22 实例验证；
- 事件表目前没有做分区/归档，一个学期量级（万级行）没有问题，跨学期需要加归档策略。

把「事实」和「解释」分开，是这套采集链路最值钱的一条经验：事实只追加、解释可重算，出了错也能重放回来。
