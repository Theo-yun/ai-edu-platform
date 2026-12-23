# 容量规划与压测

> 本文档先给出**初始假设与压测方法**，实测数据在虚拟机执行压测后填入「实测」栏。
> 未实测的数字一律标注「待实测」，禁止估算后当作实测结论。

## 1. 业务模型

| 场景 | 规模 | 特征 |
| --- | --- | --- |
| 在线考试 | 200 人并发作答 | 读题为主（GET 题目），提交为写（POST 答卷），提交峰值集中在开考后 5 分钟与交卷前 10 分钟 |
| 自动测评 | 全班 50+ 仓库每次 push 触发 | 短时 CPU 密集（容器沙箱、2 次重复运行） |
| 信号采集 | Webhook 事件 | 低 QPS，要求低延迟（≤1 分钟）与幂等 |
| 虚拟仿真实验 optics-vlab | 长期在线 | 等保二级要求可用性；CPU/内存常驻 |

## 2. 资源假设（4C8G 单机，Docker Compose 部署）

| 组件 | CPU 预留 | 内存预留 | 说明 |
| --- | --- | --- | --- |
| PostgreSQL | 0.5C | 512 MB | 共享缓冲默认值，事件表增长慢（每班学期约 10^4 行量级） |
| Gitea + Runner | 0.5C | 512 MB | CI 作业容器另计 2C/2G 上限 |
| AI_EDU ×2 副本（或 HPA 2–6） | 0.2C×2 | 256 MB×2 | 单进程 ThreadingHTTPServer，考试提交为一次 INSERT + 一次 SELECT |
| optics-vlab | 0.2C | 256 MB | 演示服务，真实虚仿实验按实际镜像调整 |
| Prometheus + Alertmanager | 0.5C | 512 MB | 30 天保留 |
| Grafana + Loki + Promtail | 0.5C | 768 MB | Loki 7 天日志保留 |
| Nginx | 0.1C | 64 MB | TLS 终止与限流 |
| 余量 | ≥1C | ≥2 GB | 留给系统与突发 |

磁盘：系统 20 GB + 镜像与容器 20 GB + PostgreSQL 20 GB + 备份 10 GB + 日志 10 GB = 80 GB 起。

## 2.1 实测环境与假设的差异（2026-12-23 补充）

- 实测环境为 WSL2（Windows 11 宿主），`nproc=32`、`free -h` 显示内存 15GiB、Swap 4GiB、根分区 1007G（可用 947G）；系统信息见 `reports/security-evidence/20261222T150148Z/00-system.txt`。
- 该环境资源高于 §2 的 4C8G 目标机型假设，且与 Windows 宿主共享 CPU/内存，因此 **P95 24.82ms、错误率 0.00% 是「资源充足环境」下的上限表现**，不能直接当作 4C8G 机型的下限；4C8G 目标机型需复测后再写入容量结论。
- 版本：k6 v2.4.0（windows/amd64，与平台同机运行，`--insecure-skip-tls-verify` 跳过自签证书）；Docker Compose 全栈（PostgreSQL 16.3-alpine、Gitea 1.22.3、Nginx 1.27-alpine、Prometheus v2.54.1、Grafana 11.2.0、Loki 3.1.1）。Docker Engine 版本以 `docker version` 现场输出为准（WSL 侧执行）。

## 3. 容量估算方法

- 单次考试提交：1 次题库查询（5 行）+ 1 次 INSERT + 1 次指标自增，无锁竞争；SQLite 单写锁是迁移 PostgreSQL 的动因之一。
- 连接数：`ThreadingHTTPServer` 每请求一个线程、每次数据库操作短连接；PostgreSQL 默认 `max_connections=100`，考试 200 并发提交需控制连接复用时间（单次操作毫秒级，实际并发连接数远低于 200）。
- 压测目标（任务书指标）：提交接口 P95 ≤ 500 ms，错误率 < 0.1%，200 VU。

## 4. 压测方法

```bash
k6 run -e BASE_URL=https://<host> -e EXAM_ID=midterm-2026 loadtest/exam.js
```

脚本场景：30s 爬坡到 50 VU → 1m 到 200 VU → 3m 保持 200 VU → 30s 回落；每次迭代随机学号提交 5 题答卷，思考 1–3s。
阈值：`p(95)<500ms`、`http_req_failed<0.001`。

## 5. 实测记录

