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


def signing_key():
    """A random key kept beside the database, for links that act without a sign-in (unsubscribe)."""
    p = data_dir() / "signing.key"
    if not p.exists():
        p.write_text(secrets.token_hex(32))
        p.chmod(0o600)
    return p.read_text().strip().encode()


def sign(*parts):
    return hmac.new(signing_key(), "|".join(map(str, parts)).encode(), hashlib.sha256).hexdigest()[:32]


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
CREATE TABLE IF NOT EXISTS domains (
  domain TEXT NOT NULL,        -- base email domain, e.g. acme.com
  company_key TEXT NOT NULL,   -- normalised company name
  company TEXT NOT NULL,       -- as first written
  status TEXT NOT NULL,        -- 'approved', 'pending' (an admin checks it) or 'rejected'
  created_at REAL NOT NULL,
  decided_at REAL,
  PRIMARY KEY (domain, company_key)
);
CREATE TABLE IF NOT EXISTS events (   -- page views and clicks, recorded by RefSort itself; kept 90 days
  id INTEGER PRIMARY KEY,
  t REAL NOT NULL,
  visitor TEXT NOT NULL,       -- anonymous, changes every day (hash of a daily secret, IP and browser); no cookie
  user_id INTEGER,             -- set when signed in, to see who comes back
  kind TEXT NOT NULL,          -- 'view', 'click' or 'here' (once a day per visitor: moved, touched, scrolled or typed)
  screen TEXT NOT NULL,        -- e.g. /@:handle/ask
  obj TEXT DEFAULT '',         -- the handle on referrer pages; the clicked label for clicks
  x REAL, y REAL,              -- clicks: x as a share of page width, y in pixels from the top
  device TEXT DEFAULT '',      -- 'mobile' or 'desktop'
  source TEXT DEFAULT ''       -- views: the other site that sent the visitor, e.g. linkedin.com
);
CREATE INDEX IF NOT EXISTS events_t ON events (t);
CREATE INDEX IF NOT EXISTS events_screen ON events (screen, kind);
CREATE INDEX IF NOT EXISTS events_visitor ON events (visitor, kind);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY,
  t REAL NOT NULL,
  user_id INTEGER NOT NULL,
  side TEXT NOT NULL,          -- 'candidate' or 'referrer'
  moment TEXT NOT NULL,        -- 'ask_sent', 'referred', 'queue'
  score INTEGER NOT NULL,      -- 1 to 5
  comment TEXT DEFAULT '',
  UNIQUE (user_id, moment)
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS broadcasts (  -- a referrer telling candidates about a role they can refer for
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL,
  title TEXT NOT NULL,
  job_url TEXT NOT NULL,
  location TEXT DEFAULT '',
  note TEXT DEFAULT '',
  created_at REAL NOT NULL,
  closed INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS broadcasts_open ON broadcasts (closed, created_at);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY,
  referrer_id INTEGER NOT NULL,
  csrf TEXT NOT NULL,
  expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (  -- one per referrer and candidate
  id INTEGER PRIMARY KEY,
  referrer_id INTEGER NOT NULL,
  candidate_id INTEGER NOT NULL,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  last_from TEXT DEFAULT '',          -- 'r' or 'c': who wrote last
  referrer_unread INTEGER DEFAULT 0,
  candidate_unread INTEGER DEFAULT 0,
  UNIQUE (referrer_id, candidate_id)
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY,
  conversation_id INTEGER NOT NULL,
  sender_id INTEGER NOT NULL,
  body TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_conv ON messages (conversation_id, created_at);
CREATE TABLE IF NOT EXISTS notices (   -- what the bell shows; names and roles are read from the request, not copied
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL,            -- who is told
  request_id INTEGER NOT NULL,
  kind TEXT NOT NULL,                  -- 'asked' or 'reminded' (to the referrer), or the request's new status (to the candidate)
  created_at REAL NOT NULL,
  seen_at REAL,
  emailed_at REAL                      -- null while an email still has to go out
);
CREATE INDEX IF NOT EXISTS notices_user ON notices (user_id, created_at);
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
                                 ("users", "notify_updates", "INTEGER DEFAULT 1"),  # candidates: emails about their requests
                                 ("requests", "referred_at", "REAL"), ("requests", "told_at", "REAL"),
                                 # Referrers confirm a work email (not Gmail and the like) before their page goes live.
                                 ("users", "work_email", "TEXT DEFAULT ''"), ("users", "work_verified", "INTEGER DEFAULT 0"),
                                 # The company a referrer names must belong to their work email's domain.
                                 ("users", "company_ok", "INTEGER DEFAULT 0"),
                                 # Sign in with Google; accounts made through it have no password of their own.
                                 ("users", "google_sub", "TEXT"), ("users", "has_password", "INTEGER DEFAULT 1"),
                                 # Sign in with LinkedIn (name, email and photo).
                                 ("users", "linkedin_sub", "TEXT"),
                                 # How many new requests a referrer takes in any 7 days (0: no limit).
                                 ("users", "ask_limit", "INTEGER DEFAULT 10"),
                                 # The job post a candidate pasted, when RefSort has no full description of the role.
                                 ("requests", "job_desc", "TEXT DEFAULT ''"), ("requests", "job_title", "TEXT DEFAULT ''"), ("requests", "role_said", "TEXT DEFAULT ''"), ("requests", "role_options", "TEXT DEFAULT ''"),
                                 # The LinkedIn account that confirmed someone's name, and the name it gave: the tick on their photo.
                                 ("users", "li_proof", "TEXT DEFAULT ''"), ("users", "li_name", "TEXT DEFAULT ''"),
                                 # A LinkedIn name that didn't match, kept so the person can ask for a manual check (and when they did).
                                 ("users", "li_seen_sub", "TEXT DEFAULT ''"), ("users", "li_seen_name", "TEXT DEFAULT ''"), ("users", "li_check_at", "REAL DEFAULT 0"),
                                 # Where someone was headed when they signed up, kept across the email confirmation.
                                 ("users", "signup_next", "TEXT DEFAULT ''"),
                                 # Candidate profile: a resume kept for every ask, a portfolio, a short brief, the role wanted.
                                 ("users", "resume_file", "TEXT DEFAULT ''"), ("users", "resume_name", "TEXT DEFAULT ''"),
                                 ("users", "portfolio_url", "TEXT DEFAULT ''"), ("users", "brief", "TEXT DEFAULT ''"),
                                 ("users", "seeking", "TEXT DEFAULT ''"), ("requests", "portfolio_url", "TEXT DEFAULT ''"),
                                 # When the referrer first opened an ask, for response times.
                                 ("requests", "opened_at", "REAL"),
                                 # When the fit was worked out, to redo it once newer roles are loaded.
                                 ("requests", "fit_at", "REAL"),
                                 # Subject line or conversation title of an ask imported from LinkedIn or Gmail.
                                 ("requests", "subject", "TEXT DEFAULT ''"),
                                 # What a candidate is looking for: where they want to work, and their notice period.
                                 ("users", "seek_location", "TEXT DEFAULT ''"), ("users", "notice_period", "TEXT DEFAULT ''"),
                                 ("users", "work_mode", "TEXT DEFAULT ''"),
                                 # The named link (?via=...) a visitor opened, and what brought each new account.
                                 ("events", "link", "TEXT DEFAULT ''"), ("users", "signup_link", "TEXT DEFAULT ''"),
                                 ("users", "signup_source", "TEXT DEFAULT ''"),
                                 # Someone's photo, if they shared one: a file name in photos/.
                                 ("users", "photo_file", "TEXT DEFAULT ''"),
                                 # Chat: whether candidates may message a referrer, and when the unread-message email last went.
                                 ("users", "questions_on", "INTEGER DEFAULT 1"), ("users", "digest_at", "REAL DEFAULT 0"), ("users", "drip_at", "REAL DEFAULT 0"), ("requests", "reminders", "INTEGER DEFAULT 0"), ("requests", "reminded_at", "REAL DEFAULT 0"), ("requests", "drips", "INTEGER DEFAULT 0"),
                                 # The referrer's own words on what it's like to work at their company, shown on their page.
                                 ("users", "work_note", "TEXT DEFAULT ''"),
                                 # Which side they last had open: refer or seek.
                                 ("users", "side", "TEXT DEFAULT ''"),
                                 # How the signed-in pages look: '' (light), dark, or auto (follows the device).
                                 ("users", "theme", "TEXT DEFAULT ''"),
                                 # First-time set-up: the last step answered, whether they'd move for a role, and the pay they want.
                                 ("users", "onb_step", "INTEGER DEFAULT 0"), ("users", "relocate", "TEXT DEFAULT ''"), ("users", "expected_pay", "TEXT DEFAULT ''"),
                                 # A closed ask: why (role = gone from the careers page, age = no answer in EXPIRE_DAYS), and the role's title then.
                                 ("requests", "expired_why", "TEXT DEFAULT ''"), ("requests", "role_title", "TEXT DEFAULT ''"),
                                 # When the daily roles reload last tried this referrer's job board, worked or not.
                                 ("users", "roles_checked_at", "REAL DEFAULT 0"),
                                 # Who can ask a referrer: open (a readable link search engines may list) or known (an unguessable
                                 # link kept out of search). New pages start on known; pages made before this stay open.
                                 ("users", "who_asks", "TEXT DEFAULT 'open'"),
                                 # The job post a referrer pasted with a role they added, so nobody who asks has to.
                                 ("broadcasts", "description", "TEXT DEFAULT ''"),
                                 # A role that isn't on the referrer's page: where the job seeker found it, and its job ID there.
                                 ("requests", "found_on", "TEXT DEFAULT ''"), ("requests", "job_id", "TEXT DEFAULT ''")):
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


# --- does the company a referrer names belong to their work email's domain? ---

_SUFFIX = set("com co org net gov edu ac in io ai app dev tech uk us de fr jp au ca sg nl se ch es it br cn kr ie il nz".split())
_STOP = set("""inc inc. llc ltd ltd. limited corp corporation co company plc pvt private pte gmbh ag sa bv the
group holdings technologies technology tech labs lab software solutions systems services global india""".split())


def base_domain(domain):
    """eng.acme.co.uk -> acme.co.uk; mail.acme.com -> acme.com."""
    parts = [p for p in (domain or "").lower().strip(".").split(".") if p]
    if len(parts) >= 3 and parts[-2] in _SUFFIX and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _label(domain):
    parts = base_domain(domain).split(".")
    while len(parts) > 1 and parts[-1] in _SUFFIX:
        parts.pop()
    return parts[-1] if parts else ""


def _words(company):
    import re
    return [w for w in re.sub(r"[^a-z0-9& ]+", " ", (company or "").lower().replace("&", " and ")).split() if w]


def company_key(company):
    words = _words(company)
    core = [w for w in words if w not in _STOP]
    return " ".join(core or words)


# What people type to get past a required company field. Real names stay out of this list, however odd: Nothing, X and Freelancer are companies.
_NOT_A_COMPANY = set("""na nan nil none null no nope notapplicable nocompany notworking notemployed unemployed jobless unknown undefined tbd tba
test testing asdf qwerty company mycompany yourcompany companyname selfemployed freelance student confidential prefernottosay""".split())


def real_company(name):
    """False for an empty name or a stand-in such as NA, N/A, none or "-"."""
    squashed = "".join(ch for ch in (name or "").casefold() if ch.isalnum())
    return bool(squashed.strip("0")) and squashed not in _NOT_A_COMPANY


def name_matches(domain, company):
    """True when the name plainly fits the domain: Acme Corp / acme.com, Scale AI / scale.com,
    International Business Machines / ibm.com. Anything else waits for an admin."""
    label = _label(domain).replace("-", "")
    words = [w for w in _words(company) if w not in _STOP] or _words(company)
    if len(label) < 2 or not words:
        return False
    squashed = "".join(words)
    initials = "".join(w[0] for w in words if w != "and")
    # Exact on purpose: a look-alike such as micro.com for Microsoft or googlecareers.com for Google waits for an admin.
    return label == squashed or (len(label) >= 3 and (label == words[0] or label == initials))


def company_status(email, company):
    """'approved', 'pending' or 'rejected' for this company at this work email's domain. A new pair that plainly
    matches is approved on the spot; any other new pair is saved as pending. Returns (status, is_new)."""
    domain, key = base_domain(email_domain(email)), company_key(company)
    if not domain or not key:
        return "pending", False
    row = q("SELECT status FROM domains WHERE domain = ? AND company_key = ?", (domain, key), one=True)
    if row:
        return row["status"], False
    status = "approved" if name_matches(domain, company) else "pending"
    run("INSERT OR IGNORE INTO domains VALUES (?,?,?,?,?,?)",
        (domain, key, company.strip()[:200], status, time.time(), time.time() if status == "approved" else None))
    return status, True


def domain_companies(email):
    """Companies already approved for this work email's domain, to offer the person as a choice."""
    return [r["company"] for r in q("SELECT company FROM domains WHERE domain = ? AND status = 'approved' ORDER BY created_at",
                                     (base_domain(email_domain(email)),))]


def refresh_company_ok(user_id):
    """Set users.company_ok from their work email and company. Returns (status, is_new)."""
    u = q("SELECT work_email, company FROM users WHERE id = ?", (user_id,), one=True)
    if not u or not u["work_email"] or not u["company"]:
        run("UPDATE users SET company_ok = 0 WHERE id = ?", (user_id,))
        return "pending", False
    status, new = company_status(u["work_email"], u["company"])
    run("UPDATE users SET company_ok = ? WHERE id = ?", (1 if status == "approved" else 0, user_id))
    return status, new


def decide_company(domain, key, approve):
    """An admin approves or rejects a pending pair; returns the ids of the referrers it affects."""
    run("UPDATE domains SET status = ?, decided_at = ? WHERE domain = ? AND company_key = ?",
        ("approved" if approve else "rejected", time.time(), domain, key))
    ids = [r["id"] for r in q("SELECT id, work_email, company FROM users WHERE gives_referrals = 1 AND work_email != ''")
           if base_domain(email_domain(r["work_email"])) == domain and company_key(r["company"]) == key]
    for i in ids:
        run("UPDATE users SET company_ok = ? WHERE id = ?", (1 if approve else 0, i))
    return ids


def check_companies():
    """At start-up: work out company_ok for referrers who have a work email (new rule, existing accounts)."""
    for r in q("SELECT id FROM users WHERE gives_referrals = 1 AND work_email != ''"):
        refresh_company_ok(r["id"])


# --- usage: anonymous page views and clicks ---

def visitor_id(ip, agent):
    """Same visitor all day, unlinkable across days: the daily secret is replaced each day and never kept."""
    day = time.strftime("%Y-%m-%d", time.gmtime())
    row = q("SELECT v FROM meta WHERE k = 'visitor_salt'", one=True)
    salt_day, _, salt = (row["v"] if row else "").partition(" ")
    if salt_day != day:
        salt = secrets.token_hex(16)
        run("INSERT OR REPLACE INTO meta VALUES ('visitor_salt', ?)", (f"{day} {salt}",))
    return hashlib.sha256(f"{salt}|{ip}|{agent}".encode()).hexdigest()[:16]


def log_event(visitor, user_id, kind, screen, obj="", x=None, y=None, device="", source="", link=""):
    run("INSERT INTO events (t, visitor, user_id, kind, screen, obj, x, y, device, source, link) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (time.time(), visitor, user_id, kind, screen[:80], (obj or "")[:80], x, y, device, (source or "")[:80], link))


# Visitors who did something a person does. The rest (page views and nothing else) are mostly bots posing as browsers.
PEOPLE = "SELECT visitor FROM events WHERE kind IN ('click', 'here') OR user_id IS NOT NULL"


def log_here(visitor, user_id, screen):
    if not q("SELECT 1 FROM events WHERE visitor = ? AND kind = 'here'", (visitor,), one=True):
        log_event(visitor, user_id, "here", screen)


def prune_events(days=90):
    run("DELETE FROM events WHERE t < ?", (time.time() - days * 86400,))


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
    files += [r["resume_file"] for r in q("SELECT resume_file FROM users WHERE id = ? AND resume_file != ''", (user_id,))]
    photos = [r["photo_file"] for r in q("SELECT photo_file FROM users WHERE id = ? AND photo_file != ''", (user_id,))]
    with _lock:
        c = db()
        c.execute("DELETE FROM messages WHERE conversation_id IN (SELECT id FROM conversations WHERE referrer_id = ? OR candidate_id = ?)",
                  (user_id, user_id))
        c.execute("DELETE FROM notices WHERE user_id = ? OR request_id IN (SELECT id FROM requests WHERE referrer_id = ? OR candidate_id = ?)",
                  (user_id, user_id, user_id))
        for sql in ("DELETE FROM requests WHERE referrer_id = ? OR candidate_id = ?",
                    "DELETE FROM conversations WHERE referrer_id = ? OR candidate_id = ?",
                    "DELETE FROM blocks WHERE referrer_id = ? OR candidate_id = ?"):
            c.execute(sql, (user_id, user_id))
        for sql in ("DELETE FROM roles WHERE referrer_id = ?", "DELETE FROM sessions WHERE referrer_id = ?",
                    "DELETE FROM events WHERE user_id = ?", "DELETE FROM feedback WHERE user_id = ?",
                    "DELETE FROM tokens WHERE user_id = ?", "DELETE FROM broadcasts WHERE user_id = ?",
                    "DELETE FROM users WHERE id = ?"):
            c.execute(sql, (user_id,))
        c.commit()
    for f in files:
        p = data_dir() / "resumes" / f
        if p.parent == data_dir() / "resumes" and p.exists():
            p.unlink()
    for f in photos:
        (data_dir() / "photos" / Path(f).name).unlink(missing_ok=True)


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
