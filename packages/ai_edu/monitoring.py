"""门户监控摘要：并行读取 Prometheus / Alertmanager，并转换为前端可安全展示的结构。"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable

JsonFetcher = Callable[[str, float], Any]
TextFetcher = Callable[[str, float], str]

HOST_QUERIES = {
    "cpu": '1 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m]))',
    "memory": "1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes",
    "disk": (
        '1 - node_filesystem_avail_bytes{mountpoint="/",fstype!~"tmpfs|overlay"} '
        '/ node_filesystem_size_bytes{mountpoint="/",fstype!~"tmpfs|overlay"}'
    ),
}


def _iso_epoch(value: float) -> str:
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _get_json(url: str, timeout: float) -> Any:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "ai-edu-monitoring-summary/1.0"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        return json.loads(response.read().decode("utf-8"))


def _get_text(url: str, timeout: float) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "ai-edu-monitoring-summary/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        return response.read().decode("utf-8", errors="replace").strip()


def _prom_query_url(base: str, expression: str) -> str:
    return f"{base.rstrip('/')}/api/v1/query?query={urllib.parse.quote(expression)}"


def _query_value(payload: Any) -> float | None:
    """返回瞬时查询结果中的最大值；空向量或非数值返回 None。"""
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return None
    rows = (payload.get("data") or {}).get("result") or []
    values: list[float] = []
    for row in rows:
        try:
            values.append(float(row["value"][1]))
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    return max(values) if values else None


def _percent(payload: Any) -> float | None:
    value = _query_value(payload)
    if value is None:
        return None
    return round(max(0.0, min(100.0, value * 100.0)), 1)


def collect_monitoring_summary(
    prometheus_url: str,
    alertmanager_url: str,
    *,
    timeout: float = 2.0,
    json_fetcher: JsonFetcher | None = None,
    text_fetcher: TextFetcher | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """并行采集监控摘要；单个数据源故障只记录错误，不使门户接口失败。"""
    json_get = json_fetcher or _get_json
    text_get = text_fetcher or _get_text
    prometheus = prometheus_url.rstrip("/")
    alertmanager = alertmanager_url.rstrip("/")
    tasks: dict[str, Callable[[], Any]] = {
        "targets": lambda: json_get(f"{prometheus}/api/v1/targets?state=active", timeout),
        "rules": lambda: json_get(f"{prometheus}/api/v1/rules?type=alert", timeout),
        "alerts": lambda: json_get(f"{prometheus}/api/v1/alerts", timeout),
        "backup": lambda: json_get(
            _prom_query_url(prometheus, "backup_last_success_timestamp_seconds"), timeout
        ),
        "alertmanager": lambda: text_get(f"{alertmanager}/-/ready", timeout),
    }
    for key, expression in HOST_QUERIES.items():
        tasks[key] = lambda expression=expression: json_get(
            _prom_query_url(prometheus, expression), timeout
        )

    results: dict[str, Any] = {}
    errors: list[dict[str, str]] = []
    with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
        futures = {pool.submit(function): key for key, function in tasks.items()}
        for future in as_completed(futures):
            key = futures[future]
            try:
                results[key] = future.result()
            except Exception as exc:  # noqa: BLE001 监控摘要必须 fail-open
                errors.append({"source": key, "error": type(exc).__name__})

    core_payloads = [results.get(key) for key in ("targets", "rules", "alerts")]
    prometheus_available = all(
        isinstance(payload, dict) and payload.get("status") == "success" for payload in core_payloads
    )

    targets_up = 0
    targets_total = 0
    targets_down: list[dict[str, str]] = []
    targets_payload = results.get("targets")
    if isinstance(targets_payload, dict) and targets_payload.get("status") == "success":
        active = (targets_payload.get("data") or {}).get("activeTargets") or []
        targets_total = len(active)
        for target in active:
            labels = target.get("labels") or {}
            if target.get("health") == "up":
                targets_up += 1
            else:
                targets_down.append(
                    {
                        "job": str(labels.get("job") or "unknown"),
                        "instance": str(labels.get("instance") or target.get("scrapeUrl") or "unknown"),
                        "error": str(target.get("lastError") or "")[:160],
                    }
                )

    rules_total = 0
    rules_healthy = 0
    rules_firing = 0
    rules_payload = results.get("rules")
    if isinstance(rules_payload, dict) and rules_payload.get("status") == "success":
        for group in (rules_payload.get("data") or {}).get("groups") or []:
            for rule in group.get("rules") or []:
                # Prometheus HTTP API 返回 "alerting"；兼容部分代理/测试桩使用的 "alert"。
                if rule.get("type") not in {"alert", "alerting"}:
                    continue
                rules_total += 1
                rules_healthy += int(rule.get("health") == "ok")
                rules_firing += int(rule.get("state") == "firing")

    alerts_for_page: list[dict[str, Any]] = []
    alerts_payload = results.get("alerts")
    if isinstance(alerts_payload, dict) and alerts_payload.get("status") == "success":
        for alert in (alerts_payload.get("data") or {}).get("alerts") or []:
            labels = alert.get("labels") or {}
            annotations = alert.get("annotations") or {}
            alerts_for_page.append(
                {
                    "name": str(labels.get("alertname") or "unknown"),
                    "severity": str(labels.get("severity") or "warning"),
                    "state": str((alert.get("state") or "active")),
                    "instance": str(labels.get("instance") or labels.get("job") or "—"),
                    "active_at": alert.get("activeAt"),
                    "summary": str(annotations.get("summary") or ""),
                }
            )

    current_time = time.time() if now is None else now
    backup_value = _query_value(results.get("backup"))
    backup = {
        "available": backup_value is not None,
        "last_success_at": _iso_epoch(backup_value) if backup_value is not None else None,
        "age_seconds": round(max(0.0, current_time - backup_value), 1)
        if backup_value is not None
        else None,
    }
    host = {
        "cpu_percent": _percent(results.get("cpu")),
        "memory_percent": _percent(results.get("memory")),
        "disk_percent": _percent(results.get("disk")),
    }
    return {
        "available": prometheus_available,
        "generated_at": _iso_epoch(current_time),
        "targets": {"up": targets_up, "total": targets_total, "down": targets_down},
        "rules": {"healthy": rules_healthy, "total": rules_total, "firing": rules_firing},
        "alerts": alerts_for_page[:20],
        "alert_count": len(alerts_for_page),
        "alertmanager_reachable": "alertmanager" in results,
        "backup": backup,
        "host": host,
        "errors": errors,
    }
