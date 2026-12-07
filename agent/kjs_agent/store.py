"""Agent's local working memory (SQLite): what was already processed, and leads waiting to be sent."""
import json
import sqlite3
import time


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS processed(key TEXT PRIMARY KEY, at REAL NOT NULL, had_contact INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                                              created REAL NOT NULL);
        """)

    def recently_processed(self, key: str, days: int) -> bool:
        row = self.db.execute("SELECT at FROM processed WHERE key=?", (key,)).fetchone()
        return bool(row) and time.time() - row[0] < days * 86400

    def mark_processed(self, key: str, had_contact: bool) -> None:
        self.db.execute("INSERT OR REPLACE INTO processed(key, at, had_contact) VALUES(?,?,?)", (key, time.time(), int(had_contact)))

    def outbox_add(self, leads: list[dict]) -> None:
        self.db.executemany("INSERT INTO outbox(payload, created) VALUES(?,?)", [(json.dumps(l), time.time()) for l in leads])

    def outbox_take(self, n: int = 50) -> list[tuple[int, dict]]:
        rows = self.db.execute("SELECT id, payload FROM outbox WHERE attempts < 20 ORDER BY id LIMIT ?", (n,)).fetchall()
        return [(i, json.loads(p)) for i, p in rows]

    def outbox_done(self, ids: list[int]) -> None:
        self.db.executemany("DELETE FROM outbox WHERE id=?", [(i,) for i in ids])

    def outbox_failed(self, ids: list[int]) -> None:
        self.db.executemany("UPDATE outbox SET attempts = attempts + 1 WHERE id=?", [(i,) for i in ids])

    def outbox_size(self) -> int:
        return self.db.execute("SELECT count(*) FROM outbox").fetchone()[0]
