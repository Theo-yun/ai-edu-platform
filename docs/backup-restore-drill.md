# 备份、恢复与演练记录

## 1. 策略

| 项目 | 方案 |
| --- | --- |
| 对象 | PostgreSQL 全库（`events`、`identities`、`signals`、`grade_results`、`exam_*`） |
| 方式 | `pg_dump -Fc`（自定义格式，支持选择性恢复）→ `pg_restore --list` 可读性校验 → 可选 `age` 公钥加密 → 对最终文件生成 sha256 |
| 频率 | 每日 02:15（cron）；迁移、大版本变更前手动额外执行一次 |
| 异地 | `rclone copy` 到另一台机器/对象存储（`BACKUP_RCLONE_REMOTE`） |
| 保留 | 本地 14 天；异地按对象存储生命周期策略 |
| 加密 | 真实试点设置 `BACKUP_ENCRYPTION=age`，最终文件为 `*.dump.age`；公钥 `BACKUP_AGE_RECIPIENT` 仅用于备份，私钥 `BACKUP_AGE_IDENTITY_FILE` 与备份分机/分目录离线保管 |
| 监控 | `backup_last_success_timestamp_seconds`、`backup_size_bytes`、`backup_encrypted` 写入 node-exporter textfile（须 644 权限，node-exporter 以 nobody 运行），超过 26 小时未更新触发 `BackupStale` |
| 目标 | RPO ≤ 24 小时，RTO ≤ 30 分钟 |
| 演练 | 每月 1 日 03:00 自动执行 `drill.sh`，每学期至少 2 次人工演练并记录 |

## 2. 脚本

- `deploy/backup/backup.sh`：临时明文归档校验 → 可选 `age` 加密 → 原子发布 → 异地复制 → 清理 → 输出指标；失败时由 `EXIT` 清理明文临时文件
- `deploy/backup/common.sh`：备份脚本共享的加密参数校验、解密与明文临时文件清理函数
- `deploy/backup/restore.sh`：自动识别 `.dump` / `.dump.age`，校验最终归档后恢复到新库并输出 RTO
- `deploy/backup/drill.sh`：自动识别并解密最新备份，校验 sha256，恢复演练并生成 `reports/generated/restore-drill-<时间戳>.json`；`replay` 校验优先用主机 `python3`（需 `psycopg`），未安装时自动回退到 `ai-edu` 容器内执行，结果中 `replay_backend` 标明实际执行位置，`encrypted` 标明演练归档是否加密

### 2.1 真实试点启用加密备份

`age` 使用公钥加密：备份机只保存公钥即可创建加密归档，恢复时必须拿到单独保管的私钥。首次配置示例：

```bash
sudo apt-get install -y age
sudo mkdir -p /secure/ai-edu-pilot/keys /secure/ai-edu-pilot/raw
sudo age-keygen -o /secure/ai-edu-pilot/keys/backup-age-identity.txt
sudo chmod 600 /secure/ai-edu-pilot/keys/backup-age-identity.txt
sudo age-keygen -y /secure/ai-edu-pilot/keys/backup-age-identity.txt
```

最后一条命令输出 `age1...` 公钥。把公钥写入备份服务的 `BACKUP_AGE_RECIPIENT`，并在备份任务中设置 `BACKUP_ENCRYPTION=age`；私钥不要放进 `/var/backups/ai-edu`、Git、网盘同步目录或每日备份服务的 `EnvironmentFile`。只在实际恢复/演练的管理会话里设置 `BACKUP_AGE_IDENTITY_FILE`。

校验和记录的是最终 `.dump.age` 的 SHA-256 且只写文件名，因此把归档与 `.sha256` 一起取回到另一目录后仍可直接校验。备份成功后 `backup_encrypted 1` 表示已加密，`0` 表示仍为兼容的明文模式。

```bash
# 备份
DATABASE_URL='postgresql://ai_edu:<密码>@127.0.0.1:5432/ai_edu' \
BACKUP_RCLONE_REMOTE='oss:ai-edu-backups' deploy/backup/backup.sh

# 真实试点：备份时启用 age（公钥可放服务环境变量）
DATABASE_URL='postgresql://ai_edu:<密码>@127.0.0.1:5432/ai_edu' \
GITEA_DATABASE_URL='postgresql://gitea:<密码>@127.0.0.1:5432/gitea' \
BACKUP_ENCRYPTION=age BACKUP_AGE_RECIPIENT='age1<公钥>' \
BACKUP_RCLONE_REMOTE='oss:ai-edu-backups' deploy/backup/backup.sh

# 演练（自动识别最新明文/加密备份；真实试点加密归档需提供私钥）
DATABASE_URL='postgresql://ai_edu:<密码>@127.0.0.1:5432/ai_edu' \
BACKUP_DIR=/var/backups/ai-edu PGHOST=127.0.0.1 PGUSER=ai_edu PGPASSWORD='<密码>' \
BACKUP_AGE_IDENTITY_FILE=/secure/ai-edu-pilot/keys/backup-age-identity.txt \
deploy/backup/drill.sh
```

