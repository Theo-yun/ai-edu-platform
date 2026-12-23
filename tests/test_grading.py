"""判分结论：铁律 3「判不了 ≠ 判错」。"""

from packages.ai_edu.grading import (
    FAILED,
    PASSED,
    RUN_FAILED,
    RUN_INFRA_ERROR,
    RUN_PASSED,
    RUN_TIMEOUT,
    UNDETERMINED,
    RunOutcome,
    classify_outcome,
    judge,
)


def ok(ms=1200):
    return RunOutcome(RUN_PASSED, 0, ms)


def fail(sig="FAIL: test_add", ms=900):
    return RunOutcome(RUN_FAILED, 1, ms, failure_signature=sig, output_tail=sig)


def test_two_passes_is_passed():
    v = judge([ok(), ok()])
    assert v.verdict == PASSED and not v.manual_review


def test_single_run_is_never_auto_graded():
    assert judge([ok()]).verdict == UNDETERMINED
    assert judge([fail()]).verdict == UNDETERMINED
    assert judge([ok()]).reasons == ["insufficient_runs"]


def test_consistent_failure_is_failed():
    v = judge([fail(), fail()])
    assert v.verdict == FAILED and v.reasons == ["deterministic_assertion_failure"]


def test_infra_error_is_undetermined_never_failed():
    infra = RunOutcome(RUN_INFRA_ERROR, None, 0, output_tail="Cannot connect to the Docker daemon")
    v = judge([infra, infra])
    assert v.verdict == UNDETERMINED and v.manual_review and "environment_fault" in v.reasons
    # 即使核心判定把一次失败也算上，只要环境标记不 ok 也必须未判定
    v2 = judge([fail(), fail()], env_ok=False, env_reason="disk full")
    assert v2.verdict == UNDETERMINED


def test_timeout_is_undetermined():
    to = RunOutcome(RUN_TIMEOUT, None, 30000)
    v = judge([to, to])
    assert v.verdict == UNDETERMINED and "timeout" in v.reasons and v.manual_review


def test_flaky_pass_then_fail_is_undetermined():
    v = judge([ok(), fail()])
    assert v.verdict == UNDETERMINED and "flaky_result_mismatch" in v.reasons


def test_flaky_middle_run_cannot_be_hidden_by_matching_endpoints():
    v = judge([ok(), fail(), ok()])
    assert v.verdict == UNDETERMINED and "flaky_result_mismatch" in v.reasons


def test_flaky_different_failure_signatures_is_undetermined():
    v = judge([fail("FAIL: test_a"), fail("FAIL: test_b")])
    assert v.verdict == UNDETERMINED and "flaky_failure_mismatch" in v.reasons


def test_failure_without_signature_is_undetermined():
    v = judge([fail(""), fail("")])
    assert v.verdict == UNDETERMINED and v.reasons == ["missing_failure_signature"]


def test_failure_text_containing_infra_pattern_reclassified():
    o = RunOutcome(RUN_FAILED, 1, 100, output_tail="error: No space left on device")
    assert classify_outcome(o) == RUN_INFRA_ERROR
    v = judge([o, o])
    assert v.verdict == UNDETERMINED


def test_unknown_status_never_becomes_student_failure():
    unknown = RunOutcome("mystery", 0, 100, output_tail="FAIL: untrusted client")
    v = judge([unknown, unknown])
    assert v.verdict == UNDETERMINED and v.reasons == ["environment_fault"]


def test_conflicting_status_and_exit_code_is_not_trusted():
    fake_pass = RunOutcome(RUN_PASSED, 1, 100)
    fake_fail = RunOutcome(RUN_FAILED, 0, 100)
    for outcome in (fake_pass, fake_fail):
        assert classify_outcome(outcome) == RUN_INFRA_ERROR
        assert judge([outcome, outcome]).verdict == UNDETERMINED
