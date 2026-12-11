"""SQLite storage for the referral platform. Standard library only."""
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path


def data_dir():
    d = Path(os.environ.get("REFERRAL_PLATFORM_HOME", Path.home() / ".referral-platform"))
    (d / "resumes").mkdir(parents=True, exist_ok=True)
    return d


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  email TEXT UNIQUE NOT NULL,
  pw_hash TEXT NOT NULL,
  name TEXT NOT NULL,
  linkedin_url TEXT DEFAULT '',
  title TEXT DEFAULT '',
  company TEXT DEFAULT '',
  location TEXT DEFAULT '',
  years_exp TEXT DEFAULT '',
  profile_done INTEGER DEFAULT 0,
  -- referrer side (only used when gives_referrals = 1)
  gives_referrals INTEGER DEFAULT 0,
  handle TEXT UNIQUE,
  team TEXT DEFAULT '',
  bio TEXT DEFAULT '',
  refer_for TEXT DEFAULT '',
  careers_url TEXT DEFAULT '',
  accepting INTEGER DEFAULT 1,
  roles_fetched_at REAL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS roles (
  referrer_id INTEGER NOT NULL,
  id TEXT NOT NULL,
  title TEXT, team TEXT, location TEXT, url TEXT, description TEXT,
  PRIMARY KEY (referrer_id, id)
);
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY,
  referrer_id INTEGER NOT NULL,
  candidate_id INTEGER NOT NULL,
  created_at REAL NOT NULL,
  name TEXT NOT NULL,
  email TEXT NOT NULL,
  linkedin_url TEXT DEFAULT '',
  current_title TEXT DEFAULT '',
  current_company TEXT DEFAULT '',
  years_exp TEXT DEFAULT '',
  location TEXT DEFAULT '',
  expected_pay TEXT DEFAULT '',
  notice_period TEXT DEFAULT '',
  job_url TEXT DEFAULT '',
  role_id TEXT DEFAULT '',
  cover_letter TEXT DEFAULT '',
  resume_file TEXT DEFAULT '',
  resume_name TEXT DEFAULT '',
  status TEXT DEFAULT 'new',
  note TEXT DEFAULT '',
  fit_state TEXT DEFAULT 'pending',
  fit_score INTEGER,
  verdict TEXT DEFAULT '',
  fit_json TEXT DEFAULT '',
  fit_engine TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY,
  referrer_id INTEGER NOT NULL,
  csrf TEXT NOT NULL,
  expires REAL NOT NULL
);
"""

_lock = threading.Lock()
_conn = None


def db():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(data_dir() / "referly.db", check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
        # Columns added after the first release: asks brought in from LinkedIn or Gmail, and the Gmail link.
        for table, col, decl in (("requests", "source", "TEXT DEFAULT 'page'"), ("requests", "external_id", "TEXT DEFAULT ''"),
                                 ("users", "gmail_token", "TEXT DEFAULT ''"), ("users", "gmail_email", "TEXT DEFAULT ''"),
                                 ("users", "synced_at", "REAL")):
            if col not in {r[1] for r in _conn.execute(f"PRAGMA table_info({table})")}:
                _conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        _conn.commit()
    return _conn


def q(sql, args=(), one=False):
    with _lock:
        cur = db().execute(sql, args)
        rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def run(sql, args=()):
    with _lock:
        cur = db().execute(sql, args)
        db().commit()
        return cur.lastrowid


# --- passwords and sessions ---

def hash_pw(pw):
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${dk}"


def check_pw(pw, stored):
    salt, dk = stored.split("$", 1)
    got = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return hmac.compare_digest(got, dk)


def new_session(referrer_id):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    run("INSERT INTO sessions VALUES (?,?,?,?)", (token, referrer_id, csrf, time.time() + 14 * 86400))
    return token


def session(token):
    if not token:
        return None
    return q("SELECT s.csrf, r.* FROM sessions s JOIN users r ON r.id = s.referrer_id "
             "WHERE s.token = ? AND s.expires > ?", (token, time.time()), one=True)


def end_session(token):
    run("DELETE FROM sessions WHERE token = ?", (token,))


# --- roles ---

def save_roles(referrer_id, jobs):
    with _lock:
        c = db()
        c.execute("DELETE FROM roles WHERE referrer_id = ?", (referrer_id,))
        c.executemany(
            "INSERT OR REPLACE INTO roles VALUES (?,?,?,?,?,?,?)",
            [(referrer_id, j["id"], j.get("title", ""), j.get("team", ""), j.get("location", ""),
              j.get("url", ""), j.get("description", "")) for j in jobs])
        c.execute("UPDATE users SET roles_fetched_at = ? WHERE id = ?", (time.time(), referrer_id))
        c.commit()


def roles(referrer_id, search=""):
    rows = q("SELECT * FROM roles WHERE referrer_id = ? ORDER BY team, title", (referrer_id,))
    words = [w for w in search.lower().split() if w]
    if words:
        rows = [r for r in rows if all(w in f"{r['title']} {r['team']} {r['location']}".lower() for w in words)]
    return rows
