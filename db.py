"""SQLite storage: people (names for labels) and a recognition log."""
import csv
import io
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from face_engine import DATA_DIR, FIRST_ENROLLED_LABEL

DB_PATH = os.path.join(DATA_DIR, "faces.db")
MAX_LOG_ROWS = 5000

SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    label       INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('demo', 'enrolled')),
    consent_at  TEXT,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recognition_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    source      TEXT NOT NULL,
    status      TEXT NOT NULL,
    label       INTEGER,
    name        TEXT,
    distance    REAL
);
CREATE INDEX IF NOT EXISTS idx_log_ts ON recognition_log (ts);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init(seed_labels):
    with connect() as c:
        c.executescript(SCHEMA)
        for label in seed_labels:
            c.execute(
                "INSERT OR IGNORE INTO people (label, name, source, consent_at, created_at) VALUES (?,?,?,?,?)",
                (label, f"Subject {label:02d}", "demo", None, now()),
            )


# ---- people ---------------------------------------------------------------
def list_people():
    with connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM people ORDER BY source DESC, label")]


def person_names():
    with connect() as c:
        return {r["label"]: r["name"] for r in c.execute("SELECT label, name FROM people")}


def get_person(label):
    with connect() as c:
        row = c.execute("SELECT * FROM people WHERE label=?", (label,)).fetchone()
        return dict(row) if row else None


def add_person(name):
    with connect() as c:
        top = c.execute("SELECT COALESCE(MAX(label), 0) FROM people").fetchone()[0]
        label = max(FIRST_ENROLLED_LABEL, top + 1)
        c.execute(
            "INSERT INTO people (label, name, source, consent_at, created_at) VALUES (?,?,?,?,?)",
            (label, name, "enrolled", now(), now()),
        )
        return label


def rename_person(label, name):
    with connect() as c:
        cur = c.execute("UPDATE people SET name=? WHERE label=?", (name, label))
        c.execute("UPDATE recognition_log SET name=? WHERE label=?", (name, label))
        return cur.rowcount > 0


def delete_person(label):
    """Removes the person. Past log rows are anonymised (name cleared) - privacy by default."""
    with connect() as c:
        c.execute("UPDATE recognition_log SET name='(deleted)' WHERE label=?", (label,))
        cur = c.execute("DELETE FROM people WHERE label=? AND source='enrolled'", (label,))
        return cur.rowcount > 0


# ---- log ------------------------------------------------------------------
def log_faces(source, faces):
    with connect() as c:
        for f in faces:
            c.execute(
                "INSERT INTO recognition_log (ts, source, status, label, name, distance) VALUES (?,?,?,?,?,?)",
                (now(), source, f["status"], f.get("label"), f.get("name"), f.get("distance")),
            )
        c.execute(
            "DELETE FROM recognition_log WHERE id <= (SELECT MAX(id) FROM recognition_log) - ?",
            (MAX_LOG_ROWS,),
        )


def get_log(limit=200, status=None):
    sql, args = "SELECT * FROM recognition_log", []
    if status in ("recognized", "unknown"):
        sql += " WHERE status=?"
        args.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(int(limit), 1000)))
    with connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


def clear_log():
    with connect() as c:
        return c.execute("DELETE FROM recognition_log").rowcount


def log_csv():
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["id", "timestamp_utc", "source", "status", "label", "name", "distance"])
    for r in get_log(MAX_LOG_ROWS):
        writer.writerow([r["id"], r["ts"], r["source"], r["status"], r["label"], r["name"], r["distance"]])
    return out.getvalue()


def stats():
    since = (datetime.now(timezone.utc) - timedelta(days=6)).date().isoformat()
    with connect() as c:
        total = c.execute("SELECT COUNT(*) FROM recognition_log").fetchone()[0]
        unknown = c.execute("SELECT COUNT(*) FROM recognition_log WHERE status='unknown'").fetchone()[0]
        top = [dict(r) for r in c.execute(
            "SELECT name, COUNT(*) AS n FROM recognition_log WHERE status='recognized' "
            "GROUP BY label ORDER BY n DESC LIMIT 5")]
        daily = {r["d"]: r["n"] for r in c.execute(
            "SELECT substr(ts,1,10) AS d, COUNT(*) AS n FROM recognition_log WHERE substr(ts,1,10) >= ? GROUP BY d",
            (since,))}
        people = c.execute("SELECT COUNT(*) FROM people").fetchone()[0]
    days = [(datetime.now(timezone.utc).date() - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    return {
        "total": total, "unknown": unknown, "recognized": total - unknown, "people": people,
        "top": top, "daily": [{"day": d, "n": daily.get(d, 0)} for d in days],
    }
