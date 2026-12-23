# 备份、恢复与演练记录

## 1. 策略

| 项目 | 方案 |
| --- | --- |
| 对象 | PostgreSQL 全库（`events`、`identities`、`signals`、`grade_results`、`exam_*`） |
| 方式 | `pg_dump -Fc`（自定义格式，支持选择性恢复）→ sha256 校验 → `pg_restore --list` 可读性校验 |
| 频率 | 每日 02:15（cron）；迁移、大版本变更前手动额外执行一次 |
| 异地 | `rclone copy` 到另一台机器/对象存储（`BACKUP_RCLONE_REMOTE`） |
| 保留 | 本地 14 天；异地按对象存储生命周期策略 |
| 监控 | `backup_last_success_timestamp_seconds` 写入 node-exporter textfile（须 644 权限，node-exporter 以 nobody 运行），超过 26 小时未更新触发 `BackupStale` |
| 目标 | RPO ≤ 24 小时，RTO ≤ 30 分钟 |
| 演练 | 每月 1 日 03:00 自动执行 `drill.sh`，每学期至少 2 次人工演练并记录 |

## 2. 脚本

- `deploy/backup/backup.sh`：备份 + 校验 + 异地复制 + 清理 + 输出指标
- `deploy/backup/restore.sh`：从指定备份恢复到新库并输出 RTO
- `deploy/backup/drill.sh`：恢复演练并生成 `reports/generated/restore-drill-<时间戳>.json`；`replay` 校验优先用主机 `python3`（需 `psycopg`），未安装时自动回退到 `ai-edu` 容器内执行，结果中 `replay_backend` 标明实际执行位置

```bash
# 备份
DATABASE_URL='postgresql://ai_edu:<密码>@127.0.0.1:5432/ai_edu' \
BACKUP_RCLONE_REMOTE='oss:ai-edu-backups' deploy/backup/backup.sh

# 演练（自动选最新备份）
DATABASE_URL='postgresql://ai_edu:<密码>@127.0.0.1:5432/ai_edu' \
BACKUP_DIR=/var/backups/ai-edu PGHOST=127.0.0.1 PGUSER=ai_edu PGPASSWORD='<密码>' \
deploy/backup/drill.sh
```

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

> 脚本输出的 JSON 已包含 `rto_seconds`、`rpo_seconds`、`rows_match`、`replay_consistent`，如实粘贴/引用即可，不改写实测数字。
