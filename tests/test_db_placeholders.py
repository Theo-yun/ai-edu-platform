"""回归：PostgreSQL 后端下，绕过 Database.execute 直接 conn.execute 也必须翻译占位符。

对应线上故障：emit signals.materialize() 在 PG 报
"the query has 0 placeholders but 7 parameters were passed"。
"""

from packages.ai_edu.db import POSTGRES_EVENT_GUARDS, Database


class _FakeCursor:
    rowcount = 1

    def __init__(self, conn):
        self.conn = conn


    def execute(self, sql, params=()):
        self.conn.calls.append((sql, params))
        return self

    def executemany(self, sql, seq):
        self.conn.calls.append((sql, list(seq)))
        return self


class _FakeConn:
    def __init__(self):
        self.calls: list[tuple[str, object]] = []

    def cursor(self):
        return _FakeCursor(self)

    def execute(self, sql, params=()):
        return self.cursor().execute(sql, params)


def test_postgres_connect_proxy_translates_placeholders():
    db = Database("postgresql://ai_edu:pw@postgres:5432/ai_edu")
    fake = _FakeConn()
    proxy = db._wrap(fake)
    proxy.execute("INSERT INTO signals (a, b, c) VALUES (?, ?, ?)", (1, 2, 3))
    proxy.executemany("INSERT INTO events (a, b) VALUES (?, ?)", [(1, 2)])
    assert fake.calls[0][0] == "INSERT INTO signals (a, b, c) VALUES (%s, %s, %s)"
    assert fake.calls[1][0] == "INSERT INTO events (a, b) VALUES (%s, %s)"
    assert not hasattr(fake, "executemany")


def test_sqlite_connect_proxy_keeps_qmark():
    db = Database("sqlite:///:memory:")
    fake = _FakeConn()
    proxy = db._wrap(fake)
    proxy.execute("SELECT * FROM events WHERE seq > ?", (1,))
    assert fake.calls[0][0] == "SELECT * FROM events WHERE seq > ?"


def test_postgres_event_store_guards_block_update_delete_and_truncate():
    sql = "\n".join(POSTGRES_EVENT_GUARDS)
    assert "BEFORE UPDATE OR DELETE ON events" in sql
    assert "BEFORE TRUNCATE ON events" in sql
    assert "events is append-only" in sql
