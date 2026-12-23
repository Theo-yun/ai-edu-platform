# 等保二级技术自查清单（对照 GB/T 22239-2019）

> 适用对象：AI_EDU 教学智能体平台、optics-vlab 虚拟仿真实验、Gitea 代码托管。
> 说明：本清单为**技术类**自查材料，结论分「符合 / 部分符合 / 不符合 / 待现场核验」。
> 标注「仓库证据」的条目已有配置实现；标注「待核验」的条目需在虚拟机/校内服务器上线后现场截图或命令输出补证。

## 一、安全物理环境（机房与物理访问，由学校机房保障）

| 序号 | 控制点 | 要求 | 结论 | 证据 / 说明 |
| --- | --- | --- | --- | --- |
| 1.1 | 物理位置选择 | 机房应防震、防风、防雨、防火、防盗、防雷击 | 待核验 | 由学校数据中心提供，向机房管理方索取证明 |
| 1.2 | 电力供应 | 提供短期备用电力供应 | 待核验 | 机房 UPS 证明 |
| 1.3 | 设备标签与介质管理 | 设备标识清晰，介质有管理 | 待核验 | 机房巡检记录 |

## 二、安全通信网络

| 序号 | 控制点 | 要求 | 结论 | 证据 / 整改 |
| --- | --- | --- | --- | --- |
| 2.1 | 网络架构 | 划分不同网络区域并按需分配地址 | 符合（实测） | Compose 已划分 `backend` / `edge` 网络；k3s Namespace（Pod Security restricted）+ `deploy/k3s/manifests/networkpolicy.yaml`（默认拒绝入站，仅放行命名空间内 Pod 与 kube-system Ingress 控制器）；WSL 实测已部署 3 条 NetworkPolicy（证据摘要 `[OK] R7`，`reports/security-evidence/*/09-k3s-networkpolicy.txt`），`optics-vlab` 与 `gitea`（rootless）在 k3s 中 Running |
| 2.2 | 通信传输完整性 | 采用校验技术保证通信过程中数据完整性 | 符合（仓库证据） | 全站 HTTPS/TLS 1.2+（`deploy/compose/nginx/ai-edu.conf`）；Webhook HMAC-SHA256 验签（`packages/adapters/gitea.py::verify_signature`）；备份文件 sha256 校验 |
| 2.3 | 通信传输保密性 | 采用密码技术保证通信过程中数据保密性 | 符合（同宿主隔离，已整改） | 对外全站 HTTPS/TLS 1.2+；单机部署下 PostgreSQL 仅绑定 `127.0.0.1:5432`，Gitea 3000/SSH、Prometheus 9090、Alertmanager 9093、Grafana 3001 均收紧为 `127.0.0.1` 回环（2026-12-23 修改 `deploy/compose/docker-compose.yml`，需 `docker compose up -d` 重建生效）；容器间仅通过本机 Docker bridge 通信，不跨主机；配合 ufw 默认拒绝入站（R1）、Nginx 唯一 443 入口、k3s NetworkPolicy（R7）；多机部署前启用内网 TLS 方案见 `reports/security-evidence/R2-intranet-isolation.md` |

## 三、安全区域边界

| 序号 | 控制点 | 要求 | 结论 | 证据 / 整改 |
| --- | --- | --- | --- | --- |
| 3.1 | 边界防护 | 保证跨越边界的访问可控 | 符合（实测） | Nginx 为唯一对外入口，`/metrics` 对外 403；Prometheus/Alertmanager/Grafana 管理端口仅内网；主机 `ufw` 已启用（默认拒绝入站、仅放行 22/80/443），证据摘要 `[OK] R1`（`01-firewall.txt`、`02-listen-ports.txt`） |
| 3.2 | 访问控制 | 在边界设置访问控制规则，默认拒绝 | 符合（实测） | Nginx 仅代理必要路径；宿主机已启用 `ufw`：`default deny incoming`、`default allow outgoing`，仅放行 `22/tcp`、`80/tcp`、`443/tcp`，`scripts/collect_security_evidence.sh` 采集 `ufw status verbose` 为 active（`[OK] R1`） |
| 3.3 | 入侵防范 | 在边界检测、防止来自外部网络的攻击 | 部分符合 | Nginx 限流 `limit_req`（webhook 10r/s、api 50r/s、在线考试 `/api/v1/exams/` 200r/s burst 400）、关闭 `server_tokens`、请求体上限 50m；整改：补充 fail2ban 或 WAF 规则并做一次扫描/攻击测试记录 |
| 3.4 | 恶意代码防范 | 在边界处防范恶意代码 | 部分符合 | 自动测评沙箱 `--network none`、只读挂载、非 root、cap-drop ALL，阻断作业代码外联与提权（`packages/grader/runner.py`）；整改：CI Runner 与生产宿主分离部署 |
| 3.5 | 安全审计 | 对边界网络行为进行审计 | 部分符合 | Nginx access/error 日志经 Promtail 进入 Loki；整改：确认 Nginx 日志格式包含源 IP、状态码、UA 并设置保留期 |

