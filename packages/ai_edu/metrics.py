"""零依赖 Prometheus 指标注册表：Counter / Gauge / Histogram。"""

from __future__ import annotations

import threading
from typing import Iterable

DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def _label_string(labels: dict[str, str]) -> str:
    if not labels:
        return ""
    parts = []
    for key in sorted(labels):
        value = str(labels[key]).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        parts.append(f'{key}="{value}"')
    return "{" + ",".join(parts) + "}"


class Counter:
    def __init__(self, name: str, help_text: str, labelnames: Iterable[str] = ()):
        self.name = name
        self.help = help_text
        self.labelnames = tuple(labelnames)
        self._values: dict[tuple[str, ...], float] = {}
        self._lock = threading.Lock()

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        key = tuple(str(labels.get(n, "")) for n in self.labelnames)
        with self._lock:
            self._values[key] = self._values.get(key, 0.0) + amount

    def value(self, **labels: str) -> float:
        key = tuple(str(labels.get(n, "")) for n in self.labelnames)
        return self._values.get(key, 0.0)

    def render(self) -> list[str]:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} counter"]
        with self._lock:
            items = sorted(self._values.items())
        if not items and not self.labelnames:
            lines.append(f"{self.name} 0")
        for key, value in items:
            labels = dict(zip(self.labelnames, key, strict=False))
            lines.append(f"{self.name}{_label_string(labels)} {value:g}")
        return lines


class Gauge:
    def __init__(self, name: str, help_text: str, labelnames: Iterable[str] = ()):
        self.name = name
        self.help = help_text
        self.labelnames = tuple(labelnames)
        self._values: dict[tuple[str, ...], float] = {}
        self._lock = threading.Lock()

    def set(self, value: float, **labels: str) -> None:
        key = tuple(str(labels.get(n, "")) for n in self.labelnames)
        with self._lock:
            self._values[key] = float(value)

    def render(self) -> list[str]:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} gauge"]
        with self._lock:
            items = sorted(self._values.items())
        if not items and not self.labelnames:
            lines.append(f"{self.name} 0")
        for key, value in items:
            labels = dict(zip(self.labelnames, key, strict=False))
            lines.append(f"{self.name}{_label_string(labels)} {value:g}")
        return lines


class Histogram:
    def __init__(self, name: str, help_text: str, labelnames: Iterable[str] = (), buckets: Iterable[float] = DEFAULT_BUCKETS):
        self.name = name
        self.help = help_text
        self.labelnames = tuple(labelnames)
        self.buckets = tuple(sorted(buckets))
        self._counts: dict[tuple[str, ...], list[int]] = {}
        self._sums: dict[tuple[str, ...], float] = {}
        self._totals: dict[tuple[str, ...], int] = {}
        self._lock = threading.Lock()

    def observe(self, value: float, **labels: str) -> None:
        key = tuple(str(labels.get(n, "")) for n in self.labelnames)
        with self._lock:
            if key not in self._counts:
                self._counts[key] = [0] * len(self.buckets)
                self._sums[key] = 0.0
                self._totals[key] = 0
            counts = self._counts[key]
            for i, bound in enumerate(self.buckets):
                if value <= bound:
                    counts[i] += 1
            self._sums[key] += value
            self._totals[key] += 1

    def render(self) -> list[str]:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} histogram"]
        with self._lock:
            keys = sorted(self._counts.keys())
            snapshot = {k: (list(self._counts[k]), self._sums[k], self._totals[k]) for k in keys}
        for key in keys:
            counts, total_sum, total = snapshot[key]
            base_labels = dict(zip(self.labelnames, key, strict=False))
            for bound, count in zip(self.buckets, counts, strict=False):
                labels = dict(base_labels)
                labels["le"] = f"{bound:g}"
                lines.append(f"{self.name}_bucket{_label_string(labels)} {count}")
            inf_labels = dict(base_labels)
            inf_labels["le"] = "+Inf"
            lines.append(f"{self.name}_bucket{_label_string(inf_labels)} {total}")
            lines.append(f"{self.name}_sum{_label_string(base_labels)} {total_sum:g}")
            lines.append(f"{self.name}_count{_label_string(base_labels)} {total}")
        return lines


class Registry:
    def __init__(self) -> None:
        self.counters: list[Counter] = []
        self.gauges: list[Gauge] = []
        self.histograms: list[Histogram] = []

    def counter(self, name: str, help_text: str, labelnames: Iterable[str] = ()) -> Counter:
        c = Counter(name, help_text, labelnames)
        self.counters.append(c)
        return c

    def gauge(self, name: str, help_text: str, labelnames: Iterable[str] = ()) -> Gauge:
        g = Gauge(name, help_text, labelnames)
        self.gauges.append(g)
        return g

    def histogram(self, name: str, help_text: str, labelnames: Iterable[str] = (), buckets: Iterable[float] = DEFAULT_BUCKETS) -> Histogram:
        h = Histogram(name, help_text, labelnames, buckets)
        self.histograms.append(h)
        return h

    def render(self) -> str:
        lines: list[str] = []
        for metric in [*self.counters, *self.gauges, *self.histograms]:
            lines.extend(metric.render())
        return "\n".join(lines) + "\n"


REGISTRY = Registry()
HTTP_REQUESTS = REGISTRY.counter(
    "ai_edu_http_requests_total", "HTTP 请求总数", ("method", "path", "status")
)
HTTP_LATENCY = REGISTRY.histogram(
    "ai_edu_http_request_duration_seconds", "HTTP 请求耗时（秒）", ("method", "path")
)
WEBHOOK_EVENTS = REGISTRY.counter(
    "ai_edu_webhook_deliveries_total", "Webhook 投递处理结果", ("result",)
)
SIGNALS_INSERTED = REGISTRY.counter(
    "ai_edu_signals_ingested_total", "新写入的事件数", ("event_type",)
)
ASSESSMENT_VERDICTS = REGISTRY.counter(
    "ai_edu_assessments_total", "自动测评结论计数", ("verdict",)
)
ASSESSMENT_JOB_EVENTS = REGISTRY.counter(
    "ai_edu_assessment_job_events_total", "自动测评任务队列事件计数", ("event",)
)
ASSESSMENT_QUEUE_DEPTH = REGISTRY.gauge(
    "ai_edu_assessment_jobs", "自动测评任务队列数量", ("status",)
)
ASSESSMENT_QUEUE_OLDEST_AGE = REGISTRY.gauge(
    "ai_edu_assessment_job_oldest_age_seconds", "最早待处理自动测评任务等待秒数"
)
EXAM_SUBMISSIONS = REGISTRY.counter(
    "ai_edu_exam_submissions_total", "在线考试提交次数", ("exam_id",)
)
LAST_INGEST = REGISTRY.gauge(
    "ai_edu_last_ingest_timestamp_seconds", "最近一次事件入库的 Unix 时间戳"
)
EXAM_ACTIVE_ATTEMPTS = REGISTRY.gauge(
    "ai_edu_exam_active_attempts", "当前进行中的正式考试答卷数"
)
EXAM_OVERDUE_ATTEMPTS = REGISTRY.gauge(
    "ai_edu_exam_overdue_attempts", "已过截止时间但尚未结算的正式答卷数"
)
EXAM_AUTO_SUBMIT_TOTAL = REGISTRY.counter(
    "ai_edu_exam_auto_submit_total", "后台自动交卷成功次数"
)
EXAM_DRAFT_CONFLICTS = REGISTRY.counter(
    "ai_edu_exam_draft_conflicts_total", "考试草稿版本冲突次数"
)
