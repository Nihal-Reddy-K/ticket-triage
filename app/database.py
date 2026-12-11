"""SQLite persistence layer with parameterized queries and safe schema migration."""

import json
import os
import sqlite3
from contextlib import contextmanager
from typing import Any

from .schemas import TicketInput, TriageResult


def get_db_path() -> str:
    """Resolve database file path dynamically from environment variables."""
    return (os.getenv("DATABASE_PATH") or "tickets.db").strip()


@contextmanager
def get_connection():
    """Yield a SQLite connection with Row factory and commit/close handling."""
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    """Create the tickets table if needed and migrate older schemas safely."""
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id TEXT,
                subject TEXT,
                body TEXT,
                category TEXT,
                priority TEXT,
                sentiment TEXT,
                team TEXT,
                reply TEXT,
                rationale TEXT,
                confidence REAL DEFAULT 0.75,
                needs_review INTEGER DEFAULT 0,
                rule_notes TEXT DEFAULT '[]',
                prompt_injection_detected INTEGER DEFAULT 0,
                source TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        existing_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(tickets)").fetchall()
        }
        migrations = {
            "confidence": "ALTER TABLE tickets ADD COLUMN confidence REAL DEFAULT 0.75",
            "needs_review": "ALTER TABLE tickets ADD COLUMN needs_review INTEGER DEFAULT 0",
            "rule_notes": "ALTER TABLE tickets ADD COLUMN rule_notes TEXT DEFAULT '[]'",
            "prompt_injection_detected": (
                "ALTER TABLE tickets ADD COLUMN prompt_injection_detected INTEGER DEFAULT 0"
            ),
        }
        for col, ddl in migrations.items():
            if col not in existing_cols:
                conn.execute(ddl)


