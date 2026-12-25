"""判分服务：归档拉取/解包/语言识别/HTTP 接口与「判不了≠判错」行为。"""

from __future__ import annotations

import io
import json
import tarfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from packages.ai_edu.grading import UNDETERMINED, RunOutcome, Verdict
from packages.grader.evaluator import Evaluation
from packages.grader.service import (
    CPP_COMMAND,
    PYTHON_COMMAND,
    ArchiveFetchError,
    GraderConfig,
    create_grader_server,
    extract_archive,
    grade_request,
    select_command,
)


def make_archive(files: dict[str, str], top: str = "project-main") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, content in files.items():
            data = content.encode("utf-8")
            info = tarfile.TarInfo(f"{top}/{name}" if top else name)
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def fake_eval_factory(verdict: str = "PASS", status: str = "passed"):
    calls: list[dict] = []

    def _evaluator(workspace, command, **kwargs):
        calls.append({"workspace": workspace, "command": list(command), **kwargs})
        runs = [RunOutcome(status, 0 if status == "passed" else 1, 120, failure_signature="")]
        return Evaluation(Verdict(verdict, [], verdict == UNDETERMINED, {"runs": []}), runs, True, "")

    return _evaluator, calls


@pytest.fixture()
def config(tmp_path):
    return GraderConfig(backend="local", work_root=str(tmp_path / "work"), service_token="")


