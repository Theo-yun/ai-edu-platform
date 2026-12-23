"""沙箱执行器：docker 后端（生产）与 local 后端（开发）。

隔离要点：无网络、内存/CPU/PID 限制、只读根文件系统、丢弃全部 capability、非 root 用户、硬超时。
任何执行器自身的问题（无法连上 docker、镜像拉取失败、磁盘满）都归类为 infra_error。
"""

from __future__ import annotations

import http.client
import json
import os
import shlex
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import Sequence

from packages.ai_edu.grading import (
    RUN_FAILED,
    RUN_INFRA_ERROR,
    RUN_PASSED,
    RUN_TIMEOUT,
    RunOutcome,
    classify_outcome,
)

FAULT_ENV = "GRADER_FAULT_INJECT"


@dataclass
class ExecResult:
    outcome: RunOutcome
    output: str


def _outcome_from_completed(status: str, exit_code: int | None, duration_ms: int, output: str) -> RunOutcome:
    sig_lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    candidate = RunOutcome(
        status=status,
        exit_code=exit_code,
        duration_ms=duration_ms,
        output_tail="\n".join(sig_lines[-20:]),
    )
    normalized = classify_outcome(candidate)
    failure_lines = [line for line in sig_lines if line.startswith(("FAIL:", "AssertionError", "E   "))]
    candidate.status = normalized
    candidate.failure_signature = (failure_lines[0] if failure_lines else (sig_lines[-1] if sig_lines else ""))[:200]
    return candidate


def _remap_workspace_paths(workspace: str, command: Sequence[str]) -> list[str]:
    """把命令中落在宿主机工作目录内的绝对路径改写到容器内挂载点 /workspace。

    沙箱把 workspace 只读挂载到 /workspace，而调用方（CLI/自测脚本）传入的
    往往是宿主机绝对路径，如 ``python3 /tmp/xxx/run.py``；直接传给容器会因
    路径不存在而误判为 FAIL。
    """
    root = os.path.abspath(workspace)
    mapped: list[str] = []
    for part in command:
        if os.path.isabs(part):
            try:
                rel = os.path.relpath(part, root)
            except ValueError:  # Windows 不同盘符
                rel = None
            if rel is not None and rel != ".." and not rel.startswith(".." + os.sep):
                mapped.append("/workspace" if rel == "." else "/workspace/" + rel.replace(os.sep, "/"))
                continue
        mapped.append(part)
    return mapped


def _wrapper_command(workspace: str, command: Sequence[str], timeout_s: int) -> str:
    inner = " ".join(shlex.quote(part) for part in _remap_workspace_paths(workspace, command))
    return f"timeout -s KILL {int(timeout_s)}s {inner}"


def demux_docker_logs(raw: bytes) -> str:
    """解析 docker logs 的 8 字节多路复用帧；无帧头时按纯文本返回。"""
    if not raw:
        return ""
    chunks: list[str] = []
    i = 0
    frames = 0
    while i + 8 <= len(raw):
        stream_type = raw[i]
        size = int.from_bytes(raw[i + 4 : i + 8], "big")
        if stream_type not in (0, 1, 2) or size > len(raw) - i - 8:
            break
        chunks.append(raw[i + 8 : i + 8 + size].decode("utf-8", "replace"))
        i += 8 + size
        frames += 1
    if frames == 0:
        return raw.decode("utf-8", "replace")
    return "".join(chunks)


def _docker_error_message(data: bytes) -> str:
    text = data.decode("utf-8", "replace").strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and parsed.get("message"):
            return str(parsed["message"])[:200]
    except (ValueError, TypeError):
        pass
    return (text or "docker engine error")[:200]


class LocalRunner:
    """本机子进程后端：用于无 Docker 环境下的单元测试与自测，不提供强隔离。"""

    name = "local"

    def __init__(self, env: dict[str, str] | None = None):
        self.extra_env = env or {}

    def preflight(self) -> tuple[bool, str]:
        injected = os.environ.get(FAULT_ENV, "")
        if injected == "infra_error":
            return False, "injected infra fault"
        return True, "ok"

    def run(self, workspace: str, command: Sequence[str], timeout_s: int = 30) -> ExecResult:
        injected = os.environ.get(FAULT_ENV, "")
        if injected == "infra_error":
            return ExecResult(
                _outcome_from_completed(RUN_INFRA_ERROR, None, 0, "Cannot connect to the Docker daemon"),
                "Cannot connect to the Docker daemon",
            )
        if injected == "timeout":
            return ExecResult(_outcome_from_completed(RUN_TIMEOUT, None, timeout_s * 1000, "timed out"), "timed out")
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8", **self.extra_env}
        start = time.perf_counter()
        try:
            proc = subprocess.run(
                list(command),
                cwd=workspace,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                encoding="utf-8",
                errors="replace",
            )
            duration_ms = int((time.perf_counter() - start) * 1000)
            output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
            status = RUN_PASSED if proc.returncode == 0 else RUN_FAILED
            outcome = _outcome_from_completed(status, proc.returncode, duration_ms, output)
            return ExecResult(outcome, output)
        except subprocess.TimeoutExpired as exc:
            duration_ms = int((time.perf_counter() - start) * 1000)
            output = (exc.stdout or b"") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            return ExecResult(_outcome_from_completed(RUN_TIMEOUT, None, duration_ms, str(output)), str(output))
        except OSError as exc:
            return ExecResult(_outcome_from_completed(RUN_INFRA_ERROR, None, 0, str(exc)), str(exc))


