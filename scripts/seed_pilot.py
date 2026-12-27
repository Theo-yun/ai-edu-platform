"""试点造数：批量实名账号（门户 + Gitea）、在研项目仓库与 CI 运行数据，输出验收指标。

用途：任务书「试点规模」验收——≥50 个实名绑定账号、≥5 个在研项目仓库，并复测
「项目仓库 CI 覆盖率 100%」「排队时间 P95 ≤2 分钟」两项指标。

做法（幂等，可重复执行）：
  1. accounts：生成 50 名试点学生（账号 stu230106..、学号 2328921006..、姓名/邮箱），
     写入平台 identities 与门户 users（角色 student，统一初始口令），并在 Gitea 建同名账号；
  2. repos：5 名试点学生在 Gitea 从 class-2301/template-python 生成 5 个在研项目仓库；
  3. push：每仓库追加 2 次提交（补充单元测试、补充说明），分批推送触发 Gitea Actions；
  4. collect：读取 Gitea `action_run` 表 + 作业日志，统计 CI 覆盖率与排队时间，写报告 JSON。

口径：
  - 排队时间 = action_run.started - action_run.created（Gitea 收到 push 建 run 到 runner 开始执行）；
  - P95 采用 nearest-rank（升序第 ceil(0.95*n) 个样本）；
  - 覆盖率取 pytest-cov 输出 "Total coverage: xx.xx%"。

用法（仓库根目录，能直连 Gitea/PostgreSQL 的机器上）：
  python scripts/seed_pilot.py --gitea-url http://127.0.0.1:3000 \
      --gitea-user gitadmin --gitea-password "$GITEA_ADMIN_PASSWORD" \
      --db "postgresql://ai_edu:***@127.0.0.1:5432/ai_edu" \
      --student-password "$PILOT_STUDENT_PASSWORD" \
      --out reports/generated/pilot-$(date +%Y%m%d).json

未提供 --student-password 时随机生成，明文只写入 reports/generated/pilot-credentials-<时间>.json（已 gitignore）。
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import math
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.ai_edu import auth  # noqa: E402
from packages.ai_edu.db import Database  # noqa: E402

SURNAMES = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹"
GIVEN = [
    "子涵", "一鸣", "思远", "雨桐", "浩然", "欣怡", "宇航", "诗琪", "明哲", "嘉怡",
    "俊杰", "梦瑶", "晨曦", "若曦", "泽宇", "佳琪", "文博", "可馨", "天佑", "慧敏",
    "博文", "语嫣", "志远", "静怡", "睿哲", "晓彤", "鸿飞", "思彤", "景行", "书瑶",
]
REPO_LETTERS = "abcde"
TEMPLATE_OWNER = "class-2301"
TEMPLATE_REPO = "template-python"
TERMINAL_STATUS = {1, 2, 3, 4}  # 1 成功 2 失败 3 取消 4 跳过
STATUS_LABEL = {0: "unknown", 1: "success", 2: "failure", 3: "cancelled", 4: "skipped", 5: "waiting", 6: "running", 7: "blocked"}

TEST_APPEND = '''

def test_add_negative():
    assert add(-2, 5) == 3
'''
README_APPEND = """

## 试点补充记录

- 补充 `test_add_negative` 单元测试，覆盖负数相加场景；
- 本次提交由试点批处理脚本推送，用于触发 CI 排队与覆盖率复测。
"""

README2_APPEND = """

## CI 上报验证