脚本回归：`make backup-scripts-test`（或 WSL 中执行 `bash tests/backup_crypto_test.sh`）使用可控 stub 验证加密发布、校验和跨目录校验、自动解密恢复、演练 JSON、明文兼容和失败清理。

## 3. 演练记录表（每次演练复制一份到 `reports/`）

| 字段 | 第 1 次 | 第 2 次 |
| --- | --- | --- |
| 日期 / 操作人 | 2026-12-18 / 闫雲箫 | 2026-12-18 / 闫雲箫 |
| 触发方式（人工 / 定时） | 人工 | 人工 |
| 备份文件与时间戳 | `ai_edu_20261217T165559Z.dump`（1,169,553 B，sha256 已校验） | `ai_edu_20261217T165608Z.dump`（1,169,554 B，sha256 已校验） |
| 故障模拟方式（停库 / 临时库恢复 / 误删表） | 临时库恢复（`ai_edu_drill_20261217165559`，完成后删除） | 临时库恢复（`ai_edu_drill_20261217165608`，完成后删除） |
| 开始时间（UTC） | 2026-12-17 16:55:59 | 2026-12-17 16:56:08 |
| 恢复完成时间（UTC） | 2026-12-17 16:56:06 | 2026-12-17 16:56:15 |
| **实测 RTO（秒）** | **7** | **7** |
| **实测 RPO（秒）** | **7** | **8** |
| 行数一致性（events/signals/identities） | 35/35、16/16、5/5（`rows_match=true`） | 35/35、16/16、5/5（`rows_match=true`） |
| 重放校验 `make replay` | `replay_consistent=true`（`replay_backend=container:ai-edu`） | `replay_consistent=true`（`replay_backend=container:ai-edu`） |
| 是否达标（RTO≤1800s，RPO≤86400s） | 达标 | 达标 |
| 问题与改进 | 主机缺 `psycopg` 导致回放失败被记 false，已改 `drill.sh` 自动回退容器执行 | 无新增问题 |

> 原始 JSON：`reports/generated/restore-drill-20261217165559.json`、`restore-drill-20261217165608.json`；汇总报告 `reports/generated/restore-drill-report-20261218.md`。
> 时刻说明：同机临时库演练 RTO 只含建库 + `pg_restore`，不含真实故障切换步骤。
> 上述历史演练发生在加入 `age` 选项前，报告中尚无 `encrypted` 字段；新脚本生成的报告会明确记录该字段。

> 脚本输出的 JSON 已包含 `rto_seconds`、`rpo_seconds`、`rows_match`、`replay_consistent`，如实粘贴/引用即可，不改写实测数字。

### 3.1 RTO 与 RPO 的当前计算口径

RTO 是演练脚本在完成解密之后，从 `CREATE DATABASE` 开始到 `pg_restore` 结束的整秒差值。当前数字不包含 SHA-256 校验、age 解密、恢复后的行数核对、重放和清理，也不包含真实故障切换、DNS 切换与业务验收，因此它是“临时库数据恢复耗时”，不是完整业务恢复时间。

RPO 是演练测量时刻减去加密备份文件 mtime 的整秒差值。备份文件 mtime 只是归档落盘时间的时间代理，不是数据库最后一条已提交业务事件的时间，因此当前值不是严格的数据零丢失窗口。若论文需要业务 RPO，应补充 `pg_current_wal_lsn()` / 恢复点、WAL 归档和最后一次业务事件时间的测量。

### 3.2 2026-12-31 真实 age 复核结果

2026-12-30 初次真实 age 演练的 `replay_consistent=false` 已定位为脚本误分类：交付目录没有运行环境 `.env` 时，旧调用让 Compose 在插值阶段返回 1，重放程序并未运行；旧脚本又把所有退出码 1 都当成派生结果不一致。修复后直接定位运行中的 `ai-edu` 容器，由容器自身配置构造临时库连接，并区分“正常不一致（退出码 1 且 JSON `ok=false`）”与“连接或执行异常（退出码 2/其他）”。

2026-12-31 使用新的离线临时密钥重新完成真实 `.dump.age` 演练，结果见 `reports/security-evidence/age-restore-20261231/`：

| 字段 | 结果 |
| --- | --- |
| 加密与 SHA-256 | `encrypted=true`；1,389,888 B；SHA-256 校验通过 |
| RTO / RPO | 8 秒 / 9 秒 |
| events / signals / identities | 287/287、235/235、56/56 |
| identity_skips | 52/52 |
| `replay_consistent` | `"true"`（`replay_exit_code=0`、`replay_error=null`） |
| 摘要与差异 | 重放前后及期望摘要相同；缺失、额外、字段变更均为 0 |

上述数值只描述本次约 1.39 MB 的小规模演示数据与本机 WSL2 环境，不外推到生产或长期运行。一次因 `docker exec -T` 参数不兼容而返回 125 的无效启动保留在 `reports/security-evidence/age-restore-20261231-attempt1/`，该次被正确标为 `skipped`，不纳入恢复结论。