class DockerRunner:
    """生产后端：每个提交在一次性容器内运行，超时后强制 kill。"""

    name = "docker"

    def __init__(self, image: str, docker_bin: str = "docker"):
        self.image = image
        self.docker_bin = docker_bin

    def preflight(self) -> tuple[bool, str]:
        injected = os.environ.get(FAULT_ENV, "")
        if injected == "infra_error":
            return False, "injected infra fault"
        try:
            proc = subprocess.run(
                [self.docker_bin, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"docker unavailable: {exc}"
        if proc.returncode != 0:
            return False, (proc.stderr or "docker info failed").strip()[:200]
        return True, "ok"

    def remap_command(self, workspace: str, command: Sequence[str]) -> list[str]:
        """兼容旧调用：把宿主机工作目录内路径改写到容器内 /workspace。"""
        return _remap_workspace_paths(workspace, command)

    def build_command(self, workspace: str, command: Sequence[str], timeout_s: int) -> list[str]:
        inner = _wrapper_command(workspace, command, timeout_s)
        return [
            self.docker_bin,
            "run",
            "--rm",
            "--network",
            "none",
            "--memory",
            "256m",
            "--memory-swap",
            "256m",
            "--cpus",
            "1.0",
            "--pids-limit",
            "64",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,size=64m,noexec",
            # C++ 作业需要可写可执行的编译目录（/work），/tmp 保持 noexec；显式 exec 覆盖默认挂载选项
            "--tmpfs",
            "/work:rw,exec,size=128m",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--user",
            "65534:65534",
            "-v",
            f"{os.path.abspath(workspace)}:/workspace:ro",
            "-w",
            "/workspace",
            self.image,
            "sh",
            "-c",
            inner,
        ]

    def run(self, workspace: str, command: Sequence[str], timeout_s: int = 30) -> ExecResult:
        ok, reason = self.preflight()
        if not ok:
            return ExecResult(_outcome_from_completed(RUN_INFRA_ERROR, None, 0, reason), reason)
        start = time.perf_counter()
        try:
            proc = subprocess.run(
                self.build_command(workspace, command, timeout_s),
                capture_output=True,
                text=True,
                timeout=timeout_s + 15,
                encoding="utf-8",
                errors="replace",
            )
            duration_ms = int((time.perf_counter() - start) * 1000)
            output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
            if proc.returncode == 124 or proc.returncode == 137:
                outcome = _outcome_from_completed(RUN_TIMEOUT, proc.returncode, duration_ms, output)
            elif proc.returncode == 125 or proc.returncode == 126:
                # docker 自身启动容器失败
                outcome = _outcome_from_completed(RUN_INFRA_ERROR, proc.returncode, duration_ms, output)
            else:
                status = RUN_PASSED if proc.returncode == 0 else RUN_FAILED
                outcome = _outcome_from_completed(status, proc.returncode, duration_ms, output)
            return ExecResult(outcome, output)
        except subprocess.TimeoutExpired as exc:
            return ExecResult(
                _outcome_from_completed(RUN_TIMEOUT, None, (timeout_s + 15) * 1000, "runner hard timeout"),
                str(exc),
            )
        except OSError as exc:
            return ExecResult(_outcome_from_completed(RUN_INFRA_ERROR, None, 0, str(exc)), str(exc))


class _UnixHTTPConnection(http.client.HTTPConnection):
    """http.client 的 unix domain socket 适配（仅标准库）。"""

    def __init__(self, socket_path: str, timeout: float = 10):
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        if not hasattr(socket, "AF_UNIX"):
            raise OSError("unix domain socket is not supported on this platform")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


class EngineRunner:
    """不依赖 docker CLI 的沙箱执行器：直接用标准库调用 Docker Engine API（unix socket）。

    用于判分服务容器内（镜像里没有 docker 客户端）——挂载 /var/run/docker.sock 即可；
    隔离参数与 DockerRunner 保持一致。
    """

    name = "engine"

    def __init__(self, image: str, socket_path: str | None = None):
        self.image = image
        raw = socket_path or os.environ.get("DOCKER_SOCKET_PATH", "unix:///var/run/docker.sock")
        self.socket_path = raw.removeprefix("unix://")

    def preflight(self) -> tuple[bool, str]:
        if os.environ.get(FAULT_ENV, "") == "infra_error":
            return False, "injected infra fault"
        try:
            status, _ = self._api("GET", "/version", timeout=5)
        except (OSError, http.client.HTTPException) as exc:
            return False, f"docker unavailable: {exc}"
        if status != 200:
            return False, f"docker unavailable: engine API /version returned {status}"
        return True, "ok"

    def _api(self, method: str, path: str, body: dict | None = None, *, timeout: float = 10) -> tuple[int, bytes]:
        conn = _UnixHTTPConnection(self.socket_path, timeout=timeout)
        try:
            payload = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"} if payload is not None else {}
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, data
        finally:
            conn.close()

    def build_spec(self, workspace: str, command: Sequence[str], timeout_s: int) -> dict:
        wrapper = _wrapper_command(workspace, command, timeout_s)
        return {
            "Image": self.image,
            "Cmd": ["sh", "-c", wrapper],
            "WorkingDir": "/workspace",
            "Tty": False,
            "NetworkDisabled": True,
            "User": "65534:65534",
            "HostConfig": {
                "NetworkMode": "none",
                "Memory": 256 * 1024 * 1024,
                "MemorySwap": 256 * 1024 * 1024,
                "NanoCpus": 1_000_000_000,
                "PidsLimit": 64,
                "ReadonlyRootfs": True,
                "Tmpfs": {"/tmp": "rw,size=64m,noexec", "/work": "rw,exec,size=128m"},
                "CapDrop": ["ALL"],
                "SecurityOpt": ["no-new-privileges:true"],
                "Binds": [f"{os.path.abspath(workspace)}:/workspace:ro"],
                "AutoRemove": False,
            },
        }

    def _logs(self, container_id: str) -> str:
        try:
            status, data = self._api("GET", f"/containers/{container_id}/logs?stdout=1&stderr=1")
        except (OSError, http.client.HTTPException):
            return ""
        if status != 200:
            return ""
        return demux_docker_logs(data)

    def _kill(self, container_id: str) -> None:
        try:
            self._api("POST", f"/containers/{container_id}/kill", timeout=5)
        except (OSError, http.client.HTTPException):
            pass

    def _remove(self, container_id: str) -> None:
        try:
            self._api("DELETE", f"/containers/{container_id}?force=1", timeout=10)
        except (OSError, http.client.HTTPException):
            pass

    def run(self, workspace: str, command: Sequence[str], timeout_s: int = 30) -> ExecResult:
        ok, reason = self.preflight()
        if not ok:
            return ExecResult(_outcome_from_completed(RUN_INFRA_ERROR, None, 0, reason), reason)
        start = time.perf_counter()
        container_id = ""
        try:
            status, data = self._api("POST", "/containers/create", self.build_spec(workspace, command, timeout_s))
            if status != 201:
                msg = _docker_error_message(data)
                return ExecResult(_outcome_from_completed(RUN_INFRA_ERROR, None, 0, msg), msg)
            container_id = str(json.loads(data.decode("utf-8", "replace")).get("Id") or "")
            if not container_id:
                msg = "docker engine returned empty container id"
                return ExecResult(_outcome_from_completed(RUN_INFRA_ERROR, None, 0, msg), msg)
            status, data = self._api("POST", f"/containers/{container_id}/start")
            if status not in (204, 304):
                msg = _docker_error_message(data)
                return ExecResult(_outcome_from_completed(RUN_INFRA_ERROR, None, 0, msg), msg)
            try:
                status, data = self._api("POST", f"/containers/{container_id}/wait", timeout=timeout_s + 15)
            except (OSError, http.client.HTTPException) as exc:
                self._kill(container_id)
                duration_ms = int((time.perf_counter() - start) * 1000)
                output = f"runner hard timeout: {exc}"
                return ExecResult(_outcome_from_completed(RUN_TIMEOUT, None, duration_ms, output), output)
            duration_ms = int((time.perf_counter() - start) * 1000)
            exit_code: int | None = None
            if status == 200:
                try:
                    exit_code = int(json.loads(data.decode("utf-8", "replace")).get("StatusCode"))
                except (ValueError, TypeError):
                    exit_code = None
            output = self._logs(container_id)
            if status != 200:
                msg = _docker_error_message(data)
                outcome = _outcome_from_completed(RUN_INFRA_ERROR, None, duration_ms, msg)
            elif exit_code in (124, 137):
                outcome = _outcome_from_completed(RUN_TIMEOUT, exit_code, duration_ms, output)
            elif exit_code is None:
                outcome = _outcome_from_completed(RUN_INFRA_ERROR, None, duration_ms, output or "wait returned no exit code")
            elif exit_code == 0:
                outcome = _outcome_from_completed(RUN_PASSED, 0, duration_ms, output)
            else:
                outcome = _outcome_from_completed(RUN_FAILED, exit_code, duration_ms, output)
            return ExecResult(outcome, output)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            msg = f"docker engine error: {exc}"
            return ExecResult(_outcome_from_completed(RUN_INFRA_ERROR, None, 0, msg), msg)
        finally:
            if container_id:
                self._remove(container_id)


def make_runner(backend: str = "local", image: str = "ai-edu/grader-python:3.12"):
    if backend == "docker":
        return DockerRunner(image)
    if backend == "engine":
        return EngineRunner(image)
    if backend == "local":
        return LocalRunner()
    raise ValueError(f"unknown grader backend: {backend}")
