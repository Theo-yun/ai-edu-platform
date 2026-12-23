"""对运行中的全栈做多轮只读 HTTP 冒烟测试（stdlib，无第三方依赖）。

用法（WSL 仓库根目录；门户接口需登录，口令可用 --password 或环境变量 AI_EDU_DEMO_PASSWORD）：
  python3 scripts/smoke_rounds.py --base https://localhost --rounds 3 --requests 60 \\
      --username teacher --password '<teacher 口令>'
  python3 scripts/smoke_rounds.py --json-out reports/generated/http-smoke-20261218.json

只请求 GET 接口（healthz/readyz/题目/信号/vlab），不写业务数据；
输出每轮成功率、错误数、P50/P95 延迟；全部成功返回 0，否则返回 1。
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import ssl
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ENDPOINTS = [
    "/healthz",
    "/ai-edu/readyz",  # Nginx 仅对外暴露 /healthz；/readyz 经 /ai-edu/ 前缀代理
    "/api/v1/exams/midterm-2026/questions",
    "/api/v1/signals?account=alice",
    "/vlab/healthz",
]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100) * (len(ordered) - 1)))))
    return ordered[idx]


def _connect(base: str, timeout: float) -> http.client.HTTPConnection:
    parts = urlsplit(base)
    if parts.scheme == "https":
        ctx = ssl._create_unverified_context()
        return http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=timeout, context=ctx)
    return http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=timeout)


def _login(base: str, username: str, password: str, timeout: float) -> tuple[str, str]:
    """登录并返回 (Cookie 头, 错误信息)。"""
    payload = json.dumps({"username": username, "password": password}).encode("utf-8")
    try:
        conn = _connect(base, timeout)
        try:
            conn.request(
                "POST",
                "/api/v1/auth/login",
                body=payload,
                headers={"Content-Type": "application/json", "User-Agent": "ai-edu-smoke/1.0"},
            )
            resp = conn.getresponse()
            body = resp.read()
            cookie = ""
            for key, value in resp.getheaders():
                if key.lower() == "set-cookie" and value.startswith("ai_edu_session="):
                    cookie = value.split(";", 1)[0]
            if resp.status == 200 and cookie:
                return cookie, ""
            detail = body[:200].decode("utf-8", "replace")
            return "", f"status={resp.status}, body={detail}"
        finally:
            conn.close()
    except Exception as exc:  # 连接失败/超时
        return "", f"{type(exc).__name__}: {exc}"


def _one_request(base: str, path: str, timeout: float, cookie: str = "") -> tuple[int, float, str]:
    start = time.perf_counter()
    try:
        conn = _connect(base, timeout)
        try:
            headers = {"User-Agent": "ai-edu-smoke/1.0"}
            if cookie:
                headers["Cookie"] = cookie
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            body = resp.read()
            status = resp.status
            err = "" if status == 200 and body else f"status={status}, body_len={len(body)}"
        finally:
            conn.close()
    except Exception as exc:  # 连接失败/超时都计为一次失败
        status, err = 0, f"{type(exc).__name__}: {exc}"
    return status, (time.perf_counter() - start) * 1000, err


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="多轮只读 HTTP 冒烟测试")
    parser.add_argument("--base", default="https://localhost")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--requests", type=int, default=60, help="每轮请求数（轮询 5 个只读接口）")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--json-out", default="")
    parser.add_argument("--username", default=os.environ.get("AI_EDU_DEMO_USER", "teacher"))
    parser.add_argument("--password", default=os.environ.get("AI_EDU_DEMO_PASSWORD", ""))
    args = parser.parse_args(argv)

    cookie = ""
    if args.password:
        cookie, login_err = _login(args.base, args.username, args.password, args.timeout)
        if login_err:
            print(f"login failed: user={args.username} {login_err}")
            return 1
        print(f"login ok: user={args.username}")
    else:
        print("warning: 未提供 --password / AI_EDU_DEMO_PASSWORD，受保护接口将返回 401")

    rounds_out = []
    all_latencies: list[float] = []
    total = 0
    failed = 0
    for r in range(1, args.rounds + 1):
        latencies: list[float] = []
        errors: list[dict[str, str]] = []
        for i in range(args.requests):
            path = ENDPOINTS[i % len(ENDPOINTS)]
            status, latency_ms, err = _one_request(args.base, path, args.timeout, cookie)
            latencies.append(latency_ms)
            all_latencies.append(latency_ms)
            total += 1
            if err:
                failed += 1
                errors.append({"path": path, "status": str(status), "error": err})
        rounds_out.append(
            {
                "round": r,
                "requests": args.requests,
                "failed": len(errors),
                "success_rate": round((args.requests - len(errors)) / args.requests * 100, 2),
                "p50_ms": round(statistics.median(latencies), 2),
                "p95_ms": round(_percentile(latencies, 95), 2),
                "max_ms": round(max(latencies), 2),
                "errors": errors[:5],
            }
        )
        print(
            f"round {r}: requests={args.requests} failed={len(errors)} "
            f"success={rounds_out[-1]['success_rate']}% p50={rounds_out[-1]['p50_ms']}ms "
            f"p95={rounds_out[-1]['p95_ms']}ms max={rounds_out[-1]['max_ms']}ms"
        )

    report = {
        "tested_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "base": args.base,
        "authenticated_as": args.username if cookie else None,
        "endpoints": ENDPOINTS,
        "rounds": rounds_out,
        "total_requests": total,
        "total_failed": failed,
        "success_rate": round((total - failed) / total * 100, 2) if total else 0.0,
        "overall_p50_ms": round(statistics.median(all_latencies), 2) if all_latencies else 0.0,
        "overall_p95_ms": round(_percentile(all_latencies, 95), 2),
        "all_ok": failed == 0,
    }
    print(
        f"total={total} failed={failed} success={report['success_rate']}% "
        f"p50={report['overall_p50_ms']}ms p95={report['overall_p95_ms']}ms all_ok={report['all_ok']}"
    )
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"json_out={out}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
