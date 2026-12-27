"""门户监控摘要聚合：只读 Prometheus/Alertmanager，单源故障不得拖垮系统状态页。"""

from __future__ import annotations

import urllib.parse

from packages.ai_edu.monitoring import collect_monitoring_summary


def _prom(value: str) -> dict:
    return {"status": "success", "data": {"resultType": "vector", "result": [{"value": [1, value]}]}}


def test_monitoring_summary_aggregates_targets_rules_alerts_backup_and_host_metrics() -> None:
    def fetch_json(url: str, timeout: float):
        assert timeout == 1.5
        if url.endswith("/api/v1/targets?state=active"):
            return {
                "status": "success",
                "data": {
                    "activeTargets": [
                        {"labels": {"job": "ai-edu", "instance": "ai-edu:8080"}, "health": "up"},
                        {
                            "labels": {"job": "cadvisor", "instance": "cadvisor:8080"},
                            "health": "down",
                            "lastError": "connection refused",
                        },
                    ]
                },
            }
        if url.endswith("/api/v1/rules?type=alert"):
            return {
                "status": "success",
                "data": {
                    "groups": [
                        {
                            "rules": [
                                {"type": "alerting", "health": "ok", "state": "inactive"},
                                {"type": "alerting", "health": "ok", "state": "firing"},
                                {"type": "recording", "health": "ok", "state": "ok"},
                            ]
                        }
                    ]
                },
            }
        if url.endswith("/api/v1/alerts"):
            return {
                "status": "success",
                "data": {
                    "alerts": [
                        {
                            "labels": {"alertname": "ServiceDown", "severity": "critical", "job": "ai-edu"},
                            "annotations": {"summary": "AI_EDU 无法抓取"},
                            "state": "firing",
                            "activeAt": "2026-12-27T08:00:00Z",
                        }
                    ]
                },
            }
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("query", [""])[0]
        if query == "backup_last_success_timestamp_seconds":
            return _prom("1000")
        if "node_cpu_seconds_total" in query:
            return _prom("0.123")
        if "node_memory_MemAvailable_bytes" in query:
            return _prom("0.456")
        if "node_filesystem_avail_bytes" in query:
            return _prom("0.789")
        raise AssertionError(f"unexpected query: {query}")

    result = collect_monitoring_summary(
        "http://prometheus:9090/",
        "http://alertmanager:9093/",
        timeout=1.5,
        json_fetcher=fetch_json,
        text_fetcher=lambda url, timeout: "OK",
        now=1100,
    )
    assert result["available"] is True
    assert result["targets"] == {
        "up": 1,
        "total": 2,
        "down": [{"job": "cadvisor", "instance": "cadvisor:8080", "error": "connection refused"}],
    }
    assert result["rules"] == {"healthy": 2, "total": 2, "firing": 1}
    assert result["alert_count"] == 1
    assert result["alerts"][0]["name"] == "ServiceDown"
    assert result["alerts"][0]["severity"] == "critical"
    assert result["alertmanager_reachable"] is True
    assert result["backup"] == {
        "available": True,
        "last_success_at": "1970-01-01T00:16:40Z",
        "age_seconds": 100.0,
    }
    assert result["host"] == {"cpu_percent": 12.3, "memory_percent": 45.6, "disk_percent": 78.9}
    assert result["errors"] == []


def test_monitoring_summary_fails_open_when_prometheus_is_unreachable() -> None:
    def unavailable(url: str, timeout: float):
        raise OSError("down")

    result = collect_monitoring_summary(
        "http://prometheus:9090",
        "http://alertmanager:9093",
        json_fetcher=unavailable,
        text_fetcher=lambda url, timeout: "OK",
        now=2000,
    )
    assert result["available"] is False
    assert result["targets"] == {"up": 0, "total": 0, "down": []}
    assert result["rules"] == {"healthy": 0, "total": 0, "firing": 0}
    assert result["alerts"] == []
    assert result["backup"]["available"] is False
    assert result["host"] == {"cpu_percent": None, "memory_percent": None, "disk_percent": None}
    assert result["alertmanager_reachable"] is True
    assert len(result["errors"]) == 7
