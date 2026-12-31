from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import db_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    note_date TEXT NOT NULL,
    summary TEXT NOT NULL,
    source TEXT NOT NULL,
    ai_error TEXT,
    warnings TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    task TEXT NOT NULL,
    owner TEXT,
    due TEXT,
    due_text TEXT,
    priority TEXT NOT NULL DEFAULT 'medium',
    status TEXT NOT NULL DEFAULT 'todo',
    evidence TEXT,
    created_at TEXT NOT NULL,
    done_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_actions_note ON actions(note_id);
"""

PRIORITY_RANK = "CASE a.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def _note(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["warnings"] = json.loads(d["warnings"] or "[]")
    return d


def create_note(title, body, note_date, extraction) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO notes(title, body, note_date, summary, source, ai_error, warnings, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (title, body, note_date.isoformat(), extraction.summary, extraction.source, extraction.ai_error,
             json.dumps(extraction.warnings), _now()),
        )
        note_id = cur.lastrowid
        for a in extraction.actions:
            conn.execute(
                "INSERT INTO actions(note_id, task, owner, due, due_text, priority, evidence, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (note_id, a.task, a.owner, a.due.isoformat() if a.due else None, a.due_text, a.priority, a.evidence, _now()),
            )
        return note_id


def get_note(note_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        if not row:
            return None
        note = _note(row)
        note["actions"] = [dict(r) for r in conn.execute(_ACTION_SQL + " WHERE a.note_id = ? ORDER BY a.id", (note_id,))]
        return note


def list_notes() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT n.*, (SELECT COUNT(*) FROM actions WHERE note_id = n.id) AS action_count FROM notes n ORDER BY n.id DESC"
        ).fetchall()
        return [_note(r) for r in rows]


def delete_note(note_id: int) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount > 0


_ACTION_SQL = "SELECT a.*, n.title AS note_title FROM actions a JOIN notes n ON n.id = a.note_id"


def list_actions(status: str | None = None, owner: str | None = None) -> list[dict]:
    sql, args, where = _ACTION_SQL, [], []
    if status:
        where.append("a.status = ?")
        args.append(status)
    if owner == "__none__":
        where.append("(a.owner IS NULL OR a.owner = '')")
    elif owner:
        where.append("a.owner = ? COLLATE NOCASE")
        args.append(owner)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY (a.status = 'done'), (a.due IS NULL), a.due, {PRIORITY_RANK}, a.id"
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def update_action(action_id: int, fields: dict) -> dict | None:
    allowed = {"task", "owner", "due", "priority", "status"}
    fields = {k: v for k, v in fields.items() if k in allowed and not (v is None and k in {"task", "priority", "status"})}
    if "due" in fields and fields["due"] is not None:
        fields["due"] = fields["due"].isoformat()
    if "owner" in fields and isinstance(fields["owner"], str):
        fields["owner"] = fields["owner"].strip() or None
    if "status" in fields:
        fields["done_at"] = _now() if fields["status"] == "done" else None
    with connect() as conn:
        if fields:
            sets = ", ".join(f"{k} = ?" for k in fields)
            cur = conn.execute(f"UPDATE actions SET {sets} WHERE id = ?", (*fields.values(), action_id))
            if cur.rowcount == 0:
                return None
        row = conn.execute(_ACTION_SQL + " WHERE a.id = ?", (action_id,)).fetchone()
        return dict(row) if row else None


def delete_action(action_id: int) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM actions WHERE id = ?", (action_id,)).rowcount > 0
