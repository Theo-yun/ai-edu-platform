# 磁盘写满 / 证书过期告警演练留档（2026-12-23）

对应任务书：7.2 逐一实际演练（磁盘写满、证书过期）、5.3 告警推送；等保整改 R7（边界告警）。

## 演练环境

- WSL2 Ubuntu 24.04.5 LTS（内核 `6.18.58.1-microsoft-standard-WSL2`，32 逻辑核），Docker 29.1.3，Compose 全栈（项目 `ai-edu`，15 容器）
- Prometheus v2.54.1 规则 `deploy/compose/prometheus/alerts.yml` → Alertmanager v0.27.0（`group_wait: 20s`、`send_resolved: true`）→ `alert-relay:9095`（`ALERT_MODE=dingtalk`）→ 钉钉自定义群机器人（安全关键词「告警」）
- 规则：`DiskSpaceLow`（根分区可用比例 `< 0.15`，`for: 5m`，warning）；`TLSCertExpiringSoon`（`probe_ssl_earliest_cert_expiry{job="blackbox-tls"} - time() < 14d`，`for: 10m`，warning）
- 基线证书：自签 365 天（`2026-12-17 13:59 UTC` 至 `2027-12-17 13:59 UTC`）；基线根分区：`/dev/sdd` 1007G，已用 11G、可用 946G（可用比例 0.939）
- 演练脚本：`scripts/drill_disk_tls.sh`（`bash scripts/drill_disk_tls.sh` 跑两场景；`bash scripts/drill_disk_tls.sh tls` 仅证书场景；结束/异常退出自动恢复 `alerts.yml` 与证书）

## 场景一：磁盘写满（阈值注入）

**方式与边界（如实说明）**：未真实占满 WSL 根分区（可用空间 946G，写满会拖垮宿主机与数据库，风险不可接受）。采用**阈值注入**：临时把 `DiskSpaceLow` 的可用空间阈值由 `< 0.15` 原地改为 `< 0.99`（当前可用比例 0.939，已低于新阈值），等效模拟「根分区可用空间跌破阈值」；规则注解仍为原文案「低于 15%」。同时执行 `docs/runbook.md` §2.1 的只读定位命令，不执行 §2.2 的破坏性清理。

| 时间（CST） | 操作 / 事件 | 结果 |
| --- | --- | --- |
| 10:29:07 | 备份 `alerts.yml` 与证书，开始演练 | 备份目录 `/tmp/ai-edu-drill-20261223T102906` |
| 10:29:08 | 阈值注入：`DiskSpaceLow` `0.15 → 0.99`（原地写入保留 bind-mount inode） | 可用比例 0.939 < 0.99 |
| 10:29:09 | `POST /-/reload` 重载 Prometheus 规则 | HTTP 200 |
| 10:29:12 | 规则进入 pending（`activeAt 2026-12-23T02:29:12Z`） | — |
| 10:34:15 | 持续 5 分钟后 `DiskSpaceLow` 进入 firing | 钉钉约 20s 后送达 |
| 约 10:35 | 钉钉群收到 `AI_EDU 告警 [firing] 共 1 条`：`DiskSpaceLow｜级别 warning｜实例 node-exporter:9100｜说明 主机根分区可用空间低于 15%｜处置 docs/runbook.md#2-磁盘写满` | 见 `01-dingtalk-disk-firing-resolved.png` |
| 10:44:15 | 还原 `alerts.yml` 并重载 Prometheus（第一轮同时等待证书告警超时后由脚本自动恢复） | — |
| 10:44:30 | Prometheus 中告警解除 | — |
| 约 10:45 | 钉钉群收到 `AI_EDU 告警 [resolved] 共 1 条`（同告警恢复） | 见 `01-dingtalk-disk-firing-resolved.png` |
| 10:44:14 | 告警期间执行 §2.1 只读定位：`df -h`、`docker system df -v`、`du /var/backups /var/log` | 输出保存于演练日志 `diagnostics.txt` 段 |

说明：第一轮（`drill-disk-tls-20261223T102906`）设计为磁盘+证书同时注入，证书告警因下述配置缺陷未触发，脚本 15 分钟超时后自动恢复；磁盘场景本身已完整验证。随后修复配置并以 `tls` 模式重跑证书场景。

## 场景二：证书过期（真实短有效期证书）

