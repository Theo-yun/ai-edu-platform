"""沙箱执行器：docker 后端（生产）与 local 后端（开发）。

隔离要点：无网络、内存/CPU/PID 限制、只读根文件系统、丢弃全部 capability、非 root 用户、硬超时。
任何执行器自身的问题（无法连上 docker、镜像拉取失败、磁盘满）都归类为 infra_error。
"""

from __future__ import annotations

import os
import shlex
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

    def build_command(self, workspace: str, command: Sequence[str], timeout_s: int) -> list[str]:
        inner = " ".join(shlex.quote(part) for part in self.remap_command(workspace, command))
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
            f"timeout -s KILL {int(timeout_s)}s {inner}",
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


def make_runner(backend: str = "local", image: str = "ai-edu/grader-python:3.12"):
    if backend == "docker":
        return DockerRunner(image)
    if backend == "local":
        return LocalRunner()
    raise ValueError(f"unknown grader backend: {backend}")
