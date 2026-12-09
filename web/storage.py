"""Transactional persistence for the local workspace and its report history."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path


class RequestError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def initial_state():
    return {
        "settings": {"provider": "demo", "model": ""},
        "document": "", "filename": "", "rounds": [], "questions": [], "latest": None,
        "revision": 0,
    }


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def snapshot(state):
    return {key: state[key] for key in ("document", "rounds", "questions")}


class Workspace:
    def __init__(self, path: Path, mysql_host: str = ""):
        self.path = path
        self.mysql_host = mysql_host
        if mysql_host:
            self.init_mysql()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.init_sqlite()
            path.chmod(0o600)

    def connect(self):
        if self.mysql_host:
            import pymysql
            return pymysql.connect(
                host=self.mysql_host,
                port=int(os.getenv("MYSQL_PORT", "3306")),
                user=os.environ["MYSQL_USER"],
                password=os.environ["MYSQL_PASSWORD"],
                database=os.environ["MYSQL_DATABASE"],
                charset="utf8mb4",
                cursorclass=pymysql.cursors.DictCursor,
                connect_timeout=5,
                read_timeout=15,
                write_timeout=15,
            )
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def session(self, *, write=False):
        with closing(self.connect()) as db, closing(db.cursor()) as cursor:
            if write and not self.mysql_host:
                cursor.execute("BEGIN IMMEDIATE")
            try:
                yield cursor
                if write:
                    db.commit()
            except Exception:
                db.rollback()
                raise

    def execute(self, cursor, query, params=()):
        cursor.execute(query.replace("?", "%s") if self.mysql_host else query, params)

    def init_sqlite(self):
        with self.session(write=True) as cursor:
            cursor.execute("CREATE TABLE IF NOT EXISTS workspace (id INTEGER PRIMARY KEY, state TEXT NOT NULL)")
            cursor.execute("""CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY, created_at TEXT, filename TEXT, provider TEXT,
                model TEXT, report TEXT NOT NULL, context TEXT
            )""")
            cursor.execute("PRAGMA table_info(reports)")
            if "context" not in {row["name"] for row in cursor.fetchall()}:
                cursor.execute("ALTER TABLE reports ADD COLUMN context TEXT")
            cursor.execute("INSERT OR IGNORE INTO workspace VALUES (1, ?)", (encode(initial_state()),))

    def init_mysql(self):
        with self.session(write=True) as cursor:
            cursor.execute("""CREATE TABLE IF NOT EXISTS workspace (
                id TINYINT UNSIGNED PRIMARY KEY, state JSON NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
            cursor.execute("""CREATE TABLE IF NOT EXISTS reports (
                id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, created_at VARCHAR(40) NOT NULL,
                filename VARCHAR(200) NOT NULL, provider VARCHAR(32) NOT NULL, model TEXT NOT NULL,
                report JSON NOT NULL, context JSON
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
            cursor.execute(
                "INSERT INTO workspace VALUES (1, %s) ON DUPLICATE KEY UPDATE id = id",
                (encode(initial_state()),),
            )
            if cursor.rowcount == 1 and self.path.is_file():
                self.import_sqlite(cursor)

    def import_sqlite(self, cursor):
        # The SQLite volume is mounted read-only during the initial import.
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as old:
            old.row_factory = sqlite3.Row
            old.execute("BEGIN")
            row = old.execute("SELECT state FROM workspace WHERE id = 1").fetchone()
            if row is None:
                return
            state = json.loads(row["state"])
            for report in old.execute("SELECT * FROM reports ORDER BY id"):
                context = report["context"] if "context" in report.keys() else None
                if context is None and report["id"] == state["latest"]:
                    context = encode(snapshot(state))
                cursor.execute(
                    """INSERT INTO reports (id, created_at, filename, provider, model, report, context)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                    (*[report[key] for key in ("id", "created_at", "filename", "provider", "model", "report")], context),
                )
            cursor.execute("UPDATE workspace SET state = %s WHERE id = 1", (encode(state),))

    def state(self):
        with self.session() as cursor:
            cursor.execute("SELECT state FROM workspace WHERE id = 1")
            return json.loads(cursor.fetchone()["state"])

    def save(self, state, generated=None):
        with self.session(write=True) as cursor:
            query = "SELECT state FROM workspace WHERE id = 1"
            cursor.execute(query + " FOR UPDATE" if self.mysql_host else query)
            current = json.loads(cursor.fetchone()["state"])
            if current["revision"] != state["revision"]:
                raise RequestError("Workspace vừa thay đổi. Hãy tải lại và thử lại.", 409)
            if generated is not None:
                report, model = generated
                self.execute(cursor, """INSERT INTO reports (created_at, filename, provider, model, report, context)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (datetime.now(timezone.utc).isoformat(), state["filename"], state["settings"]["provider"],
                     model, encode(report), encode(snapshot(state))),
                )
                state["latest"] = cursor.lastrowid
            state["revision"] += 1
            self.execute(cursor, "UPDATE workspace SET state = ? WHERE id = 1", (encode(state),))
        return state

    def reports(self):
        with self.session() as cursor:
            cursor.execute("SELECT id, created_at, filename, provider, model FROM reports ORDER BY id DESC")
            return [dict(row) for row in cursor.fetchall()]

    def report(self, report_id):
        with self.session() as cursor:
            self.execute(cursor, "SELECT * FROM reports WHERE id = ?", (report_id,))
            row = cursor.fetchone()
        if row is None:
            raise RequestError("Không tìm thấy báo cáo.", 404)
        result = dict(row)
        result["report"] = json.loads(result["report"])
        if result["context"] is not None:
            result["context"] = json.loads(result["context"])
        return result
