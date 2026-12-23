"""测评编排：重复运行 + 抖动识别 + 结论落库。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any, Sequence

from packages.ai_edu.db import Database
from packages.ai_edu.events import utc_now
from packages.ai_edu.grading import (
    RUN_FAILED,
    RunOutcome,
    Verdict,
    judge,
)
from packages.ai_edu.metrics import ASSESSMENT_VERDICTS
from packages.grader.runner import FAULT_ENV, make_runner


@dataclass
class Evaluation:
    """一次测评的完整结果：结论 + 原始运行明细（供入库/审计/接口返回）。"""

    verdict: Verdict
    runs: list[RunOutcome] = field(default_factory=list)
    env_ok: bool = True
    env_reason: str = ""


def evaluate_assignment(
    workspace: str,
    command: Sequence[str],
    *,
    backend: str = "local",
    image: str = "ai-edu/grader-python:3.12",
    timeout_s: int = 30,
    repeats: int = 2,
) -> Evaluation:
    runner = make_runner(backend, image)
    ok, reason = runner.preflight()
    if not ok:
        return Evaluation(verdict=judge([], env_ok=False, env_reason=reason), runs=[], env_ok=False, env_reason=reason)
    runs: list[RunOutcome] = []
    inject_flaky = os.environ.get(FAULT_ENV, "") == "flaky_once"
    for index in range(max(2, repeats)):
        result = runner.run(workspace, command, timeout_s=timeout_s)
        if inject_flaky and index == 1:
            # 可控故障注入：首次运行结果保持真实，第二次强制失败，验证整条判定链
            # 会把偶发不一致判为 UNDETERMINED，而不是记为学生失败。
            result.outcome = RunOutcome(
                RUN_FAILED,
                exit_code=1,
                duration_ms=result.outcome.duration_ms,
                failure_signature="FAIL: injected flaky result",
                output_tail="FAIL: injected flaky result",
            )
        runs.append(result.outcome)
    return Evaluation(verdict=judge(runs), runs=runs)


def grade_assignment(
    workspace: str,
    command: Sequence[str],
    *,
    backend: str = "local",
    image: str = "ai-edu/grader-python:3.12",
    timeout_s: int = 30,
    repeats: int = 2,
) -> Verdict:
    return evaluate_assignment(
        workspace, command, backend=backend, image=image, timeout_s=timeout_s, repeats=repeats
    ).verdict


def _deterministic_verdict(outcomes: list[RunOutcome], *, env_ok: bool, env_reason: str) -> Verdict:
    """根据给定的运行结果序列给出结论；少于两次运行由 judge 统一判为未判定。"""
    return judge(outcomes, env_ok=env_ok, env_reason=env_reason)


def snapshot_files(workspace: str) -> str:
    """用 git 状态作为提交指纹，避免同一目录被修改后结果混用。"""
    try:
        proc = subprocess.run(
            ["git", "-C", workspace, "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


def persist_verdict(
    db: Database,
    *,
    assessment_id: str,
    verdict: Verdict,
    account: str | None = None,
    assignment: str | None = None,
    repo: str | None = None,
    commit_sha: str | None = None,
) -> dict[str, Any]:
    db.init_schema()
    row = {
        "assessment_id": assessment_id,
        "account": account,
        "assignment": assignment,
        "repo": repo,
        "commit_sha": commit_sha,
        "verdict": verdict.verdict,
        "reasons": json.dumps(verdict.reasons, ensure_ascii=False),
        "detail": json.dumps(verdict.to_dict(), ensure_ascii=False),
        "created_at": utc_now(),
    }
    db.insert_ignore("grade_results", row, ["assessment_id"])
    ASSESSMENT_VERDICTS.inc(verdict=verdict.verdict)
    return row


def _main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--" in args:
        idx = args.index("--")
        opts, command = args[:idx], args[idx + 1 :]
    else:
        opts, command = args, []
    workspace = "."
    backend = os.environ.get("GRADER_BACKEND", "local")
    timeout_s = 30
    repeats = 2
    assessment_id = ""
    i = 0
    while i < len(opts):
        if opts[i] == "--workspace":
            workspace = opts[i + 1]
            i += 2
        elif opts[i] == "--backend":
            backend = opts[i + 1]
            i += 2
        elif opts[i] == "--timeout":
            timeout_s = int(opts[i + 1])
            i += 2
        elif opts[i] == "--repeats":
            repeats = int(opts[i + 1])
            i += 2
        elif opts[i] == "--assessment-id":
            assessment_id = opts[i + 1]
            i += 2
        else:
            i += 1
    if not command:
        print("usage: python -m packages.grader.cli --workspace DIR -- cmd ...", file=sys.stderr)
        return 2
    verdict = grade_assignment(workspace, command, backend=backend, timeout_s=timeout_s, repeats=repeats)
    print(json.dumps({"assessment_id": assessment_id or None, **verdict.to_dict()}, ensure_ascii=False, indent=2))
    return 0 if verdict.verdict != RUN_FAILED else 1


if __name__ == "__main__":
    raise SystemExit(_main())
