"""从 Gitea Actions 记录中采集 CI 指标（排队时间、测试覆盖率），输出 JSON 供验收留档。

Gitea 1.22.3 没有 Actions 查询 API，本脚本通过登录网页 + 作业日志完成采集：
  - 排队时间：提交时间（commit committer date）→ runner 收到任务时间（作业日志首行时间戳）
  - 覆盖率：pytest-cov 输出中的 "Total coverage: xx.xx%"

用法：
  python scripts/ci_metrics.py --base-url http://127.0.0.1:3000 \
      --user gitadmin --password "$GITEA_ADMIN_PASSWORD" \
      --repo alice/project-a --out reports/generated/ci-metrics-$(date +%Y%m%d).json
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import re
import statistics
import urllib.parse
import urllib.request
from pathlib import Path

LOG_TS = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)")
COVERAGE = re.compile(r"Total coverage:\s*([\d.]+)%")
PASSED = re.compile(r"(\d+) passed")


def parse_iso(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


class Gitea:
    def __init__(self, base_url: str, user: str, password: str):
        self.base = base_url.rstrip("/")
        self.user = user
        self.password = password
        self._opener = None

    def login(self) -> None:
        import http.cookiejar

        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        html = opener.open(self.base + "/user/login", timeout=20).read().decode("utf-8", errors="replace")
        m = re.search(r'name="_csrf" value="([^"]+)"', html)
        csrf = m.group(1) if m else ""
        data = urllib.parse.urlencode({"user_name": self.user, "password": self.password, "_csrf": csrf}).encode()
        req = urllib.request.Request(self.base + "/user/login", data=data, method="POST")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        opener.open(req, timeout=20).read()
        self._opener = opener

    def get(self, path: str) -> str:
        if self._opener is None:
            self.login()
        return self._opener.open(self.base + path, timeout=20).read().decode("utf-8", errors="replace")

    def api(self, path: str) -> dict:
        token = base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
        req = urllib.request.Request(self.base + "/api/v1" + path)
        req.add_header("Authorization", "Basic " + token)
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode())

    def csrf_token(self) -> str:
        html = self.get("/user/settings")
        m = re.search(r"csrfToken: '([^']+)'", html)
        if not m:
            raise RuntimeError("无法从 /user/settings 取得 csrfToken")
        return m.group(1)

    def job_log(self, owner: str, repo: str, run_id: str, job_idx: int) -> str:
        return self.get(f"/{owner}/{repo}/actions/runs/{run_id}/jobs/{job_idx}/logs")


def collect_repo(client: Gitea, full_name: str, max_runs: int = 8) -> list[dict]:
    owner, repo = full_name.split("/", 1)
    html = client.get(f"/{owner}/{repo}/actions")
    run_ids: list[str] = []
    for rid in re.findall(rf'href="/{re.escape(owner)}/{re.escape(repo)}/actions/runs/(\d+)"', html):
        if rid not in run_ids:
            run_ids.append(rid)
    run_ids = run_ids[:max_runs]
    records: list[dict] = []
    for rid in run_ids:
        try:
            logs = client.job_log(owner, repo, rid, 1)
        except Exception:
            continue
        if not logs.strip():
            continue
        first_line = logs.splitlines()[0]
        ts_match = LOG_TS.match(first_line)
        # 作业日志里不一定含覆盖率（C++ 模板为编译测试）
        cov = COVERAGE.search(logs)
        passed = PASSED.search(logs)
        # 提交 sha：从运行详情页（jobs JSON）或提交列表匹配，这里用 actions 列表中的链接不可靠，改从 api 的 commits 反查时间不可行。
        # 直接通过 job 日志里的 "checkout" 线索拿不到 sha；改用 actions 列表页块内 commit 链接。
        block_start = html.find(f'/actions/runs/{rid}"')
        block = html[block_start : block_start + 6000] if block_start >= 0 else ""
        sha_match = re.search(rf'/{re.escape(owner)}/{re.escape(repo)}/commit/([0-9a-f]{{7,40}})', block)
        sha = sha_match.group(1) if sha_match else ""
        commit_time = None
        if sha:
            try:
                commit = client.api(f"/repos/{owner}/{repo}/git/commits/{sha}")["commit"]
                commit_time = commit["committer"]["date"]
            except Exception:
                commit_time = None
        queue_seconds = None
        if ts_match and commit_time:
            queue_seconds = round((parse_iso(ts_match.group(1)) - parse_iso(commit_time)).total_seconds(), 1)
        records.append(
            {
                "repo": full_name,
                "run_id": int(rid),
                "commit": sha[:10],
                "commit_time": commit_time,
                "task_received_at": ts_match.group(1) if ts_match else None,
                "queue_seconds": queue_seconds,
                "coverage_percent": float(cov.group(1)) if cov else None,
                "tests_passed": int(passed.group(1)) if passed else None,
            }
        )
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="采集 Gitea Actions 的 CI 指标")
    parser.add_argument("--base-url", default="http://127.0.0.1:3000")
    parser.add_argument("--user", default="gitadmin")
    parser.add_argument("--password", required=True)
    parser.add_argument("--repo", action="append", required=True, help="owner/repo，可重复")
    parser.add_argument("--max-runs", type=int, default=8)
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)

    client = Gitea(args.base_url, args.user, args.password)
    client.csrf_token()
    all_records: list[dict] = []
    for full_name in args.repo:
        all_records.extend(collect_repo(client, full_name, args.max_runs))

    queues = [r["queue_seconds"] for r in all_records if r["queue_seconds"] is not None and r["queue_seconds"] >= 0]
    coverages = [r["coverage_percent"] for r in all_records if r["coverage_percent"] is not None]
    summary = {
        "runs_collected": len(all_records),
        "queue_samples": len(queues),
        "queue_avg_seconds": round(statistics.mean(queues), 1) if queues else None,
        "queue_p95_seconds": round(max(queues), 1) if queues else None,
        "coverage_latest_percent": coverages[0] if coverages else None,
        "coverage_min_percent": min(coverages) if coverages else None,
        "target_queue_p95_le_120s": (round(max(queues), 1) <= 120) if queues else None,
    }
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "Gitea Actions 运行记录（actions 页面 + 作业日志）",
        "summary": summary,
        "runs": all_records,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
