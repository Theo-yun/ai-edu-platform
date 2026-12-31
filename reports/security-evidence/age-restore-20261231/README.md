# 真实 age 加密备份与恢复演练复核

日期：2026-12-31（UTC）

环境：WSL2 + PostgreSQL 16.3 + `age` / `age-keygen` v1.2.1

归档：`ai_edu_20261231T162002Z.dump.age`，1,389,888 字节

SHA-256：`6604c0ca038f23b1a6c5ee4bd9af1d8d03609ce443b33a9b2678cd33a1adabed`

## 结论

本次使用一次性离线 age 密钥完成真实备份、SHA-256 校验、解密、临时库恢复、恢复库重放和清理。关键表行数一致，恢复库的派生结果也一致。

| 指标 | 结果 |
| --- | ---: |
| RTO | 8 秒 |
| RPO | 9 秒 |
| events | 287 / 287 |
| signals | 235 / 235 |
| identities | 56 / 56 |
| identity_skips | 52 / 52 |
| 恢复前后摘要 | `67c1688a8964ab06166be93b0c5942ec9fd38dc469dcdf03505b34dc485d419c` |
| `replay_consistent` | `"true"` |
| 重放退出码 | 0 |
| 重放差异 | signals 与 skips 的缺失、额外、变更计数均为 0 |

原始证据：

- `restore-drill-20261231162003.json`：演练汇总；
- `restore-drill-20261231162003-replay.stdout.json`：两次摘要、期望摘要和逐记录差异；
- `restore-drill-20261231162003-replay.stderr.log`：空，表示无错误输出；
- `backup.log`、`drill.log`：备份和演练标准输出。

## 指标口径

RTO 从执行 `CREATE DATABASE` 开始，到 `pg_restore` 完成为止，按整秒计。它不包含 SHA-256 校验、age 解密、恢复后的行数核对、重放校验和清理耗时。

RPO 按演练测量时间减去加密备份文件 mtime 计算。mtime 不是业务数据最后一次提交事件的数据库时间，因此该值是备份链路的时间代理量，不代表业务数据零丢失窗口。

上述 8 秒、9 秒仅描述本次约 1.39 MB 的小规模演示数据与本机环境，不外推到全班长期运行或生产环境。

## 原 `replay_consistent=false` 的原因

2026-12-30 的 `false` 不是已观察到的派生数据不一致。旧脚本从没有运行环境 `.env` 的交付目录调用 Compose，并丢弃了标准错误；Compose 在插值阶段因缺少 `GRADER_WORK_ROOT` 返回 1，`docker exec` 没有执行。演练脚本又把所有退出码 1 都写成“不一致”，造成误分类。

修复后，容器内重放直接使用运行容器的数据库配置，只替换目标数据库名。只有重放程序正常输出可解析 JSON、退出码为 1 且 `ok=false` 时，报告才写 `replay_consistent="false"`；连接或执行异常写 `"skipped"`、具体 `replay_exit_code` 和 `replay_error`。程序发现不一致时还会输出缺失、额外及字段变更的具体记录。

本次临时私钥、明文转储和解密临时文件均在演练后销毁，临时恢复库已删除。正式试点仍应生成独立离线密钥对并完成保管和恢复交接。