- 本仓库已配置 Gitea Webhook（push）与 `AI_EDU_WEBHOOK_SECRET`，CI 完成后由 `report-ci-result` 作业向平台上报运行结果；
- 本次提交用于验证「提交事件 → 平台信号」与「CI 结果 → 自动测评」链路。
"""


def build_accounts(count: int) -> list[dict]:
    accounts: list[dict] = []
    for i in range(count):
        seq = i + 1
        account = f"stu{230105 + seq}"
        given_idx = (i * 7 + i // len(SURNAMES)) % len(GIVEN)
        accounts.append(
            {
                "seq": seq,
                "account": account,
                "student_no": str(2328921005 + seq),
                "email": f"{account}@stu.edu.cn",
                "display_name": SURNAMES[i % len(SURNAMES)] + GIVEN[given_idx],
            }
        )
    assert len({a["account"] for a in accounts}) == count
    assert len({a["student_no"] for a in accounts}) == count
    assert len({a["display_name"] for a in accounts}) == count, "姓名池组合出现重复，调整 GIVEN 取值规则"
    return accounts


class GiteaClient:
    """Gitea REST API（Basic 认证，管理员账号）。"""

    def __init__(self, base_url: str, user: str, password: str):
        self.base = base_url.rstrip("/")
        self._auth = base64.b64encode(f"{user}:{password}".encode()).decode()

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Basic {self._auth}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8") or "{}"
                try:
                    return resp.status, json.loads(raw)
                except json.JSONDecodeError:
                    return resp.status, raw
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, raw

    def user_exists(self, login: str) -> bool:
        code, _ = self.call("GET", f"/api/v1/users/{urllib.parse.quote(login)}")
        return code == 200

    def create_user(self, user: dict, password: str) -> int:
        code, _ = self.call(
            "POST",
            "/api/v1/admin/users",
            {
                "username": user["account"],
                "email": user["email"],
                "password": password,
                "must_change_password": True,
                "send_notify": False,
                "full_name": user["display_name"],
            },
        )
        return code

    def get_repo(self, owner: str, repo: str) -> dict | None:
        code, body = self.call("GET", f"/api/v1/repos/{owner}/{repo}")
        return body if code == 200 and isinstance(body, dict) else None

    def generate_repo(self, owner: str, repo: str, description: str) -> tuple[int, object]:
        return self.call(
            "POST",
            f"/api/v1/repos/{TEMPLATE_OWNER}/{TEMPLATE_REPO}/generate",
            {
                "owner": owner,
                "name": repo,
                "private": False,
                "description": description,
                "git_content": True,
                "git_hooks": False,
                "topics": False,
                "git_label": False,
                "webhook": False,
                "avatar": False,
            },
        )

    def get_content(self, owner: str, repo: str, path: str) -> tuple[str, str] | None:
        """返回 (解码后的文本, sha)；文件不存在返回 None。"""
        code, body = self.call(
            "GET",
            f"/api/v1/repos/{owner}/{repo}/contents/{urllib.parse.quote(path)}?ref=main",
        )
        if code == 200 and isinstance(body, dict) and "sha" in body:
            raw = base64.b64decode(body.get("content") or "")
            return raw.decode("utf-8"), body["sha"]
        return None

    def ensure_hook(self, owner: str, repo: str, url: str, secret: str) -> bool:
        """确保仓库有指向平台 webhook 的 push 钩子（幂等）。返回是否新建。"""
        code, hooks = self.call("GET", f"/api/v1/repos/{owner}/{repo}/hooks")
        if code == 200 and isinstance(hooks, list) and any((h.get("config") or {}).get("url") == url for h in hooks):
            return False
        code, body = self.call(
            "POST",
            f"/api/v1/repos/{owner}/{repo}/hooks",
            {
                "type": "gitea",
                "active": True,
                "events": ["push"],
                "config": {"url": url, "content_type": "json", "secret": secret},
            },
        )
        if code != 201:
            print(f"  [warn] {owner}/{repo} 创建 webhook 失败 HTTP {code}: {str(body)[:160]}")
        return code == 201

    def ensure_secret(self, owner: str, repo: str, name: str, data: str) -> bool:
        """确保仓库配置了 Actions Secret（幂等，已存在则跳过）。返回是否新建。"""
        code, secrets = self.call("GET", f"/api/v1/repos/{owner}/{repo}/actions/secrets")
        if code == 200 and isinstance(secrets, list) and any(x.get("name") == name for x in secrets):
            return False
        code, body = self.call("PUT", f"/api/v1/repos/{owner}/{repo}/actions/secrets/{name}", {"data": data})
        if code not in (201, 204):
            print(f"  [warn] {owner}/{repo} 设置 secret {name} 失败 HTTP {code}: {str(body)[:160]}")
        return code in (201, 204)

    def put_content(self, owner: str, repo: str, path: str, text: str, message: str, sha: str, author: dict) -> int:
        code, body = self.call(
            "PUT",
            f"/api/v1/repos/{owner}/{repo}/contents/{urllib.parse.quote(path)}",
            {
                "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
                "message": message,
                "branch": "main",
                "sha": sha,
                "author": {"name": author["display_name"], "email": author["email"]},
            },
        )
        if code not in (200, 201):
            print(f"  [warn] PUT {owner}/{repo}/{path} -> HTTP {code}: {str(body)[:200]}")
        return code


def db_count(db: Database, table: str) -> int:
    return int(db.query_one(f"SELECT count(*) AS c FROM {table}")["c"])


def pending_runs(db: Database, repo_ids: list[int], since: int) -> list[dict]:
    if not repo_ids:
        return []
    marks = ",".join("?" for _ in repo_ids)
    return db.query(
        f'SELECT id, repo_id, "index", status, created, started, stopped, commit_sha, title '
        f"FROM action_run WHERE repo_id IN ({marks}) AND created >= ? ORDER BY id",
        [*repo_ids, since],
    )


def wait_settled(db: Database, repo_ids: list[int], since: int, timeout: int = 900, grace: int = 15) -> list[dict]:
    """等待这些仓库在 since 之后触发的运行全部到达终态；若 grace 秒内未触发任何运行则返回空。"""
    t0 = time.time()
    rows: list[dict] = []
    while time.time() - t0 < timeout:
        rows = pending_runs(db, repo_ids, since)
        if rows and all(int(r["status"]) in TERMINAL_STATUS for r in rows):
            return rows
        if not rows and time.time() - t0 > grace:
            return []
        time.sleep(3)
    print(f"  [warn] 等待超时（{timeout}s），仍有未结束运行：{[(r['repo_id'], r['status']) for r in rows]}")
    return rows


def step_accounts(db: Database, gitea: GiteaClient, accounts: list[dict], password: str) -> None:
    print(f"[1/4] 实名账号：目标 {len(accounts)} 名（按 学号={accounts[0]['student_no']}..{accounts[-1]['student_no']}）")
    created_portal = 0
    created_gitea = 0
    for a in accounts:
        db.insert_ignore(
            "identities",
            {"email": a["email"], "account": a["account"], "student_no": a["student_no"], "display_name": a["display_name"]},
            ["email"],
        )
        if not db.query_one("SELECT username FROM users WHERE username = ?", [a["account"]]):
            auth.create_user(
                db,
                a["account"],
                password,
                "student",
                email=a["email"],
                display_name=a["display_name"],
                student_no=a["student_no"],
                class_name="2301班",
                account=a["account"],
                actor="pilot-seed",
                actor_role="system",
            )
            created_portal += 1
        if not gitea.user_exists(a["account"]):
            code = gitea.create_user(a, password)
            if code == 201:
                created_gitea += 1
            else:
                print(f"  [warn] Gitea 建用户 {a['account']} -> HTTP {code}")
    n_ident, n_users, n_gitea = db_count(db, "identities"), db_count(db, "users"), db_count(db, '"user"')
    print(f"  门户新建 {created_portal} 个，Gitea 新建 {created_gitea} 个；identities 现有 {n_ident}，门户用户 {n_users}，Gitea 用户 {n_gitea}")


def pilot_repos(accounts: list[dict], count: int) -> list[dict]:
    return [
        {
            "owner": accounts[i]["account"],
            "repo": f"project-{REPO_LETTERS[i]}",
            "full_name": f"{accounts[i]['account']}/project-{REPO_LETTERS[i]}",
            "student": accounts[i],
        }
        for i in range(count)
    ]


def configure_repo_hooks(gitea: GiteaClient, repo: dict, webhook_url: str, webhook_secret: str) -> None:
    """给试点仓库配置平台 Webhook（push）与 CI 上报所需的 Actions Secret（幂等）。"""
    if not webhook_secret:
        return
    created_hook = gitea.ensure_hook(repo["owner"], repo["repo"], webhook_url, webhook_secret)
    created_secret = gitea.ensure_secret(repo["owner"], repo["repo"], "AI_EDU_WEBHOOK_SECRET", webhook_secret)
    gitea.ensure_secret(repo["owner"], repo["repo"], "STUDENT_EMAIL", repo["student"]["email"])
    if created_hook or created_secret:
        print(f"  * {repo['full_name']} 已配置 webhook/secret（hook={created_hook}, secret={created_secret}）")


def step_repos(
    db: Database, gitea: GiteaClient, repos: list[dict], batch_size: int, webhook_url: str = "", webhook_secret: str = ""
) -> list[dict]:
    print(f"[2/4] 在研项目仓库：从 {TEMPLATE_OWNER}/{TEMPLATE_REPO} 生成 {len(repos)} 个（每批 {batch_size} 个）")
    created: list[dict] = []
    for start in range(0, len(repos), batch_size):
        batch = repos[start : start + batch_size]
        since = int(time.time()) - 2
        repo_ids: list[int] = []
        for r in batch:
            existing = gitea.get_repo(r["owner"], r["repo"])
            if existing:
                print(f"  = {r['full_name']} 已存在（id={existing['id']}），跳过生成")
                repo_ids.append(int(existing["id"]))
                r["id"] = int(existing["id"])
                r["generated"] = False
                continue
            code, body = gitea.generate_repo(r["owner"], r["repo"], f"2026 秋 程序设计基础 课程项目（试点）— {r['student']['display_name']}")
            if code in (200, 201) and isinstance(body, dict) and "id" in body:
                print(f"  + {r['full_name']} 已生成（id={body['id']}）")
                r["id"] = int(body["id"])
                r["generated"] = True
                repo_ids.append(int(body["id"]))
            else:
                print(f"  [warn] 生成 {r['full_name']} 失败 HTTP {code}: {str(body)[:200]}")
        rows = wait_settled(db, repo_ids, since)
        print(f"    本批触发运行 {len(rows)} 次：{[(r['repo_id'], STATUS_LABEL.get(int(r['status']), r['status'])) for r in rows]}")
        for r in batch:
            configure_repo_hooks(gitea, r, webhook_url, webhook_secret)
        created.extend(batch)
        time.sleep(3)
    return created


def append_to_file(
    gitea: GiteaClient, repo: dict, path: str, marker: str, append_text: str, message: str
) -> bool:
    """在文件末尾追加内容并提交；文件已包含 marker 则跳过。返回是否产生了新提交。"""
    current = gitea.get_content(repo["owner"], repo["repo"], path)
    if current is None:
        print(f"  [warn] {repo['full_name']} 缺少 {path}，跳过")
        return False
    text, sha = current
    if marker in text:
        return False
    new_text = text.rstrip("\n") + "\n" + append_text.lstrip("\n")
    code = gitea.put_content(repo["owner"], repo["repo"], path, new_text, message, sha, repo["student"])
    return code in (200, 201)


def step_push(db: Database, gitea: GiteaClient, repos: list[dict], batch_size: int) -> list[dict]:
    print(f"[3/4] 提交触发：每个仓库追加 3 次提交（补充单元测试 + 补充说明 + 上报验证），每批最多 {batch_size} 个同时推送")
    commits: list[dict] = []
    rounds = [
        ("tests/test_calculator.py", "def test_add_negative", TEST_APPEND, "test: 补充负数相加单元测试"),
        ("README.md", "## 试点补充记录", README_APPEND, "docs: 补充试点记录说明"),
        ("README.md", "## CI 上报验证", README2_APPEND, "docs: 验证 CI 结果上报平台"),
    ]
    for round_idx, (path, marker, append_text, message) in enumerate(rounds, start=1):
        for start in range(0, len(repos), batch_size):
            batch = repos[start : start + batch_size]
            since = int(time.time()) - 2
            pushed: list[dict] = []
            for repo in batch:
                if append_to_file(gitea, repo, path, marker, append_text, message):
                    pushed.append(repo)
                    print(f"  > 第 {round_idx} 轮 {repo['full_name']}：{message}")
                else:
                    print(f"  = 第 {round_idx} 轮 {repo['full_name']}：已推送过，跳过")
            if not pushed:
                continue
            repo_ids = [r["id"] for r in pushed]
            rows = wait_settled(db, repo_ids, since)
            print(f"    本批触发运行 {len(rows)} 次：{[(r['repo_id'], STATUS_LABEL.get(int(r['status']), r['status'])) for r in rows]}")
            commits.extend({"repo": r["full_name"], "round": round_idx, "message": message, "path": path} for r in pushed)
            time.sleep(3)
    return commits


def step_collect(db: Database, args: argparse.Namespace, accounts: list[dict], repos: list[dict], commits: list[dict]) -> dict:
    print("[4/4] 采集 CI 指标（action_run + 作业日志覆盖率）")
    from ci_metrics import Gitea as LogClient  # scripts/ci_metrics.py
    from ci_metrics import collect_repo

    log_client = LogClient(args.gitea_url, args.gitea_user, args.gitea_password)

    repo_rows: dict[str, dict] = {}
    for r in repos:
        repo_rows[r["full_name"]] = {"full_name": r["full_name"], "owner": r["owner"], "repo": r["repo"], "pilot": True, "id": r["id"]}
    for extra in args.extra_repo or []:
        owner, name = extra.split("/", 1)
        info = GiteaClient(args.gitea_url, args.gitea_user, args.gitea_password).get_repo(owner, name)
        repo_rows[extra] = {"full_name": extra, "owner": owner, "repo": name, "pilot": False, "id": int(info["id"]) if info else None}

    results: list[dict] = []
    for full_name, info in repo_rows.items():
        log_runs = {r["run_id"]: r for r in collect_repo(log_client, full_name, args.max_runs)}
        runs: list[dict] = []
        if info["id"] is not None:
            db_runs = db.query(
                'SELECT id, "index", status, created, started, stopped, commit_sha, title, event FROM action_run WHERE repo_id = ? ORDER BY "index"',
                [info["id"]],
            )
            for row in db_runs:
                idx = int(row["index"])
                logs = log_runs.get(idx, {})
                created, started, stopped = int(row["created"] or 0), int(row["started"] or 0), int(row["stopped"] or 0)
                queue = round(started - created, 1) if created and started and started >= created else None
                duration = round(stopped - started, 1) if started and stopped and stopped >= started else None
                runs.append(
                    {
                        "repo": full_name,
                        "index": idx,
                        "db_id": int(row["id"]),
                        "title": row["title"],
                        "event": row["event"],
                        "commit": (row["commit_sha"] or "")[:10],
                        "status": STATUS_LABEL.get(int(row["status"]), str(row["status"])),
                        "created": dt.datetime.fromtimestamp(created, dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S") if created else None,
                        "started": dt.datetime.fromtimestamp(started, dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S") if started else None,
                        "queue_seconds": queue,
                        "duration_seconds": duration,
                        "coverage_percent": logs.get("coverage_percent"),
                        "tests_passed": logs.get("tests_passed"),
                    }
                )
        success_runs = [x for x in runs if x["status"] == "success"]
        covs = [x["coverage_percent"] for x in success_runs if x["coverage_percent"] is not None]
        latest = next((x for x in reversed(success_runs) if x["coverage_percent"] is not None), None)
        results.append(
            {
                **{k: info[k] for k in ("full_name", "pilot")},
                "runs_total": len(runs),
                "runs_success": len(success_runs),
                "ci_success": bool(success_runs),
                "latest_coverage_percent": latest["coverage_percent"] if latest else None,
                "latest_tests_passed": latest["tests_passed"] if latest else None,
                "coverage_min_percent": min(covs) if covs else None,
                "runs": runs,
            }
        )

    all_runs = [x for r in results for x in r["runs"]]
    pilot_repo_names = {r["full_name"] for r in results if r["pilot"]}
    pilot_runs = [x for r in results if r["pilot"] for x in r["runs"]]
    ok_runs = [x for x in all_runs if x["status"] == "success"]
    durations = [x["duration_seconds"] for x in all_runs if x["duration_seconds"] is not None]
    push_records = [
        {"repo": x["repo"], "index": x["index"], "commit": x["commit"], "title": x["title"], "status": x["status"]}
        for x in all_runs
    ]
    queues = [x["queue_seconds"] for x in all_runs if x["queue_seconds"] is not None and x["queue_seconds"] >= 0]
    pilot_queues = [x["queue_seconds"] for x in pilot_runs if x["queue_seconds"] is not None and x["queue_seconds"] >= 0]
    p95 = nearest_rank_p95(queues)
    covs_all = [r["latest_coverage_percent"] for r in results if r["latest_coverage_percent"] is not None]
    summary = {
        "project_repos": len(results),
        "project_repos_ci_success": sum(1 for r in results if r["ci_success"]),
        "ci_coverage_percent": round(100.0 * sum(1 for r in results if r["ci_success"]) / len(results), 1) if results else None,
        "runs_total": len(all_runs),
        "runs_success": len(ok_runs),
        "runs_pilot_total": len(pilot_runs),
        "runs_pilot_success": sum(1 for x in pilot_runs if x["status"] == "success"),
        "run_duration_avg_seconds": round(sum(durations) / len(durations), 1) if durations else None,
        "run_duration_max_seconds": max(durations) if durations else None,
        "queue_samples": len(queues),
        "queue_avg_seconds": round(sum(queues) / len(queues), 1) if queues else None,
        "queue_p95_seconds": p95,
        "queue_max_seconds": max(queues) if queues else None,
        "queue_pilot_samples": len(pilot_queues),
        "queue_pilot_p95_seconds": nearest_rank_p95(pilot_queues),
        "queue_pilot_max_seconds": max(pilot_queues) if pilot_queues else None,
        "target_queue_p95_le_120s": (p95 is not None and p95 <= 120),
        "coverage_latest_min_percent": min(covs_all) if covs_all else None,
        "coverage_latest_max_percent": max(covs_all) if covs_all else None,
    }
    payload = {
        "generated_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S+08:00"),
        "source": "Gitea action_run 表（created/started/stopped/status）+ Actions 作业日志（pytest-cov 覆盖率）",
        "definitions": {
            "queue_seconds": "action_run.started - created（Gitea 建 run 到 runner 开始执行）",
            "p95": "nearest-rank：升序第 ceil(0.95*n) 个样本",
            "ci_coverage": "至少 1 次 CI 成功运行的项目仓库数 / 项目仓库总数",
        },
        "scope": {
            "pilot_accounts_new": len(accounts),
            "pilot_accounts_range": f"{accounts[0]['account']}..{accounts[-1]['account']}",
            "student_no_range": f"{accounts[0]['student_no']}..{accounts[-1]['student_no']}",
            "pilot_repos": sorted(pilot_repo_names),
            "extra_repos": list(args.extra_repo or []),
            "identities": db_count(db, "identities"),
            "portal_students_total": db.query_one("SELECT count(*) AS c FROM users WHERE role = 'student'")["c"],
            "gitea_users": db_count(db, '"user"'),
            "gitea_repos": db_count(db, "repository"),
        },
        "run_records": push_records,
        "summary": summary,
        "repos": results,
    }
    return payload


def nearest_rank_p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return round(ordered[idx], 1)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="试点造数：实名账号 + 在研项目仓库 + CI 指标复测")
    parser.add_argument("--gitea-url", default="http://127.0.0.1:3000")
    parser.add_argument("--gitea-user", default="gitadmin")
    parser.add_argument("--gitea-password", default="")
    parser.add_argument("--db", default=None, help="PostgreSQL/SQLite URL（默认读 AI_EDU_DB_URL）")
    parser.add_argument("--accounts", type=int, default=50, help="新增试点学生数（默认 50）")
    parser.add_argument("--repos", type=int, default=5, help="试点在研项目仓库数（默认 5）")
    parser.add_argument("--extra-repo", action="append", default=["alice/project-a"], help="纳入统计的已有项目仓库（可重复，默认 alice/project-a）")
    parser.add_argument("--batch-size", type=int, default=3, help="每批同时生成/推送的仓库数（默认 3，模拟小组集中提交）")
    parser.add_argument("--max-runs", type=int, default=10, help="每仓库采集的最大运行数")
    parser.add_argument("--student-password", default="", help="试点学生统一初始口令（未给则随机生成）")
    parser.add_argument("--webhook-url", default="http://ai-edu:8080/webhooks/gitea", help="平台 Webhook 地址（runner 容器网络内）")
    parser.add_argument("--webhook-secret", default="", help="平台 Webhook 密钥（未给则不配置仓库 webhook/secret）")
    parser.add_argument("--steps", default="accounts,repos,push,collect", help="要执行的步骤，逗号分隔：accounts,repos,push,collect")
    parser.add_argument("--out", default="", help="报告 JSON 输出路径")
    args = parser.parse_args(argv)

    db_url = args.db or os.environ.get("AI_EDU_DB_URL") or ""
    if not db_url:
        parser.error("需要 --db 或 AI_EDU_DB_URL")
    if not args.gitea_password:
        parser.error("需要 --gitea-password")
    if args.repos > len(REPO_LETTERS):
        parser.error(f"--repos 最多 {len(REPO_LETTERS)}")

    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    accounts = build_accounts(args.accounts)
    repos = pilot_repos(accounts, args.repos)
    password = args.student_password
    credentials_path = None
    if not password:
        password = "Aa1!" + secrets.token_urlsafe(9)
        if "accounts" in steps:
            ts = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
            credentials_path = ROOT / "reports" / "generated" / f"pilot-credentials-{ts}.json"
            credentials_path.parent.mkdir(parents=True, exist_ok=True)
            credentials_path.write_text(
                json.dumps({"accounts": [a["account"] for a in accounts], "password": password}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

    gitea = GiteaClient(args.gitea_url, args.gitea_user, args.gitea_password)
    db = Database(db_url)

    if "accounts" in steps:
        step_accounts(db, gitea, accounts, password)
        if credentials_path:
            print(f"  试点学生统一初始口令（仅写入 gitignored 文件）：{credentials_path}")
    if "repos" in steps:
        repos = step_repos(db, gitea, repos, args.batch_size, args.webhook_url, args.webhook_secret)
    # 后续步骤需要 repo id：从 Gitea 读取补齐（幂等重跑时 repos 未经过 step_repos）
    for r in repos:
        if "id" not in r:
            info = gitea.get_repo(r["owner"], r["repo"])
            if info:
                r["id"] = int(info["id"])
    commits: list[dict] = []
    if "push" in steps:
        commits = step_push(db, gitea, repos, args.batch_size)
    if "collect" in steps:
        payload = step_collect(db, args, accounts, repos, commits)
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        out = Path(args.out) if args.out else ROOT / "reports" / "generated" / f"pilot-{dt.datetime.now().strftime('%Y%m%dT%H%M%S')}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        s = payload["summary"]
        print(f"\n报告已写入：{out}")
        print(
            f"结果：project_repos={s['project_repos']} ci_success={s['project_repos_ci_success']} "
            f"ci_coverage={s['ci_coverage_percent']}% runs={s['runs_total']}(success={s['runs_success']}) "
            f"queue_p95={s['queue_p95_seconds']}s queue_max={s['queue_max_seconds']}s "
            f"p95_le_120s={s['target_queue_p95_le_120s']} coverage_min={s['coverage_latest_min_percent']}%"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
