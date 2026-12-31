"""重放一致性与“SQLite → PostgreSQL”迁移校验（同构双 SQLite 模拟跨库比对）。"""

import json

from packages.ai_edu.events import EVENT_CI_COMPLETED, EVENT_COMMIT_PUSHED, Event, ingest_events
from packages.ai_edu.replay import digest_from_events, main, replay, with_database_name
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


def test_replay_reports_specific_record_and_field_differences(db):
    _seed(db)
    materialize(db)
    target = db.query_one("SELECT signal_id FROM signals WHERE signal_type = 'code_commit' ORDER BY signal_id LIMIT 1")
    db.execute("UPDATE signals SET account = 'wrong-account' WHERE signal_id = ?", [target["signal_id"]])

    report = replay(db)

    signals = report["differences"]["before"]["signals"]
    assert signals["changed_count"] == 1
    assert signals["changed"][0]["id"] == target["signal_id"]
    assert set(signals["changed"][0]["fields"]) == {"account"}
    assert signals["changed"][0]["fields"]["account"]["stored"] == "wrong-account"
    assert report["differences"]["after"]["signals"]["changed_count"] == 0


def test_replay_cli_separates_inconsistency_from_operational_error(db, capsys):
    _seed(db)
    materialize(db)
    db.execute("DELETE FROM signals WHERE signal_type = 'build_test'")

    assert main(["--db", db.url]) == 1
    inconsistent = json.loads(capsys.readouterr().out)
    assert inconsistent["mode"] == "replay"
    assert inconsistent["ok"] is False
    assert inconsistent["differences"]["before"]["signals"]["missing_count"] == 1

    assert main(["--database-name", "not-a-valid-name"]) == 2
    failed = json.loads(capsys.readouterr().out)
    assert failed["ok"] is False
    assert failed["error"]["type"] == "ValueError"
    assert failed["error"]["message"]


def test_with_database_name_preserves_encoded_credentials_and_query():
    dsn = "postgresql://ai_edu:p%40ss%3Aword@postgres:5432/ai_edu?sslmode=disable"
    result = with_database_name(dsn, "ai_edu_drill_20261231")
    assert result == "postgresql://ai_edu:p%40ss%3Aword@postgres:5432/ai_edu_drill_20261231?sslmode=disable"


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
