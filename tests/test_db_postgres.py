from app.db import Connection


class FakeCursor:
    def __init__(self, row=None):
        self.row = row
        self.rowcount = 1

    def fetchone(self):
        row, self.row = self.row, None
        return row

    def fetchall(self):
        rows = [self.row] if self.row is not None else []
        self.row = None
        return rows

    def __iter__(self):
        return iter(self.fetchall())


class FakePostgresConnection:
    def __init__(self):
        self.calls = []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        return FakeCursor({"id": 17} if "RETURNING id" in sql else None)


def test_postgres_insert_exposes_generated_id():
    raw = FakePostgresConnection()
    conn = Connection(raw, postgres=True)

    cursor = conn.execute("INSERT INTO sites (name) VALUES (?)", ("Riverside",))

    assert raw.calls == [("INSERT INTO sites (name) VALUES (%s) RETURNING id", ("Riverside",))]
    assert cursor.lastrowid == 17
    assert cursor.fetchone() == {"id": 17}


def test_postgres_transaction_and_join_table_sql():
    raw = FakePostgresConnection()
    conn = Connection(raw, postgres=True)

    conn.execute("BEGIN IMMEDIATE")
    conn.execute("INSERT INTO user_sites (user_id, site_id) VALUES (?, ?)", (2, 4))

    assert raw.calls == [
        ("BEGIN", ()),
        ("INSERT INTO user_sites (user_id, site_id) VALUES (%s, %s)", (2, 4)),
    ]
