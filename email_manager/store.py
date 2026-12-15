"""SQLite store of seen messages, classifications and run history."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .classify import Classification
from .models import Message

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    key          TEXT PRIMARY KEY,
    folder       TEXT NOT NULL,
    uid          TEXT,
    message_id   TEXT,
    subject      TEXT,
    from_addr    TEXT,
    sent_at      TEXT,
    bucket       TEXT NOT NULL,
    score        INTEGER DEFAULT 0,
    reasons      TEXT,
    unsubscribe  TEXT,
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL,
    report_count INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_messages_bucket ON messages(bucket);
CREATE INDEX IF NOT EXISTS idx_messages_sent_at ON messages(sent_at);

CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT,
    finished_at TEXT,
    folder      TEXT,
    scanned     INTEGER DEFAULT 0,
    new_count   INTEGER DEFAULT 0,
    applied     INTEGER DEFAULT 0
);
"""


class Store:
    def __init__(self, path: str):
        self.path = str(Path(path).expanduser())
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # -- lifecycle ------------------------------------------------------
    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # -- lookups --------------------------------------------------------
    def is_known(self, key: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM messages WHERE key = ? LIMIT 1", (key.lower(),)
        ).fetchone()
        return row is not None

    def known_keys(self, keys: Iterable[str]) -> List[str]:
        keys = [k.lower() for k in keys if k]
        if not keys:
            return []
        found: List[str] = []
        chunk = 400
        for start in range(0, len(keys), chunk):
            batch = keys[start:start + chunk]
            placeholders = ",".join("?" for _ in batch)
            rows = self.conn.execute(
                f"SELECT key FROM messages WHERE key IN ({placeholders})", batch
            ).fetchall()
            found.extend(row["key"] for row in rows)
        return found

    # -- writes ---------------------------------------------------------
    def record(self, msg: Message, cls: Classification, now: Optional[datetime] = None) -> None:
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        sent = msg.date.isoformat() if msg.date else ""
        self.conn.execute(
            """
            INSERT INTO messages (key, folder, uid, message_id, subject, from_addr, sent_at,
                                  bucket, score, reasons, unsubscribe, first_seen, last_seen,
                                  report_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(key) DO UPDATE SET
                last_seen = excluded.last_seen,
                bucket = excluded.bucket,
                score = excluded.score,
                reasons = excluded.reasons,
                report_count = messages.report_count + 1
            """,
            (
                msg.key.lower(), msg.folder, msg.uid, msg.message_id, msg.subject,
                msg.from_addr, sent, cls.bucket, cls.score, json.dumps(cls.reasons),
                cls.unsubscribe, stamp, stamp,
            ),
        )
        self.conn.commit()

    def record_many(
        self,
        pairs: Sequence[tuple],
        now: Optional[datetime] = None,
    ) -> None:
        for msg, cls in pairs:
            self.record(msg, cls, now=now)

    def start_run(self, folder: str, now: Optional[datetime] = None) -> int:
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        cursor = self.conn.execute(
            "INSERT INTO runs (started_at, folder) VALUES (?, ?)", (stamp, folder)
        )
        self.conn.commit()
        return int(cursor.lastrowid)

    def finish_run(
        self,
        run_id: int,
        scanned: int,
        new_count: int,
        applied: int = 0,
        now: Optional[datetime] = None,
    ) -> None:
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        self.conn.execute(
            "UPDATE runs SET finished_at = ?, scanned = ?, new_count = ?, applied = ? WHERE id = ?",
            (stamp, scanned, new_count, applied, run_id),
        )
        self.conn.commit()

    # -- reporting ------------------------------------------------------
    def stats(self) -> Dict[str, Any]:
        total = self.conn.execute("SELECT COUNT(*) AS n FROM messages").fetchone()["n"]
        by_bucket = {
            row["bucket"]: row["n"]
            for row in self.conn.execute(
                "SELECT bucket, COUNT(*) AS n FROM messages GROUP BY bucket"
            )
        }
        runs = self.conn.execute("SELECT COUNT(*) AS n FROM runs").fetchone()["n"]
        last_run = self.conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return {
            "messages": total,
            "by_bucket": by_bucket,
            "runs": runs,
            "last_run": dict(last_run) if last_run else None,
            "db_path": self.path,
        }

    def history(self, limit: int = 20, bucket: Optional[str] = None) -> List[Dict[str, Any]]:
        query = "SELECT * FROM messages"
        params: List[Any] = []
        if bucket:
            query += " WHERE bucket = ?"
            params.append(bucket)
        query += " ORDER BY last_seen DESC LIMIT ?"
        params.append(limit)
        return [dict(row) for row in self.conn.execute(query, params)]

    def unsubscribe_candidates(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT from_addr, COUNT(*) AS n FROM messages
            WHERE unsubscribe != '' GROUP BY from_addr ORDER BY n DESC, from_addr LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [{"sender": row["from_addr"], "count": row["n"]} for row in rows]
