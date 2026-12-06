"""core の永続化（SQLite）: 取引状態・販売記録・イベントログ.

停電・再起動後も「投入済み残高」「払出し途中の取引」を復元できるようにする。
画像・音声・個人を特定する情報は記録しない。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any


class CoreStore:
    def __init__(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(p, isolation_level=None)  # 自動コミット
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
                txn TEXT NOT NULL, slot INTEGER NOT NULL, price INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
                kind TEXT NOT NULL, detail TEXT NOT NULL);
            """
        )

    @staticmethod
    def _ts() -> str:
        return datetime.now().isoformat(timespec="seconds")

    def load(self) -> dict[str, Any] | None:
        row = self._db.execute("SELECT value FROM kv WHERE key='core'").fetchone()
        return json.loads(row[0]) if row else None

    def save(self, state: dict[str, Any]) -> None:
        self._db.execute("INSERT OR REPLACE INTO kv(key, value) VALUES('core', ?)", (json.dumps(state, ensure_ascii=False),))

    def record_sale(self, txn: str, slot: int, price: int) -> None:
        self._db.execute("INSERT INTO sales(ts, txn, slot, price) VALUES(?,?,?,?)", (self._ts(), txn, slot, price))

    def log_event(self, kind: str, **detail: Any) -> None:
        self._db.execute("INSERT INTO events(ts, kind, detail) VALUES(?,?,?)", (self._ts(), kind, json.dumps(detail, ensure_ascii=False)))

    def sales(self) -> list[tuple]:
        return self._db.execute("SELECT ts, txn, slot, price FROM sales ORDER BY id").fetchall()

    def stats(self, recent: int = 5) -> dict[str, Any]:
        count, total = self._db.execute("SELECT COUNT(*), COALESCE(SUM(price), 0) FROM sales").fetchone()
        by_slot = {str(slot): n for slot, n in self._db.execute("SELECT slot, COUNT(*) FROM sales GROUP BY slot")}
        rows = self._db.execute("SELECT ts, slot, price FROM sales ORDER BY id DESC LIMIT ?", (recent,)).fetchall()
        return {
            "sales_count": count, "sales_total": total, "by_slot": by_slot,
            "recent": [{"ts": ts, "slot": slot, "price": price} for ts, slot, price in rows],
        }

    def events(self, kind: str | None = None) -> list[tuple]:
        if kind:
            return self._db.execute("SELECT ts, kind, detail FROM events WHERE kind=? ORDER BY id", (kind,)).fetchall()
        return self._db.execute("SELECT ts, kind, detail FROM events ORDER BY id").fetchall()

    def close(self) -> None:
        self._db.close()