## 四、安全计算环境（重点）

### 4.1 身份鉴别

| 序号 | 控制点 | 要求 | 结论 | 证据 / 整改 |
| --- | --- | --- | --- | --- |
| 4.1.1 | 身份标识唯一 | 对登录用户进行唯一标识，鉴别信息复杂度并定期更换 | 部分符合 | AI_EDU 门户已实现 RBAC（`packages/ai_edu/auth.py`）：口令 PBKDF2-HMAC-SHA256（随机盐 24 万次迭代）、长度 ≥10 位且四类字符占三类、系统不开放自助注册、管理员重置口令；Gitea 关闭自助注册（`DISABLE_REGISTRATION=true`，登录页无注册入口，账号由管理员后台创建，共 6 个账号、`gitadmin` 为管理员）；Grafana 关闭注册（`GF_USERS_ALLOW_SIGN_UP=false`，仅 `admin` 账号）；截图归档 `reports/security-evidence/R3-{gitea-login,gitea-admin-users,grafana-users}.png`；整改：管理员口令按周期更换并避免复用，测评时提供口令复杂度/更换记录说明 |
| 4.1.2 | 登录失败处理 | 启用登录失败处理，结束会话、限制非法登录次数 | 部分符合 | AI_EDU 门户连续失败 5 次锁定 600 秒（`AI_EDU_LOGIN_MAX_FAILURES` / `AI_EDU_LOGIN_LOCK_SECONDS`，返回 429+`Retry-After`；不存在的用户名不计数以防枚举/恶意锁定；实测前 5 次 401、第 6 次 `HTTP/2 429` + `retry-after: 600`，截图 `reports/security-evidence/R3-portal-lockout-429.png`）；会话默认 8 小时到期，登出即吊销；Grafana 默认启用登录暴力破解防护；Gitea 无内置失败锁定，以关闭公开注册 + 管理员后台建号 + 强口令控制（如实说明），整改：可选在 Nginx/fail2ban 层为 Gitea 登录补充失败限速 |
| 4.1.3 | 远程管理防窃听 | 远程管理时防止鉴别信息被窃听 | 符合（仓库证据） | 运维通过 SSH + HTTPS 管理，Nginx 强制 TLS；禁用 Telnet |

### 4.2 访问控制

| 序号 | 控制点 | 要求 | 结论 | 证据 / 整改 |
| --- | --- | --- | --- | --- |
| 4.2.1 | 账户权限分配 | 按最小权限原则分配账户权限 | 符合（仓库证据） | 容器非 root（UID 10001/10002/10003）、`read_only` 根文件系统、`cap_drop: ALL`、`no-new-privileges`；k3s `restricted` Pod Security；测试沙箱 `--user 65534:65534`、只读工作目录；Gitea 组织按角色授权 |
| 4.2.2 | 默认账户与口令 | 重命名/删除默认账户，修改默认口令 | 部分符合 | 模板 `.env.example` 全部为 `change-me` 占位并强制修改；整改：上线检查表核对无默认口令、Grafana admin 密码已修改 |
| 4.2.3 | 访问控制粒度 | 授予管理用户所需最小权限，分离重要账户 | 部分符合 | Gitea 管理员与普通教师账号分离；整改：数据库超级用户仅用于运维，应用连接使用 `ai_edu` 普通用户且仅授权本库 |

### 4.3 安全审计

