"""optics-vlab 虚拟仿真实验服务（最小可运行实现，供编排与监控演示）。

生产环境应替换为真实的虚拟仿真实验后端；此处保留 /healthz、/metrics 与首页，
用于验证滚动更新、告警与压测链路。
"""

from __future__ import annotations

import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

START = time.time()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path == "/healthz":
            self._send(200, b'{"status":"ok"}', "application/json")
        elif self.path == "/metrics":
            body = (
                "# HELP optics_vlab_up 服务存活\n# TYPE optics_vlab_up gauge\noptics_vlab_up 1\n"
                f"# HELP optics_vlab_uptime_seconds 运行时长\n# TYPE optics_vlab_uptime_seconds gauge\n"
                f"optics_vlab_uptime_seconds {time.time() - START:.3f}\n"
            ).encode()
            self._send(200, body, "text/plain; version=0.0.4")
        else:
            self._send(200, b"optics-vlab running", "text/plain; charset=utf-8")

    do_HEAD = do_GET


if __name__ == "__main__":
    print("optics-vlab listening on :8090", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8090), Handler).serve_forever()
