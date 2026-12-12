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
CREATE TABLE IF NOT EXISTS tokens (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  kind TEXT NOT NULL,          -- 'verify' (confirm email) or 'reset' (new password)
  expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS blocks (
  referrer_id INTEGER NOT NULL,
  candidate_id INTEGER NOT NULL,
  created_at REAL NOT NULL,
  PRIMARY KEY (referrer_id, candidate_id)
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
        _conn.execute("PRAGMA journal_mode=WAL")  # safer with concurrent readers, and what Litestream backs up
        _conn.execute("PRAGMA foreign_keys=ON")
        _conn.execute("PRAGMA secure_delete=ON")  # overwrite deleted data (old tokens, deleted accounts) instead of leaving it in the file
        _conn.executescript(SCHEMA)
        # Columns added after the first release: asks brought in from LinkedIn or Gmail, and the Gmail link.
        for table, col, decl in (("requests", "source", "TEXT DEFAULT 'page'"), ("requests", "external_id", "TEXT DEFAULT ''"),
                                 ("users", "gmail_token", "TEXT DEFAULT ''"), ("users", "gmail_email", "TEXT DEFAULT ''"),
                                 ("users", "synced_at", "REAL"),
                                 # Accounts made before email confirmation existed count as confirmed; new sign-ups set 0.
                                 ("users", "email_verified", "INTEGER DEFAULT 1"),
                                 # Emails: referrers can turn off new-ask emails; candidates hear once when they're referred.
                                 ("users", "notify_asks", "INTEGER DEFAULT 1"),
                                 ("requests", "referred_at", "REAL"), ("requests", "told_at", "REAL"),
                                 # Referrers confirm a work email (not Gmail and the like) before their page goes live.
                                 ("users", "work_email", "TEXT DEFAULT ''"), ("users", "work_verified", "INTEGER DEFAULT 0")):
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


def end_all_sessions(user_id, keep=None):
    run("DELETE FROM sessions WHERE referrer_id = ? AND token != ?", (user_id, keep or ""))


# --- one-time links (email confirmation, password reset); only a hash is stored ---

def _h(token):
    return hashlib.sha256(token.encode()).hexdigest()


# Personal email providers: a referrer must confirm an address at their employer, not one of these.
PERSONAL_DOMAINS = set("""gmail.com googlemail.com yahoo.com ymail.com rocketmail.com outlook.com hotmail.com live.com msn.com
icloud.com me.com mac.com aol.com proton.me protonmail.com pm.me zoho.com zohomail.com zohomail.in yandex.com yandex.ru
mail.com gmx.com gmx.net gmx.de web.de rediffmail.com rediff.com qq.com 163.com 126.com tutanota.com tuta.io tutamail.com
fastmail.com hey.com duck.com mail.ru inbox.com hushmail.com email.com usa.com""".split())
PERSONAL_PREFIXES = ("gmail.", "yahoo.", "hotmail.", "outlook.", "live.", "aol.", "icloud.", "yandex.", "gmx.", "zoho")


def email_domain(email):
    return (email or "").rsplit("@", 1)[-1].strip().lower() if "@" in (email or "") else ""


def personal_email(email):
    d = email_domain(email)
    return not d or d in PERSONAL_DOMAINS or d.startswith(PERSONAL_PREFIXES)


def confirm_work_emails():
    """Referrers whose confirmed sign-in email is already at a company domain need no second confirmation."""
    for r in q("SELECT id, email FROM users WHERE email_verified = 1 AND work_verified = 0 AND work_email = ''"):
        if not personal_email(r["email"]):
            run("UPDATE users SET work_email = ?, work_verified = 1 WHERE id = ?", (r["email"].lower(), r["id"]))


def new_token(user_id, kind, hours):
    token = secrets.token_urlsafe(32)
    run("DELETE FROM tokens WHERE user_id = ? AND kind = ?", (user_id, kind))
    run("INSERT INTO tokens VALUES (?,?,?,?)", (_h(token), user_id, kind, time.time() + hours * 3600))
    return token


def use_token(token, kind):
    """Return the user id for a valid token and spend it, or None."""
    if not token:
        return None
    row = q("SELECT user_id FROM tokens WHERE token_hash = ? AND kind = ? AND expires > ?",
            (_h(token), kind, time.time()), one=True)
    if row:
        run("DELETE FROM tokens WHERE token_hash = ?", (_h(token),))
        return row["user_id"]
    return None


# --- encrypted secrets ---

def reseal_secrets():
    """Encrypt Gmail tokens stored before TOKEN_KEY was set, or re-encrypt them after a key rotation."""
    import secretbox
    n = 0
    for r in q("SELECT id, gmail_token FROM users WHERE gmail_token != ''"):
        if secretbox.needs_resealing(r["gmail_token"]):
            try:
                run("UPDATE users SET gmail_token = ? WHERE id = ?", (secretbox.reseal(r["gmail_token"]), r["id"]))
                n += 1
            except ValueError:  # can't open it with these keys: leave it; that person reconnects Gmail
                pass
    if n:  # rewrite the file so no old copy survives in the write-ahead log or free pages
        with _lock:
            db().execute("PRAGMA wal_checkpoint(TRUNCATE)")
            db().execute("VACUUM")
    return n


# --- deleting an account and everything tied to it ---

def delete_user(user_id):
    """Remove the account, its sessions and links, its page's roles, every ask sent to or by it, and their resumes."""
    files = [r["resume_file"] for r in q("SELECT resume_file FROM requests WHERE (referrer_id = ? OR candidate_id = ?) "
                                          "AND resume_file != ''", (user_id, user_id))]
    with _lock:
        c = db()
        for sql in ("DELETE FROM requests WHERE referrer_id = ? OR candidate_id = ?",
                    "DELETE FROM blocks WHERE referrer_id = ? OR candidate_id = ?"):
            c.execute(sql, (user_id, user_id))
        for sql in ("DELETE FROM roles WHERE referrer_id = ?", "DELETE FROM sessions WHERE referrer_id = ?",
                    "DELETE FROM tokens WHERE user_id = ?", "DELETE FROM users WHERE id = ?"):
            c.execute(sql, (user_id,))
        c.commit()
    for f in files:
        p = data_dir() / "resumes" / f
        if p.parent == data_dir() / "resumes" and p.exists():
            p.unlink()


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
