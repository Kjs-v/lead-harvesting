"""Agent's local working memory (SQLite): what was already processed, leads waiting to be sent, where each task's
list of searches got to, and websites already looked up for shops without one."""
import json
import sqlite3
import time

SET_ASIDE = 1000  # outbox.attempts of a lead the website refused (kept for checking, never sent again)


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS processed(key TEXT PRIMARY KEY, at REAL NOT NULL, had_contact INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                                              created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS rotation(task_id INTEGER PRIMARY KEY, pos INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS site_lookup(key TEXT PRIMARY KEY, website TEXT NOT NULL, at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS fair_cache(key TEXT PRIMARY KEY, data TEXT NOT NULL, at REAL NOT NULL);
        """)
        # Before 0.3 a lead was given up after 20 failed sends, so a website outage of ~20 minutes lost leads.
        # Send those again: a failed send is no longer counted; only a lead the website refuses is set aside.
        self.db.execute("UPDATE outbox SET attempts = 0 WHERE attempts BETWEEN 1 AND ?", (SET_ASIDE - 1,))

    def rotation_get(self, task_id: int) -> int:
        row = self.db.execute("SELECT pos FROM rotation WHERE task_id=?", (task_id,)).fetchone()
        return row[0] if row else 0

    def rotation_set(self, task_id: int, pos: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO rotation(task_id, pos) VALUES(?,?)", (task_id, pos))

    def lookup_get(self, key: str, days: int) -> str | None:
        """A website found earlier for this shop or brand ("" = looked, none found). None = not looked up lately."""
        row = self.db.execute("SELECT website, at FROM site_lookup WHERE key=?", (key,)).fetchone()
        return row[0] if row and time.time() - row[1] < days * 86400 else None

    def lookup_set(self, key: str, website: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO site_lookup(key, website, at) VALUES(?,?,?)", (key, website, time.time()))

    def cache_get(self, key: str, days: float):
        """A trade-fair page read earlier (list, sitemap or exhibitor), so it is not fetched again. None = not cached."""
        row = self.db.execute("SELECT data, at FROM fair_cache WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row and time.time() - row[1] < days * 86400 else None

    def cache_set(self, key: str, data) -> None:
        self.db.execute("INSERT OR REPLACE INTO fair_cache(key, data, at) VALUES(?,?,?)", (key, json.dumps(data), time.time()))

    def recently_processed(self, key: str, days: int) -> bool:
        row = self.db.execute("SELECT at FROM processed WHERE key=?", (key,)).fetchone()
        return bool(row) and time.time() - row[0] < days * 86400

    def mark_processed(self, key: str, had_contact: bool) -> None:
        self.db.execute("INSERT OR REPLACE INTO processed(key, at, had_contact) VALUES(?,?,?)", (key, time.time(), int(had_contact)))

    def outbox_add(self, leads: list[dict]) -> None:
        self.db.executemany("INSERT INTO outbox(payload, created) VALUES(?,?)", [(json.dumps(l), time.time()) for l in leads])

    def outbox_take(self, n: int = 50, after: int = 0) -> list[tuple[int, dict]]:
        rows = self.db.execute("SELECT id, payload FROM outbox WHERE attempts < ? AND id > ? ORDER BY id LIMIT ?",
                               (SET_ASIDE, after, n)).fetchall()
        return [(i, json.loads(p)) for i, p in rows]

    def outbox_failed(self, ids: list[int], limit: int) -> list[int]:
        """These leads made the website fail while others went through: count it. Returns the ids that have now
        failed `limit` times, which are set aside so one broken lead can't hold up the outbox for ever."""
        self.db.executemany("UPDATE outbox SET attempts = attempts + 1 WHERE id=?", [(i,) for i in ids])
        bad = [i for (i,) in self.db.execute(
            f"SELECT id FROM outbox WHERE attempts >= ? AND attempts < ? AND id IN ({','.join('?' * len(ids))})",
            (limit, SET_ASIDE, *ids)).fetchall()] if ids else []
        self.outbox_set_aside(bad)
        return bad

    def outbox_done(self, ids: list[int]) -> None:
        self.db.executemany("DELETE FROM outbox WHERE id=?", [(i,) for i in ids])

    def outbox_set_aside(self, ids: list[int]) -> None:
        """The website refused these leads (invalid data): sending them again would fail the same way."""
        self.db.executemany("UPDATE outbox SET attempts = ? WHERE id=?", [(SET_ASIDE, i) for i in ids])

    def outbox_size(self) -> int:
        """Leads waiting to be sent."""
        return self.db.execute("SELECT count(*) FROM outbox WHERE attempts < ?", (SET_ASIDE,)).fetchone()[0]

    def outbox_refused(self) -> int:
        return self.db.execute("SELECT count(*) FROM outbox WHERE attempts >= ?", (SET_ASIDE,)).fetchone()[0]
