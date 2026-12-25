"""可观测性资产契约：关键队列信号必须出现在可导入的 Grafana 总览大盘。"""

from __future__ import annotations

import json
from pathlib import Path

import yaml


def test_overview_dashboard_exposes_assessment_queue_metrics() -> None:
    dashboard_path = Path(__file__).resolve().parents[1] / "deploy/compose/grafana/dashboards/ai-edu-overview.json"
    dashboard = json.loads(dashboard_path.read_text(encoding="utf-8"))
    panels = dashboard["panels"]

    ids = [panel["id"] for panel in panels]
    assert len(ids) == len(set(ids)), "Grafana 面板 id 不得重复"

    expressions = "\n".join(
        str(target.get("expr", ""))
        for panel in panels
        for target in panel.get("targets", [])
    )
    assert "ai_edu_assessment_jobs" in expressions
    assert "ai_edu_assessment_job_oldest_age_seconds" in expressions
    assert "ai_edu_assessment_job_events_total" in expressions


def test_prometheus_covers_grader_runner_gitea_and_assessment_queue() -> None:
    root = Path(__file__).resolve().parents[1] / "deploy/compose/prometheus"
    alerts_doc = yaml.safe_load((root / "alerts.yml").read_text(encoding="utf-8"))
    rules = {
        rule["alert"]: rule
        for group in alerts_doc["groups"]
        for rule in group["rules"]
    }
    for name in (
        "GiteaProbeFailed",
        "GraderProbeFailed",
        "AssessmentQueueBacklog",
        "AssessmentOldestPendingHigh",
        "GraderDeadLetterPresent",
    ):
        assert name in rules and rules[name]["expr"]
    container_expr = rules["ContainerDown"]["expr"]
    for service in ("gitea", "gitea-runner", "grader", "prometheus", "grafana", "optics-vlab"):
        assert service in container_expr

    prometheus = yaml.safe_load((root / "prometheus.yml").read_text(encoding="utf-8"))
    blackbox = next(job for job in prometheus["scrape_configs"] if job["job_name"] == "blackbox-http")
    targets = set(blackbox["static_configs"][0]["targets"])
    assert "http://gitea:3000/api/healthz" in targets
    assert "http://grader:8081/healthz" in targets
