# Grafana 监控大盘截图（2026-12-23）

两张截图均通过 Nginx `/monitor/` HTTPS 访问，管理员 `admin` 登录，无头 Chrome 1600 宽视口截取。

## 1. 平台总览（`ai-edu-overview`）

- 文件：`grafana-ai-edu-overview-20261223.png`（193,285 B）
- 时间范围：近 7 天（`from=now-7d&to=now`），1600×1100 视口
- 可见内容：服务可用率 99.87%、在库事件数 2、HTTP 请求速率与 5xx、接口延迟 P50/P95/P99、自动测评结论分布、Webhook 投递处理结果、主机 CPU/内存/磁盘可用率、容器日志（Loki）。
- 说明：近 24 小时无测评/考试提交时「考试提交接口 P95」「测评未判定占比」面板显示 No data，属正常。

## 2. 容器资源监控（`ai-edu-containers`，cAdvisor）

- 文件：`grafana-ai-edu-containers-20261223.png`（145,864 B）
- 时间范围：近 15 分钟（`from=now-15m&to=now`），1600×1280 视口
- 可见内容：运行中容器数 15、AI_EDU 容器 CPU 0.009 核、内存 44.0 MiB、已运行 9.66 小时；各容器 CPU 使用、内存工作集、网络吞吐（接收/发送）、磁盘读写（读/写）曲线，覆盖 ai-edu / gitea / gitea-runner / postgres / nginx / prometheus / alertmanager / grafana / loki / promtail / optics-vlab / blackbox / node-exporter / cadvisor 等容器。
- 说明：截图时 cAdvisor 刚重启约 2 分钟，曲线只在最右侧有数据，属正常。

## 3. 本轮使 cAdvisor 生效的改动

1. 重建容器使端口回环与 Prometheus 新配置（含 `cadvisor` job）生效：`docker compose -f deploy/compose/docker-compose.yml up -d --force-recreate gitea prometheus alertmanager grafana cadvisor`。
2. cAdvisor 初始只暴露根 cgroup（`id="/"`）。排查日志：`client version 1.41 is too old. Minimum supported API version is 1.44` —— 宿主机 Docker 较新，v0.49.1 内置 Docker 客户端过旧。
3. 将 cAdvisor 升级为 `ghcr.m.daocloud.io/google/cadvisor:v0.61.1`（`gcr.io` 仓库最新只到 v0.55.1；DaoCloud 的 ghcr 镜像源已验证可用），并补充 `privileged: true`、`/var/run` 读写、`/sys/fs/cgroup:ro` 挂载与 `--docker=unix:///var/run/docker.sock`。
4. 重建后 `up{job="cadvisor"}` 为 1，`container_last_seen` 发现 15 个容器；Prometheus 9 个抓取目标全部 up。
5. 重建 grafana 后 Nginx 仍缓存旧容器 IP，`/monitor/` 一度 404（被转发到 Gitea）；执行 `docker compose -f deploy/compose/docker-compose.yml restart nginx` 后恢复。
