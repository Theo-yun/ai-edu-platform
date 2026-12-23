"""沙箱执行器与端到端判分（本机后端）。"""

import sys
import textwrap

from packages.ai_edu.grading import FAILED, PASSED, UNDETERMINED
from packages.grader.evaluator import grade_assignment
from packages.grader.runner import (
    FAULT_ENV,
    DockerRunner,
    EngineRunner,
    demux_docker_logs,
    make_runner,
)


def _write(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return str(path)


def test_grade_passed(tmp_path):
    script = _write(tmp_path, "good.py", "print('ok')\n")
    v = grade_assignment(str(tmp_path), [sys.executable, script], backend="local", timeout_s=10)
    assert v.verdict == PASSED


def test_grade_failed(tmp_path):
    script = _write(tmp_path, "bad.py", "import sys\nprint('FAIL: test_add')\nsys.exit(1)\n")
    v = grade_assignment(str(tmp_path), [sys.executable, script], backend="local", timeout_s=10)
    assert v.verdict == FAILED


def test_grade_timeout_is_undetermined(tmp_path):
    script = _write(tmp_path, "slow.py", "import time\ntime.sleep(5)\n")
    v = grade_assignment(str(tmp_path), [sys.executable, script], backend="local", timeout_s=1)
    assert v.verdict == UNDETERMINED and "timeout" in v.reasons


def test_grade_flaky_is_undetermined(tmp_path):
    flag = tmp_path / "counter.txt"
    script = _write(
        tmp_path,
        "flaky.py",
        f"""
        import sys, pathlib
        p = pathlib.Path({str(flag)!r})
        n = int(p.read_text()) if p.exists() else 0
        p.write_text(str(n + 1))
        print('FAIL: intermittent' if n % 2 else 'ok')
        sys.exit(1 if n % 2 else 0)
        """,
    )
    v = grade_assignment(str(tmp_path), [sys.executable, script], backend="local", timeout_s=10, repeats=2)
    assert v.verdict == UNDETERMINED and "flaky_result_mismatch" in v.reasons


def test_controlled_flaky_injection_is_undetermined(tmp_path, monkeypatch):
    script = _write(tmp_path, "good.py", "print('ok')\n")
    monkeypatch.setenv(FAULT_ENV, "flaky_once")
    v = grade_assignment(str(tmp_path), [sys.executable, script], backend="local", timeout_s=10)
    assert v.verdict == UNDETERMINED and "flaky_result_mismatch" in v.reasons
    assert v.detail["runs"][0]["status"] == "passed"
    assert v.detail["runs"][1]["status"] == "failed"


def test_grade_env_fault_is_undetermined(tmp_path, monkeypatch):
    script = _write(tmp_path, "good.py", "print('ok')\n")
    monkeypatch.setenv(FAULT_ENV, "infra_error")
    v = grade_assignment(str(tmp_path), [sys.executable, script], backend="local", timeout_s=10)
    assert v.verdict == UNDETERMINED and "environment_fault" in v.reasons


def test_docker_command_has_isolation_flags(tmp_path):
    runner = DockerRunner("ai-edu/grader-python:3.12")
    cmd = runner.build_command(str(tmp_path), ["pytest", "-q"], timeout_s=20)
    joined = " ".join(cmd)
    for flag in ["--network none", "--memory 256m", "--cpus 1.0", "--pids-limit 64", "--read-only", "--cap-drop ALL", "--security-opt no-new-privileges:true", "--user 65534:65534", "/workspace:ro", "timeout -s KILL 20s"]:
        assert flag in joined, flag


def test_docker_command_remaps_workspace_paths(tmp_path):
    """宿主机绝对路径应改写为容器内 /workspace/...，否则沙箱内找不到脚本。"""
    runner = DockerRunner("ai-edu/grader-python:3.12")
    script = tmp_path / "sub" / "run.py"
    cmd = runner.build_command(str(tmp_path), ["python3", str(script)], timeout_s=10)
    inner = cmd[-1]
    assert "/workspace/sub/run.py" in inner
    assert str(script) not in inner
    # 不在 workspace 内的参数（如解释器名、普通 flags）保持原样
    assert "python3" in inner


def test_docker_command_has_work_tmpfs_for_cpp_builds(tmp_path):
    cmd = DockerRunner("ai-edu/grader-python:3.12").build_command(str(tmp_path), ["make", "test"], timeout_s=20)
    joined = " ".join(cmd)
    assert "/tmp:rw,size=64m,noexec" in joined
    assert "/work:rw,exec,size=128m" in joined


def test_engine_spec_matches_sandbox_contract(tmp_path):
    runner = EngineRunner("ai-edu/grader-python:3.12", socket_path=str(tmp_path / "docker.sock"))
    script_dir = tmp_path / "repo"
    script_dir.mkdir()
    spec = runner.build_spec(str(script_dir), ["python3", str(script_dir / "run.py")], timeout_s=20)
    hc = spec["HostConfig"]
    assert spec["Image"] == "ai-edu/grader-python:3.12"
    assert spec["User"] == "65534:65534"
    assert spec["WorkingDir"] == "/workspace"
    assert spec["NetworkDisabled"] is True and hc["NetworkMode"] == "none"
    assert hc["Memory"] == 256 * 1024 * 1024 and hc["MemorySwap"] == 256 * 1024 * 1024
    assert hc["NanoCpus"] == 1_000_000_000 and hc["PidsLimit"] == 64
    assert hc["ReadonlyRootfs"] is True
    assert hc["CapDrop"] == ["ALL"]
    assert "no-new-privileges:true" in hc["SecurityOpt"]
    assert hc["Tmpfs"]["/tmp"] == "rw,size=64m,noexec"
    assert hc["Tmpfs"]["/work"] == "rw,exec,size=128m"
    assert hc["Binds"][0].endswith(":/workspace:ro")
    cmd = spec["Cmd"]
    assert cmd[:2] == ["sh", "-c"]
    assert "timeout -s KILL 20s" in cmd[2]
    assert "/workspace/run.py" in cmd[2]


def test_engine_preflight_unavailable_socket(tmp_path):
    runner = EngineRunner("ai-edu/grader-python:3.12", socket_path=str(tmp_path / "no-such.sock"))
    ok, reason = runner.preflight()
    assert not ok and "docker unavailable" in reason
    result = runner.run(str(tmp_path), ["python3", "-c", "print(1)"], timeout_s=5)
    assert result.outcome.status == "infra_error"


def test_engine_fault_injection_is_infra_error(tmp_path, monkeypatch):
    monkeypatch.setenv(FAULT_ENV, "infra_error")
    runner = make_runner("engine", "ai-edu/grader-python:3.12")
    assert isinstance(runner, EngineRunner)
    ok, reason = runner.preflight()
    assert not ok and reason == "injected infra fault"
    result = runner.run(str(tmp_path), ["python3", "-c", "print(1)"], timeout_s=5)
    assert result.outcome.status == "infra_error"
    verdict = grade_assignment(str(tmp_path), ["python3", "-c", "print(1)"], backend="engine", timeout_s=5)
    assert verdict.verdict == UNDETERMINED and "environment_fault" in verdict.reasons


def test_demux_docker_logs_frames_and_plain_text():
    frame = b"\x01\x00\x00\x00" + (5).to_bytes(4, "big") + b"hello"
    err = b"\x02\x00\x00\x00" + (5).to_bytes(4, "big") + b" oops"
    assert demux_docker_logs(frame + err) == "hello oops"
    assert demux_docker_logs(b"plain output\n") == "plain output\n"
    assert demux_docker_logs(b"") == ""
