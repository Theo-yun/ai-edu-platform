"""告警中继：接收 Alertmanager Webhook，格式化为企业微信/钉钉 Markdown 并转发。

环境变量：
  ALERT_WEBHOOK_URL  企业微信机器人或钉钉机器人地址；为空时仅打印到日志
  ALERT_MODE         wecom（默认）| dingtalk | raw
"""

from __future__ import annotations

import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODE = os.environ.get("ALERT_MODE", "wecom").lower()
TARGET = os.environ.get("ALERT_WEBHOOK_URL", "").strip()


def format_markdown(payload: dict) -> str:
    status = payload.get("status", "firing")
    alerts = payload.get("alerts") or []
    lines = [f"### AI_EDU 告警 [{status}] 共 {len(alerts)} 条"]
    for alert in alerts[:10]:
        labels = alert.get("labels", {})
        annotations = alert.get("annotations", {})
        lines.append(
            f"> 告警: {labels.get('alertname', '-')} | 级别: {labels.get('severity', '-')}\n"
            f"> 实例: {labels.get('instance', labels.get('job', '-'))}\n"
            f"> 说明: {annotations.get('summary', '-')}\n"
            f"> 处置: {annotations.get('runbook', 'docs/runbook.md')}"
        )
    return "\n".join(lines)


def build_request(markdown: str) -> dict:
    if MODE == "dingtalk":
        return {"msgtype": "markdown", "markdown": {"title": "AI_EDU 告警", "text": markdown}}
    if MODE == "raw":
        return {"text": markdown}
    return {"msgtype": "markdown", "markdown": {"content": markdown[:4000]}}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002
        return

    def _reply(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        self._reply(200, {"status": "ok", "mode": MODE, "target_configured": bool(TARGET)})

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._reply(400, {"error": "invalid json"})
            return
        markdown = format_markdown(payload)
        print(markdown, flush=True)
        if TARGET:
            data = json.dumps(build_request(markdown), ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(TARGET, data=data, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    print(f"[alert-relay] forwarded status={resp.status}", flush=True)
            except Exception as exc:  # noqa: BLE001
                print(f"[alert-relay] forward failed: {exc!r}", flush=True)
                self._reply(502, {"error": "forward failed"})
                return
        self._reply(200, {"status": "accepted"})


if __name__ == "__main__":
    print(f"[alert-relay] listening on :9095 mode={MODE}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 9095), Handler).serve_forever()
