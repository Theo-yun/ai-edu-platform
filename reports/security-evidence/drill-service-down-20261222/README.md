# 服务宕机告警演练留档（2026-12-22）

对应任务书：5.3 告警推送到企业微信、钉钉或邮件；7.2 服务宕机场景演练；等保整改 R7（边界入侵检测/告警）。

## 演练环境

- WSL2 Ubuntu 24.04 + Docker Compose 全栈（`deploy/compose/docker-compose.yml`）
- Prometheus（`ServiceDown: up{job=~"ai-edu|optics-vlab"} == 0 for 1m`）→ Alertmanager（`group_wait: 20s`、`send_resolved: true`）→ `alert-relay:9095`（`ALERT_MODE=dingtalk`）→ 钉钉自定义群机器人（安全设置：自定义关键词「告警」）
- 机器人名称：`AI_EDU告警`；Webhook 地址仅写入本机 `deploy/compose/.env` 的 `ALERT_WEBHOOK_URL`，不纳入版本库、不在本文档中记录

## 演练步骤与结果

| 时间（CST） | 操作 / 事件 | 结果 |
| --- | --- | --- |
| 23:4x | `docker compose stop optics-vlab`（主动停服注入故障） | 容器停止，`up{job="optics-vlab"}` 变为 0 |
| 约 100s 后（钉钉消息时间 23:46） | `ServiceDown` 持续 1 分钟触发 + Alertmanager 分组等待 20s 后推送 | 钉钉群收到 `AI_EDU 告警 [firing] 共 1 条`：`ServiceDown｜级别 critical｜实例 optics-vlab:8090｜服务 optics-vlab 无法抓取（疑似宕机）｜处置 docs/runbook.md#1-服务宕机`（见 `01-dingtalk-firing.png`） |
| 23:47–23:48 | `docker compose start optics-vlab` 恢复服务 | Prometheus 抓取恢复，`ServiceDown` 解除 |
| 恢复后约 2 分钟内 | Alertmanager 发送 resolved 通知（`send_resolved: true`） | 钉钉群收到 `AI_EDU 告警 [resolved] 共 1 条`，同一条告警恢复（见 `02-dingtalk-resolved.png`） |

补充：停服超过 2 分钟时 blackbox `HttpProbeFailed` 也会按规则触发，属预期联动告警，本次演练未单独截图。

## 证据文件

- `01-dingtalk-firing.png`：钉钉机器人 `AI_EDU告警` 收到的 firing 消息（ServiceDown，critical）
- `02-dingtalk-resolved.png`：服务恢复后收到的 resolved 消息

## 结论

告警全链路（规则评估 → Alertmanager 分组推送 → alert-relay 钉钉 Markdown 格式化 → 机器人实际送达）与恢复通知均已实测打通，且与本仓库 `docs/runbook.md#1-服务宕机` 处置路径一致。
