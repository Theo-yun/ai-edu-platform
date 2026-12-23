"""事件幂等、实名映射跳过、信号派生。"""

from packages.ai_edu.events import EVENT_CI_COMPLETED, EVENT_COMMIT_PUSHED, Event, ingest_events
from packages.ai_edu.signals import materialize, materialize_events, signal_digest


def test_duplicate_delivery_inserts_once(db):
    ev = Event(EVENT_COMMIT_PUSHED, "gitea", "2026-04-01T08:00:00Z", {"repo": "r", "branch": "main", "commits": []}, source_ref="r:push:abc")
    first = ingest_events(db, [ev])
    second = ingest_events(db, [ev])
    assert first.inserted == 1 and second.inserted == 0 and second.duplicates == 1
    assert db.query_one("SELECT COUNT(*) AS c FROM events")["c"] == 1


def test_signals_derived_and_unmapped_email_skipped(db):
    events = [
        Event(
            EVENT_COMMIT_PUSHED,
            "gitea",
            "2026-04-01T08:00:00Z",
            {
                "repo": "class-2301/project-a",
                "branch": "main",
                "commits": [
                    {"sha": "c1", "message": "init", "author_email": "alice@stu.edu.cn", "timestamp": "2026-04-01T08:00:00Z", "additions": 10, "deletions": 2, "files_changed": 3},
                    {"sha": "c2", "message": "anon", "author_email": "stranger@qq.com", "timestamp": "2026-04-01T08:01:00Z"},
                    {"sha": "c3", "message": "upper", "author_email": "BOB@stu.edu.cn", "timestamp": "2026-04-01T08:02:00Z"},
                ],
            },
            source_ref="r:push:head1",
        ),
        Event(
            EVENT_CI_COMPLETED,
            "gitea",
            "2026-04-01T08:05:00Z",
            {
                "repo": "class-2301/project-a",
                "run_id": 7,
                "workflow": "ci",
                "commit_sha": "c1",
                "conclusion": "failure",
                "duration_ms": 5000,
                "actor_email": "",
                "commit_author_email": "alice@stu.edu.cn",
                "tests_total": 12,
                "tests_failed": 2,
            },
            source_ref="r:run:7",
        ),
        Event(
            EVENT_CI_COMPLETED,
            "gitea",
            "2026-04-01T08:06:00Z",
            {"repo": "class-2301/project-a", "run_id": 8, "conclusion": "success", "actor_email": "ghost@qq.com", "commit_author_email": ""},
            source_ref="r:run:8",
        ),
    ]
    ingest_events(db, events)
    signals_count, skips_count = materialize(db)
    # 3 commits: only c1 + c3 mapped; 2 CI runs: only run 7 mapped → 3 signals, 2 skips
    assert signals_count == 3
    assert skips_count == 2
    rows = db.query("SELECT signal_type, account, repo, payload FROM signals ORDER BY signal_id")
    types = [r["signal_type"] for r in rows]
    assert types.count("code_commit") == 2 and types.count("build_test") == 1
    by_account = {r["account"] for r in rows}
    assert by_account == {"alice", "bob"}
    # 未映射邮箱绝不生成任何信号
    for row in rows:
        assert "stranger" not in row["payload"] and "ghost" not in row["payload"]
    skip_emails = {r["email"] for r in db.query("SELECT email FROM identity_skips")}
    assert skip_emails == {"stranger@qq.com", "ghost@qq.com"}
    digest = signal_digest(db)
    assert digest["code_commit"] == 2 and digest["build_test"] == 1


def test_ci_signal_skips_conflicting_actor_and_author(db):
    events = [
        Event(
            EVENT_CI_COMPLETED,
            "gitea",
            "2026-04-01T08:05:00Z",
            {
                "repo": "class-2301/project-a",
                "run_id": 9,
                "conclusion": "success",
                "actor_email": "alice@stu.edu.cn",
                "commit_author_email": "bob@stu.edu.cn",
            },
            source_ref="r:run:9",
        ),
    ]
    # 两名已映射学生同时出现在操作者和作者字段时应拒绝归属，不能猜测。
    ingest_events(db, events[:1])
    assert materialize(db) == (0, 1)
    assert db.query_one("SELECT reason FROM identity_skips")["reason"] == "identity_conflict"


def test_incremental_materialize_is_idempotent_and_does_not_rebuild_existing_rows(db):
    # 模拟上次事件写入成功但派生结果未生成，重复投递仍可补齐。
    event = Event(
        EVENT_CI_COMPLETED,
        "gitea",
        "2026-04-01T08:05:00Z",
        {
            "repo": "class-2301/project-a",
            "run_id": 77,
            "conclusion": "success",
            "actor_email": "",
            "commit_author_email": "alice@stu.edu.cn",
        },
        source_ref="r:run:77",
    )
    ingest_events(db, [event])
    event.finalize()
    assert materialize_events(db, [event.event_id]) == (1, 0)
    assert materialize_events(db, [event.event_id]) == (0, 0)
    assert db.query_one("SELECT COUNT(*) AS n FROM signals WHERE signal_id = ?", ["build_test:class-2301/project-a:77"])["n"] == 1

    # 增量物化不能像全量重建那样删除缓存之外的历史行。
    db.execute(
        "INSERT INTO signals (signal_id, signal_type, account, repo, occurred_at, source_event_id, payload) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ["sentinel", "code_commit", "alice", "r", "2026-04-01T00:00:00Z", "evt-sentinel", "{}"],
    )
    another = Event(
        EVENT_COMMIT_PUSHED,
        "gitea",
        "2026-04-02T08:00:00Z",
        {
            "repo": "class-2301/project-a",
            "branch": "main",
            "commits": [{"sha": "c-new", "author_email": "alice@stu.edu.cn", "timestamp": "2026-04-02T08:00:00Z"}],
        },
        source_ref="r:push:c-new",
    )
    ingest_events(db, [another])
    another.finalize()
    assert materialize_events(db, [another.event_id])[0] == 1
    assert db.query_one("SELECT COUNT(*) AS n FROM signals WHERE signal_id = 'sentinel'")["n"] == 1
