"""CI 模板契约：学生作业不依赖外部 gitea.com checkout Action，避免外网抖动阻断提交。"""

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


def test_platform_deploy_templates_do_not_depend_on_gitea_checkout_mirror() -> None:
    root = Path(__file__).resolve().parents[1]
    for rel in (
        "ci_templates/python/.gitea/workflows/ci.yml",
        "ci_templates/cpp/.gitea/workflows/ci.yml",
    ):
        text = (root / rel).read_text(encoding="utf-8")
        assert "gitea.com/actions/checkout" not in text
