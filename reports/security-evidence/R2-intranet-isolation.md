# R2 内网通信传输与同宿主隔离说明

> 对应控制点：GB/T 22239-2019 第二级「2.3 通信传输—通信传输保密性」；整改台账 R2。
> 编写日期：2026-12-23；适用范围：WSL2 单机 Docker Compose 演示/试点环境（`deploy/compose/docker-compose.yml`）与 k3s 演练环境（`deploy/k3s/`）。

## 1. 控制要求与现状

任务书/等保二级要求「采用密码技术保证通信过程中数据的保密性」。当前系统对外通信已全部走 HTTPS，但内网 PostgreSQL、Gitea、AI_EDU 等服务之间在 Docker 桥接网络内仍为明文 HTTP/PostgreSQL 协议，需要说明整改方式。

本次按「**同一宿主 + 网络命名空间隔离 + 管理端口仅回环**」完成整改，并保留多机部署时启用内网 TLS 的方案。

## 2. 当前部署拓扑（单宿主）

- 只有 `nginx` 对外发布端口：`80/tcp`、`443/tcp`；80 强制 301 跳转 HTTPS，TLS 1.2+（`deploy/compose/nginx/ai-edu.conf`）。
- 宿主机 `ufw` 默认拒绝入站（`default deny incoming`），仅放行 `22/80/443`（见历史证据包 `20261222T150148Z/01-firewall.txt`，采集摘要 `[OK] R1`）。
- 数据库 `postgres` 仅绑定宿主机回环：`127.0.0.1:5432:5432`，不监听外部网卡。
- 演示与运维组件端口已收紧为回环绑定（2026-12-23 修改；同日在 WSL 执行 `docker compose -f deploy/compose/docker-compose.yml up -d --force-recreate gitea prometheus alertmanager grafana cadvisor` 重建，`ss -lntp` 复核 9093/9090/2222/3001/3000 均只监听 `127.0.0.1`）：
  - `gitea`：`127.0.0.1:3000:3000`、`127.0.0.1:${GITEA_SSH_PORT}:22`
  - `prometheus`：`127.0.0.1:9090:9090`
  - `alertmanager`：`127.0.0.1:9093:9093`
  - `grafana`：`127.0.0.1:3001:3000`（对外仍统一经 Nginx `/monitor/` HTTPS 访问）
- 容器间通过 Docker bridge 网络 `backend` 通信（`gitea`、`ai-edu`、`optics-vlab`、`prometheus`、`loki` 等），流量不离开本机内核网络栈；`nginx` 通过 `edge`/`backend` 访问后端。`ai-edu`、`optics-vlab`、`postgres`、`loki` 等未向宿主机发布端口。

## 3. 隔离与访问控制措施

1. **同宿主隔离**：PostgreSQL 不对外发布端口；Gitea/Prometheus/Alertmanager/Grafana 仅监听 `127.0.0.1`，即使 `ufw` 规则误改，也无法从校园网/局域网直接连接。
2. **唯一入口**：所有用户流量经 Nginx 反向代理，对外只暴露 443（及跳转用 80）；`/metrics` 对外返回 403。
3. **容器最小权限**：AI_EDU、optics-vlab、alert-relay 等容器非 root、`read_only`、`cap_drop: ALL`、`no-new-privileges`；PostgreSQL 仅应用用户可连接本库。
4. **k3s 侧网络策略**：`deploy/k3s/manifests/networkpolicy.yaml` 实施 default-deny-ingress、命名空间内互访与 `kube-system` Ingress 白名单，共 3 条 NetworkPolicy（证据包 `09-k3s-networkpolicy.txt`，`[OK] R7`）；Pod Security 为 `restricted`。
5. **风险边界**：Docker 桥接网络内明文仅可在本机 root、宿主机抓包或挂载 `docker.sock` 的特权组件（`gitea-runner`、`promtail`）视角可见；当前为单机演示/试点环境，宿主由学校机房/开发者本机控制，无跨主机内网链路，风险可接受。

## 4. 多机/生产部署前的内网 TLS 方案（预留）

若后续 AI_EDU、PostgreSQL、Gitea 分机部署，上线前需完成：

- **PostgreSQL TLS**：生成内部 CA/SAN 证书，`postgresql.conf` 开启 `ssl = on`、`ssl_cert_file`/`ssl_key_file`，`pg_hba.conf` 对应用网段使用 `hostssl`；`AI_EDU_DB_URL` 增加 `?sslmode=require`（或 `verify-full` + 挂载 CA）。验收：`openssl s_client -starttls postgres -connect <db>:5432` 返回证书链，`SHOW ssl;` 为 `on`。
- **Gitea/内部 HTTP**：Nginx 或 Gitea 前置 TLS 终止，Runner 与 Webhook 使用 HTTPS 地址；内部签名证书加入信任链。
- **服务网格/网络策略**：k3s/生产 K8s 保留 default-deny NetworkPolicy，仅允许必要服务端口（当前清单已做）。
- **证书生命周期**：内部证书有效期 ≤ 1 年，纳入 `scripts/check-certs.sh` 与 `TLSCertExpiringSoon` 告警（当前已覆盖对外 Nginx 证书）。

## 5. 证据清单

| 证据 | 位置 |
| --- | --- |
| Compose 端口/网络定义（回环绑定） | `deploy/compose/docker-compose.yml`（postgres/gitea/prometheus/alertmanager/grafana/nginx） |
| Nginx TLS 与 HTTPS 跳转配置 | `deploy/compose/nginx/ai-edu.conf` |
| ufw 状态与监听端口 | `reports/security-evidence/20261222T150148Z/01-firewall.txt`、`02-listen-ports.txt` |
| k3s NetworkPolicy 清单与采集输出 | `deploy/k3s/manifests/networkpolicy.yaml`、`reports/security-evidence/20261222T161604Z/09-k3s-networkpolicy.txt` |
| 容器安全基线 | `docs/security-baseline.md` 4.2.1、`deploy/Dockerfile.*`、Helm `values.yaml` |

## 6. 结论

当前单机部署采用「同宿主 Docker 桥接隔离 + 管理端口仅回环 + ufw 默认拒绝入站 + 唯一 HTTPS 入口 + k3s NetworkPolicy」组合措施，符合二级要求中「同宿主/网络隔离」的替代实现口径；**残余风险**为桥接网络内明文，已在单宿主可控范围内接受，并已给出多机部署前启用内网 TLS 的明确方案与验收步骤。状态：**已整改（同宿主隔离）；多机部署前按 §4 启用内网 TLS**。
