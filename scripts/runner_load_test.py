#!/usr/bin/env python3
"""Runner 并发压测：准备临时学生仓库、同刻提交、采集 action_run 排队与运行结果。"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import json
import math
import os
import pathlib
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any


def load_env(path: pathlib.Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.strip() and not raw.lstrip().startswith("#") and "=" in raw:
            key, value = raw.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def api(base: str, token: str, method: str, path: str, payload: Any = None, timeout: float = 30.0) -> tuple[int, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        base.rstrip("/") + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"token {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except ValueError:
            body = raw
        return exc.code, body


def psql_rows(sql: str) -> list[list[str]]:
    output = subprocess.check_output(
        [
            "docker",
            "exec",
            "ai-edu-postgres-1",
            "psql",
            "-U",
            "ai_edu",
            "-d",
            "ai_edu",
            "-At",
            "-F",
            "\t",
            "-c",
            sql,
        ],
        text=True,
    )
    return [line.split("\t") for line in output.splitlines() if line.strip()]


def percentile(values: list[int], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(p * len(ordered)) - 1))
    return float(ordered[index])


def setup_repo(
    base: str,
    token: str,
    webhook_secret: str,
    student: dict[str, str],
    repo: str,
) -> dict[str, Any]:
    owner = student["account"]
    code, _ = api(base, token, "GET", f"/api/v1/repos/{owner}/{repo}")
    created = False
    if code == 404:
        code, body = api(
            base,
            token,
            "POST",
            "/api/v1/repos/class-2301/template-python/generate",
            {
                "owner": owner,
                "name": repo,
                "private": False,
                "description": "Runner 30 并发压测临时仓库",
                "git_content": True,
                "git_hooks": False,
                "topics": False,
                "git_label": False,
                "webhook": False,
                "avatar": False,
            },
        )
        if code not in (200, 201):
            return {"ok": False, "owner": owner, "error": f"generate HTTP {code}: {str(body)[:120]}"}
        created = True
    elif code != 200:
        return {"ok": False, "owner": owner, "error": f"lookup HTTP {code}"}

    webhook_url = "http://ai-edu:8080/webhooks/gitea"
    code, hooks = api(base, token, "GET", f"/api/v1/repos/{owner}/{repo}/hooks")
    if code != 200 or not isinstance(hooks, list):
        return {"ok": False, "owner": owner, "error": f"hooks HTTP {code}"}
    if not any((item.get("config") or {}).get("url") == webhook_url for item in hooks):
        code, body = api(
            base,
            token,
            "POST",
            f"/api/v1/repos/{owner}/{repo}/hooks",
            {
                "type": "gitea",
                "active": True,
                "events": ["push"],
                "config": {"url": webhook_url, "content_type": "json", "secret": webhook_secret},
            },
        )
        if code not in (200, 201):
            return {"ok": False, "owner": owner, "error": f"hook HTTP {code}: {str(body)[:120]}"}

    for name, value in (
        ("AI_EDU_WEBHOOK_SECRET", webhook_secret),
        ("STUDENT_EMAIL", student["email"]),
    ):
        code, body = api(
            base,
            token,
            "PUT",
            f"/api/v1/repos/{owner}/{repo}/actions/secrets/{urllib.parse.quote(name, safe='')}",
            {"data": value},
        )
        if code not in (200, 201, 204):
            return {"ok": False, "owner": owner, "error": f"secret {name} HTTP {code}: {str(body)[:120]}"}

    code, info = api(base, token, "GET", f"/api/v1/repos/{owner}/{repo}")
    if code != 200 or not isinstance(info, dict):
        return {"ok": False, "owner": owner, "error": f"repo info HTTP {code}"}
    return {"ok": True, "owner": owner, "repo_id": int(info["id"]), "created": created}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--repo", default="loadtest-20261230")
    parser.add_argument("--report", required=True)
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--recreate", action="store_true")
    parser.add_argument("--restart-runner", action="store_true")
    args = parser.parse_args()

    repo = pathlib.Path(__file__).resolve().parents[1]
    env_path = repo / "deploy/compose/.env"
    env = load_env(env_path) if env_path.exists() else {}
    token = os.environ.get("GITEA_ADMIN_TOKEN") or env["GITEA_ADMIN_TOKEN"]
    webhook_secret = os.environ.get("AI_EDU_WEBHOOK_SECRET") or env["AI_EDU_WEBHOOK_SECRET"]
    base = os.environ.get("GITEA_BASE_URL") or "http://127.0.0.1:3000"
    if args.restart_runner:
        print("[runner] restarting inside the same WSL runtime", flush=True)
        subprocess.run(["docker", "restart", "ai-edu-gitea-runner-1"], check=True, stdout=subprocess.DEVNULL)
        time.sleep(8)

    rows = psql_rows(
        "SELECT username,email,display_name,account FROM users "
        "WHERE role='student' AND active=1 AND LEFT(username, 7)='stu2301' "
        f"ORDER BY username LIMIT {int(args.count)}"
    )
    students = [
        {"username": row[0], "email": row[1], "display_name": row[2], "account": row[3]}
        for row in rows
    ]
    if len(students) != args.count:
        raise SystemExit(f"需要 {args.count} 名学生，实际 {len(students)}")

    if args.recreate:
        print(f"[reset] deleting existing {args.repo} repositories and old runs", flush=True)
        for student in students:
            api(base, token, "DELETE", f"/api/v1/repos/{student['account']}/{args.repo}")

    print(f"[setup] preparing {len(students)} repositories: {repo}", flush=True)
    prepared: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = [
            pool.submit(setup_repo, base, token, webhook_secret, student, args.repo)
            for student in students
        ]
        for future in concurrent.futures.as_completed(futures):
            item = future.result()
            prepared.append(item)
    failures = [item for item in prepared if not item.get("ok")]
    if failures:
        print(json.dumps(failures, ensure_ascii=False), flush=True)
        return 1
    print(f"[setup] ready={len(prepared)}", flush=True)

    barrier = threading.Barrier(len(students))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    def submit(student: dict[str, str]) -> dict[str, Any]:
        owner = student["account"]
        code, current = api(
            base,
            token,
            "GET",
            f"/api/v1/repos/{owner}/{args.repo}/contents/README.md?ref=main",
        )
        if code != 200 or not isinstance(current, dict):
            return {"owner": owner, "http": code, "started": time.time(), "error": f"read README HTTP {code}"}
        original = base64.b64decode(current.get("content") or "").decode("utf-8", errors="replace")
        payload = {
            "content": base64.b64encode(
                f"{original.rstrip()}\n\n<!-- runner load test {stamp} {owner} -->\n".encode()
            ).decode(),
            "message": f"test: runner concurrent load {stamp}",
            "branch": "main",
            "sha": current["sha"],
            "author": {"name": student["display_name"], "email": student["email"]},
        }
        barrier.wait(timeout=60)
        started = time.time()
        code, body = api(
            base,
            token,
            "PUT",
            f"/api/v1/repos/{owner}/{args.repo}/contents/README.md",
            payload,
            timeout=60.0,
        )
        return {"owner": owner, "http": code, "started": started, "error": "" if code in (200, 201) else str(body)[:160]}

    print("[submit] barrier release: all 30 pushes at once", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(students)) as pool:
        submissions = list(pool.map(submit, students))
    submit_failures = [item for item in submissions if item["http"] not in (200, 201)]
    print(f"[submit] accepted={len(submissions) - len(submit_failures)} failed={len(submit_failures)}", flush=True)

    deadline = time.time() + args.timeout
    last_count = -1
    runs: list[list[str]] = []
    while time.time() < deadline:
        runs = psql_rows(
            "SELECT id,repo_id,status,created,started,stopped,commit_sha,title "
            "FROM action_run WHERE repo_id IN "
            f"(SELECT id FROM repository WHERE name='{args.repo}') ORDER BY id"
        )
        terminal = [row for row in runs if int(row[2]) in (1, 2, 3, 4)]
        if len(terminal) != last_count:
            last_count = len(terminal)
            print(f"[poll] total={len(runs)} terminal={len(terminal)}", flush=True)
        if len(runs) >= len(students) and len(terminal) == len(runs):
            break
        time.sleep(5)

    records = []
    for row in runs:
        run_id, repo_id, status, created, started, stopped = map(int, row[:6])
        records.append(
            {
                "run_id": run_id,
                "repo_id": repo_id,
                "status": status,
                "created": created,
                "started": started or None,
                "stopped": stopped or None,
                "queue_seconds": started - created if started else None,
                "run_seconds": stopped - started if started and stopped else None,
                "total_seconds": stopped - created if stopped else None,
                "commit_sha": row[6],
                "title": row[7],
            }
        )
    queues = [item["queue_seconds"] for item in records if item["queue_seconds"] is not None]
    durations = [item["run_seconds"] for item in records if item["run_seconds"] is not None]
    summary = {
        "submitted": args.count,
        "push_accepted": len(submissions) - len(submit_failures),
        "runs_created": len(records),
        "terminal": sum(item["status"] in (1, 2, 3, 4) for item in records),
        "success": sum(item["status"] == 1 for item in records),
        "failed": sum(item["status"] == 2 for item in records),
        "cancelled": sum(item["status"] == 3 for item in records),
        "queue_p50_seconds": percentile(queues, 0.50),
        "queue_p95_seconds": percentile(queues, 0.95),
        "queue_max_seconds": max(queues) if queues else None,
        "run_p95_seconds": percentile(durations, 0.95),
        "run_max_seconds": max(durations) if durations else None,
    }
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": args.count,
        "temporary_repo": args.repo,
        "runner_id": "runner-cpu-1",
        "configured_capacity": 2,
        "submission_failures": submit_failures,
        "summary": summary,
        "runs": records,
        "submissions": submissions,
    }
    report_path = pathlib.Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("[summary] " + json.dumps(summary, ensure_ascii=False), flush=True)
    print(f"[report] {report_path}", flush=True)

    if not args.keep:
        print("[cleanup] deleting temporary repositories", flush=True)
        for student in students:
            code, _ = api(base, token, "DELETE", f"/api/v1/repos/{student['account']}/{args.repo}")
            if code not in (204, 404):
                print(f"[cleanup-warn] {student['account']}/{args.repo} HTTP {code}", flush=True)
    return 0 if summary["runs_created"] >= args.count and summary["terminal"] >= args.count else 2


if __name__ == "__main__":
    raise SystemExit(main())
