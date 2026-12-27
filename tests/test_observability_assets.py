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


def test_probe_and_alert_rules_do_not_have_silent_or_duplicate_failure_modes() -> None:
    root = Path(__file__).resolve().parents[1] / "deploy/compose"
    blackbox = yaml.safe_load((root / "blackbox/blackbox.yml").read_text(encoding="utf-8"))
    assert blackbox["modules"]["http_2xx"]["http"]["valid_status_codes"] == [200]

    alerts_doc = yaml.safe_load((root / "prometheus/alerts.yml").read_text(encoding="utf-8"))
    rules = {
        rule["alert"]: rule
        for group in alerts_doc["groups"]
        for rule in group["rules"]
    }
    generic_probe = rules["HttpProbeFailed"]["expr"]
    assert "gitea:3000/api/healthz" in generic_probe
    assert "grader:8081/healthz" in generic_probe
    assert "instance!~" in generic_probe

    memory = rules["ContainerMemoryHigh"]["expr"]
    assert "container_spec_memory_limit_bytes" in memory
    assert "node_memory_MemTotal_bytes" in memory
    assert "<= 0" in memory

    container_down = rules["ContainerDown"]["expr"]
    for service in ("alert-relay", "loki", "promtail"):
        assert service in container_down
    assert 'min(up{job="cadvisor"}) == 1' in container_down

    assert "absent(backup_last_success_timestamp_seconds)" in rules["BackupMetricMissing"]["expr"]
    assert rules["BackupMetricMissing"]["labels"]["severity"] == "critical"
    assert "blackbox-http" in rules["MonitoringTargetDown"]["expr"]
    assert "HostMemoryPressure" in rules and "HostCPUSaturation" in rules
    assert "ai_edu_exam_overdue_attempts" in rules["ExamOverdueBacklog"]["expr"]


def test_overview_availability_uses_metrics_and_probe_targets_and_labels_event_counter_honestly() -> None:
    root = Path(__file__).resolve().parents[1]
    dashboard = json.loads(
        (root / "deploy/compose/grafana/dashboards/ai-edu-overview.json").read_text(encoding="utf-8")
    )
    panels = {panel["id"]: panel for panel in dashboard["panels"]}
    availability = panels[1]
    assert "监控目标可用率" in availability["title"]
    expr = availability["targets"][0]["expr"]
    assert 'job=~"prometheus|ai-edu|optics-vlab|node|cadvisor|blackbox-http|blackbox-tls"' in expr
    assert "probe_success" in expr
    assert "本次启动新入库事件数" in panels[3]["title"]
