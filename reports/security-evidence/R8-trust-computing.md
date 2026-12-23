# R8 可信计算环境说明（依赖机房/虚拟化平台）

> 对应控制点：GB/T 22239-2019 第二级「4.6 可信验证—4.6.1 基于可信根对通信设备的系统引导程序、系统程序、重要配置参数和应用程序等进行可信验证」；整改台账 R8。
> 编写日期：2026-12-23；适用范围：WSL2 单机演练/试点环境。

## 1. 控制要求

4.6.1 要求基于可信根对设备的系统引导程序、系统程序、重要配置参数和应用程序等进行可信验证，并在检测到其可信性受到破坏后进行报警，并将验证结果形成审计记录送至安全管理中心。

## 2. 现状与差距

- 当前部署/演练环境为 Windows 11 上的 **WSL2（Ubuntu 24.04）**，内核为微软定制内核（`6.18.58.1-microsoft-standard-WSL2`），虚拟化层不向 WSL2 暴露 vTPM/TPM 设备，也不支持对 Linux 内核、initramfs、容器镜像做基于可信根的度量启动（measured boot）。
- 学校虚拟仿真实验平台若部署在普通虚拟机/虚拟化集群上，是否提供 vTPM、UEFI Secure Boot 与可信启动由**学校机房/虚拟化平台**决定，应用侧无法自行开启。
- 因此，本项**暂不能由项目侧独立实现**，属于依赖基础设施的条款，如实记录为「不符合/依赖机房」，并给出补偿措施与上线要求。

## 3. 已采取的补偿性技术措施

| 层面 | 措施 | 证据 |
| --- | --- | --- |
| 镜像来源与完整性 | 三个业务镜像基础镜像固定 digest（`python:3.12-slim@sha256:d34834…e7eb70c14`）；镜像构建后可复现；trivy 两轮扫描 HIGH 64→53 / CRITICAL 0，记录归档 | `deploy/Dockerfile.*`、`reports/security-evidence/r4-trivy/` |
| 运行时最小权限 | 容器非 root（UID 10001/10002/10003）、`read_only` 根文件系统、`cap_drop: ALL`、`no-new-privileges`；k3s `restricted` Pod Security；测评沙箱 `--network none`、`--read-only`、非 root | `deploy/compose/docker-compose.yml`、`deploy/helm/ai-edu`、`docs/security-baseline.md` 4.2.1 |
| 配置与变更管理 | 配置全部代码化（Compose/Helm/Kustomize/CI 模板）；生产变更写入 `docs/change-log.md`（含命令、影响、回滚）；`.env`/密钥不入库 | `docs/change-log.md`、`.gitignore` |
| 审计与监测 | 门户 `audit_log` 只追加（PostgreSQL/SQLite 触发器，R6 已闭环）；Prometheus + Grafana 监控主机/容器/接口；异常告警推送钉钉（R7）；SSH 访问受 ufw 与密钥控制 | `docs/security-baseline.md` 4.3.1、R6/R7 证据 |
| 应用层完整性 | 前端静态资源由只读挂载提供；权限按角色最小化；登录失败锁定、CSRF 防护 | `frontend/`、`packages/ai_edu/auth.py`、`docs/verification.md` |

> 说明：以上措施可降低运行期被篡改的风险，但**不等价于**基于可信根的启动度量与远程证明（如 TPM PCR 度量、UEFI Secure Boot、IMA 等），论文与等保材料中应明确区分。

## 4. 上线环境要求与建议（由学校机房/虚拟化平台落实）

1. **物理机/虚拟机启用 UEFI Secure Boot**（禁用 CSM/Legacy），开启 TPM 2.0 或 vTPM，并在虚拟化平台启用「可信启动/度量启动」。
2. **Linux 主机开启可信验证**：内核启用 `CONFIG_IMA`/`CONFIG_EVM` 或采用等保合规的可信计算模块，对 `/boot`、内核模块、`/etc` 关键配置、容器运行时二进制做完整性度量；`systemd` 可信启动链（`systemd-cryptsetup`/`systemd-veritysetup`）。
3. **宿主机磁盘加密**（LUKS/自加密盘）与安全启动/TPM 绑定，防止离线篡改。
4. **启动/度量异常告警**：将 `dmesg`、IMA 度量日志、TPM 事件日志接入日志平台（Loki/集中日志），异常时通知管理员并留存记录。
5. **验证命令示例**（上线环境执行并留档）：
   ```bash
   mokutil --sb-state                 # Secure Boot enabled
   ls /sys/class/tpm/tpm0              # TPM 设备存在
   dmesg | grep -i -E 'tpm|ima|secure boot'
   cat /sys/kernel/security/tpm0/binary_bios_measurements 2>/dev/null | wc -c
   ```
6. **责任人/复核**：学校机房负责物理/虚拟化可信根；项目负责人每学期复核一次启动完整性配置并记录。

## 5. 结论与风险接受

- 结论：**暂不符合（依赖机房/基础设施）**，已按任务书与等保要求提交书面说明、补偿措施与上线整改要求。
- 风险接受理由：当前为单机演示/试点环境，不含真实学生个人信息（演示身份均为虚构，见 `docs/data-compliance.md`），未接入校园网生产业务；待部署到校内虚拟仿真平台/校内服务器时，由机房按 §4 提供可信启动与 vTPM 后复核。若届时机房无法提供，需由学校信息化部门书面确认风险接受或纳入机房整体等保测评范围。