| 序号 | 控制点 | 要求 | 结论 | 证据 / 整改 |
| --- | --- | --- | --- | --- |
| 4.3.1 | 审计覆盖 | 启用安全审计功能，覆盖每个用户 | 部分符合 | AI_EDU 门户 `audit_log` 记录登录成功/失败、登出、改密、用户增删改、重置口令、测评写入、考试提交与审计查询（含操作者、角色、IP、结果）；事件流只追加（幂等键 + `ingested_at`），`identity_skips` 留痕，HTTP 请求按 method/path/status 计数；Gitea 保留操作日志；整改：Grafana/Loki 仅管理员可读，Nginx 访问日志集中收集 |
| 4.3.2 | 审计记录保护 | 审计记录避免未预期的删除、修改或覆盖 | 部分符合 | `audit_log` 应用层只 INSERT，数据库层再以触发器拦截 UPDATE/DELETE（SQLite `audit_log_no_update/no_delete`、PostgreSQL `audit_log_no_update_delete/no_truncate`，见 `packages/ai_edu/db.py`，单测 `test_audit_log_append_only_triggers`）；Loki 仅追加日志、日志卷只读挂载；整改：回收应用账号多余权限、备份保留 ≥6 个月 |

### 4.4 入侵防范

| 序号 | 控制点 | 要求 | 结论 | 证据 / 整改 |
| --- | --- | --- | --- | --- |
| 4.4.1 | 最小安装 | 遵循最小安装原则，仅安装需要的组件和应用程序 | 符合（仓库证据） | 镜像基于 `python:3.12-slim` / `alpine`，应用零第三方依赖核心，运行镜像无编译工具链 |
| 4.4.2 | 漏洞修补 | 关闭不需要的系统服务、默认共享和高危端口，及时修补漏洞 | 部分符合 | 对外仅 80/443/SSH（Gitea SSH 端口可改）；`trivy` 已完成两轮扫描（2026-12-23，`ai-edu/platform:1.0.0`，Debian 13.8）：首轮 **HIGH 64 / CRITICAL 0**（21 个去重 CVE），更新 `python:3.12-slim` 并固定 digest 后复扫 **HIGH 53 / CRITICAL 0**（16 个去重 CVE），已消除 5 个 `fixed` 项；剩余 16 个全部为 `affected/fix_deferred`（上游 Debian 13 尚未发布修复），应用层 Python 依赖无 HIGH/CRITICAL；容器非 root/只读/cap-drop 降低可利用性；整改：按月复扫跟踪上游修复，记录见 `reports/security-evidence/r4-trivy/` |
| 4.4.3 | 入侵行为检测 | 检测到攻击行为时记录并告警 | 符合（实测） | Prometheus 规则含 `WebhookSignatureFailures`、5xx、服务宕机、容器异常、磁盘、备份、证书等告警；Alertmanager → `alert-relay` → 钉钉机器人实推演练通过：停 `optics-vlab` 后收到 `ServiceDown [firing]`，恢复后收到 `[resolved]`（留档 `reports/security-evidence/drill-service-down-20261222/`）；2026-12-23 补充磁盘写满（阈值注入）与证书过期（3 天自签证书）两场景实推，`DiskSpaceLow`、`TLSCertExpiringSoon` 均 firing/resolved 并截图（`reports/security-evidence/drill-disk-tls-20261223/`）；主机登录失败告警可在后续接入 fail2ban exporter 增强 |
| 4.4.4 | 数据有效性校验 | 对重要程序或文件进行完整性检测 | 部分符合 | 三个业务 Dockerfile 的基础镜像已固定 digest（`python:3.12-slim@sha256:d34834…e7eb70c14`，2026-12-23 更新后）；镜像标签固定版本；备份 sha256；`05-image-digests.txt` 记录了全部本地镜像的 `RepoDigests` 与应用镜像 ID；`r4-trivy/` 留存首轮与基础镜像更新后的复扫记录（HIGH 64→53 / CRITICAL 0）；整改：应用镜像推送仓库后统一按 `@sha256:` 引用，发布前执行 trivy 扫描 |

### 4.5 数据备份恢复

