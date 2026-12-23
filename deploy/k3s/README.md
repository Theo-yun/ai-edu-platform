# k3s 部署说明

## 1. 安装 k3s（单控制面 + 可选多节点）

```bash
# 物理机/云主机（默认启用 traefik、servicelb、metrics-server）
curl -sfL https://get.k3s.io | sh -
mkdir -p ~/.kube && sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config && sudo chown $USER ~/.kube/config
kubectl get nodes
```

WSL2 本地演练（与 Compose 全栈共存时，80/443 已被 Nginx 占用，建议关闭 traefik/servicelb/metrics-server，并指定 `--write-kubeconfig-mode` 免去反复 sudo）：

```bash
curl -sfL https://rancher-mirror.rancher.cn/k3s/k3s-install.sh | \
  INSTALL_K3S_MIRROR=cn INSTALL_K3S_EXEC="--disable traefik --disable servicelb --disable metrics-server --write-kubeconfig-mode 0644" sh -
mkdir -p ~/.kube && cp /etc/rancher/k3s/k3s.yaml ~/.kube/config
kubectl get nodes -o wide
```

> WSL2 需在 `/etc/wsl.conf` 开启 `[boot] systemd=true`（本项目环境已开启）；若 k3s 未自动启动：`sudo systemctl status k3s`。
> 安装 Helm：`curl -fsSL https://get.helm.sh/helm-v3.16.2-linux-amd64.tar.gz | tar -xz -C /tmp && sudo mv /tmp/linux-amd64/helm /usr/local/bin/helm`。

镜像准备（单机 k3s 的 containerd 不共享 docker 镜像库，需从本机 docker 导入；`1.0.1` 用于滚动更新演练）：

k3s 内置 containerd 还需要拉取基础镜像（`rancher/mirrored-pause`、CoreDNS、flannel、local-path-provisioner），国内网络直连 Docker Hub 会超时导致 CoreDNS/local-path 一直 `ContainerCreating`、PVC 卡在 Pending。部署前先配置与 Docker 相同的镜像加速并重启 k3s：

```bash
sudo tee /etc/rancher/k3s/registries.yaml >/dev/null <<'EOF'
mirrors:
  docker.io:
    endpoint:
      - "https://docker.m.daocloud.io"
      - "https://docker.1ms.run"
      - "https://hub.rat.dev"
EOF
sudo systemctl restart k3s
sleep 15 && sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config
kubectl -n kube-system rollout status deploy/coredns deploy/local-path-provisioner --timeout=180s
```

```bash
docker tag ai-edu/platform:1.0.0 ai-edu/platform:1.0.1
docker save ai-edu/platform:1.0.0 | sudo k3s ctr images import -
docker save ai-edu/platform:1.0.1 | sudo k3s ctr images import -
docker save postgres:16.3-alpine | sudo k3s ctr images import -
# 完整数据面还需要 gitea / optics-vlab 镜像（必须预先导入，Docker Hub 无 ai-edu/optics-vlab 该仓库）：
docker pull gitea/gitea:1.22.3-rootless && docker save gitea/gitea:1.22.3-rootless | sudo k3s ctr images import -
docker save ai-edu/optics-vlab:1.0.0 | sudo k3s ctr images import -
```

## 2. 创建命名空间与凭据（凭据不落盘到仓库）

清单已拆分为 `manifests/namespace.yaml`、`postgres.yaml`、`gitea.yaml`；`secrets.example.yaml` 仅作格式示例、**不纳入 kustomization**，避免占位值覆盖真实 Secret。

```bash
kubectl apply -f deploy/k3s/manifests/namespace.yaml

kubectl -n ai-edu create secret generic ai-edu-secrets \
  --from-literal=AI_EDU_DB_URL="postgresql://ai_edu:<密码>@postgres:5432/ai_edu" \
  --from-literal=AI_EDU_WEBHOOK_SECRET="<随机密钥>" \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl -n ai-edu create secret generic postgres-credentials \
  --from-literal=POSTGRES_USER=ai_edu \
  --from-literal=POSTGRES_PASSWORD="<密码>" \
  --from-literal=POSTGRES_DB=ai_edu \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl apply -k deploy/k3s     # 创建 postgres + gitea 数据层
```

> 命名空间启用 Pod Security Admission `restricted`：postgres 以 uid/gid 70 运行（`postgres:16.3-alpine` 内置 postgres 用户），gitea 以 1000 运行，均声明 `seccompProfile: RuntimeDefault`、`runAsNonRoot`、`allowPrivilegeEscalation: false`、`drop: ["ALL"]`。
> 本地演练只需 postgres 数据层，可直接运行 `deploy/k3s/drill.sh`（自动建命名空间、Secret、postgres 并发布 ai-edu）。

## 3. 用 Helm 部署 AI_EDU 与 optics-vlab

```bash
kubectl create namespace ai-edu --dry-run=client -o yaml | kubectl apply -f -
cp deploy/helm/ai-edu/values-prod.yaml.example deploy/helm/ai-edu/values-prod.yaml

helm upgrade --install ai-edu deploy/helm/ai-edu -n ai-edu \
  -f deploy/helm/ai-edu/values-prod.yaml --wait --timeout 3m

kubectl -n ai-edu rollout status deploy/ai-edu
kubectl -n ai-edu get pods,svc,ingress,hpa,pdb
```

