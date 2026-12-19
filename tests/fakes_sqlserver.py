"""Fake DB-API connection and credential used by the SQL Server tests (no real server)."""

import re
from types import SimpleNamespace

TOKEN = "eyJ-SECRET-TOKEN-VALUE"


class FakeDb:
    def __init__(self, tables=(), created=(), fks=(), encrypt="TRUE", perms=None,
                 fail_on=None, nonempty=()):
        self.tables = {(s.lower(), t.lower()) for s, t in tables}
        self.created = {(s.lower(), t.lower()) for s, t in created}
        self.fks = list(fks)
        self.encrypt = encrypt
        self.perms = perms or {"CREATE TABLE": 1, "INSERT": 1, "SELECT": 1, "ALTER": 1}
        self.fail_on = fail_on
        self.nonempty = {(s.lower(), t.lower()) for s, t in nonempty}
        self.statements = []
        self.deleted = []
        self.rows = {}
        self.commits = 0
        self.rollbacks = 0
        self.closed = False


class FakeCursor:
    fast_executemany = False

    def __init__(self, db):
        self.db = db
        self._result = []

    def _table(self, sql):
        m = re.search(r"\[(\w+)\]\.\[(\w+)\]", sql)
        return (m.group(1).lower(), m.group(2).lower()) if m else None

    def execute(self, sql, params=()):
        db = self.db
        db.statements.append(sql)
        if self.db.fail_on and self.db.fail_on in sql:
            raise RuntimeError("boom")
        if "INFORMATION_SCHEMA.TABLES" in sql:
            self._result = [(s, t) for s, t in db.tables]
        elif "sys.extended_properties" in sql:
            self._result = [(s, t) for s, t in db.created]
        elif "sys.foreign_keys" in sql:
            self._result = list(db.fks)
        elif "dm_exec_connections" in sql:
            self._result = [(db.encrypt,)] if db.encrypt is not None else []
        elif "HAS_PERMS_BY_NAME" in sql:
            self._result = [(db.perms.get(params[0], 0),)]
        elif sql.startswith("SELECT TOP 1 1"):
            key = self._table(sql)
            self._result = [(1,)] if key in db.nonempty or db.rows.get(key, 0) else []
        elif "COUNT_BIG" in sql:
            self._result = [(db.rows.get(self._table(sql), 0),)]
        elif sql.lstrip().upper().startswith("DELETE FROM"):
            key = self._table(sql)
            db.deleted.append(key)
            db.rows[key] = 0
            db.nonempty.discard(key)
        elif sql.lstrip().upper().startswith("DROP TABLE"):
            db.tables.discard(self._table(sql))
            db.rows.pop(self._table(sql), None)
        else:
            for name in re.findall(r"CREATE TABLE\s+\[?(\w+)\]?", sql, re.IGNORECASE):
                db.tables.add(("dbo", name.lower()))
            self._result = []

    def executemany(self, sql, rows):
        self.db.statements.append(sql)
        if self.db.fail_on and self.db.fail_on in sql:
            raise RuntimeError("boom")
        if sql.startswith("INSERT"):
            key = self._table(sql)
            self.db.rows[key] = self.db.rows.get(key, 0) + len(rows)

    def fetchone(self):
        return self._result[0] if self._result else None

    def fetchall(self):
        return list(self._result)


class FakeConnection:
    def __init__(self, db):
        self.db = db

    def cursor(self):
        return FakeCursor(self.db)

    def commit(self):
        self.db.commits += 1

    def rollback(self):
        self.db.rollbacks += 1

    def close(self):
        self.db.closed = True


class Connector:
    def __init__(self, db, error=None):
        self.db, self.error, self.calls = db, error, []

    def __call__(self, conn_str, attrs):
        self.calls.append((conn_str, attrs))
        if self.error:
            raise self.error
        return FakeConnection(self.db)


class FakeCredential:
    def __init__(self, token=TOKEN, error=None):
        self.token, self.error, self.scopes = token, error, []

    def get_token(self, *scopes):
        self.scopes.append(scopes)
        if self.error:
            raise self.error
        return SimpleNamespace(token=self.token)