| 日期 | 主机规格 | 部署方式 | 场景 | VU / 持续 | 提交接口 P95 (ms) | 错误率 | 吞吐 (req/s) | 结论 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-18 | WSL2 实测主机：Intel i9-14900HX，`nproc=32`（透传宿主逻辑核）、内存 15GiB + Swap 4GiB，Ubuntu 24.04.5，内核 `6.18.58.1-microsoft-standard-WSL2` | Compose 全栈（Nginx TLS → AI_EDU → PostgreSQL） | 200 VU 读题+提交（k6 v2.4.0，`BASE_URL=https://localhost`，自签证书跳过校验） | 200 / 5m（ramp 30s→50、1m→200、3m@200、30s 回落） | 46.99（仅统计到 AI_EDU 的请求；含 503 时为 17.66 avg / 46.99 p95） | **45.18%**（10623/23510，全部为 Nginx 503） | 77.74（完成迭代 23510 次） | **首轮未达标，已定位并整改，待复测** |
| 2026-12-18 | 同上（`free -h`: total 15Gi / used 2.2Gi / available 13Gi；宿主机 CPU 峰值 58.9%、内存峰值 10.8%、load1 峰值 2.53） | Compose 全栈（Nginx reload 新限流配置后） | 200 VU 读题+提交（k6 v2.4.0，`BASE_URL=https://localhost`，`EXAM_ID=midterm-2026`，5 题） | 200 / 5m（ramp 30s→50、1m→200、3m@200、30s 回落） | **24.82**（avg 17.67，med 16.36，p90 22.17，max 164.85） | **0.00%**（0/23505；AI_EDU 侧 submit 全部 201，0 个 5xx） | 77.76（完成迭代 23504 次，checks 47009/47009 通过） | **达标（全部阈值通过，k6 exit 0）** |

结果文件：`reports/generated/k6-summary-20261218.json`（首轮）、`reports/generated/k6-summary-20261218-rerun.json`（复测）；
汇总报告见 `reports/generated/loadtest-report-20261218.md`。

### 5.1 首轮压测未达标根因分析（2026-12-18）

- 现象：`http_req_failed{name:exam_submit}` = 45.18%，`check submit status 201` 通过率 54%；但 P95 仅 46.99ms，AI_EDU 侧指标
  `ai_edu_http_requests_total{path="/api/v1/exams/{exam_id}/submit",status="201"}` = 12870，与成功迭代数一致，**没有任何 500**。
- 定位：压测客户端全部来自 `127.0.0.1`，Nginx `/api/` 共用 `zone=api rate=50r/s burst=100`；200 VU、1–3s 思考时间下理论吞吐约
  100 req/s，超过单 IP 限流后被 Nginx 以 503 拒绝（并发 200 次 GET 题目复现：110×200、90×503），请求根本未到达 AI_EDU。
- 整改：Nginx 新增 `/api/v1/exams/` 独立限流区 `zone=exam rate=200r/s burst=400`（其余 `/api/` 保持 50r/s），并在
  `docs/security-baseline.md` 3.3 更新证据；已同步 `deploy/compose/nginx/ai-edu.conf`，待 reload Nginx 后复测。
- 说明：真实考试场景 200 名学生分散在教室/校园网出口，可能共享出口 IP，限流阈值必须按出口 NAT 后的聚合流量设计；这是容量规划必须覆盖的边界。

### 5.2 复测结论（2026-12-18，Nginx reload 后）

- 前置验证：并发 200 次 `GET /api/v1/exams/midterm-2026/questions`，整改前 110×200 + 90×503，整改后 **200×200、0×503**，确认新限流区生效。
- 复测（相同 k6 参数，5m02s）：三个阈值全部通过 —— `checks rate>0.999` = 100.00%（47009/47009）、
  `http_req_duration{name:exam_submit} p(95)<500` = **24.82ms**、`http_req_failed rate<0.001` = **0.00%**（0/23505），k6 退出码 0。
- 请求明细：`http_reqs` 23505（77.76 req/s），`iterations` 23504，`vus_max` 200；提交接口 avg 17.67ms / med 16.36ms / p90 22.17ms /
  p95 24.82ms / max 164.85ms；TLS 握手与 200 VU 并发下无明显长尾（>1s 请求为 0）。
- 数据库侧：压测期间 `ai_edu_exam_submissions_total{exam_id="midterm-2026"}` 由 12870 增至 36391，`/api/v1/exams/{exam_id}/submit`
  全部返回 201，无 5xx；Prometheus 主机指标（15s 步长）CPU 峰值 58.9%、内存使用率峰值 10.8%、`node_load1` 峰值 2.53，资源余量充足。
- 结论：**满足任务书「200 并发、提交接口 P95 ≤500ms、错误率 <0.1%」**。改进项：后续可在 Grafana 大盘补充 DB 连接数峰值与 P99 面板；
  真实部署建议对 `/api/v1/exams/` 额外按考场/出口 IP 维度限流，并配置 HPA 应对 k3s 多副本场景。
