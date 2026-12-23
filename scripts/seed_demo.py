"""写入演示数据：实名身份、考试题、Gitea 事件流，并物化标准信号。

用法：python scripts/seed_demo.py [--db URL] [--reset]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.ai_edu.config import get_settings  # noqa: E402
from packages.ai_edu.db import Database  # noqa: E402
from packages.ai_edu.events import (  # noqa: E402
    EVENT_CI_COMPLETED,
    EVENT_COMMIT_PUSHED,
    Event,
    ingest_events,
    sha256_hex,  # noqa: E402
)
from packages.ai_edu.signals import materialize  # noqa: E402

IDENTITIES = [
    ("alice@stu.edu.cn", "alice", "2328921001", "林晓"),
    ("bob@stu.edu.cn", "bob", "2328921002", "陈默"),
    ("carol@stu.edu.cn", "carol", "2328921003", "苏然"),
    ("dave@stu.edu.cn", "dave", "2328921004", "周远"),
    ("erin@stu.edu.cn", "erin", "2328921005", "许清"),
]

QUESTIONS = [
    ("q1", "midterm-2026", "TCP 三次握手中，服务器回复的第二个报文段的标志位是什么？", "SYN-ACK", 20),
    ("q2", "midterm-2026", "HTTP 状态码 404 表示什么？请写出英文标准短语。", "Not Found", 20),
    ("q3", "midterm-2026", "子网掩码 255.255.255.192 对应的 CIDR 前缀长度是多少？", "/26", 20),
    ("q4", "midterm-2026", "DNS 默认使用的 UDP 端口号是多少？", "53", 20),
    ("q5", "midterm-2026", "在 Linux 中查看监听端口的命令 ss 的常用参数组合是什么？（写 ss -lnt 即可）", "ss -lnt", 20),
]


def build_events() -> list[Event]:
    events: list[Event] = []
    repos = ["class-2301/project-a", "class-2301/project-b", "class-2301/project-c"]
    for i, (email, account, _, _) in enumerate(IDENTITIES[:4]):
        repo = repos[i % len(repos)]
        commit = {
            "sha": sha256_hex(f"demo-commit-{i}")[:40],
            "message": f"feat: 完成实验 {i + 1} 核心功能",
            "author_email": email,
            "author_name": account,
            "timestamp": f"2026-04-{10 + i:02d}T08:00:00Z",
            "additions": 120 + i * 15,
            "deletions": 10 + i * 3,
            "files_changed": 4 + i,
        }
        events.append(
            Event(
                EVENT_COMMIT_PUSHED,
                "gitea",
                commit["timestamp"],
                {"repo": repo, "branch": "main", "commits": [commit], "delivery_id": f"seed-push-{i}"},
                actor_email=email,
                source_ref=f"{repo}:{commit['sha']}",
            )
        )
        for j, conclusion in enumerate(("success", "failure" if i == 1 else "success")):
            events.append(
                Event(
                    EVENT_CI_COMPLETED,
                    "gitea",
                    f"2026-04-{10 + i:02d}T08:{10 + j * 5:02d}:00Z",
                    {
                        "repo": repo,
                        "run_id": 1000 + i * 10 + j,
                        "workflow": "ci",
                        "commit_sha": commit["sha"],
                        "conclusion": conclusion,
                        "duration_ms": 42000 + i * 1000 + j * 500,
                        "tests_total": 18,
                        "tests_failed": 0 if conclusion == "success" else 2,
                        "coverage": 86.5 if conclusion == "success" else 71.2,
                        "actor_email": email,
                        "commit_author_email": email,
                    },
                    source_ref=f"{repo}:run:{1000 + i * 10 + j}",
                )
            )
    # 未实名邮箱（应被跳过并留痕）
    events.append(
        Event(
            EVENT_COMMIT_PUSHED,
            "gitea",
            "2026-04-14T09:00:00Z",
            {
                "repo": "class-2301/project-a",
                "branch": "main",
                "commits": [
                    {
                        "sha": sha256_hex("unknown")[:40],
                        "message": "chore: 未绑定邮箱的提交",
                        "author_email": "unknown@qq.com",
                        "timestamp": "2026-04-14T09:00:00Z",
                    }
                ],
            },
            source_ref="seed-unknown",
        )
    )
    return events


def seed(db: Database) -> dict:
    db.init_schema()
    for row in IDENTITIES:
        db.insert_ignore(
            "identities",
            {"email": row[0], "account": row[1], "student_no": row[2], "display_name": row[3]},
            ["email"],
        )
    for row in QUESTIONS:
        db.insert_ignore(
            "exam_questions",
            {"question_id": row[0], "exam_id": row[1], "prompt": row[2], "answer_key": row[3], "points": row[4]},
            ["question_id"],
        )
    db.insert_ignore(
        "exams",
        {
            "exam_id": "midterm-2026",
            "title": "网络工程期中测验",
            "description": "演示考试：支持服务端草稿、限时自动交卷与幂等提交。",
            "start_at": "2020-01-01T00:00:00Z",
            "end_at": "2099-12-31T23:59:59Z",
            "duration_minutes": 30,
            "attempts_allowed": 1,
            "result_policy": "immediate",
            "shuffle_questions": 0,
            "published": 1,
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
        },
        ["exam_id"],
    )
    result = ingest_events(db, build_events())
    signals, skips = materialize(db)
    return {"events_inserted": result.inserted, "duplicates": result.duplicates, "signals": signals, "identity_skips": skips}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=None)
    parser.add_argument("--reset", action="store_true", help="清空 events/signals 后重新写入")
    args = parser.parse_args(argv)
    db = Database(args.db or get_settings().db_url)
    db.init_schema()
    if args.reset:
        with db.connect() as conn:
            for table in ("signals", "identity_skips", "events", "identity_skips"):
                conn.execute(f"DELETE FROM {table}")
    summary = seed(db)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
