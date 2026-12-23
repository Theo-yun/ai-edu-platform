# R4 镜像漏洞扫描记录（trivy）

对应任务书：4.4.2 漏洞修补、4.4.4 数据有效性校验；等保整改 R4（镜像 trivy 月度扫描记录，镜像引用固定 digest）。

本目录保留两轮扫描原始输出：

| 轮次 | 时间（CST） | 原始文件 | 基础镜像 | 结果 |
| --- | --- | --- | --- | --- |
| 首轮 | 2026-12-23 00:17 | `R4-trivy-ai-edu-platform-20261223.txt` | `python:3.12-slim`（旧） | HIGH 64 / CRITICAL 0，去重 21 CVE |
| 复扫 | 2026-12-23 00:34 | `R4-trivy-ai-edu-platform-20261223-after-base-update.txt` | `python:3.12-slim@sha256:d3483490…e7eb70c14`（更新后） | **HIGH 53 / CRITICAL 0，去重 16 CVE** |

## 扫描方式

- 扫描工具：`docker.m.daocloud.io/aquasec/trivy:0.58.2`（容器方式，经 Docker socket 扫描本地镜像）
- 漏洞库：`ghcr.m.daocloud.io/aquasecurity/trivy-db:2`（DaoCloud 镜像源）
- 扫描目标：`ai-edu/platform:1.0.0`（业务主镜像，基础镜像 `python:3.12-slim`，Debian 13.8）
- 命令：

```bash
docker run --rm \
  -v /var/run/docker.sock:/var/run/docker.sock \
  docker.m.daocloud.io/aquasec/trivy:0.58.2 image \
  --severity HIGH,CRITICAL --no-progress \
  --db-repository ghcr.m.daocloud.io/aquasecurity/trivy-db \
  ai-edu/platform:1.0.0 \
  2>&1 | tee reports/security-evidence/r4-trivy/R4-trivy-ai-edu-platform-20261223.txt
```

## 首轮结果（2026-12-23 00:17 CST）

- **Total: 64（HIGH: 64，CRITICAL: 0）**；按去重 CVE 计 21 个，64 是“软件包 × CVE”命中条数（如 util-linux 的 CVE-2026-76642/78408/78409/78410 同时命中 bsdutils、libblkid1、libmount1 等多个系统包）。
- 状态分布：部分为 `fixed`（有可用修复版本，如 glibc CVE-2026-136270、openssl/libssl CVE-2026-107494/124709、zstd CVE-2026-124851、shadow CVE-2026-150246），其余为 `affected` / `fix_deferred`（上游尚未发布修复，主要涉及 util-linux、dpkg、libacl1、sqlite、ncurses、systemd、perl-base）。
- 全部命中的是基础镜像（`python:3.12-slim` / Debian 13.8）的系统包，**未发现应用层 Python 依赖漏洞**（`[python-pkg]` 检测 1 个语言包文件，未列出 HIGH/CRITICAL）。

## 复扫结果（2026-12-23 00:34 CST，基础镜像更新后）

- 更新步骤：`docker pull python:3.12-slim`（新 digest `sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`）→ `docker compose -f deploy/compose/docker-compose.yml build ai-edu`（产物 `ai-edu/platform:1.0.0`，manifest list `sha256:f0f823e1bdb737b85c2f45d8856a0c98671054cb15c1603320cace6bfbf9cf87`）→ 同命令复扫。
- **Total: 53（HIGH: 53，CRITICAL: 0）**，去重 CVE 16 个；较首轮减少 11 条命中 / 5 个 CVE（均为首轮 `fixed` 项）：
  - `CVE-2026-107494`、`CVE-2026-124709`（openssl / libssl3t64）
  - `CVE-2026-124851`（libzstd1）
  - `CVE-2026-136270`（glibc / libc6）
  - `CVE-2026-150246`（shadow / passwd）
- **剩余 16 个 CVE 全部为 `affected` 或 `fix_deferred`（上游尚未发布 Debian 13 修复），无 `fixed` 项**：util-linux 系列（CVE-2026-76642/78408/78409/78410，命中 bsdutils/libblkid1/libmount1/libsmartcols1/libuuid1/login/mount/util-linux 等）、dpkg CVE-2026-91094、libacl1 CVE-2026-54369、glibc CVE-2026-146838、ncurses CVE-2025-69720（libncursesw6/libtinfo6/ncurses-base/ncurses-bin）、sqlite 6 项（CVE-2026-119373/119374/119379/119586/154739/154740）、systemd CVE-2026-16742（libsystemd0/libudev1）、perl-base CVE-2026-9538（`fix_deferred`）。
- 应用层 Python 依赖仍无 HIGH/CRITICAL（`[python-pkg]` 未列出）。
- 基础镜像已固定 digest：`deploy/Dockerfile.ai-edu`、`deploy/Dockerfile.optics-vlab`、`deploy/Dockerfile.alert-relay` 的 `FROM` 均改为 `python:3.12-slim@sha256:d34834…e7eb70c14` 并附升级注释。

## 风险评估与处置

- 镜像以非 root（uid 10001）、只读根文件系统、`cap_drop: ALL`、`no-new-privileges` 运行；测评沙箱额外 `--network none`；剩余系统包漏洞多为本地提权/挂载辅助工具路径，在无特权、无 mount 能力的容器内不可达，风险可接受，已在文档中如实记录。
- 剩余 16 个 CVE 跟踪 Debian 13 上游修复，按月复扫（`R4-trivy-<镜像>-<YYYYMMDD>.txt`）；出现 `fixed` 项时更新基础镜像 digest 后重建复扫。
- 生产部署建议：应用镜像推送到镜像仓库后改为 `image: <repo>/ai-edu/platform@sha256:<digest>` 引用（本地构建阶段以 `1.0.0` tag 引用，镜像 ID/RepoDigests 记录在 `reports/security-evidence/<时间>/05-image-digests.txt`），每次发布前重跑本扫描命令归档到本目录。

## 后续计划

- 每月 1 日复扫业务镜像（`ai-edu/platform`、`ai-edu/optics-vlab`、`ai-edu/alert-relay`）并更新本目录记录；
- 基础镜像更新后复扫闭环 `fixed` 项。
