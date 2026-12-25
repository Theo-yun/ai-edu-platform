"""判分服务：接收平台提交的仓库引用，在沙箱中重复运行两次并返回确定性结论。

端点：
  GET  /healthz   存活探针与当前配置（backend / image / work_root）
  POST /grade     请求体 JSON：
                    {"assessment_id": "...", "repo": "owner/name", "ref": "<sha>",
                     "timeout_s": 30, "language": "auto|python|cpp"}
                  配置了 GRADER_SERVICE_TOKEN 时需请求头 X-Grader-Token。

流程：按 repo/ref 从 Gitea API 下载 tar.gz 归档 → 安全解包 → 自动识别语言 →
调用 packages.grader.evaluator.evaluate_assignment 在沙箱中运行两次 →
返回 verdict/run 明细。拉取/解包/内部异常一律返回 UNDETERMINED（不判学生失败）。
"""

from __future__ import annotations

import hmac
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from packages.ai_edu.grading import UNDETERMINED, RunOutcome
from packages.grader.evaluator import Evaluation, evaluate_assignment

REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
REF_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_EXTRACTED_BYTES = 200 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 10_000
MAX_BODY_BYTES = 64 * 1024

# 沙箱工作目录只读挂载到 /workspace；pytest 缓存关闭，避免写只读目录失败
PYTHON_COMMAND = ["python3", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", "-o", "pythonpath=src"]
# C++：把只读 /workspace 复制到可写可执行的 /work 再 make test
CPP_COMMAND = ["sh", "-c", "cp -a /workspace/. /work/ && cd /work && make test"]


class ArchiveFetchError(RuntimeError):
    """归档拉取失败（网络、鉴权、仓库不存在等）——属于环境故障，不判学生失败。"""


@dataclass(frozen=True)
class GraderConfig:
    backend: str = "local"
    image: str = "ai-edu/grader-python:3.12"
    work_root: str = "/tmp/grader-work"
    gitea_base_url: str = "http://gitea:3000"
    gitea_token: str = ""
    service_token: str = ""
    host: str = "0.0.0.0"
    port: int = 8081

    @classmethod
    def from_env(cls) -> "GraderConfig":
        return cls(
            backend=os.environ.get("GRADER_BACKEND", "local").strip() or "local",
            image=os.environ.get("GRADER_IMAGE", "ai-edu/grader-python:3.12").strip(),
            work_root=os.environ.get("GRADER_WORK_ROOT", "/tmp/grader-work").strip(),
            gitea_base_url=os.environ.get("GITEA_BASE_URL", "http://gitea:3000").strip().rstrip("/"),
            gitea_token=os.environ.get("GITEA_TOKEN", "").strip(),
            service_token=os.environ.get("GRADER_SERVICE_TOKEN", "").strip(),
            host=os.environ.get("GRADER_SERVICE_HOST", "0.0.0.0").strip(),
            port=int(os.environ.get("GRADER_SERVICE_PORT", "8081")),
        )


def fetch_gitea_archive(base_url: str, token: str, repo: str, ref: str, timeout: float = 20.0) -> bytes:
    """从 Gitea API 下载指定 commit/branch 的 tar.gz 归档。"""
    url = f"{base_url.rstrip('/')}/api/v1/repos/{repo}/archive/{ref}.tar.gz"
    headers = {"Accept": "application/gzip", "User-Agent": "ai-edu-grader/1.0"}
    if token:
        headers["Authorization"] = f"token {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = resp.read(MAX_ARCHIVE_BYTES + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ArchiveFetchError(f"archive fetch failed: {exc}") from exc
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ArchiveFetchError("archive too large")
    if not data:
        raise ArchiveFetchError("empty archive")
    return data


def _safe_members(
    tar: tarfile.TarFile,
    dest: Path,
    *,
    max_members: int | None = None,
    max_total_bytes: int | None = None,
):
    """校验归档成员，拒绝路径穿越、链接/设备文件、重复项与解压炸弹。"""
    member_limit = MAX_ARCHIVE_MEMBERS if max_members is None else max_members
    size_limit = MAX_EXTRACTED_BYTES if max_total_bytes is None else max_total_bytes
    base = dest.resolve()
    seen: set[Path] = set()
    total_bytes = 0
    count = 0
    # 逐个读取并在超过上限时立即停止，避免先 getmembers() 把海量头信息全部载入内存。
    for member in tar:
        count += 1
        if count > member_limit:
            raise ValueError(f"archive contains too many members (limit {member_limit})")
        target = (base / member.name).resolve()
        if target != base and base not in target.parents:
            raise ValueError(f"unsafe tar member: {member.name}")
        if member.issym() or member.islnk() or member.isdev() or member.isfifo():
            raise ValueError(f"unsupported tar member: {member.name}")
        if target in seen:
            raise ValueError(f"duplicate tar member: {member.name}")
        seen.add(target)
        if member.isfile():
            if member.size < 0:
                raise ValueError(f"invalid tar member size: {member.name}")
            total_bytes += member.size
            if total_bytes > size_limit:
                raise ValueError(
                    f"archive uncompressed size exceeds limit ({size_limit} bytes)"
                )
        yield member


def _normalize_permissions(root: str) -> None:
    """沙箱以 nobody(65534) 只读挂载，需保证目录可进入、文件可读。"""
    base = Path(root)
    os.chmod(base, 0o755)
    for path in base.rglob("*"):
        if path.is_symlink():
            continue
        if path.is_dir():
            os.chmod(path, 0o755)
        elif path.is_file():
            executable = bool(path.stat().st_mode & 0o111)
            os.chmod(path, 0o755 if executable else 0o644)


def extract_archive(
    data: bytes,
    dest: str,
    *,
    max_members: int | None = None,
    max_total_bytes: int | None = None,
) -> str:
    """安全解包 Gitea 归档，返回仓库内容根目录（归档通常带一层顶层目录）。"""
    dest_path = Path(dest)
    dest_path.mkdir(parents=True, exist_ok=True)
    os.chmod(dest_path, 0o755)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        members = list(
            _safe_members(
                tar,
                dest_path,
                max_members=max_members,
                max_total_bytes=max_total_bytes,
            )
        )
        if sys.version_info >= (3, 12):
            tar.extractall(dest_path, members=members, filter="data")
        else:
            tar.extractall(dest_path, members=members)
    entries = list(dest_path.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        root = entries[0]
    else:
        root = dest_path
    _normalize_permissions(str(root))
    return str(root)


def detect_language(repo_root: str) -> str:
    root = Path(repo_root)
    if (root / "pyproject.toml").exists() or (root / "tests").is_dir() and any(root.rglob("*.py")):
        return "python"
    if (root / "Makefile").exists() and (any(root.rglob("*.cpp")) or any(root.rglob("*.cc"))):
        return "cpp"
    return "python"


def select_command(repo_root: str, language: str = "auto") -> tuple[str, list[str]]:
    lang = detect_language(repo_root) if language == "auto" else language
    if lang == "cpp":
        return "cpp", list(CPP_COMMAND)
    return "python", list(PYTHON_COMMAND)


def _run_dict(run: RunOutcome) -> dict[str, Any]:
    return {
        "status": run.status,
        "exit_code": run.exit_code,
        "duration_ms": run.duration_ms,
        "failure_signature": run.failure_signature,
        "output_tail": (run.output_tail or "")[:2000],
    }


def _undetermined(env_reason: str, message: str) -> dict[str, Any]:
    return {
        "verdict": UNDETERMINED,
        "reasons": ["environment_fault"],
        "manual_review": True,
        "env_ok": False,
        "env_reason": env_reason,
        "runs": [],
        "detail": {"env": env_reason, "message": message[:300]},
    }


def grade_request(
    payload: dict[str, Any],
    config: GraderConfig,
    *,
    fetcher: Callable[[str, str], bytes] | None = None,
    evaluator: Callable[..., Evaluation] = evaluate_assignment,
) -> tuple[int, dict[str, Any]]:
    """处理一次 POST /grade；返回 (HTTP 状态码, JSON 响应体)。"""
    repo = str(payload.get("repo") or "").strip()
    ref = str(payload.get("ref") or "").strip()
    assessment_id = str(payload.get("assessment_id") or "").strip()
    language_req = str(payload.get("language") or "auto").strip().lower()
    if not REPO_RE.match(repo):
        return 400, {"error": "repo 格式必须为 owner/name"}
    if not REF_RE.match(ref):
        return 400, {"error": "ref 缺失或包含非法字符"}
    if language_req not in ("auto", "python", "cpp"):
        return 400, {"error": "language 仅支持 auto/python/cpp"}
    try:
        timeout_s = max(5, min(120, int(payload.get("timeout_s") or 30)))
    except (TypeError, ValueError):
        timeout_s = 30

    base: dict[str, Any] = {"assessment_id": assessment_id or None, "repo": repo, "ref": ref}
    fetch = fetcher or (lambda r, f: fetch_gitea_archive(config.gitea_base_url, config.gitea_token, r, f))
    os.makedirs(config.work_root, exist_ok=True)
    workspace_parent = tempfile.mkdtemp(prefix="grade-", dir=config.work_root)
    try:
        os.chmod(workspace_parent, 0o755)
        try:
            data = fetch(repo, ref)
        except Exception as exc:  # noqa: BLE001 任何拉取失败都不得判学生失败
            return 200, {**base, **_undetermined("source_fetch_failed", str(exc))}
        try:
            repo_root = extract_archive(data, os.path.join(workspace_parent, "src"))
        except Exception as exc:  # noqa: BLE001 归档损坏/非法同样属于环境侧异常
            return 200, {**base, **_undetermined("source_extract_failed", str(exc))}
        language, command = select_command(repo_root, language_req)
        try:
            evaluation = evaluator(
                repo_root,
                command,
                backend=config.backend,
                image=config.image,
                timeout_s=timeout_s,
            )
        except Exception as exc:  # noqa: BLE001 判分器内部错误不得判学生失败
            return 200, {**base, **_undetermined("grader_internal_error", str(exc))}
        return 200, {
            **base,
            "language": language,
            "verdict": evaluation.verdict.verdict,
            "reasons": evaluation.verdict.reasons,
            "manual_review": evaluation.verdict.manual_review,
            "env_ok": evaluation.env_ok,
            "env_reason": evaluation.env_reason,
            "runs": [_run_dict(r) for r in evaluation.runs],
            "detail": evaluation.verdict.detail,
        }
    finally:
        shutil.rmtree(workspace_parent, ignore_errors=True)


class GraderHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ai-edu-grader/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if urlparse(self.path).path == "/healthz":
            cfg: GraderConfig = self.server.config  # type: ignore[attr-defined]
            self._send_json(200, {"status": "ok", "backend": cfg.backend, "image": cfg.image})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path != "/grade":
            self._send_json(404, {"error": "not found"})
            return
        cfg: GraderConfig = self.server.config  # type: ignore[attr-defined]
        if cfg.service_token:
            supplied = self.headers.get("X-Grader-Token", "")
            if not hmac.compare_digest(supplied, cfg.service_token):
                self._send_json(401, {"error": "invalid grader token"})
                return
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY_BYTES:
            self._send_json(400, {"error": "请求体为空或过大"})
            return
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._send_json(400, {"error": "请求体必须为合法 JSON"})
            return
        if not isinstance(payload, dict):
            self._send_json(400, {"error": "请求体必须为 JSON 对象"})
            return
        server: GraderServer = self.server  # type: ignore[assignment]
        status, body = grade_request(payload, cfg, fetcher=server.fetcher, evaluator=server.evaluator)
        self._send_json(status, body)


class GraderServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        config: GraderConfig,
        *,
        fetcher: Callable[[str, str], bytes] | None = None,
        evaluator: Callable[..., Evaluation] = evaluate_assignment,
    ):
        super().__init__(address, GraderHandler)
        self.config = config
        self.fetcher = fetcher
        self.evaluator = evaluator


def create_grader_server(
    config: GraderConfig | None = None,
    host: str | None = None,
    port: int | None = None,
    *,
    fetcher: Callable[[str, str], bytes] | None = None,
    evaluator: Callable[..., Evaluation] = evaluate_assignment,
) -> GraderServer:
    cfg = config or GraderConfig.from_env()
    return GraderServer(
        (host or cfg.host, port if port is not None else cfg.port),
        cfg,
        fetcher=fetcher,
        evaluator=evaluator,
    )


def main() -> int:
    cfg = GraderConfig.from_env()
    server = create_grader_server(cfg)
    host, port = server.server_address[:2]
    print(f"[grader] listening on http://{host}:{port} backend={cfg.backend} image={cfg.image}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
