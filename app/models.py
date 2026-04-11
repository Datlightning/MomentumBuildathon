"""SQLite database for escalation events, alerts, and privacy blocks."""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "momentum.db"


def get_db():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS escalation_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT UNIQUE NOT NULL,
            device_id TEXT NOT NULL,
            worker_id TEXT NOT NULL,
            worker_name TEXT NOT NULL,
            zone_id TEXT NOT NULL,
            zone_name TEXT NOT NULL,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            timestamp TEXT NOT NULL,
            escalation_score REAL NOT NULL,
            summary TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS manager_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id TEXT UNIQUE NOT NULL,
            event_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            worker_id TEXT NOT NULL,
            worker_name TEXT NOT NULL,
            zone_id TEXT NOT NULL,
            zone_name TEXT NOT NULL,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            timestamp TEXT NOT NULL,
            escalation_score REAL NOT NULL,
            summary TEXT NOT NULL,
            status TEXT DEFAULT 'new',
            acknowledged_at TEXT,
            resolved_at TEXT
        );
        CREATE TABLE IF NOT EXISTS privacy_blocks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id TEXT NOT NULL,
            worker_id TEXT NOT NULL,
            zone_id TEXT NOT NULL,
            zone_name TEXT NOT NULL,
            timestamp TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()


def insert_event(e):
    conn = get_db()
    conn.execute(
        "INSERT INTO escalation_events (event_id,device_id,worker_id,worker_name,zone_id,zone_name,latitude,longitude,timestamp,escalation_score,summary) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (e["event_id"], e["device_id"], e["worker_id"], e["worker_name"], e["zone_id"], e["zone_name"], e["latitude"], e["longitude"], e["timestamp"], e["escalation_score"], e["summary"]),
    )
    conn.commit()
    conn.close()


def insert_alert(a):
    conn = get_db()
    conn.execute(
        "INSERT INTO manager_alerts (alert_id,event_id,device_id,worker_id,worker_name,zone_id,zone_name,latitude,longitude,timestamp,escalation_score,summary,status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (a["alert_id"], a["event_id"], a["device_id"], a["worker_id"], a["worker_name"], a["zone_id"], a["zone_name"], a["latitude"], a["longitude"], a["timestamp"], a["escalation_score"], a["summary"], "new"),
    )
    conn.commit()
    conn.close()


def insert_privacy_block(b):
    conn = get_db()
    conn.execute(
        "INSERT INTO privacy_blocks (device_id,worker_id,zone_id,zone_name,timestamp) VALUES (?,?,?,?,?)",
        (b["device_id"], b["worker_id"], b["zone_id"], b["zone_name"], b["timestamp"]),
    )
    conn.commit()
    conn.close()


def update_alert_status(alert_id, status, ts=None):
    conn = get_db()
    if status == "acknowledged":
        conn.execute("UPDATE manager_alerts SET status=?, acknowledged_at=? WHERE alert_id=?", (status, ts, alert_id))
    elif status == "resolved":
        conn.execute("UPDATE manager_alerts SET status=?, resolved_at=? WHERE alert_id=?", (status, ts, alert_id))
    conn.commit()
    conn.close()


def get_events(limit=200):
    conn = get_db()
    rows = conn.execute("SELECT * FROM escalation_events ORDER BY timestamp DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_active_alerts():
    conn = get_db()
    rows = conn.execute("SELECT * FROM manager_alerts WHERE status IN ('new','acknowledged') ORDER BY timestamp DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_all_alerts():
    conn = get_db()
    rows = conn.execute("SELECT * FROM manager_alerts ORDER BY timestamp DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_analytics():
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) c FROM escalation_events").fetchone()["c"]
    by_worker = [dict(r) for r in conn.execute("SELECT worker_name, COUNT(*) as count FROM escalation_events GROUP BY worker_name ORDER BY count DESC").fetchall()]
    by_zone = [dict(r) for r in conn.execute("SELECT zone_name, COUNT(*) as count FROM escalation_events GROUP BY zone_name ORDER BY count DESC").fetchall()]
    by_hour = [dict(r) for r in conn.execute("SELECT substr(timestamp,12,2) as hour, COUNT(*) as count FROM escalation_events GROUP BY hour ORDER BY hour").fetchall()]
    active = conn.execute("SELECT COUNT(*) c FROM manager_alerts WHERE status IN ('new','acknowledged')").fetchone()["c"]
    blocks = conn.execute("SELECT COUNT(*) c FROM privacy_blocks").fetchone()["c"]
    conn.close()
    return {"total_escalations": total, "by_worker": by_worker, "by_zone": by_zone, "by_hour": by_hour, "active_alerts": active, "privacy_blocks": blocks}