def test_grade_request_python_repo_returns_verdict_and_runs(config):
    archive = make_archive(
        {
            "pyproject.toml": "[tool.pytest.ini_options]\npythonpath = ['src']\n",
            "src/homework/calculator.py": "def add(a, b):\n    return a + b\n",
            "tests/test_calculator.py": "from homework.calculator import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        }
    )
    evaluator, calls = fake_eval_factory()
    status, body = grade_request(
        {"assessment_id": "ci-a-b-abc123", "repo": "class-2301/project-a", "ref": "abc123"},
        config,
        fetcher=lambda repo, ref: archive,
        evaluator=evaluator,
    )
    assert status == 200
    assert body["verdict"] == "PASS" and body["manual_review"] is False
    assert body["language"] == "python"
    assert body["runs"][0]["status"] == "passed"
    assert body["repo"] == "class-2301/project-a" and body["ref"] == "abc123"
    assert calls[0]["command"] == PYTHON_COMMAND
    assert calls[0]["backend"] == "local"
    # 工作目录在请求结束后必须清理干净
    assert list(Path(config.work_root).iterdir()) == []


def test_grade_request_detects_cpp_repo(config):
    archive = make_archive(
        {
            "Makefile": "test:\n\t./build/test_calculator\n",
            "src/calculator.cpp": "int add(int a, int b) { return a + b; }\n",
        }
    )
    evaluator, calls = fake_eval_factory()
    status, body = grade_request(
        {"repo": "class-2301/project-c", "ref": "deadbeef"},
        config,
        fetcher=lambda repo, ref: archive,
        evaluator=evaluator,
    )
    assert status == 200
    assert body["language"] == "cpp"
    assert calls[0]["command"] == CPP_COMMAND


def test_grade_request_explicit_language_overrides_detection(config, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert select_command(str(repo), "python") == ("python", PYTHON_COMMAND)
    assert select_command(str(repo), "cpp") == ("cpp", CPP_COMMAND)


def test_fetch_failure_is_undetermined_not_failed(config):
    def broken(repo, ref):
        raise ArchiveFetchError("404 repository not found")

    status, body = grade_request(
        {"repo": "class-2301/project-a", "ref": "abc123"}, config, fetcher=broken
    )
    assert status == 200
    assert body["verdict"] == UNDETERMINED and body["manual_review"] is True
    assert body["env_ok"] is False and body["env_reason"] == "source_fetch_failed"
    assert body["runs"] == []


def test_extract_failure_is_undetermined(config):
    status, body = grade_request(
        {"repo": "class-2301/project-a", "ref": "abc123"}, config, fetcher=lambda r, f: b"not a tar"
    )
    assert status == 200
    assert body["verdict"] == UNDETERMINED and body["env_reason"] == "source_extract_failed"


def test_evaluator_exception_is_undetermined(config):
    archive = make_archive({"tests/test_a.py": "def test_a():\n    assert True\n"})

    def exploding(*args, **kwargs):
        raise RuntimeError("sandbox exploded")

    status, body = grade_request(
        {"repo": "class-2301/project-a", "ref": "abc123"}, config, fetcher=lambda r, f: archive, evaluator=exploding
    )
    assert status == 200
    assert body["verdict"] == UNDETERMINED and body["env_reason"] == "grader_internal_error"


@pytest.mark.parametrize(
    ("payload", "needle"),
    [
        ({"repo": "bad", "ref": "abc123"}, "repo"),
        ({"repo": "class-2301/project-a"}, "ref"),
        ({"repo": "class-2301/project-a", "ref": "../etc"}, "ref"),
        ({"repo": "class-2301/project-a", "ref": "abc123", "language": "java"}, "language"),
    ],
)
def test_bad_requests_return_400(config, payload, needle):
    status, body = grade_request(payload, config, fetcher=lambda r, f: b"")
    assert status == 400 and needle in body["error"]


def test_extract_archive_returns_repo_root_and_rejects_traversal(tmp_path):
    data = make_archive({"a.txt": "hello"}, top="project-main")
    root = extract_archive(data, str(tmp_path / "ok"))
    assert root.endswith("project-main")

    evil = io.BytesIO()
    with tarfile.open(fileobj=evil, mode="w:gz") as tar:
        info = tarfile.TarInfo("../evil.txt")
        info.size = 4
        tar.addfile(info, io.BytesIO(b"evil"))
    with pytest.raises(ValueError, match="unsafe tar member"):
        extract_archive(evil.getvalue(), str(tmp_path / "evil"))

    link = io.BytesIO()
    with tarfile.open(fileobj=link, mode="w:gz") as tar:
        info = tarfile.TarInfo("repo/link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tar.addfile(info)
    with pytest.raises(ValueError, match="unsupported tar member"):
        extract_archive(link.getvalue(), str(tmp_path / "link"))


def test_extract_archive_rejects_excessive_uncompressed_size(tmp_path):
    archive = make_archive({"a.txt": "hello", "b.txt": "world"})
    with pytest.raises(ValueError, match="uncompressed size exceeds limit"):
        extract_archive(archive, str(tmp_path / "oversize"), max_total_bytes=9)


def test_extract_archive_rejects_excessive_member_count(tmp_path):
    archive = make_archive({"a.txt": "a", "b.txt": "b"})
    with pytest.raises(ValueError, match="too many members"):
        extract_archive(archive, str(tmp_path / "many"), max_members=1)


def test_extract_archive_rejects_duplicate_members(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for content in (b"first", b"second"):
            info = tarfile.TarInfo("repo/duplicate.txt")
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    with pytest.raises(ValueError, match="duplicate tar member"):
        extract_archive(buf.getvalue(), str(tmp_path / "duplicate"))


def test_archive_limit_violation_is_undetermined(config, monkeypatch):
    archive = make_archive({"tests/test_big.py": "x" * 100})
    monkeypatch.setattr("packages.grader.service.MAX_EXTRACTED_BYTES", 10)
    status, body = grade_request(
        {"repo": "class-2301/project-a", "ref": "abc123"},
        config,
        fetcher=lambda r, f: archive,
    )
    assert status == 200
    assert body["verdict"] == UNDETERMINED
    assert body["env_reason"] == "source_extract_failed"


def _http(url, method="GET", payload=None, headers=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_service_http_health_auth_and_grade(tmp_path):
    archive = make_archive({"tests/test_ok.py": "def test_ok():\n    assert True\n"})
    evaluator, _ = fake_eval_factory()
    cfg = GraderConfig(
        backend="local",
        work_root=str(tmp_path / "work"),
        service_token="expected-token",
        host="127.0.0.1",
        port=0,
    )
    server = create_grader_server(
        cfg, host="127.0.0.1", port=0, fetcher=lambda repo, ref: archive, evaluator=evaluator
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        code, health = _http(base + "/healthz")
        assert code == 200 and health["status"] == "ok" and health["backend"] == "local"

        code, body = _http(base + "/grade", method="POST", payload={"repo": "class-2301/project-a", "ref": "abc123"})
        assert code == 401 and "token" in body["error"]

        code, body = _http(
            base + "/grade",
            method="POST",
            payload={"assessment_id": "ci-a-b-abc", "repo": "class-2301/project-a", "ref": "abc123"},
            headers={"X-Grader-Token": "expected-token"},
        )
        assert code == 200 and body["verdict"] == "PASS" and body["assessment_id"] == "ci-a-b-abc"

        code, _ = _http(base + "/nope")
        assert code == 404
    finally:
        server.shutdown()
        server.server_close()
