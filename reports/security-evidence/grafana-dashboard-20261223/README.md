# Grafana 监控大盘截图（2026-12-23）

- 文件：`grafana-ai-edu-overview-20261223.png`
- 来源：`https://localhost/monitor/d/ai-edu-overview/...`（通过 Nginx `/monitor/` HTTPS 访问，管理员 `admin` 登录）
- 时间范围：近 7 天（`from=now-7d&to=now`），1600×1100 视口
- 可见内容：服务可用率 99.87%、在库事件数 2、HTTP 请求速率与 5xx、接口延迟 P50/P95/P99、自动测评结论分布、Webhook 投递处理结果、主机 CPU/内存/磁盘可用率、容器日志（Loki）。
- 说明：近 24 小时无测评/考试提交时「考试提交接口 P95」「测评未判定占比」面板显示 No data，属正常；容器资源大盘（`ai-edu-containers`）依赖 cAdvisor 指标，当前运行的 Prometheus 容器仍为旧配置（未加载 `cadvisor` job），需在 WSL 执行 `docker compose -f deploy/compose/docker-compose.yml up -d --force-recreate prometheus cadvisor` 后再截图补档。