optics-vlab 已提供独立清单 `manifests/optics-vlab.yaml`（Deployment + Service，Pod Security restricted 合规），随 `kubectl apply -k deploy/k3s` 一并创建；先用 `docker save ai-edu/optics-vlab:1.0.0 | sudo k3s ctr images import -` 导入镜像，验证 `kubectl -n ai-edu rollout status deploy/optics-vlab` 与 `kubectl -n ai-edu port-forward svc/optics-vlab 8090:8090` 访问 `/healthz`。

## 4. 滚动更新与一键回滚演练

自动演练脚本（持续探测 `/readyz`，统计更新/回滚期间失败请求与耗时，结果写 `reports/generated/k3s-rollout-drill-<UTC>.json`）：

```bash
deploy/k3s/drill.sh
```

手动步骤：

```bash
# 滚动更新（maxUnavailable=0，就绪探针通过后才摘除旧实例）
kubectl -n ai-edu set image deploy/ai-edu ai-edu=ai-edu/platform:1.0.1
kubectl -n ai-edu rollout status deploy/ai-edu --timeout=180s

# 回滚到上一版本（目标 ≤ 5 分钟）
kubectl -n ai-edu rollout undo deploy/ai-edu
kubectl -n ai-edu rollout status deploy/ai-edu --timeout=180s

# 指定历史版本
kubectl -n ai-edu rollout history deploy/ai-edu
kubectl -n ai-edu rollout undo deploy/ai-edu --to-revision=2
```

> 说明：演练脚本关闭了 HPA（单节点 k3s 未装 metrics-server，HPA 指标不可用）并使用 NodePort 供宿主机探活；生产环境的 `values-prod.yaml` 保持 HPA/Ingress/ServiceMonitor 开启。

## 5. 使用 kustomize 管理环境差异（可选）

```bash
kubectl kustomize deploy/k3s | less
```

NetworkPolicy（`manifests/networkpolicy.yaml`，默认拒绝入站，仅放行命名空间内 Pod 与 kube-system Ingress 控制器）已纳入 kustomization；单独应用与核对：

```bash
kubectl apply -f deploy/k3s/manifests/networkpolicy.yaml
kubectl -n ai-edu get networkpolicy
```

## 6. 常用排障

```bash
kubectl -n ai-edu describe pod -l app.kubernetes.io/name=ai-edu
kubectl -n ai-edu logs deploy/ai-edu --tail=200
kubectl -n ai-edu top pods
```

- `optics-vlab` 一直 `ImagePullBackOff`：`docker save ai-edu/optics-vlab:1.0.0 | sudo k3s ctr images import -` 后 `kubectl -n ai-edu rollout restart deploy/optics-vlab`。
- `gitea` `CrashLoopBackOff`，日志为 `s6-svscan: fatal: unable to open .s6-svscan/lock: Permission denied`：
  - 根因：普通 `gitea/gitea:1.22.3` 镜像的 entrypoint 以 root 启动 `/bin/s6-svscan /etc/s6`，而 s6-svscan 会 `chdir("/etc/s6")` 并在该目录创建 `.s6-svscan/lock`；restricted 模式下容器以 uid 1000 运行，无法写 root 属主的 `/etc/s6`（设置 `workingDir` 无效）。
  - 处理：k3s 清单已换用官方非 root 镜像 `gitea/gitea:1.22.3-rootless`（uid 1000，不依赖 s6/root），并在容器内把 `GITEA_WORK_DIR=/data/gitea`、`GITEA_CUSTOM=/data/gitea/custom`、`GITEA_APP_INI=/data/gitea/conf/app.ini`、`HOME=/data/git` 指向 PVC；内置 SSH 以非特权端口 2222 监听，Service 对外仍为 22。首次部署需先导入 rootless 镜像：

    ```bash
    docker pull gitea/gitea:1.22.3-rootless && docker save gitea/gitea:1.22.3-rootless | sudo k3s ctr images import -
    ```

  - local-path 卷不会应用 Pod 的 `fsGroup`，首次挂载的卷目录属主是 root，rootless 镜像启动时会校验 `HOME`/配置目录可写，需按 PVC 卷名修正宿主机目录属主一次：

    ```bash
    kubectl -n ai-edu get pvc gitea-data -o jsonpath='{.spec.volumeName}{"\n"}'   # 得到 pvc-<uuid>
    sudo chown -R 1000:1000 /var/lib/rancher/k3s/storage/<pvc-uuid>_ai-edu_gitea-data
    kubectl apply -k deploy/k3s && kubectl -n ai-edu rollout status deploy/gitea --timeout=180s
    ```

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `kube-system` 的 coredns / local-path-provisioner 一直 `ContainerCreating`，事件 `FailedCreatePodSandBox ... failed to pull image "docker.io/rancher/mirrored-pause:3.10.2": i/o timeout` | k3s containerd 直连 Docker Hub 超时（Docker daemon 的镜像加速对 k3s 无效） | 配置 `/etc/rancher/k3s/registries.yaml` 并 `sudo systemctl restart k3s` |
| `postgres-0` 一直 `Pending`，事件 `waiting for first consumer` / `ExternalProvisioning` | local-path-provisioner 未就绪，PVC 无法绑定 | 先按上一条修复基础组件；`kubectl -n kube-system get pods -o wide` 确认 local-path 为 Running |
| 事件 `failed to load flannel 'subnet.env'` | flannel Pod 未启动（同样是基础镜像未拉到） | 同上，重启后等待 flannel Pod Running |
