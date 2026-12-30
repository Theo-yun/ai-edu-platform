# 真实 age 加密备份与恢复演练

日期：2026-12-30  
环境：WSL2 + PostgreSQL 16.3 + 交付仓库当前备份脚本  
工具：`age` / `age-keygen` v1.2.1

## 执行摘要

- 使用一次性临时密钥对，私钥未进入 Git 或长期备份目录；
- 执行 `deploy/backup/backup.sh`，设置 `BACKUP_ENCRYPTION=age`；
- 生成约 1.34 MB 的 `ai_edu_20261230T110445Z.dump.age`；
- SHA-256 校验通过；
- 指标 `backup_encrypted 1`；
- 使用离线临时私钥调用 `deploy/backup/drill.sh`；
- 成功解密、创建临时数据库、恢复数据并核对关键表；
- 演练结束后清理临时私钥、明文和解密归档。

## 结果

| 指标 | 结果 |
| --- | ---: |
| 加密 | true |
| SHA-256 | 通过 |
| RTO | 8 秒 |
| RPO | 8 秒 |
| events | 97 / 97 |
| signals | 47 / 47 |
| identities | 56 / 56 |
| rows_match | true |
| replay_consistent（恢复库） | false |
| replay（运行源库同时刻） | true，前后 digest 一致 |

## 边界说明

本次已证明真实 `.dump.age` 可加密、校验、解密并恢复数据库行数，满足教师要求的真实恢复演练。

但演练脚本对恢复库执行的 `packages.ai_edu.replay` 返回 `replay_consistent=false`；同时刻对运行源库执行 replay 返回 `ok=true`，前后 47 条信号、50 条 skip、97 条事件摘要一致。该差异没有在本报告中掩盖，列为后续排查项，不影响“加密归档可恢复且关键表行数匹配”的本次结论。

临时密钥只是一次性演练密钥，正式试点仍需生成并离线保管正式密钥对后重新演练。

