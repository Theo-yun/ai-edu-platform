# 六条核心告警触发与恢复演练

日期：2026-12-30  
环境：WSL2 Docker Compose，Prometheus v2.54.1、Alertmanager v0.27.0、alert-relay、钉钉机器人

## 验证方式

每条告警均保存四类真实截图：

1. `01-prometheus-firing.png`：Prometheus 页面显示告警 Firing；
2. `02-dingtalk-firing.png`：钉钉收到 firing 通知；
3. `03-prometheus-recovered.png`：恢复后 Prometheus 中告警消失或 inactive；
4. `04-dingtalk-resolved.png`：钉钉收到 resolved 通知。

资源阈值类告警采用临时阈值注入模拟，其他告警使用真实目标故障或指标移除。每次先备份 `alerts.yml`，演练结束后原地恢复并热加载，当前 21 条规则恢复原值。

## 演练结果

| 告警 | 注入方法 | 持续时间 | 结果 | 截图前缀 |
| --- | --- | ---: | --- | --- |
| `HostMemoryPressure` | 可用内存分支阈值 0.9 → 0.01 | 5m | firing 与 resolved 均完成 | `host-memory-*` |
| `HostCPUSaturation` | CPU 使用率阈值 0.9 → 0.0001 | 10m | firing 与 resolved 均完成 | `host-cpu-*` |
| `ContainerMemoryHigh` | 无内存限额分支阈值 0.25 → 0.0001 | 5m | firing 与 resolved 均完成 | `container-memory-*` |
| `MonitoringTargetDown` | 真实停止 `ai-edu-node-exporter-1`，恢复后启动 | 1m | firing 与 resolved 均完成 | `target-down-*` |
| `BackupMetricMissing` | 临时移走 `ai-edu-backup.prom` textfile 指标 | 10m | firing 与 resolved 均完成 | `backup-missing-*` |
| `ExamOverdueBacklog` | `> 0` 临时改为 `>= 0` | 1m | firing 与 resolved 均完成 | `exam-overdue-*` |

## 恢复核对

- `BackupMetricMissing` 恢复时先确认 textfile 文件进入正确挂载目录，node-exporter metrics 与 Prometheus 查询重新出现 `backup_last_success_timestamp_seconds`，`absent(...)` 为空，规则最终为 inactive。
- `MonitoringTargetDown` 恢复后 `node-exporter:9100` 抓取状态恢复 up。
- 全部规则演练后恢复原始 `alerts.yml`，Prometheus 当前活动告警为 0。

## 文件清单

本目录包含 6 条告警 × 4 张 PNG，共 24 张截图；每条告警的命名前缀见表中最后一列。

