"""自动测评判定一致性自测。

验证样例：
  - 已知正确样例 → PASS
  - 已知错误样例 → FAIL
  - 超时样例 → UNDETERMINED
  - 偶发失败样例（flaky）→ UNDETERMINED（local 用跨进程状态；docker/engine 用受控故障注入）
  - 故障注入（环境故障）→ UNDETERMINED

用法：
  python scripts/grader_selftest.py                      # local 子进程后端
  python scripts/grader_selftest.py --backend docker     # 生产 Docker 沙箱后端（需 docker 可用且镜像存在）
  python scripts/grader_selftest.py --backend engine     # 判分服务使用的 Docker Engine API 后端
  python scripts/grader_selftest.py --backend docker --image ai-edu/grader-python:3.12 --json-out reports/generated/grader-selftest-docker.json

输出表格并给出“判定一致率”；任一不符合预期即返回非零退出码。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.ai_edu.grading import FAILED, PASSED, UNDETERMINED  # noqa: E402
from packages.grader.evaluator import grade_assignment  # noqa: E402
from packages.grader.runner import FAULT_ENV  # noqa: E402

CASES = [
    ("known_good", "print('ok')", PASSED, {"timeout_s": 10}),
    ("known_bad", "import sys\nprint('FAIL: test_add')\nsys.exit(1)", FAILED, {"timeout_s": 10}),
    ("timeout", "import time\ntime.sleep(5)", UNDETERMINED, {"timeout_s": 1}),
]


def run_case(
    work: Path,
    name: str,
    code: str,
    expected: str,
    timeout_s: int,
    *,
    backend: str = "local",
    image: str = "ai-edu/grader-python:3.12",
    env_fault: bool = False,
    flaky: bool = False,
    inject_flaky: bool = False,
):
    case_dir = work / name
    case_dir.mkdir(parents=True, exist_ok=True)
    script = case_dir / "run.py"
    if flaky:
        flag = case_dir / "counter.txt"
        code = (
            "import pathlib, sys\n"
            f"p = pathlib.Path({str(flag)!r})\n"
            "n = int(p.read_text()) if p.exists() else 0\n"
            "p.write_text(str(n + 1))\n"
            "print('FAIL: intermittent' if n % 2 else 'ok')\n"
            "sys.exit(1 if n % 2 else 0)\n"
        )
    script.write_text(code, encoding="utf-8")
    # Docker 沙箱以 nobody(65534) 只读挂载工作目录，需保证可进入/可读
    if backend in ("docker", "engine"):
        os.chmod(case_dir, 0o755)
        os.chmod(script, 0o644)
    python_exec = "python3" if backend in ("docker", "engine") else sys.executable
    if env_fault:
        os.environ[FAULT_ENV] = "infra_error"
    if inject_flaky:
        os.environ[FAULT_ENV] = "flaky_once"
    try:
        verdict = grade_assignment(
            str(case_dir),
            [python_exec, str(script)],
            backend=backend,
            image=image,
            timeout_s=timeout_s,
            repeats=2,
        )
    finally:
        if env_fault or inject_flaky:
            os.environ.pop(FAULT_ENV, None)
    ok = verdict.verdict == expected
    return {"case": name, "expected": expected, "actual": verdict.verdict, "reasons": verdict.reasons, "ok": ok}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="自动测评判定一致性自测")
    parser.add_argument(
        "--backend",
        choices=["local", "docker", "engine"],
        default=os.environ.get("GRADER_BACKEND", "local"),
        help="local=本机子进程；docker=docker CLI 沙箱；engine=纯 Python Docker Engine API 沙箱",
    )
    parser.add_argument("--image", default=os.environ.get("GRADER_IMAGE", "ai-edu/grader-python:3.12"))
    parser.add_argument("--json-out", default="", help="可选：把结果写入 JSON 文件")
    args = parser.parse_args(argv)

    skipped: list[str] = []
    sandbox = args.backend in ("docker", "engine")
    with tempfile.TemporaryDirectory(prefix="grader-selftest-") as tmp:
        work = Path(tmp)
        if sandbox:
            os.chmod(work, 0o755)
        results = []
        for name, code, expected, kwargs in CASES:
            results.append(run_case(work, name, code, expected, backend=args.backend, image=args.image, **kwargs))
        results.append(
            run_case(
                work,
                "flaky",
                "print('ok')",
                UNDETERMINED,
                backend=args.backend,
                image=args.image,
                timeout_s=10,
                flaky=not sandbox,
                inject_flaky=sandbox,
            )
        )
        results.append(
            run_case(work, "env_fault", "print('ok')", UNDETERMINED, backend=args.backend, image=args.image, timeout_s=10, env_fault=True)
        )
    matched = sum(1 for r in results if r["ok"])
    consistency = matched / len(results) * 100
    for r in results:
        mark = "OK " if r["ok"] else "BAD"
        print(f"[{mark}] {r['case']:<12} expected={r['expected']:<12} actual={r['actual']:<12} reasons={','.join(r['reasons'])}")
    for item in skipped:
        print(f"[SKIP] {item}")
    print(f"backend={args.backend} consistency={consistency:.1f}% ({matched}/{len(results)})")
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(
                {
                    "backend": args.backend,
                    "image": args.image if sandbox else None,
                    "consistency": round(consistency, 1),
                    "matched": matched,
                    "total": len(results),
                    "results": results,
                    "skipped": skipped,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"json_out={out}")
    return 0 if matched == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
