# 等保二级技术证据目录

本目录用于存放等保二级自查的**原始证据**（命令输出、配置截图编号、外部证明），对应 `docs/security-baseline.md` 的控制点与整改台账 R1–R8。

## 采集方式

在 WSL / 部署机仓库根目录执行：

```bash
bash scripts/collect_security_evidence.sh            # 只读采集，输出 reports/security-evidence/<UTC时间>/
bash scripts/collect_security_evidence.sh --trivy    # 同时执行 trivy 镜像漏洞扫描（需已安装 trivy）
```

脚本不打印任何口令/密钥值，产出 `00-system.txt` … `12-gitea-security-env.txt`、`summary.txt` 与 `README.md`，自动检查摘要会给出 `[OK]` / `[MISSING]`。

## 手动补充的证据（脚本无法自动采集）

| 编号 | 证据 | 采集方式 | 保存建议 |
| --- | --- | --- | --- |
| R1 | `ufw status verbose` 截图 | 宿主机执行 | 已闭环：截图 `R1-ufw-status.png`（`Status: active`、默认 deny incoming、放行 22/80/443），另有脚本输出 `01-firewall.txt` 与历史完整输出 `20261222T150148Z/01-firewall.txt` |
| R2 | 内网 TLS 或同宿主隔离说明 | 架构说明 + 配置核对 | 已闭环（2026-12-23）：`R2-intranet-isolation.md`（同宿主 Docker bridge 隔离、Postgres/Gitea/Prometheus/Alertmanager/Grafana 管理端口收紧 `127.0.0.1`、ufw + NetworkPolicy，附多机部署内网 TLS 方案；2026-12-23 已在 WSL 重建并经 `ss -lntp` 复核仅监听 `127.0.0.1`） |
| R3 | Grafana / Gitea 管理员强口令与失败锁定配置截图 | 管理后台页面 | 已闭环（2026-12-23）：`R3-gitea-login.png`（登录页无注册入口，`DISABLE_REGISTRATION=true`）、`R3-gitea-admin-users.png`（管理后台共 6 个账号，`gitadmin` 为管理员；顶部 ROOT_URL 提示因经 localhost 访问而 ROOT_URL 按部署域名配置，属正常提示）、`R3-grafana-users.png`（Users 仅 admin，关闭注册 `GF_USERS_ALLOW_SIGN_UP=false`）、`R3-portal-lockout-429.png`（门户连续 5 次 401 后第 6 次 `HTTP/2 429` + `retry-after: 600` + 中文提示） |
| R4 | trivy 月度扫描记录、镜像 digest | 脚本 `--trivy` + `05-image-digests.txt` | 已闭环（2026-12-23）：`r4-trivy/` 含首轮（HIGH 64 / CRITICAL 0，21 CVE）与基础镜像更新后复扫（HIGH 53 / CRITICAL 0，16 CVE，消除 5 个 `fixed` 项）原始输出与 `README.md`；三个 Dockerfile 基础镜像已固定 digest；按月归档 `R4-trivy-<镜像>-YYYYMMDD.txt` |
| R5 | rclone 异地副本恢复验证 | 配置远端后执行 `drill.sh` | 已闭环：`reports/generated/restore-drill-20261222150551.json` + `docs/verification.md` 第三轮实测（异地副本 sha256 一致，RTO 9s/RPO 87s） |
| R6 | 审计日志只追加触发器 | 脚本 `08-postgres-audit.txt`（`audit_log_no_update_delete`） | 已闭环，保留输出 |
| R7 | NetworkPolicy 与边界告警 | `kubectl -n ai-edu get networkpolicy` + 告警截图 | 已闭环：`09-k3s-networkpolicy.txt`（3 条） + 告警实推截图：`drill-service-down-20261222/`（ServiceDown）、`drill-disk-tls-20261223/`（DiskSpaceLow、TLSCertExpiringSoon） |
| R8 | 可信计算说明（依赖机房） | 书面说明 | 已说明（2026-12-23）：`R8-trust-computing.md`（WSL2 无 vTPM/可信根，列明补偿措施、机房 Secure Boot/vTPM 整改要求与风险接受理由） |
| 演练 | 服务宕机 / 磁盘写满 / 证书过期 / 数据库恢复 | 按 `docs/runbook.md` 逐场景演练 | 四场景均已完成：服务宕机 `drill-service-down-20261222/`；磁盘写满与证书过期 `drill-disk-tls-20261223/`（2026-12-23，`scripts/drill_disk_tls.sh`）；数据库恢复 3 次 `restore-drill-*.json` |

## 注意

- 证据目录可能包含内网 IP、邮箱、真实域名，**提交到公开仓库前先脱敏或仅保留输出摘要**；本目录不纳入自动生成的脱敏流程。
- 更新结论后同步修改 `docs/security-baseline.md` 对应控制点的「结论」列，并在整改台账把状态改为「已整改 / 已说明」。