**方式**：使用 `CERT_DAYS=3 bash scripts/gen-selfsigned.sh deploy/compose/nginx/certs` 重新签发 3 天有效期自签证书（`2026-12-23 02:29 UTC` 至 `2026-12-26 02:29 UTC`），`nginx -t && nginx -s reload` 热加载；结束后恢复原 365 天证书并热加载。

| 时间（CST） | 操作 / 事件 | 结果 |
| --- | --- | --- |
| 10:53:19 | 备份证书与 `alerts.yml`，开始演练（`tls` 模式） | `/tmp/ai-edu-drill-20261223T105318` |
| 10:53:21 | 生成 3 天证书并热加载 Nginx，重载 Prometheus | 证书 `notAfter=Dec 26 02:29:08 2026 GMT` |
| 10:53:28 | `blackbox-tls` 探测反映新证书，规则进入 pending（`activeAt 2026-12-23T02:53:28Z`） | — |
| 11:03:30 | 持续 10 分钟后 `TLSCertExpiringSoon` 进入 firing | 钉钉约 20s 后送达 |
| 约 11:04 | 钉钉群收到 `AI_EDU 告警 [firing] 共 1 条`：`TLSCertExpiringSoon｜级别 warning｜实例 nginx:443｜说明 HTTPS 证书将在 14 天内过期｜处置 docs/runbook.md#4-证书过期` | 见 `02-dingtalk-tls-firing-resolved.png` |
| 11:07:09 | 恢复原证书（`2026-12-17 → 2027-12-17`）并重载 Nginx、Prometheus | 校验 `healthz {"status":"ok"}`、探测全部 up |
| 11:07:14 | Prometheus 中告警解除 | — |
| 约 11:08 | 钉钉群收到 `AI_EDU 告警 [resolved] 共 1 条` | 见 `02-dingtalk-tls-firing-resolved.png` |
| 11:09:07 | 演练报告生成 | `reports/generated/drill-disk-tls-20261223T105318.json` |

## 演练中发现并修复的问题（`deploy/compose/prometheus/prometheus.yml`）

1. **`blackbox-tls` 探测目标写法错误**：原目标 `https://nginx:443`，而 blackbox TCP 探测器要求 `host:port`（不带 scheme），导致 `probe_success{job="blackbox-tls"}=0`、从未产出 `probe_ssl_earliest_cert_expiry`，`TLSCertExpiringSoon` 规则永远无法触发。改为 `nginx:443` 并热加载后：`probe_success=1`、证书指标正常上报（当前值对应 2027-12-17）。
2. **HTTP 探活目标在 RBAC 后返回 401**：排查时发现 `HttpProbeFailed`（critical）自 09:49 起持续 firing——探测目标 `/api/v1/exams/midterm-2026/questions` 启用角色权限后需登录（401）。改为匿名可访问的 `https://nginx/ai-edu/readyz`（经 Nginx→AI_EDU→数据库就绪检查，200）。修复后 4 个探测目标（3×blackbox-http + 1×blackbox-tls）全部 `probe_success=1`，告警列表清空。

## 证据文件

- `01-dingtalk-disk-firing-resolved.png`：钉钉机器人 `AI_EDU告警` 收到的 `DiskSpaceLow` firing 与 resolved 消息
- `02-dingtalk-tls-firing-resolved.png`：钉钉机器人收到的 `TLSCertExpiringSoon` firing 与 resolved 消息
- `reports/generated/drill-disk-tls-20261223T102906.json` / `.log`：磁盘场景时间线、诊断输出（`df`/`docker system df`/`du`/证书有效期/抓取目标）
- `reports/generated/drill-disk-tls-20261223T105318.json` / `.log`：证书场景时间线与诊断输出

## 局限与结论

- 磁盘场景为阈值注入，**未实测**磁盘写满后 PostgreSQL 写失败、容器日志无法写入等次生影响，也未实际执行 Runbook §2.2 清理步骤；验证范围是「规则评估 → Alertmanager 分组推送 → 钉钉送达 → 恢复 → resolved」全链路与 §2.1 定位命令。
- 证书场景使用自签证书，生产换校内 CA / 正式证书后按 Runbook §4.2 方式 A 复核即可。
- **结论**：两场景均在规则 `for` 时长后由 Prometheus 判 firing、钉钉实际送达；恢复后告警解除并收到 resolved 通知，与 `docs/runbook.md` §2、§4 处置路径一致。至此 Runbook 要求的四类场景（服务宕机、磁盘写满、数据库损坏恢复、证书过期）均已有演练记录。