def _serialize_row(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a SQLite row into an API-friendly dictionary."""
    raw = dict(row)
    try:
        notes = json.loads(raw.get("rule_notes") or "[]")
        if not isinstance(notes, list):
            notes = []
    except (json.JSONDecodeError, TypeError):
        notes = []

    return {
        "id": raw["id"],
        "ticket_id": raw["ticket_id"] or "UNASSIGNED",
        "subject": raw.get("subject") or "",
        "body": raw.get("body") or "",
        "category": raw.get("category") or "",
        "priority": raw.get("priority") or "",
        "sentiment": raw.get("sentiment") or "",
        "team": raw.get("team") or "",
        "reply": raw.get("reply") or "",
        "explanation": raw.get("rationale") or "",
        "confidence": float(raw.get("confidence") if raw.get("confidence") is not None else 0.75),
        "needs_review": bool(raw.get("needs_review")),
        "rule_notes": notes,
        "prompt_injection_detected": bool(raw.get("prompt_injection_detected")),
        "source": raw.get("source") or "unknown",
        "created_at": raw.get("created_at") or "",
    }


def save_ticket(ticket: TicketInput, result: TriageResult, source: str) -> int:
    """Persist a single classified ticket and return its SQLite row id."""
    init_db()
    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO tickets (
                ticket_id, subject, body, category, priority, sentiment, team,
                reply, rationale, confidence, needs_review, rule_notes,
                prompt_injection_detected, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result.ticket_id,
                ticket.subject,
                ticket.body,
                result.category.value,
                result.priority.value,
                result.sentiment.value,
                result.team.value,
                result.reply,
                result.explanation,
                result.confidence,
                int(result.needs_review),
                json.dumps(result.rule_notes, ensure_ascii=False),
                int(result.prompt_injection_detected),
                source,
            ),
        )
        return int(cursor.lastrowid)


def list_tickets(
    *,
    q: str = "",
    category: str = "",
    priority: str = "",
    sentiment: str = "",
    needs_review: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Query stored tickets using parameterized filters and safe LIKE escaping."""
    init_db()
    bounded_limit = max(1, min(500, int(limit)))
    query = "SELECT * FROM tickets WHERE 1=1"
    args: list[Any] = []

    if category:
        query += " AND category = ?"
        args.append(category)
    if priority:
        query += " AND priority = ?"
        args.append(priority)
    if sentiment:
        query += " AND sentiment = ?"
        args.append(sentiment)
    if needs_review.lower() in {"true", "1", "yes"}:
        query += " AND needs_review = 1"
    elif needs_review.lower() in {"false", "0", "no"}:
        query += " AND needs_review = 0"

    if q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        query += (
            " AND (ticket_id LIKE ? ESCAPE '\\' OR subject LIKE ? ESCAPE '\\' "
            "OR body LIKE ? ESCAPE '\\' OR team LIKE ? ESCAPE '\\' "
            "OR rationale LIKE ? ESCAPE '\\')"
        )
        args.extend([pattern, pattern, pattern, pattern, pattern])

    query += " ORDER BY id DESC LIMIT ?"
    args.append(bounded_limit)

    with get_connection() as conn:
        rows = conn.execute(query, args).fetchall()
    return [_serialize_row(row) for row in rows]


def get_ticket(ticket_ref: str) -> dict[str, Any] | None:
    """Retrieve a ticket by numeric SQLite row ID or string ticket_id."""
    init_db()
    with get_connection() as conn:
        if ticket_ref.isdigit():
            row = conn.execute(
                "SELECT * FROM tickets WHERE id = ? OR ticket_id = ? ORDER BY id DESC LIMIT 1",
                (int(ticket_ref), ticket_ref),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM tickets WHERE ticket_id = ? ORDER BY id DESC LIMIT 1",
                (ticket_ref,),
            ).fetchone()
    return _serialize_row(row) if row else None


def delete_ticket(ticket_ref: str) -> bool:
    """Delete a single ticket by numeric row ID or ticket_id. Returns True if deleted."""
    init_db()
    with get_connection() as conn:
        if ticket_ref.isdigit():
            cursor = conn.execute(
                "DELETE FROM tickets WHERE id = ? OR ticket_id = ?",
                (int(ticket_ref), ticket_ref),
            )
        else:
            cursor = conn.execute(
                "DELETE FROM tickets WHERE ticket_id = ?",
                (ticket_ref,),
            )
        return cursor.rowcount > 0


def clear_tickets() -> None:
    """Delete all persisted tickets."""
    init_db()
    with get_connection() as conn:
        conn.execute("DELETE FROM tickets")


def get_stats() -> dict[str, Any]:
    """Compute aggregated analytics across all persisted tickets."""
    init_db()
    with get_connection() as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0])
        needs_review_count = int(
            conn.execute("SELECT COUNT(*) FROM tickets WHERE needs_review = 1").fetchone()[0]
        )
        urgent_priority_count = int(
            conn.execute(
                "SELECT COUNT(*) FROM tickets WHERE priority IN ('P1 - Critical', 'P2 - High')"
            ).fetchone()[0]
        )
        categories = [
            dict(r)
            for r in conn.execute(
                "SELECT category AS label, COUNT(*) AS value FROM tickets GROUP BY category ORDER BY value DESC"
            ).fetchall()
        ]
        priorities = [
            dict(r)
            for r in conn.execute(
                "SELECT priority AS label, COUNT(*) AS value FROM tickets GROUP BY priority ORDER BY priority ASC"
            ).fetchall()
        ]
        sentiments = [
            dict(r)
            for r in conn.execute(
                "SELECT sentiment AS label, COUNT(*) AS value FROM tickets GROUP BY sentiment ORDER BY value DESC"
            ).fetchall()
        ]
        teams = [
            dict(r)
            for r in conn.execute(
                "SELECT team AS label, COUNT(*) AS value FROM tickets GROUP BY team ORDER BY value DESC"
            ).fetchall()
        ]
        sources = [
            dict(r)
            for r in conn.execute(
                "SELECT source AS label, COUNT(*) AS value FROM tickets GROUP BY source ORDER BY value DESC"
            ).fetchall()
        ]
        recent_rows = conn.execute(
            "SELECT * FROM tickets ORDER BY id DESC LIMIT 8"
        ).fetchall()

    return {
        "total": total,
        "needs_review_count": needs_review_count,
        "urgent_priority_count": urgent_priority_count,
        "categories": categories,
        "priorities": priorities,
        "sentiments": sentiments,
        "teams": teams,
        "sources": sources,
        "recent_activity": [_serialize_row(r) for r in recent_rows],
    }
