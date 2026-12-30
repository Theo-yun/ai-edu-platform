"""CI 模板契约：学生作业不依赖外部 Action，避免外网抖动阻断提交。"""

from __future__ import annotations

from pathlib import Path

import yaml


def test_templates_use_internal_git_checkout_instead_of_remote_action() -> None:
    root = Path(__file__).resolve().parents[1]
    paths = [
        root / "ci_templates/python/.gitea/workflows/ci.yml",
        root / "ci_templates/cpp/.gitea/workflows/ci.yml",
    ]
    for path in paths:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        checkouts = [
            step
            for job in document["jobs"].values()
            for step in job.get("steps", [])
            if step.get("name") == "Checkout"
        ]
        assert checkouts
        for step in checkouts:
            assert "uses" not in step
            assert "http://gitea:3000/${GITHUB_REPOSITORY}.git" in step["run"]
            assert 'git fetch --depth 1 origin "${GITHUB_SHA}"' in step["run"]


def test_platform_deploy_templates_do_not_depend_on_external_actions() -> None:
    root = Path(__file__).resolve().parents[1]
    for rel in (
        "ci_templates/python/.gitea/workflows/ci.yml",
        "ci_templates/cpp/.gitea/workflows/ci.yml",
    ):
        text = (root / rel).read_text(encoding="utf-8")
        assert "gitea.com/actions/" not in text
        document = yaml.safe_load(text)
        external_actions = [
            step.get("uses")
            for job in document["jobs"].values()
            for step in job.get("steps", [])
            if str(step.get("uses", "")).startswith(("http://", "https://"))
        ]
        assert external_actions == []


def test_report_uses_bound_student_email_instead_of_automation_commit_author() -> None:
    root = Path(__file__).resolve().parents[1]
    for rel in (
        "ci_templates/python/.gitea/workflows/ci.yml",
        "ci_templates/cpp/.gitea/workflows/ci.yml",
    ):
        document = yaml.safe_load((root / rel).read_text(encoding="utf-8"))
        report_steps = [
            step
            for job in document["jobs"].values()
            for step in job.get("steps", [])
            if step.get("name") == "Report CI result to AI_EDU"
        ]
        assert len(report_steps) == 1
        step = report_steps[0]
        assert step["env"]["STUDENT_EMAIL"] == "${{ secrets.STUDENT_EMAIL }}"
        assert 'os.environ.get("STUDENT_EMAIL") or git("log", "-1", "--format=%ae")' in step["run"]


def test_python_template_builds_with_preinstalled_runner_dependencies() -> None:
    root = Path(__file__).resolve().parents[1]
    text = (root / "ci_templates/python/.gitea/workflows/ci.yml").read_text(encoding="utf-8")
    assert "python3 -m build --wheel --no-isolation --outdir dist" in text