| 序号 | 控制点 | 要求 | 结论 | 证据 / 整改 |
| --- | --- | --- | --- | --- |
| 4.5.1 | 数据备份 | 提供重要数据的本地数据备份与恢复功能 | 符合（实测） | `deploy/backup/backup.sh`（`pg_dump -Fc` + sha256 + `pg_restore --list` 校验 + 可选 `age` 加密）、`restore.sh`、`drill.sh`；已安装 systemd timer `ai-edu-backup.timer`（每日 02:15，Persistent），首次手动执行 `status=0/SUCCESS` 生成 `ai_edu_20261222T150433Z.dump`（1,180,764 B）与 `.sha256`；累计 3 次恢复演练（RTO 7s/7s/9s，历史证据为明文兼容路径）；`age` 路径已通过 `make backup-scripts-test`，真实试点仍需用真实私钥完成一次加密归档演练 |
| 4.5.2 | 异地备份 | 利用通信网络将重要数据实时或定时传输到其他安全区域 | 符合（实测） | `backup.sh` 通过 `rclone copy` 将备份与 `.sha256` 复制到 OneDrive 同步目录（远端 `ai-edu-onedrive:/mnt/c/Users/闫雲箫/OneDrive/ai-edu-offsite`），由 timer 每日自动执行；已从 OneDrive 异地副本取回校验 sha256 一致并完成恢复演练：`rows_match=true`（events 37/37、signals 18/18、identities 5/5）、`replay_consistent=true`、RTO **9s**、RPO **87s**，报告 `reports/generated/restore-drill-20261222150551.json` |
| 4.5.3 | 剩余信息保护 | 保证鉴别信息与敏感数据所在存储空间被释放前完全清除 | 部分符合 | 容器临时层销毁；整改：备份介质退役前擦除流程文档化 |

### 4.6 可信验证

| 序号 | 控制点 | 要求 | 结论 | 证据 / 整改 |
| --- | --- | --- | --- | --- |
| 4.6.1 | 可信验证 | 基于可信根对通信设备的系统引导程序、系统程序等进行可信验证 | 暂不符合（依赖机房，已书面说明） | WSL2 演示环境不暴露 vTPM/TPM，无法做基于可信根的度量启动；已提交 `reports/security-evidence/R8-trust-computing.md`：列出镜像 digest 固定/trivy 扫描、非 root+只读+cap-drop、restricted Pod Security、审计只追加、监控告警等补偿措施，并明确上线环境需由学校机房启用 UEFI Secure Boot + vTPM/可信启动后复核；当前单机演示无真实个人数据，风险接受理由已记录 |

## 五、安全管理中心

| 序号 | 控制点 | 要求 | 结论 | 证据 / 整改 |
| --- | --- | --- | --- | --- |
| 5.1 | 系统管理 | 对系统管理员进行身份鉴别，仅允许其通过特定管理终端管理 | 部分符合 | 运维仅通过 SSH 密钥 + 内网访问 Prometheus/Alertmanager；整改：堡垒机或 SSH 白名单，禁用密码登录 |
| 5.2 | 审计管理 | 对审计管理员进行身份鉴别，仅允许其进行审计操作 | 部分符合 | 日志存储与业务账号权限分离（只读挂载、独立 Loki 卷）；整改：明确审计管理员账号与操作流程 |
| 5.3 | 集中管控 | 划分管理区域，对安全设备与组件进行集中管控 | 符合（实测） | Prometheus + Alertmanager + Grafana + Loki 集中监控；`alert-relay` 对接钉钉自定义机器人（`ALERT_MODE=dingtalk`），完成「停服 → firing → 恢复 → resolved」真实推送与处置闭环留档（`reports/security-evidence/drill-service-down-20261222/`）；后续补充日志留存周期书面说明 |

## 六、整改台账（按优先级）

