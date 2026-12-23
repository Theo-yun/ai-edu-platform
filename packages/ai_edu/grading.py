"""判分结论模型。铁律 3：判不了 ≠ 判错。

- PASSED：两次运行一致通过
- FAILED：两次运行一致地失败在同一个可复现的断言上
- UNDETERMINED：环境故障 / 超时 / 两次结果不一致（flaky）——一律转人工，不计为学生失败
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PASSED = "PASS"
FAILED = "FAIL"
UNDETERMINED = "UNDETERMINED"

# 运行结果状态
RUN_PASSED = "passed"
RUN_FAILED = "failed"
RUN_TIMEOUT = "timeout"
RUN_INFRA_ERROR = "infra_error"

INFRA_ERROR_PATTERNS = (
    "cannot connect to the docker daemon",
    "no space left on device",
    "failed to pull image",
    "i/o timeout",
    "temporarily unavailable",
    "resource temporarily unavailable",
    "runner host out of memory",
    "sandbox image not found",
)


@dataclass
class RunOutcome:
    status: str
    exit_code: int | None = None
    duration_ms: int = 0
    failure_signature: str = ""
    output_tail: str = ""


@dataclass
class Verdict:
    verdict: str
    reasons: list[str] = field(default_factory=list)
    manual_review: bool = False
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "reasons": self.reasons,
            "manual_review": self.manual_review,
            "detail": self.detail,
        }


def classify_outcome(outcome: RunOutcome) -> str:
    """把原始运行结果归一为四类状态；识别基础设施类错误的文字特征。"""
    if outcome.status in (RUN_PASSED, RUN_FAILED, RUN_TIMEOUT, RUN_INFRA_ERROR):
        status = outcome.status
    else:
        status = RUN_FAILED if outcome.exit_code == 0 else RUN_INFRA_ERROR
    if status == RUN_FAILED:
        text = (outcome.output_tail or "").lower()
        if any(p in text for p in INFRA_ERROR_PATTERNS):
            return RUN_INFRA_ERROR
    return status


def _signature(outcome: RunOutcome) -> str:
    if outcome.failure_signature:
        return outcome.failure_signature
    tail = (outcome.output_tail or "").strip().splitlines()
    return tail[-1][:200] if tail else ""


def judge(runs: list[RunOutcome], *, env_ok: bool = True, env_reason: str = "") -> Verdict:
    """根据若干次重复运行给出结论。调用方应至少传入 2 次运行结果。"""
    if not runs:
        reason = "environment_fault" if (not env_ok or env_reason) else "no_run"
        return Verdict(UNDETERMINED, [reason], True, {"env": env_reason or "unknown"})

    statuses = [classify_outcome(r) for r in runs]
    detail: dict[str, Any] = {
        "runs": [
            {"status": s, "exit_code": r.exit_code, "duration_ms": r.duration_ms}
            for s, r in zip(statuses, runs, strict=False)
        ],
        "env": env_reason or "ok",
    }

    if statuses[0] != statuses[-1]:
        return Verdict(UNDETERMINED, ["flaky_result_mismatch"], True, detail)

    status = statuses[0]
    if status == RUN_INFRA_ERROR or not env_ok:
        return Verdict(UNDETERMINED, ["environment_fault"], True, detail)
    if status == RUN_TIMEOUT:
        # 超时可能是题目死循环，也可能是机器抖动；不自动判错，转人工
        return Verdict(UNDETERMINED, ["timeout"], True, detail)
    if status == RUN_PASSED:
        return Verdict(PASSED, [], False, detail)

    # FAILED：要求所有次失败签名一致，否则视为不稳定（flaky）
    sigs = {_signature(r) for r in runs}
    if len(sigs) != 1:
        return Verdict(UNDETERMINED, ["flaky_failure_mismatch"], True, detail)
    return Verdict(FAILED, ["deterministic_assertion_failure"], False, detail)
