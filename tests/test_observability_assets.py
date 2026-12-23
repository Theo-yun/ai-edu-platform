"""可观测性资产契约：关键队列信号必须出现在可导入的 Grafana 总览大盘。"""

from __future__ import annotations

import json
from pathlib import Path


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
