"""
storage.py  —  SQLite backend
Replaces the flat JSON files with a proper database.
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from config import DATA_DIR, FILES_DIR

DATA_DIR.mkdir(exist_ok=True)
FILES_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "cmm.db"

@contextmanager
def get_db():
    conn = sqlite3.connect(str(DB_PATH), timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init_db():
    with get_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            username    TEXT PRIMARY KEY,
            role        TEXT NOT NULL DEFAULT 'client',
            created_at  TEXT NOT NULL,
            active      INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS logs (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          TEXT    NOT NULL,
            username    TEXT    NOT NULL,
            action      TEXT    NOT NULL,
            detail      TEXT    NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS files (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            username    TEXT    NOT NULL,
            filename    TEXT    NOT NULL,
            uploaded_at TEXT    NOT NULL,
            size        INTEGER NOT NULL DEFAULT 0,
            converted   INTEGER NOT NULL DEFAULT 0,
            json_name   TEXT,
            json_size   INTEGER,
            UNIQUE(username, filename)
        );
        CREATE INDEX IF NOT EXISTS idx_logs_ts       ON logs(ts DESC);
        CREATE INDEX IF NOT EXISTS idx_logs_username ON logs(username);
        CREATE INDEX IF NOT EXISTS idx_files_user    ON files(username);
        """)

init_db()

def row_to_dict(row) -> dict:
    if row is None:
        return None
    d = dict(row)
    if "active"    in d: d["active"]    = bool(d["active"])
    if "converted" in d: d["converted"] = bool(d["converted"])
    return d

# ── Users ─────────────────────────────────────────────────────
def load_users() -> list:
    with get_db() as db:
        rows = db.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
    return [row_to_dict(r) for r in rows]

def get_user(username: str):
    with get_db() as db:
        row = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    return row_to_dict(row)

def create_user(username: str, role: str = "client") -> bool:
    try:
        with get_db() as db:
            db.execute(
                "INSERT INTO users (username, role, created_at, active) VALUES (?,?,?,1)",
                (username, role, datetime.now().isoformat()))
        user_dir(username, "uploads").mkdir(parents=True, exist_ok=True)
        user_dir(username, "outputs").mkdir(parents=True, exist_ok=True)
        return True
    except sqlite3.IntegrityError:
        return False

def delete_user(username: str) -> bool:
    with get_db() as db:
        cur = db.execute("DELETE FROM users WHERE username=?", (username,))
    return cur.rowcount > 0

def toggle_user(username: str):
    with get_db() as db:
        row = db.execute("SELECT active FROM users WHERE username=?", (username,)).fetchone()
        if row is None:
            return None
        new = 0 if row["active"] else 1
        db.execute("UPDATE users SET active=? WHERE username=?", (new, username))
    return bool(new)

# ── File helpers ──────────────────────────────────────────────
def user_dir(username: str, kind: str) -> Path:
    p = FILES_DIR / username / kind
    p.mkdir(parents=True, exist_ok=True)
    return p

def register_upload(username: str, filename: str, size: int):
    with get_db() as db:
        db.execute("""
            INSERT INTO files (username, filename, uploaded_at, size, converted, json_name, json_size)
            VALUES (?,?,?,?,0,NULL,NULL)
            ON CONFLICT(username, filename) DO UPDATE SET
                uploaded_at=excluded.uploaded_at, size=excluded.size,
                converted=0, json_name=NULL, json_size=NULL
        """, (username, filename, datetime.now().isoformat(), size))

def mark_converted(username: str, filename: str, json_name: str, json_size: int):
    with get_db() as db:
        db.execute("""
            UPDATE files SET converted=1, json_name=?, json_size=?
            WHERE username=? AND filename=?
        """, (json_name, json_size, username, filename))

def _enrich_file(d: dict) -> dict:
    """Add pass/fail/no_data counts and pass_pct by reading the output JSON."""
    if d.get("converted") and d.get("json_name"):
        jp = FILES_DIR / d["username"] / "outputs" / d["json_name"]
        try:
            import json as _json
            data = _json.loads(jp.read_text(encoding="utf-8"))
            meas = data.get("measurements") or []
            if not meas:
                for sh in data.get("sheets", {}).values():
                    meas = sh.get("measurements", []); break
            total   = len(meas)
            pass_c  = sum(1 for m in meas if m.get("status") == "PASS")
            fail_c  = sum(1 for m in meas if m.get("status") == "FAIL")
            nd_c    = sum(1 for m in meas if m.get("status") == "NO_DATA")
            d["total_meas"] = total
            d["pass_count"] = pass_c
            d["fail_count"] = fail_c
            d["no_data_count"] = nd_c
            d["pass_pct"]   = round(pass_c / total * 100, 1) if total else 0
            d["template"]   = data.get("template", "—")
        except Exception:
            d["total_meas"] = d["pass_count"] = d["fail_count"] = d["no_data_count"] = 0
            d["pass_pct"] = 0
            d["template"] = "—"
    else:
        d["total_meas"] = d["pass_count"] = d["fail_count"] = d["no_data_count"] = 0
        d["pass_pct"] = 0
        d["template"] = "—"
    return d

def list_user_files(username: str) -> list:
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM files WHERE username=? ORDER BY uploaded_at DESC",
            (username,)).fetchall()
    return [_enrich_file(row_to_dict(r)) for r in rows]

def list_all_files() -> list:
    with get_db() as db:
        rows = db.execute("SELECT * FROM files ORDER BY uploaded_at DESC").fetchall()
    return [_enrich_file(row_to_dict(r)) for r in rows]

def delete_file_record(username: str, filename: str):
    with get_db() as db:
        db.execute("DELETE FROM files WHERE username=? AND filename=?", (username, filename))

# ── Logs ──────────────────────────────────────────────────────
def append_log(username: str, action: str, detail: str = ""):
    with get_db() as db:
        db.execute(
            "INSERT INTO logs (ts, username, action, detail) VALUES (?,?,?,?)",
            (datetime.now().isoformat(), username, action, detail))

def load_logs(limit: int = 1000) -> list:
    with get_db() as db:
        rows = db.execute("SELECT * FROM logs ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    return [row_to_dict(r) for r in rows]

def clear_logs():
    with get_db() as db:
        db.execute("DELETE FROM logs")