| 编号 | 整改项 | 对应条目 | 优先级 | 计划完成 | 状态 |
| --- | --- | --- | --- | --- | --- |
| R1 | 主机防火墙默认拒绝入站，仅放行 80/443 与 SSH 白名单 | 3.2、5.1 | 高 | 上线前 | 已整改（WSL 实测 `ufw` active，default deny incoming，放行 22/80/443；完整 `Status: active` 与 `iptables -P INPUT DROP` 证据见 `reports/security-evidence/20261222T150148Z/01-firewall.txt`；后续采集以 `ufw.conf ENABLED=yes` + systemd enabled 判定 `[OK] R1`） |
| R2 | 内网 PostgreSQL/Gitea 连接启用 TLS 或同宿主隔离 | 2.3 | 中 | 上线前 | 已整改（同宿主隔离 + 管理端口仅回环：`deploy/compose/docker-compose.yml` 中 Postgres/Gitea/Prometheus/Alertmanager/Grafana 绑定 `127.0.0.1`，Docker bridge 内不跨主机；书面说明与多机 TLS 方案 `reports/security-evidence/R2-intranet-isolation.md`；2026-12-23 10:0x 已在 WSL 重建并 `ss -lntp` 复核 3000/2222/9090/9093/3001 仅监听 `127.0.0.1`） |
| R3 | Grafana/Gitea/DB 管理员强口令与登录失败锁定配置截图 | 4.1.1、4.1.2 | 高 | 上线前 | 已整改（2026-12-23 归档 4 张截图：`R3-gitea-login.png` 无注册入口、`R3-gitea-admin-users.png` 6 个账号/`gitadmin` 管理员、`R3-grafana-users.png` 仅 admin 且关闭注册、`R3-portal-lockout-429.png` 门户 5 次 401 后第 6 次 429+`Retry-After: 600`；不存在的用户名不计数；Gitea 无内置失败锁定，以关闭注册+强口令控制，如实记录） |
| R4 | 镜像 `trivy` 月度扫描记录，镜像引用固定 digest | 4.4.2、4.4.4 | 中 | 第 12 周 | 已整改（2026-12-23 完成两轮 `trivy` 扫描：首轮 `ai-edu/platform:1.0.0` HIGH **64** / CRITICAL **0**（21 CVE）→ 更新 `python:3.12-slim` 并固定 digest 后复扫 HIGH **53** / CRITICAL **0**（16 CVE，消除 5 个 `fixed` 项，剩余全部 `affected/fix_deferred`）；三个 Dockerfile 基础镜像已固定 digest；记录 `reports/security-evidence/r4-trivy/`；按月复扫其他业务镜像与上游修复，应用镜像推仓库后改为 `@sha256:` 引用） |
| R5 | 异地备份真实目标配置 + 一次异地恢复验证 | 4.5.2 | 高 | 第 10 周 | 已整改（systemd timer 每日 02:15 + rclone/OneDrive 异地；异地副本 sha256 一致并恢复演练通过：RTO 9s、RPO 87s、rows_match/replay_consistent=true，`restore-drill-20261222150551.json`） |
| R6 | 审计日志只追加保护（权限/触发器）与保留期 ≥6 个月 | 4.3.2 | 中 | 第 12 周 | 已整改（SQLite/PostgreSQL 触发器 + 单测通过，WSL PostgreSQL 实测 `[OK] R6`；保留期随备份策略设置） |
| R7 | 补充 NetworkPolicy 与边界入侵检测/告警 | 2.1、3.3、4.4.3 | 中 | 第 13 周 | 已整改（k3s 3 条 NetworkPolicy `[OK] R7`、`optics-vlab`/`gitea` Running；cAdvisor 容器监控 + 告警规则；钉钉实推 firing/resolved 截图 `drill-service-down-20261222/`，2026-12-23 补磁盘 `DiskSpaceLow`、证书 `TLSCertExpiringSoon` 实推 `drill-disk-tls-20261223/`；同时修复 blackbox-tls 目标写法与 HTTP 探活 401 问题） |
| R8 | 可信计算环境说明（依赖机房） | 4.6.1 | 低 | 答辩前 | 已说明（`reports/security-evidence/R8-trust-computing.md`：WSL2 无 vTPM/可信根，暂不符合；列明补偿措施、上线环境 Secure Boot/vTPM 整改要求与风险接受理由，由学校机房/虚拟化平台复核） |

> **2026-12-23 进展**：R1–R8 已全部闭环或书面说明（R1/R3/R4/R5/R6/R7 已整改；R2 已按同宿主隔离整改并附多机 TLS 方案；R8 已书面说明并给出机房整改要求与风险接受理由）。待上线环境复核项：机房提供 Secure Boot/vTPM 后复核 R8（管理端口仅回环已在 WSL 重建后 `ss -lntp` 复核）。

> 使用方法：上线后在 WSL/部署机执行 `bash scripts/collect_security_evidence.sh`（可加 `--trivy`）自动采集命令输出到 `reports/security-evidence/<时间>/`（说明见该目录 `README.md`），再按 `summary.txt` 的 `[OK]/[MISSING]` 逐条补齐截图与整改，结论由「待核验/待整改」更新为「符合」并保留原始输出；外部依赖项（机房物理环境、可信计算 R8）如实写说明。
