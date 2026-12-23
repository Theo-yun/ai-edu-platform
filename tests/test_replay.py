"""重放一致性与“SQLite → PostgreSQL”迁移校验（同构双 SQLite 模拟跨库比对）。"""

from packages.ai_edu.events import EVENT_CI_COMPLETED, EVENT_COMMIT_PUSHED, Event, ingest_events
from packages.ai_edu.replay import digest_from_events, replay
from packages.ai_edu.signals import materialize, signal_digest


def _seed(db):
    ingest_events(
        db,
        [
            Event(
                EVENT_COMMIT_PUSHED,
                "gitea",
                "2026-04-01T08:00:00Z",
                {
                    "repo": "class-2301/project-a",
                    "branch": "main",
                    "commits": [
                        {"sha": "s1", "author_email": "alice@stu.edu.cn", "timestamp": "2026-04-01T08:00:00Z"},
                        {"sha": "s2", "author_email": "bob@stu.edu.cn", "timestamp": "2026-04-01T08:01:00Z"},
                        {"sha": "s3", "author_email": "nobody@x.com", "timestamp": "2026-04-01T08:02:00Z"},
                    ],
                },
                source_ref="r:push:1",
            ),
            Event(
                EVENT_CI_COMPLETED,
                "gitea",
                "2026-04-01T08:10:00Z",
                {"repo": "class-2301/project-a", "run_id": 9, "conclusion": "success", "commit_author_email": "bob@stu.edu.cn"},
                source_ref="r:run:9",
            ),
        ],
    )


def test_replay_is_deterministic_and_idempotent(db):
    _seed(db)
    materialize(db)
    before = signal_digest(db)
    report = replay(db)
    assert report["ok"] is True
    assert report["before"]["digest"] == report["after"]["digest"] == report["expected"]["digest"]
    again = replay(db)
    assert again["ok"] and again["after"]["digest"] == before["digest"]


def test_tampered_derived_table_detected_and_repaired(db):
    _seed(db)
    materialize(db)
    good = signal_digest(db)["digest"]
    # 人为破坏派生表（模拟迁移后残留脏数据）
    db.execute("DELETE FROM signals WHERE signal_type = 'build_test'")
    assert signal_digest(db)["digest"] != good
    report = replay(db)
    assert report["after"]["digest"] == good


def test_migration_compare_between_two_databases(db, tmp_path):
    _seed(db)
    materialize(db)
    # 模拟迁移：把 events + identities 原样复制到目标库，派生表留空后由目标库重算
    from packages.ai_edu.db import Database

    target = Database(f"sqlite:///{tmp_path / 'pg_stub.db'}")
    target.init_schema()
    for row in db.query("SELECT event_id, idempotency_key, event_type, source, occurred_at, ingested_at, actor_email, payload FROM events ORDER BY seq"):
        target.execute(
            "INSERT INTO events (event_id, idempotency_key, event_type, source, occurred_at, ingested_at, actor_email, payload) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [row[k] for k in ("event_id", "idempotency_key", "event_type", "source", "occurred_at", "ingested_at", "actor_email", "payload")],
        )
    for row in db.query("SELECT email, account, student_no, display_name FROM identities"):
        target.execute(
            "INSERT INTO identities (email, account, student_no, display_name) VALUES (?, ?, ?, ?)",
            [row["email"], row["account"], row["student_no"], row["display_name"]],
        )
    left, right = digest_from_events(target), digest_from_events(db)
    assert left["digest"] == right["digest"]
    materialize(target)
    assert signal_digest(target)["digest"] == signal_digest(db)["digest"]
