#!/usr/bin/env python3
"""Referral platform, local prototype.

Everyone signs up, then creates a profile (with their LinkedIn link) as the
first step. People who give referrals also publish a page (/@handle) with
their company and its open roles. Signed-in people ask for a referral there,
like a job application (resume, cover letter, expected pay, job link). Each
request gets an automatic fit check, the referrer works through requests on a
dashboard, and the candidate can follow the status of what they sent.

Run:  python3 server.py  [--port 8787]
"""
import argparse
import base64
import hashlib
import html
import json
import os
import re
import secrets
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from email.parser import BytesParser
from email.policy import HTTP
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "skills" / "referrals" / "scripts"))

import fetch_jobs  # noqa: E402  (shared with the Claude Code plugin)
import fitcheck  # noqa: E402
import functions  # noqa: E402
import imports  # noqa: E402
import mailer  # noqa: E402
import secretbox  # noqa: E402
import store  # noqa: E402

# Public deployment settings (all optional for local use; see README, "Deploying").
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")  # e.g. https://refsort.app
SECURE = PUBLIC_URL.startswith("https://")  # cookies only over HTTPS, plus HSTS
TRUST_PROXY = os.environ.get("TRUST_PROXY") == "1"
ADMIN_EMAILS = {x.strip().lower() for x in os.environ.get("ADMIN_EMAILS", "").split(",") if x.strip()}  # who sees /admin  # behind Caddy/Fly: read the client IP from X-Forwarded-For

MAX_UPLOAD = 5 * 1024 * 1024
MAX_EXPORT = 200 * 1024 * 1024  # LinkedIn export zip
SOURCES = {"linkedin": "LinkedIn", "gmail": "Gmail"}
STATUSES = ["new", "reviewing", "waiting", "referred", "declined"]
CANDIDATE_STATUS = {"new": "Sent", "reviewing": "In review", "waiting": "Waiting on you",
                    "referred": "Referred", "declined": "Not referred"}
VERDICTS = {"strong": "Strong fit", "possible": "Possible fit", "needs_info": "Needs info", "no_match": "No match"}
HANDLE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,29}$")
LINKEDIN_RE = re.compile(r"^https?://([a-z]{2,3}\.)?linkedin\.com/in/[^/?#\s]+/?(\?.*)?$", re.I)
_ask_log = defaultdict(deque)  # user id -> recent submit times
_hits = defaultdict(deque)  # (bucket, key) -> recent times; one process, so memory is enough
_hits_lock = threading.Lock()


def limited(bucket, key, n, window):
    """True if `key` has used up `n` tries in the last `window` seconds; otherwise counts this try."""
    now = time.time()
    with _hits_lock:
        log = _hits[(bucket, key)]
        while log and log[0] < now - window:
            log.popleft()
        if len(log) >= n:
            return True
        log.append(now)
        return False


def e(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def safe_url(u):
    u = (u or "").strip()
    return u if re.match(r"^https?://", u, re.I) else ""


def norm_linkedin(u):
    u = (u or "").strip()
    if u and not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    return u.split("?")[0].rstrip("/")


def safe_next(n):
    return n if n and n.startswith("/") and not n.startswith("//") else ""


def ago(ts):
    d = time.time() - ts
    for n, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if d >= n:
            return f"{int(d // n)}{unit} ago"
    return "just now"


CSS = (HERE / "style.css").read_text()
ASSETS = {  # brand files from refsort-brand/, served from this origin so the CSP stays 'self'
    name: ((HERE / "assets" / name).read_bytes(), ctype)
    for name, ctype in [("favicon.svg", "image/svg+xml"), ("primary.svg", "image/svg+xml"), ("reversed.svg", "image/svg+xml"),
                        ("akt-400.woff2", "font/woff2"), ("akt-500.woff2", "font/woff2"), ("akt-700.woff2", "font/woff2"),
                        ("symbol.svg", "image/svg+xml"), ("pile.jpg", "image/jpeg"),
                        ("kit.js", "text/javascript; charset=utf-8")]
}


CONTACT = os.environ.get("CONTACT_EMAIL", "")
FOOTER = ('<a href="/privacy">Privacy</a> · <a href="/terms">Terms</a>'
          + (' · <a href="mailto:' + e(CONTACT) + '">Contact</a>' if CONTACT else ""))


def page(title, body, user=None, refresh=None, here="", bar=True):
    def a(href, text):
        return f'<a href="{href}"{" class=here" if href == here else ""}>{text}</a>'
    if user:
        links = []
        if user["profile_done"] and user["gives_referrals"]:
            links += [a("/dashboard", "Requests to me"), a(f'/@{e(user["handle"])}', "My page")]
        links.append(a("/get-referred", "Get referred"))
        if user["profile_done"]:
            links.append(a("/me/requests", "My asks"))
        links.append(a("/profile", "Profile"))
        if is_admin(user):
            links.append(a("/admin", "Admin"))
        links.append(f'<form method="post" action="/logout" class="inline"><input type="hidden" name="csrf" value="{e(user["csrf"])}">'
                     '<button class="link">Log out</button></form>')
        nav = "".join(links)
    else:
        nav = (a("/refer", "Refer") + a("/get-referred", "Get referred") + '<a href="/login">Log in</a>'
               '<a class="btn small" href="/signup">Sign up</a>')
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    if bar and user and not user["email_verified"]:
        nav_note = (f'<div class="verify-bar">Confirm your email: we sent a link to <b>{e(user["email"])}</b>. '
                    f'Until then you can\'t send asks, and your page stays hidden. '
                    f'<form method="post" action="/verify/resend" class="inline"><input type="hidden" name="csrf" value="{e(user["csrf"])}">'
                    f'<button class="link">Send it again</button></form></div>')
        body = nav_note + body
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{meta}
<title>{e(title)} · RefSort</title><link rel="icon" type="image/svg+xml" href="/favicon.svg"><style>{CSS}</style></head><body>
<header class="top"><a class="logo" href="/"><img src="/assets/primary.svg" alt="RefSort"></a><nav>{nav}</nav></header>
<main>{body}</main>
<footer><div class="in"><img src="/assets/reversed.svg" alt="RefSort"><span>{FOOTER}</span></div></footer></body></html>"""


def is_admin(u):
    return bool(u and u["email_verified"] and u["email"].lower() in ADMIN_EMAILS)


def page_live(u):
    """A referrer page is public once the email and a work email are confirmed and the company named belongs to that
    work email's domain (admins are exempt)."""
    return bool(u["email_verified"] and ((u["work_verified"] and u["company_ok"]) or is_admin(u)))


def google_signin():
    return bool(os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET"))


def flash(msg="", err=""):
    return (f'<p class="flash ok">{e(msg)}</p>' if msg else "") + (f'<p class="flash error">{e(err)}</p>' if err else "")


def session_cookie(token, max_age=14 * 86400):
    return f"sid={token}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax" + ("; Secure" if SECURE else "")


def make_handle(linkedin_url, name, user_id):
    """Page address from the LinkedIn profile slug (else the name), made unique."""
    slug = (linkedin_url or "").rstrip("/").rsplit("/", 1)[-1] if "/in/" in (linkedin_url or "") else ""
    base = re.sub(r"-+", "-", re.sub(r"[^a-z0-9-]", "", unicodedata.normalize("NFKD", urllib.parse.unquote(slug or name or "")).encode("ascii", "ignore").decode().lower().replace(" ", "-")))
    base = base.strip("-")[:26].strip("-") or "me"
    base = base if len(base) >= 2 else base + "-page"
    h, n = base, 2
    while store.q("SELECT 1 FROM users WHERE handle = ? AND id != ?", (h, user_id), one=True):
        h, n = f"{base}-{n}", n + 1
    return h


def toggle(u, back):
    on = bool(u["accepting"])
    return (f'<form method="post" action="/profile/accepting" class="toggle-form"><input type="hidden" name="csrf" value="{e(u["csrf"])}">'
            f'<input type="hidden" name="back" value="{e(back)}">'
            f'<button class="toggle{" on" if on else ""}" role="switch" aria-checked="{"true" if on else "false"}">'
            f'<span class="knob"></span>Taking referral requests <b>{"On" if on else "Off"}</b></button></form>')


def notify_toggle(u, back):
    on = bool(u["notify_asks"])
    return (f'<form method="post" action="/profile/notify" class="toggle-form"><input type="hidden" name="csrf" value="{e(u["csrf"])}">'
            f'<input type="hidden" name="back" value="{e(back)}">'
            f'<button class="toggle{" on" if on else ""}" role="switch" aria-checked="{"true" if on else "false"}">'
            f'<span class="knob"></span>Email me about new asks <b>{"On" if on else "Off"}</b></button></form>')


def first_name(name):
    return (name or "").split()[0] if (name or "").split() else "there"


def avatar(name):
    initials = "".join(w[0] for w in (name or "?").split()[:2]).upper()
    return f'<div class="avatar">{e(initials)}</div>'


def field(label, name, value="", kind="text", req=False, hint="", attrs=""):
    r = " required" if req else ""
    if kind == "textarea":
        inp = f'<textarea name="{name}" rows="6"{r} {attrs}>{e(value)}</textarea>'
    else:
        inp = f'<input type="{kind}" name="{name}" value="{e(value)}"{r} {attrs}>'
    h = f'<small>{e(hint)}</small>' if hint else ""
    return f'<label>{e(label)}{" *" if req else ""}{inp}{h}</label>'


def linkedin_link(u, text="LinkedIn profile"):
    u = safe_url(u)
    return f'<a class="li" href="{e(u)}" target="_blank" rel="noopener">{e(text)}</a>' if u else ""


class App(BaseHTTPRequestHandler):
    server_version = "RefSort/0.2"
    timeout = 60  # drop connections that stall (slow clients holding threads)

    def base_url(self):
        """The site's public address, for links people copy and for OAuth and email links."""
        return PUBLIC_URL or f'http://{self.headers.get("Host", "127.0.0.1:8787")}'

    def client_ip(self):
        if TRUST_PROXY and self.headers.get("X-Forwarded-For"):
            return self.headers["X-Forwarded-For"].split(",")[-1].strip()
        return self.client_address[0]

    # ---------- plumbing ----------
    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.command, self.path.split("?")[0]))

    def send(self, body, status=200, ctype="text/html; charset=utf-8", headers=None):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; img-src 'self' data:; "
                                                    "form-action 'self' https://accounts.google.com; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if SECURE:
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to, cookie=None):
        self.send_response(303)
        self.send_header("Location", to)
        if SECURE:
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def not_found(self):
        self.send(page("Not found", '<section class="card"><h1>Not found</h1><p><a href="/">Home</a></p></section>',
                       self.user()), 404)

    def cookie_token(self):
        c = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        return c["sid"].value if "sid" in c else None

    def user(self):
        if not hasattr(self, "_user"):
            self._user = store.session(self.cookie_token())
        return self._user

    def reload_user(self):
        self._user = store.session(self.cookie_token())
        return self._user

    def query(self):
        return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}

    def form(self, limit=MAX_UPLOAD):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit + 200_000:
            raise ValueError(f"Upload too large ({limit // (1024 * 1024)} MB max).")
        raw = self.rfile.read(n)
        ctype = self.headers.get("Content-Type", "")
        fields, files = {}, {}
        if ctype.startswith("multipart/form-data"):
            msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + raw)
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                fname = part.get_filename()
                payload = part.get_payload(decode=True) or b""
                if fname is not None:
                    if payload:
                        files[name] = (fname, payload)
                else:
                    fields[name] = payload.decode("utf-8", "replace")
        else:
            fields = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode("utf-8", "replace")).items()}
        return {k: v.strip() for k, v in fields.items()}, files

    def need_user(self, f=None, profile=True, referrer=False, verified=True):
        """Signed-in user with a confirmed email (unless verified=False) and a finished profile (unless
        profile=False). Sends the response itself if not."""
        u = self.user()
        if not u:
            self.redirect("/login?next=" + urllib.parse.quote(self.path))
            return None
        if f is not None and not secrets.compare_digest(f.get("csrf", ""), u["csrf"]):
            self.send("Bad form token. Go back, reload and try again.", 403, "text/plain")
            return None
        if verified and not u["email_verified"]:
            self.redirect("/check-email")
            return None
        if profile and not u["profile_done"]:
            self.redirect("/profile?next=" + urllib.parse.quote(self.path))
            return None
        if referrer and not u["gives_referrals"]:
            self.redirect("/profile")
            return None
        return u

    # ---------- routing ----------
    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        try:
            if path == "/healthz":
                store.q("SELECT 1")
                return self.send("ok", ctype="text/plain")
            if path == "/":
                return self.home()
            if path == "/refer":
                return self.refer_page()
            if path == "/get-referred":
                return self.seek_page()
            if path in ("/favicon.svg", "/favicon.ico"):
                path = "/assets/favicon.svg"
            if path.startswith("/assets/") and path[8:] in ASSETS:
                data, ctype = ASSETS[path[8:]]
                return self.send(data, ctype=ctype, headers={"Cache-Control": "public, max-age=86400"})
            if path in ("/signup", "/login"):
                return self.auth_page(path[1:])
            if path == "/verify":
                return self.verify()
            if path == "/check-email":
                return self.check_email()
            if path == "/verify-work":
                return self.verify_work()
            if path == "/admin":
                return self.admin_page()
            if path in ("/privacy", "/terms"):
                return self.legal(path[1:])
            if path == "/auth/google":
                return self.google_start()
            if path == "/auth/google/callback":
                return self.google_callback()
            if path == "/forgot":
                return self.forgot_page()
            if path == "/reset":
                return self.reset_page()
            if path == "/profile":
                return self.profile_page()
            if path == "/me/requests":
                return self.my_requests()
            if path == "/dashboard":
                return self.dashboard()
            if path == "/dashboard/reply-kit":
                return self.reply_kit()
            if path == "/gmail/connect":
                return self.gmail_connect()
            if path == "/gmail/callback":
                return self.gmail_callback()
            m = re.match(r"^/dashboard/r/(\d+)(/resume)?$", path)
            if m:
                return self.request_detail(int(m.group(1)), bool(m.group(2)))
            m = re.match(r"^/@([a-z0-9-]+)(/ask|/thanks)?$", path)
            if m:
                return {None: self.public_page, "/ask": self.ask_form, "/thanks": self.thanks}[m.group(2)](m.group(1))
            return self.not_found()
        except BrokenPipeError:
            pass

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/import/linkedin" and not self.user():
            return self.send("Log in first.", 401, "text/plain", headers={"Connection": "close"})
        try:
            f, files = self.form(MAX_EXPORT if path == "/import/linkedin" else MAX_UPLOAD)
        except ValueError as ex:
            return self.send(str(ex), 413, "text/plain")
        if path in ("/signup", "/login"):
            return self.auth_submit(path[1:], f)
        if path == "/verify-work/resend":
            return self.verify_work_resend(f)
        if path == "/verify/resend":
            return self.verify_resend(f)
        if path == "/forgot":
            return self.forgot_submit(f)
        if path == "/reset":
            return self.reset_submit(f)
        if path == "/logout":
            if self.need_user(f, profile=False, verified=False):
                store.end_session(self.cookie_token())
                self.redirect("/", session_cookie("", 0))
            return
        if path == "/profile":
            return self.profile_submit(f)
        if path == "/account/delete":
            u = self.need_user(f, profile=False, verified=False)
            if not u:
                return
            ok = (store.check_pw(f.get("password", ""), u["pw_hash"]) if u["has_password"]
                  else f.get("confirm_email", "").lower() == u["email"].lower())
            if limited("delete", u["id"], 5, 3600) or not ok:
                return self.profile_page(err=("That password isn't right" if u["has_password"] else "That email doesn't match your account")
                                         + ", so nothing was deleted.")
            store.delete_user(u["id"])
            return self.send(page("Account deleted", '<section class="card narrow"><h1>Your account and data are deleted.</h1>'
                                  '<p><a href="/">Back to RefSort</a></p></section>'),
                             headers={"Set-Cookie": session_cookie("", 0)})
        if path == "/profile/roles":
            return self.roles_refresh(f)
        if path == "/profile/company":
            return self.company_choose(f)
        if path == "/admin/company":
            return self.admin_company(f)
        if path == "/profile/notify":
            u = self.need_user(f, referrer=True)
            if u:
                store.run("UPDATE users SET notify_asks = 1 - notify_asks WHERE id = ?", (u["id"],))
                self.redirect(safe_next(f.get("back", "")) or "/dashboard")
            return
        if path == "/profile/accepting":
            u = self.need_user(f, referrer=True)
            if u:
                store.run("UPDATE users SET accepting = 1 - accepting WHERE id = ?", (u["id"],))
                self.redirect(safe_next(f.get("back", "")) or "/dashboard")
            return
        if path == "/import/linkedin":
            return self.import_linkedin(f, files)
        if path == "/import/gmail":
            return self.import_gmail(f)
        if path == "/gmail/disconnect":
            u = self.need_user(f, referrer=True)
            if u:
                store.run("UPDATE users SET gmail_token = '', gmail_email = '' WHERE id = ?", (u["id"],))
                self.dashboard(msg="Gmail disconnected. RefSort no longer has access.")
            return
        m = re.match(r"^/dashboard/r/(\d+)/(status|recheck|block|unblock|referred)$", path)
        if m:
            return self.request_action(int(m.group(1)), m.group(2), f)
        m = re.match(r"^/@([a-z0-9-]+)/ask$", path)
        if m:
            return self.ask_submit(m.group(1), f, files)
        self.not_found()

    def referrer(self, handle):
        r = store.q("SELECT * FROM users WHERE handle = ? AND gives_referrals = 1 AND profile_done = 1",
                    (handle,), one=True)
        if r and not page_live(r):
            u = self.user()
            return r if u and u["id"] == r["id"] else None  # unconfirmed pages are visible only to their owner
        return r

    # ---------- public pages ----------
    WINS = """<section class="wins"><div class="win"><span class="eyebrow">For candidates</span><h3>Get seen, not buried.</h3>
<ul><li>Ask on one page: resume, note, expected pay, job link</li><li>Checked against the real opening</li>
<li>If you fit, you're at the top of the list</li></ul></div>
<div class="win"><span class="eyebrow">For referrers</span><h3>Refer the best. Get paid for it.</h3>
<ul><li>Every ask scored against your open roles</li><li>Strengths and gaps written out</li>
<li>Refer with confidence and earn the bonus</li></ul></div>
<div class="win"><span class="eyebrow">For companies</span><h3>Better hires through referrals.</h3>
<ul><li>Referrals matched to the role's must-haves</li><li>Vouched for by employees who know them</li>
<li>Candidates who can do the job</li></ul></div></section>"""

    def home(self):
        u = self.user()
        body = f"""<section class="choose-hero"><span class="eyebrow">One product. Three wins.</span>
<h1>Referral asks pile up. The right ones get lost.</h1>
<p>Every day, referral requests land in LinkedIn DMs and email, and most are never opened. The genuine candidate sits unread
on page four of an inbox. RefSort puts every ask in one list, checked against the company's real open roles and sorted by fit, so:</p>
<ul class="three-wins"><li><b>The right candidate</b> gets the job</li><li><b>The employee who refers</b> earns the bonus</li>
<li><b>The company</b> hires someone checked against the real role</li></ul><p class="which">Which side are you on?</p></section>
<section class="choose"><a class="side refer" href="/refer"><span class="eyebrow">I work at a company</span><h2>Refer</h2>
<p>Turn the referral asks in your LinkedIn DMs into one list sorted by fit. Refer the best and earn the bonus.</p>
<span class="go">Start referring →</span></a>
<a class="side seek" href="/get-referred"><span class="eyebrow">I'm looking for my next job</span><h2>Get referred</h2>
<p>Ask on a referrer's own page instead of their crowded inbox. Your ask is checked against the real opening, so if you fit, you're seen first.</p>
<span class="go">Get referred →</span></a></section>
{self.WINS}"""
        self.send(page("Referrals that work for everyone", body, u, here="/"))

    def refer_page(self):
        u = self.user()
        if not u:
            cta = '<a class="btn" href="/signup">Make my referral page</a>'
        elif not u["profile_done"]:
            cta = '<a class="btn" href="/profile">Finish your profile</a>'
        elif u["gives_referrals"]:
            cta = '<a class="btn" href="/dashboard">See your asks</a>'
        else:
            cta = '<a class="btn" href="/profile">Add your company to get a page</a>'
        body = f"""<section class="hero"><div><span class="eyebrow">Refer</span>
<h1>Refer the right people. Earn the bonus.</h1>
<p>RefSort turns the referral asks piling up in your LinkedIn inbox into one list, sorted by fit. The candidates who fit get seen,
you refer them in minutes and collect your company's referral bonus, and your company hires people already checked against the real role.</p>
<div class="ctas">{cta}<a class="btn ghost" href="/get-referred">I want to get referred</a></div></div>
<figure><img src="/assets/pile.jpg" alt="A stack of envelopes with one vermilion card on top"></figure></section>
<section class="steps"><div><b>01</b><h3>Share one page</h3><p>Your company, your team and the roles you can refer for, at an address made from your LinkedIn.
Asks already in your LinkedIn DMs come in too.</p></div>
<div><b>02</b><h3>Every ask is checked</h3><p>Resume, note and job link are scored on the role's must-haves, seniority and location, with the evidence shown.</p></div>
<div><b>03</b><h3>Refer the best first</h3><p>A short list sorted by fit. The genuine candidate is at the top, so the right person gets the job
and you get the bonus.</p></div></section>"""
        self.send(page("Refer the right people", body, u, here="/refer"))

    def seek_page(self):
        u = self.user()
        q = (self.query().get("q") or "").strip()[:80]
        sql = ("SELECT handle, name, title, company FROM users WHERE gives_referrals = 1 AND accepting = 1 AND profile_done = 1 "
               "AND email_verified = 1 AND (work_verified = 1 AND company_ok = 1" + " OR LOWER(email) = ?" * len(ADMIN_EMAILS) + ")")
        args = tuple(sorted(ADMIN_EMAILS))
        if q:
            sql += " AND (company LIKE ? OR name LIKE ? OR title LIKE ? OR team LIKE ?)"
            args += (f"%{q}%",) * 4
        people = store.q(sql + " ORDER BY created_at DESC LIMIT 60", args)
        cards = "".join(
            f'<a class="person" href="/@{e(p["handle"])}">{avatar(p["name"])}<div><b>{e(p["name"])}</b>'
            f'<span>{e(p["title"])}{" · " if p["title"] and p["company"] else ""}{e(p["company"])}</span></div></a>'
            for p in people)
        invite = f'{e(self.base_url())}/refer'
        if not cards:
            who = f'at {e(q)} ' if q else ''
            cards = (f'<div class="empty invite"><b>No one {who}is on RefSort yet.</b> If you know someone there, send them '
                     f'<code>{invite}</code> so they can make a referral page and you can ask them properly.'
                     + (' <a href="/get-referred#people">See everyone on RefSort</a>' if q else '') + '</div>')
        if not u:
            cta = '<a class="btn" href="/signup?next=/get-referred">Create my profile</a>'
        elif not u["profile_done"]:
            cta = '<a class="btn" href="/profile?next=/get-referred">Finish your profile</a>'
        else:
            cta = '<a class="btn" href="/me/requests">See my asks</a>'
        body = f"""<section class="hero"><div><span class="eyebrow">Get referred</span>
<h1>Get referred by someone inside.</h1>
<p>A referral is the surest way into a company, but asks sent as LinkedIn DMs mostly go unread. On RefSort you ask on the
referrer's own page, your ask is checked against the real opening, and if you fit, you're at the top of their list.</p>
<div class="ctas">{cta}<a class="btn ghost" href="#people">Referrers on RefSort</a></div></div>
<figure><img src="/assets/pile.jpg" alt="A stack of envelopes with one vermilion card on top"></figure></section>
<section class="steps"><div><b>01</b><h3>Make your profile once</h3><p>Your title, experience and resume, ready to attach to every ask.</p></div>
<div><b>02</b><h3>Open your referrer's page</h3><p>From the link they share on LinkedIn, or the list below. Their open roles are filtered to your kind of work.</p></div>
<div><b>03</b><h3>Ask once, properly</h3><p>Resume, a short note, expected pay and the job link. Everything they need to refer you, in one place.</p></div></section>
<section id="people"><span class="eyebrow">Taking referral requests now</span><h2>Referrers on RefSort</h2>
<p class="muted" style="max-width:640px;margin-top:-6px">Employees who have a RefSort page and are taking requests. Most people will share their page link
with you directly; if someone you know isn't here yet, invite them.</p>
<form class="search" method="get" action="/get-referred#people"><input name="q" value="{e(q)}" placeholder="Company, name or team">
<button class="btn dark small">Search</button></form>
<div class="people">{cards}</div></section>"""
        self.send(page("Get referred", body, u, here="/get-referred"))

    def public_page(self, handle):
        r = self.referrer(handle)
        if not r:
            return self.not_found()
        qs = self.query()
        qy, show_all = qs.get("q", ""), qs.get("all") == "1"
        roles = store.roles(r["id"], qy)
        total = len(store.roles(r["id"]))
        me = self.user()
        # A signed-in visitor with a profile sees the roles in their own function first.
        fit_note, mine = "", set()
        if me and me["profile_done"] and me["id"] != r["id"] and total:
            mine, matched = functions.matching_roles(roles, me["title"], me["team"])
            if mine:
                what = e(functions.label(mine))
                keep_q = f"&q={urllib.parse.quote(qy)}" if qy else ""
                if show_all:
                    fit_note = (f'<p class="role-filter">Showing all roles. '
                                f'<a href="/@{e(handle)}?{keep_q.lstrip("&")}">Show only {what} roles</a></p>')
                elif matched:
                    roles = matched
                    fit_note = (f'<p class="role-filter">Showing {len(matched)} {what} role{"s" if len(matched) != 1 else ""}, '
                                f'from your profile. <a href="/@{e(handle)}?all=1{keep_q}">Show all {total} roles</a></p>')
                elif not qy:
                    fit_note = (f'<p class="role-filter">No {what} roles are open right now, so here are all of them. '
                                f'<a href="/profile">Edit your profile</a></p>')
        elif me and not me["profile_done"] and total:
            fit_note = '<p class="role-filter"><a href="/profile">Fill in your profile</a> to see the roles that match your work first.</p>'
        teams = defaultdict(list)
        for x in roles:
            teams[x["team"] or "Other"].append(x)

        def role_li(x):
            u = safe_url(x["url"])
            post = f'<a href="{e(u)}" target="_blank" rel="noopener">Job post</a>' if u else ""
            ask = (f'<a class="btn small" href="/@{e(handle)}/ask?role={urllib.parse.quote(x["id"])}">Ask for referral</a>'
                   if r["accepting"] else "")
            return (f'<li><div><b>{e(x["title"])}</b><span class="muted">{e(x["location"])}</span></div>'
                    f'<div class="actions">{post}{ask}</div></li>')

        role_html = "".join(
            f'<h4>{e(t)} · {len(xs)}</h4><ul class="roles">'
            + "".join(role_li(x) for x in xs) + "</ul>"
            for t, xs in sorted(teams.items()))
        first = e(r["name"].split()[0])
        closed = "" if r["accepting"] else '<p class="notice">Not taking new referral requests right now.</p>'
        ask_btn = (f'<a class="btn" href="/@{e(handle)}/ask">Ask {first} for a referral</a>'
                   f'<p class="muted small" style="margin:10px 0 0">Found the role somewhere else? Ask here and paste the job link.</p>'
                   if r["accepting"] else "")
        if not role_html:
            role_html = (f'<div class="empty">No roles match that search.</div>' if qy else
                         f'<div class="empty">{first} hasn\'t loaded {e(r["company"] or "the company")}\'s open roles yet. '
                         f'{"You can still ask with a job link." if r["accepting"] else ""}</div>')
        hidden = self.work_note(r) if me and me["id"] == r["id"] else ""
        body = hidden + f"""<div class="page"><aside class="badge-card"><div class="band"><img src="/assets/symbol.svg" alt=""></div><div class="body">
<h1>{e(r["name"])}</h1><p class="role">{e(r["title"])}{" at " if r["title"] and r["company"] else ""}<b>{e(r["company"])}</b>{" · " + e(r["team"]) if r["team"] else ""}</p>
{f'<p class="verified">✓ Verified work email · @{e(store.email_domain(r["work_email"]))}</p>' if r["work_verified"] and r["work_email"] and not store.personal_email(r["work_email"]) else ""}
{linkedin_link(r["linkedin_url"])}
{f'<p class="who" style="border:0;padding:0">{e(r["bio"])}</p>' if r["bio"] else ""}
{f'<p class="who"><b>Who I can refer</b><br>{e(r["refer_for"])}</p>' if r["refer_for"] else ""}
{closed}{ask_btn}<p class="foot">Ask me on RefSort</p></div></aside>
<section><div class="roles-head"><div><span class="eyebrow">Open roles · {total}</span><h2>Roles at {e(r["company"] or "the company")}</h2></div>
<form class="search">{'<input type="hidden" name="all" value="1">' if show_all else ""}<input name="q" value="{e(qy)}" placeholder="Search roles, teams, places"><button class="btn dark small">Search</button></form></div>
{fit_note}{role_html}</section></div>"""
        self.send(page(r["name"], body, me, here=f"/@{handle}"))

    # ---------- asking for a referral ----------
    def ask_form(self, handle, errors="", f=None):
        r = self.referrer(handle)
        if not r:
            return self.not_found()
        u = self.need_user()
        if not u:
            return
        if u["id"] == r["id"]:
            return self.send(page("Your page", '<section class="card narrow"><h1>This is your own page.</h1>'
                                  '<p>Share it with people who want a referral from you.</p></section>', u))
        if not u["email_verified"]:
            return self.send(page("Confirm your email", '<section class="card narrow"><h1>Confirm your email first.</h1>'
                                  '<p>We sent a link when you signed up. Use "Send it again" at the top if you can\'t find it.</p></section>', u))
        if store.q("SELECT 1 FROM blocks WHERE referrer_id = ? AND candidate_id = ?", (r["id"], u["id"]), one=True):
            return self.send(page("Closed", f'<section class="card narrow"><h1>{e(r["name"])} isn\'t taking requests from you.</h1></section>', u))
        if not r["accepting"]:
            return self.send(page("Closed", f'<section class="card narrow"><h1>{e(r["name"])} isn\'t taking requests right now.</h1></section>', u))
        f = f or {}
        role_id = f.get("role_id", self.query().get("role", ""))
        role = store.q("SELECT * FROM roles WHERE referrer_id = ? AND id = ?", (r["id"], role_id), one=True) if role_id else None
        if role:
            u_post = safe_url(role["url"])
            role_html = f"""<fieldset><legend>The role</legend>
<input type="hidden" name="role_id" value="{e(role["id"])}">
<div class="picked"><b>{e(role["title"])}</b><span class="muted">{e(role["team"])} · {e(role["location"])}</span>
{f'<a href="{e(u_post)}" target="_blank" rel="noopener">Job post</a>' if u_post else ""}</div>
<p class="small"><a href="/@{e(handle)}">Choose a different role</a></p></fieldset>"""
        else:
            role_html = f"""<fieldset><legend>The role</legend>
{field("Job link", "job_url", f.get("job_url", ""), "url", req=True, hint=f"Paste the job post URL. To pick from {r['company']}'s open roles instead, go back to {r['name'].split()[0]}'s page.")}
</fieldset>"""
        # Prefill from the candidate's own profile.
        def v(k, prof=None):
            return f.get(k, u[prof or k] if (prof or k) in u.keys() else "")
        err = flash(err=errors)
        body = f"""<a class="back" href="/@{e(handle)}">← {e(r["name"])}</a><section class="card narrow"><span class="eyebrow">Referral request</span>
<h1>Ask {e(r["name"])} for a referral</h1>
<p class="muted">to {e(r["company"])}. {e(r["name"].split()[0])} sees your answers, your resume and your LinkedIn profile, plus an automatic check of how well you match the role.</p>{err}
<form method="post" enctype="multipart/form-data" class="grid">
<input type="hidden" name="csrf" value="{e(u["csrf"])}">
{role_html}
<fieldset><legend>About you</legend>
<p class="small muted">From your profile: <b>{e(u["name"])}</b> · {e(u["email"])} · {linkedin_link(u["linkedin_url"])} · <a href="/profile">edit</a></p>
{field("Current title", "current_title", v("current_title", "title"))}
{field("Current company", "current_company", v("current_company", "company"))}
{field("Years of experience", "years_exp", v("years_exp"))}
{field("Location", "location", v("location"))}
{field("Expected pay", "expected_pay", f.get("expected_pay", ""), hint="Optional")}
{field("Notice period", "notice_period", f.get("notice_period", ""), hint="Optional")}
</fieldset>
<fieldset><legend>Application</legend>
<label>Resume (PDF, max 5 MB) *<input type="file" name="resume" accept="application/pdf,.pdf" required></label>
{field("Cover letter / why you", "cover_letter", f.get("cover_letter", ""), "textarea", hint="Optional, but it helps.")}
<label class="check"><input type="checkbox" name="consent" value="1" required> I agree that {e(r["name"])} can see this information and that it is checked automatically against the role, including by an AI model.</label>
</fieldset>
<div><button class="btn">Send request</button></div></form></section>"""
        self.send(page("Ask for a referral", body, u), 400 if errors else 200)

    def ask_submit(self, handle, f, files):
        r = self.referrer(handle)
        if not r or not r["accepting"]:
            return self.not_found()
        u = self.need_user(f)
        if not u:
            return
        if u["id"] == r["id"]:
            return self.redirect(f"/@{handle}")
        if not u["email_verified"] or store.q("SELECT 1 FROM blocks WHERE referrer_id = ? AND candidate_id = ?",
                                              (r["id"], u["id"]), one=True):
            return self.redirect(f"/@{handle}/ask")
        log = _ask_log[u["id"]]
        while log and log[0] < time.time() - 3600:
            log.popleft()
        if len(log) >= 10:
            return self.send("Too many requests in the last hour. Try again later.", 429, "text/plain")
        role_ok = f.get("role_id") and store.q("SELECT 1 FROM roles WHERE referrer_id = ? AND id = ?",
                                               (r["id"], f["role_id"]), one=True)
        err = ""
        if not role_ok and not safe_url(f.get("job_url")):
            err = "Paste a job link that starts with http:// or https://." if f.get("job_url") or not f.get("role_id") \
                else "That role is no longer listed. Go back and pick another, or paste a job link."
        elif "resume" not in files or not files["resume"][1].startswith(b"%PDF"):
            err = "Please attach your resume as a PDF."
        elif len(files["resume"][1]) > MAX_UPLOAD:
            err = "The resume is larger than 5 MB."
        elif not f.get("consent"):
            err = "Please tick the consent box."
        if err:
            if not role_ok:
                f["role_id"] = ""
            return self.ask_form(handle, err, f)
        log.append(time.time())
        fname, data = files["resume"]
        stored = f"{secrets.token_hex(12)}.pdf"
        (store.data_dir() / "resumes" / stored).write_bytes(data)
        vals = {
            "name": u["name"], "email": u["email"], "linkedin_url": u["linkedin_url"],
            "current_title": f.get("current_title", ""), "current_company": f.get("current_company", ""),
            "years_exp": f.get("years_exp", ""), "location": f.get("location", ""),
            "expected_pay": f.get("expected_pay", ""), "notice_period": f.get("notice_period", ""),
            "job_url": "" if role_ok else f.get("job_url", ""), "role_id": f["role_id"] if role_ok else "",
            "cover_letter": f.get("cover_letter", ""),
        }
        vals = {k: v[:8000] for k, v in vals.items()}
        rid = store.run(
            f"INSERT INTO requests (referrer_id, candidate_id, created_at, {', '.join(vals)}, resume_file, resume_name) "
            f"VALUES (?, ?, ?, {', '.join('?' * len(vals))}, ?, ?)",
            [r["id"], u["id"], time.time(), *vals.values(), stored, Path(fname).name[:200]])
        threading.Thread(target=fitcheck.run, args=(rid,), daemon=True).start()
        if r["notify_asks"]:
            who = " at ".join(x for x in (vals["current_title"], vals["current_company"]) if x)
            mailer.send(r["email"], f'New referral ask from {u["name"]}',
                        f'Hi {first_name(r["name"])},\n\n{u["name"]}{f" ({who})" if who else ""} asked you for a referral for '
                        f'{self.role_name(r["id"], vals["role_id"], vals["job_url"])}.\n\nRefSort is checking their resume against the role. '
                        f'See the ask and its fit score:\n{self.base_url()}/dashboard/r/{rid}\n\n'
                        f'To stop these emails, turn off "Email me about new asks" on your dashboard: {self.base_url()}/dashboard\n')
        self.redirect(f"/@{handle}/thanks")

    def role_name(self, referrer_id, role_id, job_url):
        role = store.q("SELECT title FROM roles WHERE referrer_id = ? AND id = ?", (referrer_id, role_id), one=True) if role_id else None
        return role["title"] if role else ("the role at " + job_url if job_url else "a role")

    def thanks(self, handle):
        r = self.referrer(handle)
        if not r:
            return self.not_found()
        self.send(page("Sent", f'<section class="card narrow"><span class="eyebrow">Done</span><h1>Request sent.</h1><p>{e(r["name"])} will review it. '
                       'You can follow its status under <a href="/me/requests">My requests</a>. '
                       'If they refer you, the company\'s recruiting team usually reaches out by email.</p>'
                       f'<p><a href="/@{e(handle)}">Back to {e(r["name"])}\'s page</a></p></section>', self.user()))

    def my_requests(self):
        u = self.need_user()
        if not u:
            return
        rows = store.q("SELECT q.*, r.name AS ref_name, r.handle, r.company FROM requests q JOIN users r ON r.id = q.referrer_id "
                       "WHERE q.candidate_id = ? ORDER BY q.created_at DESC", (u["id"],))
        items = []
        for q in rows:
            role = store.q("SELECT title FROM roles WHERE referrer_id = ? AND id = ?", (q["referrer_id"], q["role_id"]), one=True) \
                if q["role_id"] else None
            what = e(role["title"]) if role else (f'<a href="{e(safe_url(q["job_url"]))}" target="_blank" rel="noopener">job link</a>'
                                                  if safe_url(q["job_url"]) else "a role")
            items.append(f'<div class="ask"><div class="bar{" fit" if q["status"] == "referred" else ""}"><div class="who"><b>{what}</b><span>{e(q["company"])} · asked '
                         f'{e(q["ref_name"])}</span></div></div>'
                         f'<div class="meta"><span class="st {e(q["status"])}">{e(CANDIDATE_STATUS.get(q["status"], q["status"]))}</span>'
                         f'<span>{ago(q["created_at"])}</span></div></div>')
        body = (f'<section><span class="eyebrow">Asks you have sent</span><h1 class="tally">{len(items)} ask{"s" if len(items) != 1 else ""}.</h1><div class="bars">'
                f'{"".join(items) or "<div class=empty>You haven&#x27;t asked anyone yet. <a href=/get-referred>See how to get referred</a>.</div>"}'
                f'</div></section>')
        self.send(page("My asks", body, u, here="/me/requests"))

    # ---------- accounts ----------
    def auth_page(self, kind, err="", f=None):
        f = f or {}
        nxt = safe_next(f.get("next") or self.query().get("next", ""))
        hidden = f'<input type="hidden" name="next" value="{e(nxt)}">' if nxt else ""
        q = "?next=" + urllib.parse.quote(nxt) if nxt else ""
        if kind == "signup":
            fields = (field("Your name", "name", f.get("name", ""), req=True) +
                      field("Email", "email", f.get("email", ""), "email", req=True) +
                      field("Password", "password", "", "password", req=True, attrs='minlength="8"', hint="At least 8 characters."))
            title, button = "Sign up", "Sign up"
            other = f'<span class="muted">Have an account?</span> <a href="/login{q}">Log in</a>'
            intro = '<p class="muted">Next you\'ll set up your page or your profile.</p>'
        else:
            fields = field("Email", "email", f.get("email", ""), "email", req=True) + field("Password", "password", "", "password", req=True)
            title, button = "Log in", "Log in"
            other = (f'<span class="muted">New here?</span> <a href="/signup{q}">Sign up</a>'
                     f' <span class="muted">·</span> <a href="/forgot">Forgot your password?</a>')
            intro = ""
        side = ("Make your referral page." if kind == "signup" else "Your asks, sorted.")
        google = (f'<a class="btn google" href="/auth/google{q}">Continue with Google</a><div class="or"><span>or</span></div>'
                  if google_signin() else "")
        if kind == "signup":
            other += ('<p class="muted small">By signing up you agree to the <a href="/terms">Terms</a> and the '
                      '<a href="/privacy">Privacy policy</a>.</p>')
        self.send(page(title, f'<section class="auth"><div class="side"><img src="/assets/symbol.svg" alt=""><div class="d">{side}</div></div>'
                       f'<div class="main"><h1>{title}</h1>{intro}{flash(err=err)}{google}<form method="post" class="grid">'
                       f'{hidden}{fields}<button class="btn">{button}</button></form><p style="margin-top:22px">{other}</p></div></section>'),
                  400 if err else 200)

    def auth_submit(self, kind, f):
        email = f.get("email", "").lower()
        nxt = safe_next(f.get("next", ""))
        ip = self.client_ip()
        if kind == "login":
            if limited("login-ip", ip, 20, 900) or limited("login-email", email, 10, 900):
                return self.auth_page("login", "Too many tries. Wait 15 minutes, or reset your password.", f)
            r = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
            if not r or not store.check_pw(f.get("password", ""), r["pw_hash"]):
                return self.auth_page("login", "Wrong email or password.", f)
        else:
            if limited("signup-ip", ip, 5, 3600):
                return self.auth_page("signup", "Too many sign-ups from this network. Try again in an hour.", f)
            if len(f.get("password", "")) < 8:
                return self.auth_page("signup", "Password must be at least 8 characters.", f)
            if not f.get("name") or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
                return self.auth_page("signup", "Please enter your name and a valid email.", f)
            if store.q("SELECT 1 FROM users WHERE email = ?", (email,), one=True):
                return self.auth_page("signup", "That email already has an account. Log in instead.", f)
            store.run("INSERT INTO users (email, pw_hash, name, created_at, email_verified) VALUES (?,?,?,?,0)",
                      (email, store.hash_pw(f["password"]), f["name"][:200], time.time()))
            r = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
            self.send_verify(r)
        token = store.new_session(r["id"])
        if not r["email_verified"]:
            to = "/check-email"
        elif not r["profile_done"]:
            to = "/profile" + ("?next=" + urllib.parse.quote(nxt) if nxt else "")
        else:
            to = nxt or ("/dashboard" if r["gives_referrals"] else "/")
        self.redirect(to, session_cookie(token))

    # ---------- Sign in with Google (name and email only; nothing from Gmail) ----------
    def google_start(self):
        if not google_signin():
            return self.redirect("/login")
        state, nonce, verifier = (secrets.token_urlsafe(24) for _ in range(3))
        nxt = safe_next(self.query().get("next", ""))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
            "client_id": os.environ["GOOGLE_CLIENT_ID"], "redirect_uri": self.base_url() + "/auth/google/callback",
            "response_type": "code", "scope": "openid email profile", "state": state, "nonce": nonce,
            "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"})
        val = ".".join([state, nonce, verifier, base64.urlsafe_b64encode(nxt.encode()).decode().rstrip("=")])
        self.redirect(url, f'gsi={val}; Path=/auth/google; Max-Age=600; HttpOnly; SameSite=Lax{"; Secure" if SECURE else ""}')

    def google_callback(self):
        qy = self.query()
        c = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        parts = c["gsi"].value.split(".") if "gsi" in c else []
        if len(parts) != 4 or not secrets.compare_digest(qy.get("state", ""), parts[0]):
            return self.auth_page("login", "That Google sign-in expired. Try again.")
        state, nonce, verifier, nxt = parts[0], parts[1], parts[2], safe_next(base64.urlsafe_b64decode(parts[3] + "=" * (-len(parts[3]) % 4)).decode())
        if "code" not in qy:
            return self.auth_page("login", "Google sign-in was cancelled.")
        try:
            body = urllib.parse.urlencode({
                "code": qy["code"], "client_id": os.environ["GOOGLE_CLIENT_ID"], "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
                "redirect_uri": self.base_url() + "/auth/google/callback", "grant_type": "authorization_code",
                "code_verifier": verifier}).encode()
            with urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/token", body, method="POST"), timeout=20) as r:
                tok = json.load(r)
            # The ID token came straight from Google's token endpoint over HTTPS, so its claims are checked, not its signature
            # (OpenID Connect Core 3.1.3.7).
            seg = tok["id_token"].split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4)))
        except Exception:
            return self.auth_page("login", "Couldn't finish signing in with Google. Try again.")
        if (claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
                or claims.get("aud") != os.environ["GOOGLE_CLIENT_ID"] or claims.get("exp", 0) < time.time()
                or not secrets.compare_digest(str(claims.get("nonce", "")), nonce)):
            return self.auth_page("login", "Couldn't finish signing in with Google. Try again.")
        email, sub = (claims.get("email") or "").lower(), str(claims.get("sub", ""))
        if not email or not sub or claims.get("email_verified") not in (True, "true"):
            return self.auth_page("login", "Your Google account has no confirmed email. Sign up with email and a password instead.")
        r = store.q("SELECT * FROM users WHERE google_sub = ?", (sub,), one=True)
        if not r:
            r = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
            if r and not r["email_verified"]:
                # Someone may have signed up with this address without owning it: Google proves the owner, so their password goes.
                store.run("UPDATE users SET pw_hash = ?, has_password = 0 WHERE id = ?", (store.hash_pw(secrets.token_urlsafe(32)), r["id"]))
                store.end_all_sessions(r["id"])
            if r:
                store.run("UPDATE users SET google_sub = ?, email_verified = 1 WHERE id = ?", (sub, r["id"]))
            else:
                if limited("signup-ip", self.client_ip(), 5, 3600):
                    return self.auth_page("signup", "Too many sign-ups from this network. Try again in an hour.")
                name = (claims.get("name") or email.split("@")[0])[:200]
                store.run("INSERT INTO users (email, pw_hash, name, created_at, email_verified, google_sub, has_password) "
                          "VALUES (?,?,?,?,1,?,0)", (email, store.hash_pw(secrets.token_urlsafe(32)), name, time.time(), sub))
            store.confirm_work_emails()  # a company Google account confirms the work email too
            r = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
        token = store.new_session(r["id"])
        to = (("/profile" + ("?next=" + urllib.parse.quote(nxt) if nxt else "")) if not r["profile_done"] else
              nxt or ("/dashboard" if r["gives_referrals"] else "/"))
        self.send_response(303)
        self.send_header("Location", to)
        self.send_header("Set-Cookie", session_cookie(token))
        self.send_header("Set-Cookie", f'gsi=; Path=/auth/google; Max-Age=0; HttpOnly; SameSite=Lax{"; Secure" if SECURE else ""}')
        if SECURE:
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---------- privacy policy and terms ----------
    def legal(self, kind):
        contact = (f'<a href="mailto:{e(CONTACT)}">{e(CONTACT)}</a>' if CONTACT else "the Contact link at the foot of every page")
        if kind == "privacy":
            title = "Privacy policy"
            body = f"""<p class="muted">Last updated 13 December 2026.</p>
<p>RefSort lets employees take referral requests on a page of their own, and lets candidates ask them there. This page says what
we keep, who sees it, and how to remove it. The short version: an ask goes only to the person you send it to; we don't sell data,
show ads or use tracking cookies.</p>
<h2>What we keep</h2>
<ul><li><b>Your account:</b> name and email. Your password is stored only as a salted hash. If you sign in with Google, we receive
your name, email and Google account ID, and nothing from your Gmail, Drive or contacts.</li>
<li><b>Your profile:</b> LinkedIn link, title, company, team and location. Referrers also give a work email, which we use once
to confirm they work there.</li>
<li><b>Referral asks:</b> what a candidate sends with an ask: resume, note, expected pay, notice period, job link and contact
details, plus the fit check RefSort writes about it and the referrer's status and notes.</li>
<li><b>Imported asks:</b> if a referrer uploads their LinkedIn data export, we keep only the conversations that mention a referral.
The rest of the file is read and discarded, never stored.</li>
<li><b>Server logs:</b> the page address of each request, kept briefly to keep the site running. No analytics.</li></ul>
<h2>Who sees it</h2>
<ul><li><b>A referrer's page is public:</b> name, title, company, team, the text they write and their company's open roles. The
work email itself is never shown, only its domain, like @acme.com.</li>
<li><b>An ask is private:</b> only the referrer you sent it to, and you, can see it and its resume.</li>
<li><b>RefSort's operator</b> can reach the database to run and fix the service, and sees overall counts. We look at individual
records only to fix a problem, stop abuse or answer you.</li>
<li><b>Services we use to run RefSort,</b> each only for its job:
<ul><li>Fly.io hosts the site and the database, on encrypted disks.</li>
<li>Resend sends our emails.</li>
<li>Google handles "Sign in with Google".</li>
<li>Anthropic, when the fit check uses Claude, reads the ask, its resume and the open roles to score the fit. Under Anthropic's API
terms, that data isn't used to train its models.</li></ul></li></ul>
<p>We never sell your data or share it for advertising.</p>
<h2>Emails</h2>
<p>We send emails to confirm your address, reset a password, tell a referrer about a new ask (they can turn this off), and tell a
candidate once when they've been referred.</p>
<h2>Cookies</h2>
<p>One cookie keeps you signed in, and a short-lived one protects "Sign in with Google". There are no advertising or tracking cookies.</p>
<h2>How long we keep it, and deleting it</h2>
<p>We keep your data while you have an account. "Delete my account" at the bottom of your profile removes your profile, your page,
every ask you sent or received and their resumes, straight away. Daily backups are kept for 5 days, so deleted data is gone from
them within 5 days.</p>
<h2>Your rights</h2>
<p>You can see and correct your profile at any time, and delete everything yourself. For a copy of your data, or any other
privacy question, write to {contact}.</p>
<h2>Security</h2>
<p>The site is served only over HTTPS. Passwords are hashed, stored Gmail access is encrypted, and the database sits on an
encrypted disk. No system is perfectly secure; if we learn of a breach that affects you, we'll tell you.</p>
<h2>Changes</h2>
<p>If we change this policy in a way that matters, we'll email account holders before it takes effect.</p>"""
        else:
            title = "Terms of use"
            body = f"""<p class="muted">Last updated 13 December 2026.</p>
<p>These terms apply when you use RefSort. By creating an account, you agree to them.</p>
<h2>What RefSort is</h2>
<p>RefSort is a free tool. Employees take referral requests on their own page, and candidates ask them there. RefSort isn't an
employer, a recruiter or an agent of any company listed on it. It isn't affiliated with them, and it doesn't promise a referral,
an interview or a job.</p>
<h2>Your account</h2>
<ul><li>You must be at least 18, give true information and keep your password to yourself. One account per person.</li>
<li>If you take referrals, you must work at the company you name and confirm a work email there that is yours.</li>
<li>Your page may stay hidden until we've checked that your company and your work email's domain match.</li></ul>
<h2>Using it fairly</h2>
<p>Don't:</p>
<ul><li>send spam, mass asks, harassment or anything unlawful</li>
<li>pretend to be someone else, or misstate where you work</li>
<li>upload anyone else's details without their permission</li>
<li>scrape the site, or try to get around its limits or security</li></ul>
<p>Referrers follow their own employer's referral rules. Whether to refer someone, and any referral bonus, is between the referrer
and their employer.</p>
<h2>Your content</h2>
<p>You own what you upload: your resume, notes and page. You let RefSort store it, show it to the people it's meant for and process
it, including the automated fit check, only to run the service. Fit checks are automated estimates. They can be wrong, and they
aren't a hiring decision.</p>
<h2>Ending things</h2>
<p>You can delete your account at any time from your profile. We may hide a page or close an account that breaks these terms or
misstates who someone works for.</p>
<h2>No guarantees</h2>
<p>RefSort is provided as it is, without warranties, and we may change or stop it. As far as the law allows, we aren't liable for
indirect losses, or for decisions referrers, candidates or companies make.</p>
<h2>Changes and contact</h2>
<p>If these terms change in a way that matters, we'll email account holders first. Questions: {contact}.</p>"""
        self.send(page(title, f'<section class="card legal"><span class="eyebrow">RefSort</span><h1>{title}</h1>{body}</section>', self.user()))

    # ---------- email confirmation and password reset ----------
    def send_verify(self, u):
        link = f'{self.base_url()}/verify?t={store.new_token(u["id"], "verify", 48)}'
        mailer.send(u["email"], "Confirm your email for RefSort",
                    f'Hi {u["name"]},\n\nConfirm your email to start using RefSort:\n{link}\n\n'
                    "The link works for 48 hours. If you didn't sign up, ignore this email.\n")

    def verify(self):
        uid = store.use_token(self.query().get("t", ""), "verify")
        if not uid:
            return self.send(page("Link expired", '<section class="card narrow"><h1>That link has expired or was already used.</h1>'
                                  '<p>Log in and use "Send it again" at the top of the page for a new one.</p></section>', self.user()), 400)
        store.run("UPDATE users SET email_verified = 1 WHERE id = ?", (uid,))
        u = self.reload_user()
        nxt = "/profile" if not u or not u["profile_done"] else "/dashboard" if u["gives_referrals"] else "/get-referred"
        self.send(page("Email confirmed", f'<section class="card narrow"><span class="eyebrow">Done</span><h1>Email confirmed.</h1>'
                       f'<p><a class="btn" href="{nxt if u else "/login"}">Continue</a></p></section>', u))

    def verify_resend(self, f):
        u = self.need_user(f, profile=False, verified=False)
        if not u:
            return
        if u["email_verified"]:
            return self.redirect("/profile")
        if limited("verify-resend", u["id"], 3, 3600):
            return self.redirect("/check-email?sent=limit")
        self.send_verify(u)
        self.redirect("/check-email?sent=1")

    def send_work_verify(self, u):
        link = f'{self.base_url()}/verify-work?t={store.new_token(u["id"], "work", 72)}'
        mailer.send(u["work_email"], "Confirm your work email for RefSort",
                    f'Hi {first_name(u["name"])},\n\nConfirm this is your work email, so your RefSort referral page can go live:\n{link}\n\n'
                    "Your page shows only the domain (like @yourcompany.com), never the address. The link works for 72 hours. "
                    "If you didn't ask for this, ignore this email.\n")

    def verify_work(self):
        uid = store.use_token(self.query().get("t", ""), "work")
        u = self.user()
        if not uid:
            return self.send(page("Link expired", '<section class="card narrow"><h1>That link has expired or was already used.</h1>'
                                  '<p>Open your dashboard and use "Send it again" for a new one.</p></section>', u), 400)
        store.run("UPDATE users SET work_verified = 1 WHERE id = ?", (uid,))
        self.check_company(uid)
        u = self.reload_user()
        live = store.q("SELECT company_ok FROM users WHERE id = ?", (uid,), one=True)["company_ok"]
        msg = ("Your referral page is live, with a verified badge for your company's domain." if live else
               "Next we check that your company matches this email's domain. Your page goes live once it does; we'll email you.")
        self.send(page("Work email confirmed", '<section class="card narrow"><span class="eyebrow">Done</span><h1>Work email confirmed.</h1>'
                       f'<p>{e(msg)}</p><p><a class="btn" href="{"/profile#company" if u and not live else "/dashboard" if u else "/login"}">Continue</a></p></section>', u))

    def verify_work_resend(self, f):
        u = self.need_user(f, referrer=True)
        if not u:
            return
        if u["work_email"] and not u["work_verified"] and not limited("work-resend", u["id"], 3, 3600):
            self.send_work_verify(u)
            return self.dashboard(msg=f'Sent a new link to {u["work_email"]}.')
        self.dashboard(err="You've asked for 3 emails this hour. Check your spam folder, or try again later.")

    def check_company(self, uid):
        """Does the company named belong to the work email's domain? A new pair that needs a look goes to the admins."""
        status, new = store.refresh_company_ok(uid)
        u = store.q("SELECT name, company, work_email FROM users WHERE id = ?", (uid,), one=True)
        if status == "pending" and new and u and u["work_email"]:
            for to in sorted(ADMIN_EMAILS):
                mailer.send(to, f'Company to check: {u["company"]} · @{store.base_domain(store.email_domain(u["work_email"]))}',
                            f'{u["name"]} says they work at {u["company"]}, with a work email at '
                            f'@{store.email_domain(u["work_email"])}.\n\nApprove or reject it here:\n{self.base_url()}/admin#companies\n')
        return status

    def company_check(self, u):
        """On the profile: whether the company matches the work email's domain, with a choice when it doesn't."""
        if not u["gives_referrals"] or not u["work_email"] or not u["company"] or u["company_ok"] or is_admin(u):
            return ""
        domain = store.base_domain(store.email_domain(u["work_email"]))
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        row = store.q("SELECT status FROM domains WHERE domain = ? AND company_key = ?",
                      (domain, store.company_key(u["company"])), one=True)
        known = [c for c in store.domain_companies(u["work_email"]) if store.company_key(c) != store.company_key(u["company"])]
        pick = ""
        if known:
            buttons = "".join(f'<button class="btn dark small" name="company" value="{e(c)}">Yes, {e(c)}</button>' for c in known[:5])
            pick = (f'<p>People with an @{e(domain)} email are listed at <b>{e(", ".join(known[:5]))}</b>. Is that your company?</p>'
                    f'<form method="post" action="/profile/company" class="actions">{csrf}{buttons}</form>'
                    f'<p class="muted small">If not, keep <b>{e(u["company"])}</b> and we\'ll check it.</p>')
        if row and row["status"] == "rejected":
            return (f'<div class="work-note" id="company"><b>We couldn\'t match {e(u["company"])} to @{e(domain)}, so your page is hidden.</b> '
                    'Check the company name below, or use the work email you have at that company.' + pick + '</div>')
        return (f'<div class="work-note" id="company"><b>We\'re checking that {e(u["company"])} uses @{e(domain)}.</b> '
                'Your page goes live once we have, usually within a day. We\'ll email you.' + pick + '</div>')

    def company_choose(self, f):
        u = self.need_user(f, referrer=True)
        if not u:
            return
        choice = f.get("company", "")
        if choice not in store.domain_companies(u["work_email"]):
            return self.profile_page(err="Pick one of the companies shown, or edit the company name.")
        store.run("UPDATE users SET company = ? WHERE id = ?", (choice, u["id"]))
        self.check_company(u["id"])
        self.reload_user()
        self.profile_page(msg=f"Saved: {choice}.")

    def work_note(self, u):
        """Banner for referrers whose page is hidden until they confirm a work email."""
        if not u["gives_referrals"] or page_live(u):
            return ""
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        if u["work_verified"] and not u["company_ok"]:
            return ('<div class="work-note"><b>Your page is hidden while we check that your company matches your work email.</b> '
                    '<a href="/profile#company">See the details</a></div>')
        if not u["work_email"]:
            return ('<div class="work-note"><b>Your page is hidden until you confirm a work email.</b> '
                    'Add the email you use at your company, so candidates know you really work there. '
                    '<a href="/profile#work">Add your work email</a></div>')
        return (f'<div class="work-note"><b>Your page is hidden until you confirm your work email.</b> We sent a link to '
                f'<b>{e(u["work_email"])}</b>. <form method="post" action="/verify-work/resend" class="inline">{csrf}'
                '<button class="link">Send it again</button></form> · <a href="/profile#work">Change it</a></div>')

    def check_email(self):
        """Where new accounts wait until they click the link in their confirmation email."""
        u = self.user()
        if not u:
            return self.redirect("/login")
        if u["email_verified"]:
            return self.redirect("/profile" if not u["profile_done"] else "/dashboard" if u["gives_referrals"] else "/get-referred")
        sent = self.query().get("sent")
        note = (flash("Sent. The new link replaces the old one.") if sent == "1" else
                flash(err="You've asked for 3 emails this hour. Check your spam folder, or try again later.") if sent == "limit" else "")
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        body = f"""<section class="card narrow check-email"><span class="eyebrow">One more step</span>
<h1>Check your email.</h1>{note}
<p>We sent a link to <b>{e(u["email"])}</b>. Click it to confirm your email, then you can set up your profile and your referral page.</p>
<p class="muted small">It can take a minute. Not there? Check your spam or promotions folder. The link works for 48 hours.</p>
<div class="actions"><form method="post" action="/verify/resend">{csrf}<button class="btn dark">Send it again</button></form>
<form method="post" action="/logout">{csrf}<button class="link">Wrong email? Log out and sign up again</button></form></div></section>"""
        self.send(page("Check your email", body, u, bar=False))

    def forgot_page(self, msg="", err=""):
        self.send(page("Reset password", f'<section class="card narrow"><h1>Reset your password</h1>{flash(msg, err)}'
                       '<p class="muted">We\'ll email you a link to choose a new one.</p>'
                       f'<form method="post" action="/forgot" class="grid">{field("Email", "email", "", "email", req=True)}'
                       '<div><button class="btn">Email me a link</button></div></form></section>', self.user()))

    def forgot_submit(self, f):
        email = f.get("email", "").lower()
        if limited("forgot-ip", self.client_ip(), 5, 3600) or limited("forgot-email", email, 3, 3600):
            return self.forgot_page(err="Too many requests. Try again in an hour.")
        u = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
        if u:
            link = f'{self.base_url()}/reset?t={store.new_token(u["id"], "reset", 1)}'
            mailer.send(u["email"], "Reset your RefSort password",
                        f'Hi {u["name"]},\n\nChoose a new password here:\n{link}\n\n'
                        "The link works for one hour. If you didn't ask for this, ignore this email; your password stays the same.\n")
        # Same answer either way, so this form can't be used to find out who has an account.
        self.forgot_page(msg="If that email has an account, a reset link is on its way. It works for one hour.")

    def reset_page(self, token="", err=""):
        token = token or self.query().get("t", "")
        pw = field("New password", "password", "", "password", req=True, attrs='minlength="8"', hint="At least 8 characters.")
        self.send(page("New password", f'<section class="card narrow"><h1>Choose a new password</h1>{flash(err=err)}'
                       f'<form method="post" action="/reset" class="grid"><input type="hidden" name="t" value="{e(token)}">'
                       f'{pw}'
                       '<div><button class="btn">Save password</button></div></form></section>'), 400 if err else 200)

    def reset_submit(self, f):
        if len(f.get("password", "")) < 8:
            return self.reset_page(f.get("t", ""), "Password must be at least 8 characters.")
        uid = store.use_token(f.get("t", ""), "reset")
        if not uid:
            return self.reset_page(f.get("t", ""), 'That link has expired or was already used. Ask for a new one on the "Forgot your password?" page.')
        # Owning the inbox proves the email too. Every old session ends.
        store.run("UPDATE users SET pw_hash = ?, email_verified = 1, has_password = 1 WHERE id = ?", (store.hash_pw(f["password"]), uid))
        store.end_all_sessions(uid)
        self.redirect("/dashboard", session_cookie(store.new_session(uid)))

    # ---------- profile (first step after sign-up) ----------
    def profile_page(self, msg="", err="", f=None):
        u = self.need_user(profile=False)
        if not u:
            return
        f = f or {}

        def v(k):
            return f.get(k, u[k] or "")
        first = not u["profile_done"]
        nxt = safe_next(f.get("next") or self.query().get("next", ""))
        note = flash(msg, err)
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        has_page = u["gives_referrals"] and u["handle"] and u["profile_done"]
        # Someone who came here to ask for a referral needs a profile, not a page.
        asker = nxt.startswith("/@") or (not first and not u["gives_referrals"])
        if first and asker:
            top = "<span class=\"eyebrow\">Step 2 of 2</span><h1>Create your profile</h1><p class=\"muted\">The person you ask sees it with your request.</p>"
        elif first:
            top = ("<span class=\"eyebrow\">Step 2 of 2</span><h1>Make your referral page</h1><p class=\"muted\">Tell candidates where you work and who you can refer. "
                   "Your page address comes from your LinkedIn link. Next, bring in the referral asks already sitting in your "
                   "LinkedIn messages, so every one is sorted by fit.</p>")
        else:
            share = f'{e(self.base_url())}/@{e(u["handle"])}'
            top = (f'<div class="row"><h1>Your profile</h1>{toggle(u, "/profile") if has_page else ""}</div>'
                   + (f'<p class="muted">Your page: <a href="/@{e(u["handle"])}">{share}</a></p>' if has_page else ""))
        personal = store.personal_email(u["email"])
        known = store.domain_companies(u["work_email"] or ("" if personal else u["email"]))
        suggested = known[0] if len(known) == 1 and not asker else ""  # the one company already confirmed for this domain
        work_val = f.get("work_email", u["work_email"] or ("" if personal else u["email"]))
        work_hint = ("We email a link to confirm you work there. Your page shows only the domain, like @acme.com, never the address. "
                     "Personal addresses (Gmail, Outlook, Yahoo and so on) aren't accepted.")
        if u["work_verified"]:
            work_hint = "Confirmed. Changing it means confirming the new one."
        work_field = "" if asker else (f'<div id="work">{field("Work email", "work_email", work_val, "email", req=not is_admin(u), hint=work_hint)}</div>')
        page_fields = "" if asker else f"""<fieldset><legend>Your page</legend>
{field("About you, for your page", "bio", v("bio"), "textarea", hint="What you work on, in a few lines.")}
{field("Who you can refer", "refer_for", v("refer_for"), "textarea", hint="e.g. Engineering roles in the US; I know the infra and ML teams best.")}
{field("Careers page URL", "careers_url", v("careers_url"), "url", hint="Greenhouse, Lever, Ashby, SmartRecruiters or Workable board, e.g. https://job-boards.greenhouse.io/yourcompany")}
</fieldset>"""
        body = f"""<section class="card narrow">{top}{note}{(self.company_check(u) or self.work_note(u)) if u["profile_done"] else ""}
<form method="post" action="/profile" class="grid">{csrf}<input type="hidden" name="next" value="{e(nxt)}">
<fieldset><legend>About you</legend>
{field("Name", "name", v("name"), req=True)}
{field("LinkedIn profile URL", "linkedin_url", v("linkedin_url"), "url", req=True, hint="e.g. https://www.linkedin.com/in/your-name")}
{field("Title", "title", v("title"), hint="e.g. Senior Software Engineer")}
{field("Company", "company", v("company") or suggested, req=not asker)}
{work_field}
{field("Team", "team", v("team"))}
{field("Location", "location", v("location"))}
</fieldset>
{page_fields}
<div><button class="btn">{"Make my referral page" if first and not asker else "Create profile" if first else "Save profile"}</button></div></form></section>"""
        if has_page:
            body += f'<section class="card narrow">{self.import_card(u, wide=True)}</section>'
            n = len(store.roles(u["id"]))
            fetched = f'{n} roles, updated {ago(u["roles_fetched_at"])}' if u["roles_fetched_at"] else "No roles loaded yet."
            body += (f'<section class="card narrow" id="roles"><span class="eyebrow">Open roles</span><h2>{e(fetched)}</h2>'
                     f'<p class="muted">RefSort checks every ask against these. Add your careers page above, then load them.</p>'
                     f'<form method="post" action="/profile/roles">{csrf}<button class="btn dark">Load roles from careers page</button></form></section>')
        body += (f'<section class="card narrow danger-zone" id="delete"><span class="eyebrow">Your data</span><h2>Delete my account</h2>'
                 '<p class="muted">Removes your profile, your page and its roles, every ask you sent or received with their resumes, '
                 'and your Gmail link. This can\'t be undone.</p>'
                 f'<form method="post" action="/account/delete" class="grid">{csrf}'
                 + (field("Type your password to confirm", "password", "", "password", req=True) if u["has_password"] else
                    field("Type your email to confirm", "confirm_email", "", "email", req=True, hint=u["email"]))
                 + '<div><button class="btn danger">Delete my account and data</button></div></form></section>')
        self.send(page("Profile", body, u, here="/profile"), 400 if err else 200)

    def profile_submit(self, f):
        u = self.need_user(f, profile=False)
        if not u:
            return
        li = norm_linkedin(f.get("linkedin_url"))
        f["linkedin_url"] = li
        if not f.get("name"):
            return self.profile_page(err="Your name is required.", f=f)
        if not LINKEDIN_RE.match(li):
            return self.profile_page(err="Add your LinkedIn profile link, like https://www.linkedin.com/in/your-name.", f=f)
        asker = safe_next(f.get("next", "")).startswith("/@") or (u["profile_done"] and not u["gives_referrals"])
        if not f.get("company") and not asker:
            return self.profile_page(err="Add your company so people know where you can refer them.", f=f)
        we = (f.get("work_email") or "").strip().lower()
        if not asker:
            if not we and not is_admin(u):
                return self.profile_page(err="Add your work email, the one you use at your company. It shows candidates you really work there.", f=f)
            if we and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", we):
                return self.profile_page(err="That work email doesn't look right.", f=f)
            if we and store.personal_email(we) and not is_admin(u):
                return self.profile_page(err="Use your work email, like you@yourcompany.com. Personal addresses such as Gmail or "
                                             "Outlook can't show that you work there.", f=f)
        if f.get("careers_url") and not safe_url(f["careers_url"]):
            return self.profile_page(err="The careers page link must start with https://.", f=f)
        first = not u["profile_done"]
        gives = bool(f.get("company"))  # anyone with a company gets a page; asking needs only a profile
        handle = u["handle"] or (make_handle(li, f["name"], u["id"]) if gives else None)
        store.run("UPDATE users SET name=?, linkedin_url=?, title=?, company=?, location=?, gives_referrals=?, "
                  "handle=?, team=?, bio=?, refer_for=?, careers_url=?, profile_done=1 WHERE id=?",
                  (f["name"], li, f.get("title", ""), f.get("company", ""), f.get("location", ""), 1 if gives else 0,
                   handle, f.get("team", ""), f.get("bio", "")[:2000], f.get("refer_for", "")[:1000],
                   f.get("careers_url", ""), u["id"]))
        if gives and not asker and we and we != (u["work_email"] or "").lower():
            same = we == u["email"].lower() and u["email_verified"]
            store.run("UPDATE users SET work_email = ?, work_verified = ? WHERE id = ?", (we, 1 if same else 0, u["id"]))
            if not same:
                self.send_work_verify(self.reload_user())
        if gives and not asker:
            self.check_company(u["id"])
        u = self.reload_user()
        nxt = safe_next(f.get("next", ""))
        if first and nxt:
            return self.redirect(nxt)
        if first and gives and u["careers_url"]:
            return self.roles_refresh({"csrf": u["csrf"]}, welcome=True)
        if first and gives:
            return self.redirect("/dashboard")
        self.profile_page(msg="Saved.")

    def roles_refresh(self, f, welcome=False):
        u = self.need_user(f, referrer=True)
        if not u:
            return
        if not u["careers_url"]:
            return self.profile_page(err="Add your careers page URL first.")
        if limited("roles", u["id"], 10, 3600):
            return self.profile_page(err="Roles were loaded many times this hour. Try again later.")
        ats, token = fetch_jobs.detect(u["careers_url"])
        # The server only ever calls the five boards' own APIs; the board name goes into their URL, so keep it plain.
        if ats and not (re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", token or "") and token.strip(".")):
            ats = None
        if not ats:
            return self.profile_page(err="That careers page isn't a supported job board. Look for a Greenhouse, Lever, "
                                         "Ashby, SmartRecruiters or Workable link on it and use that instead.")
        try:
            jobs = fetch_jobs.FETCHERS[ats](token)
        except Exception as ex:
            return self.profile_page(err=f"Couldn't load roles from {ats}: {ex}")
        store.save_roles(u["id"], jobs)
        self.reload_user()
        self.profile_page(msg=("Profile created. " if welcome else "") + f"Loaded {len(jobs)} open roles from {ats}.")

    # ---------- referrer dashboard ----------
    def dashboard(self, msg="", err=""):
        u = self.need_user(referrer=True)
        if not u:
            return
        qy = self.query()
        sql, args = "SELECT * FROM requests WHERE referrer_id = ?", [u["id"]]
        if qy.get("status") in STATUSES:
            sql += " AND status = ?"
            args.append(qy["status"])
        if qy.get("verdict") in VERDICTS:
            sql += " AND verdict = ?"
            args.append(qy["verdict"])
        rows = store.q(sql + " ORDER BY (fit_state = 'pending'), COALESCE(fit_score, -1) DESC, created_at DESC", args)
        counts = {s: 0 for s in STATUSES}
        for c in store.q("SELECT status, COUNT(*) n FROM requests WHERE referrer_id = ? GROUP BY status", (u["id"],)):
            counts[c["status"]] = c["n"]
        total = sum(counts.values())
        fits = store.q("SELECT COUNT(*) n FROM requests WHERE referrer_id = ? AND verdict IN ('strong', 'possible') "
                       "AND fit_state = 'done'", (u["id"],), one=True)["n"]
        pending = any(r["fit_state"] == "pending" for r in rows)

        def link(key, val):
            other = {k: v for k, v in qy.items() if k != key}
            if val:
                other[key] = val
            return "/dashboard" + ("?" + urllib.parse.urlencode(other) if other else "")

        tabs = f'<a class="{"active" if not qy.get("status") else ""}" href="{link("status", "")}">All<i>{total}</i></a>' + "".join(
            f'<a class="{"active" if qy.get("status") == st else ""}" href="{link("status", st)}">{st.title()}<i>{counts[st]}</i></a>'
            for st in STATUSES)
        pills = "".join(
            f'<a class="pill{" active" if qy.get("verdict") == v else ""}" href="{link("verdict", "" if qy.get("verdict") == v else v)}">{e(l)}</a>'
            for v, l in VERDICTS.items())
        items = []
        for i, r in enumerate(rows):
            fit = json.loads(r["fit_json"]) if r["fit_json"] else {}
            role = (fit.get("role") or {}).get("title")
            alts = fit.get("alternatives") or []
            if not role:
                role = (f"Maybe {alts[0]['title']}" if alts else
                        "Job link not among open roles" if r["job_url"] else "No role named")
            who = " · ".join(x for x in (r["current_title"], r["current_company"]) if x)
            src = f'<span class="src">{SOURCES[r["source"]]}</span>' if r["source"] in SOURCES else ""
            if r["fit_state"] == "pending":
                cls, score, width = "pending", "…", 100
            else:
                sc = int(r["fit_score"] or 0)
                good = r["verdict"] in ("strong", "possible")
                cls = ("top" if i == 0 and good else "fit" if good else "")
                score, width = (sc if sc or r["verdict"] != "needs_info" else "–"), 42 + 58 * sc / 100
            chip = '<span class="chip-fit">Strong fit</span>' if r["verdict"] == "strong" and r["fit_state"] != "pending" else ""
            sub = " · ".join(x for x in (who, "→ " + role) if x)
            items.append(
                f'<a class="ask" href="/dashboard/r/{r["id"]}"><div class="bar {cls}" style="width:{width:.1f}%">'
                f'<div class="who"><b>{e(r["name"])}{chip}{src}</b><span>{e(sub)}</span></div>'
                f'<div class="score">{score}</div></div>'
                f'<div class="meta"><span class="st {e(r["status"])}">{e(r["status"])}</span><span>{ago(r["created_at"])}</span></div></a>')
        share = f'{e(self.base_url())}/@{e(u["handle"])}'
        empty = (f'<div class="empty">No asks match these filters. <a href="/dashboard">Show all</a></div>' if qy else
                 f'<div class="empty">No asks yet. Share your page: <code>{share}</code><br>'
                 f'<a href="/dashboard/reply-kit">Get a ready reply that sends people there</a></div>')
        if total == 0:
            tally = "No asks yet."
        else:
            tally = (f'{total} ask{"s" if total != 1 else ""}.<br><span class="v">'
                     f'{str(fits) + " fit." if fits else "None fit yet." if not pending else "Checking…"}</span>')
        roles_n = len(store.roles(u["id"]))
        load = "" if roles_n else (
            '<div class="load-roles"><div><b>Load your company\'s open roles to sort these.</b>'
            '<span>Every ask is scored against the real roles. Without them, RefSort can\'t tell who fits.</span></div>'
            '<a class="btn" href="/profile#roles">Add your careers page</a></div>')
        body = f"""<section><div class="dash-head"><div><span class="eyebrow">Requests to me</span><h1 class="tally">{tally}</h1>{toggle(u, "/dashboard")}{notify_toggle(u, "/dashboard")}</div>{self.import_card(u)}</div>
{self.work_note(u)}<div class="share">Your page <a href="/@{e(u["handle"])}">{share}</a><a class="kit-link" href="/dashboard/reply-kit">Reply kit: answer every referral DM with this link →</a></div>{flash(msg, err)}{load}
<nav class="tabs">{tabs}</nav><div class="pills">{pills}</div>
<div class="bars">{"".join(items) or empty}</div></section>"""
        self.send(page("Requests", body, u, refresh=5 if pending and not (msg or err) else None, here="/dashboard"))

    # ---------- reply kit: send people to the page instead of answering in DMs ----------
    def reply_kit(self):
        u = self.need_user(referrer=True)
        if not u:
            return
        link = f'{self.base_url()}/@{u["handle"]}'
        bare = re.sub(r"^https?://", "", link)
        company = u["company"] or "my company"
        first = (u["name"] or "").split()[0] if u["name"] else ""
        texts = {
            "reply": (f"Thanks for reaching out! I take all referral requests for {company} through one page, so I can see "
                      f"your resume and the role side by side: {link} It takes about 5 minutes, and I go through every request there."),
            "short": f"Thanks for asking! I take referral requests here: {link}",
            "email": (f"Hi,\n\nThanks for reaching out about a referral at {company}. I handle all referral requests through one page, "
                      f"where you can add your resume, the role you want and a short note: {link}\n\nIt takes about 5 minutes, and "
                      f"your request is checked against the open roles, so it doesn't get lost in my inbox.\n\nBest,\n{first}"),
            "headline": f"Referral requests: {bare}",
            "about": (f"Asking for a referral at {company}? Please send it through my page rather than a DM: {link} "
                      f"I see every request there with your resume and the role."),
            "featured": f"Ask me for a referral at {company}",
            "filter": '(referral OR "refer me") -from:linkedin.com -category:promotions',
        }

        def box(key, rows=3, label="Copy"):
            return (f'<div class="copy"><textarea id="kit-{key}" rows="{rows}" spellcheck="false">{e(texts[key])}</textarea>'
                    f'<button type="button" class="btn dark small" data-copy="kit-{key}">{label}</button></div>')

        body = f"""<section class="kit"><a class="back" href="/dashboard">← Requests to me</a>
<span class="eyebrow">Reply kit</span><h1>Answer every referral DM with one link.</h1>
<p class="lead muted">Don't read and answer each ask in LinkedIn. Send people to your page, where they add their resume and the role,
and RefSort sorts them by fit. Edit any text below before you copy it.</p>

<div class="kit-card"><span class="step">1</span><div><h2>The reply</h2>
<p class="muted">Paste this as your answer to a referral DM on LinkedIn.</p>{box("reply", 4)}
<h4>Shorter version</h4>{box("short", 2)}</div></div>

<div class="kit-card"><span class="step">2</span><div><h2>Make it a two-second shortcut</h2>
<p class="muted">Save the reply as a text shortcut on your phone and laptop. Typing <code>;ref</code> anywhere, LinkedIn included,
then fills in the whole message. Nothing is sent for you: you still press send.</p>
<div class="how"><div><h3>iPhone</h3><ol><li>Copy the reply above.</li><li>Settings → General → Keyboard → Text Replacement → <b>+</b>.</li>
<li>Paste it into <b>Phrase</b>, type <code>;ref</code> as the <b>Shortcut</b>, then Save.</li></ol></div>
<div><h3>Mac</h3><ol><li>Copy the reply above.</li><li>System Settings → Keyboard → Text Replacements… → <b>+</b>.</li>
<li>Type <code>;ref</code> under <b>Replace</b> and paste the reply under <b>With</b>.</li></ol>
<p class="muted small">With iCloud on, iPhone and Mac share these shortcuts.</p></div>
<div><h3>Android (Gboard)</h3><ol><li>Copy the shorter version above.</li><li>Gboard settings → Dictionary → Personal dictionary → your language → <b>+</b>.</li>
<li>Paste it as the word and type <code>;ref</code> as the shortcut.</li></ol>
<p class="muted small">Some keyboards cap the length, which is why the shorter version is there.</p></div></div></div></div>

<div class="kit-card"><span class="step">3</span><div><h2>Get fewer DMs in the first place</h2>
<p class="muted">Put your page on your LinkedIn profile, so people find it before they message you.</p>
<div class="how two"><div><h3>Add to your headline</h3>{box("headline", 1)}</div>
<div><h3>Add to your About section</h3>{box("about", 3)}</div>
<div><h3>Featured link</h3><p class="muted small">Profile → Add section → Featured → Add a link. Paste your page, then use this title:</p>
{box("featured", 1, "Copy title")}<div class="copy"><textarea id="kit-link" rows="1" spellcheck="false">{e(link)}</textarea>
<button type="button" class="btn dark small" data-copy="kit-link">Copy link</button></div></div></div></div></div>

<div class="kit-card"><span class="step">4</span><div><h2>Referral emails: reply automatically</h2>
<p class="muted">Gmail can answer referral emails for you with a saved reply. This is Gmail's own feature, set up in your account.</p>
{box("email", 8, "Copy email")}
<ol><li>Gmail → Settings → See all settings → <b>Advanced</b> → Templates: <b>Enable</b> → Save changes.</li>
<li>Compose a new email, paste the text above, then ⋮ → Templates → Save draft as template → <b>Save as new template</b>. Call it "Referral reply".</li>
<li>In the Gmail search bar, open the search options. Paste this into <b>Has the words</b>:</li></ol>
{box("filter", 1, "Copy filter")}
<ol start="4"><li>Click <b>Create filter</b>, tick <b>Send template</b>, choose "Referral reply", then <b>Create filter</b>.</li></ol>
<p class="muted small">It answers every email that matches, so check your sent mail for the first few days, and narrow the words if it
replies to emails it shouldn't.</p></div></div>

<p class="muted small kit-why">Why isn't the LinkedIn reply automatic? LinkedIn bans tools that send messages for you, and accounts that
use them get restricted. RefSort never logs in to LinkedIn for you.</p></section>
<script src="/assets/kit.js" defer></script>"""
        self.send(page("Reply kit", body, u, here="/dashboard"))

    # ---------- bringing in asks from LinkedIn and Gmail ----------
    def import_card(self, u, wide=False):
        """LinkedIn and Gmail sync. Compact at the top of the dashboard; wide on the profile page."""
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        synced = f'<span class="muted small">Last synced {ago(u["synced_at"])}.</span>' if u["synced_at"] else ""
        if u["gmail_token"]:
            gmail = (f'<div class="sync-row"><span>Gmail · <b>{e(u["gmail_email"])}</b></span><div class="actions">'
                     f'<form method="post" action="/import/gmail">{csrf}<button class="btn dark small">Sync Gmail</button></form>'
                     f'<form method="post" action="/gmail/disconnect">{csrf}<button class="link">Disconnect</button></form></div></div>')
        elif imports.gmail_configured():
            gmail = ('<div class="sync-row"><span>Gmail <span class="muted small">read-only, referral emails only</span></span>'
                     '<a class="btn dark small" href="/gmail/connect">Connect Gmail</a></div>')
        else:
            gmail = ""  # Gmail import is off until GMAIL_IMPORT=1 (Google must review the Gmail permission first)
        linkedin = (f'<form method="post" action="/import/linkedin" enctype="multipart/form-data" class="sync-row">{csrf}'
                    f'<label class="file"><span>LinkedIn export</span><input type="file" name="export" accept=".zip,application/zip" required></label>'
                    f'<button class="btn dark small">Upload and sync</button></form>')
        how = ('<details><summary>How to get your LinkedIn export</summary><p class="muted small">In LinkedIn: Settings → Data privacy → '
               'Get a copy of your data → tick Messages and Invitations. LinkedIn emails you a zip, usually within a day. '
               'Upload it as it is; it\'s read on this machine.</p></details>')
        where = "LinkedIn and Gmail" if imports.gmail_configured() else "LinkedIn"
        intro = (f"<h2>Bring in the asks already in your inbox.</h2><p class=\"muted\">Referral requests sent to your {where} "
                 "before you had a page get the same fit check and join one sorted list.</p>" if wide else
                 f"<b>Bring in your {where} asks</b>")
        return (f'<section class="sync{" wide" if wide else ""}" id="sync">{"<span class=\"eyebrow\">Sync</span>" if wide else ""}'
                f'{intro}{linkedin}{gmail}{how}{synced}</section>')

    def save_asks(self, u, source, asks):
        """Store imported asks; returns (new, updated). Re-imports update the text and re-run the fit check."""
        new = updated = 0
        for a in asks:
            old = store.q("SELECT id, cover_letter FROM requests WHERE referrer_id = ? AND source = ? AND external_id = ?",
                          (u["id"], source, a["external_id"]), one=True)
            text = a["text"][:8000]
            if old:
                if old["cover_letter"] == text:
                    continue
                store.run("UPDATE requests SET cover_letter = ?, job_url = COALESCE(NULLIF(?, ''), job_url), fit_state = 'pending' "
                          "WHERE id = ?", (text, safe_url(a.get("job_url")), old["id"]))
                rid, updated = old["id"], updated + 1
            else:
                rid = store.run(
                    "INSERT INTO requests (referrer_id, candidate_id, created_at, name, email, linkedin_url, job_url, "
                    "cover_letter, source, external_id) VALUES (?, 0, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (u["id"], a["date"], a["name"][:200], a.get("email", "")[:200], a.get("linkedin_url", "")[:300],
                     safe_url(a.get("job_url"))[:1000], text, source, a["external_id"][:200]))
                new += 1
            threading.Thread(target=fitcheck.run, args=(rid,), daemon=True).start()
        store.run("UPDATE users SET synced_at = ? WHERE id = ?", (time.time(), u["id"]))
        self.reload_user()
        return new, updated

    def import_linkedin(self, f, files):
        u = self.need_user(f, referrer=True)
        if not u:
            return
        if limited("import", u["id"], 10, 3600):
            return self.dashboard(err="That's a lot of uploads for one hour. Try again later.")
        if "export" not in files:
            return self.dashboard(err="Choose the LinkedIn export zip first.")
        try:
            asks, info = imports.linkedin_asks(files["export"][1], u["linkedin_url"])
        except ValueError as ex:
            return self.dashboard(err=str(ex))
        new, updated = self.save_asks(u, "linkedin", asks)
        self.dashboard(msg=f"Read {info['conversations']} LinkedIn conversations: {len(asks)} mention a referral. "
                           + (f"{new} new, {updated} updated. Fit checks are running." if new or updated else "All of them were already here."))

    def import_gmail(self, f):
        u = self.need_user(f, referrer=True)
        if not u:
            return
        if limited("import", u["id"], 10, 3600):
            return self.dashboard(err="That's a lot of syncs for one hour. Try again later.")
        if not u["gmail_token"] or not imports.gmail_configured():
            return self.dashboard(err="Connect Gmail first.")
        try:
            asks = imports.gmail_asks(secretbox.unseal(u["gmail_token"]), u["gmail_email"])
        except Exception as ex:  # network or revoked access
            return self.dashboard(err=f"Couldn't read Gmail ({ex}). Try again, or disconnect and connect it again.")
        new, updated = self.save_asks(u, "gmail", asks)
        self.dashboard(msg=f"Found {len(asks)} referral emails from the last 6 months: {new} new, {updated} updated.")

    def gmail_connect(self):
        u = self.need_user(referrer=True)
        if not u:
            return
        if not imports.gmail_configured():
            return self.dashboard(err="Gmail isn't set up on this server.")
        self.redirect(imports.gmail_auth_url(self.base_url(), u["csrf"]))

    def gmail_callback(self):
        u = self.need_user(referrer=True)
        if not u:
            return
        qy = self.query()
        if not secrets.compare_digest(qy.get("state", ""), u["csrf"]):
            return self.send("Bad sign-in state. Go back to RefSort and try again.", 403, "text/plain")
        if "code" not in qy:
            return self.dashboard(err="Gmail wasn't connected" + (f" ({qy['error']})." if qy.get("error") else "."))
        try:
            token, email = imports.gmail_exchange(self.base_url(), qy["code"])
        except Exception as ex:
            return self.dashboard(err=f"Couldn't finish connecting Gmail: {ex}")
        if not token:
            return self.dashboard(err="Google didn't return lasting access. Remove RefSort at myaccount.google.com/permissions and connect again.")
        store.run("UPDATE users SET gmail_token = ?, gmail_email = ? WHERE id = ?", (secretbox.seal(token), email, u["id"]))
        self.reload_user()
        self.redirect("/dashboard")

    def request_detail(self, rid, resume=False):
        u = self.need_user(referrer=True)
        if not u:
            return
        r = store.q("SELECT * FROM requests WHERE id = ? AND referrer_id = ?", (rid, u["id"]), one=True)
        if not r:
            return self.not_found()
        if resume:
            p = store.data_dir() / "resumes" / r["resume_file"]
            if not r["resume_file"] or not p.exists():
                return self.not_found()
            safe = re.sub(r"[^\w.-]", "_", r["resume_name"] or "resume.pdf")
            return self.send(p.read_bytes(), ctype="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{safe}"'})
        fit = json.loads(r["fit_json"]) if r["fit_json"] else {}
        role = fit.get("role")
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'

        def ul(items):
            return "<ul>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>" if items else '<p class="muted">—</p>'

        pend = r["fit_state"] == "pending"
        sc = int(r["fit_score"] or 0)
        vd = "pending" if pend else (r["verdict"] or "needs_info")
        top = store.q("SELECT id FROM requests WHERE referrer_id = ? AND fit_state = 'done' ORDER BY COALESCE(fit_score, -1) DESC, "
                      "created_at DESC LIMIT 1", (u["id"],), one=True)
        score_cls = vd + (" top" if top and top["id"] == rid and vd in ("strong", "possible") else "")
        if pend:
            fit_html = '<p class="muted">Checking fit… this page refreshes itself.</p>'
        else:
            alts = "".join(f'<li><b>{e(a["title"])}</b> · {e(a["fit"])}. {e(a["reason"])}</li>' for a in fit.get("alternatives", []))
            engine = ("Checked by Claude." if r["fit_engine"] == "claude" else
                      "Basic keyword match. Connect Claude for a real read of the resume (see README).")
            # Rubric breakdown (fit checks from before the rubric have no "scores" or "flags": both stay optional).
            rubric = (fitcheck._scores_line(fit["scores"]) + (f' · evidence for {fit["evidence_coverage"]}% of the weight'
                      if fit.get("evidence_coverage") is not None else "")) if isinstance(fit.get("scores"), dict) else ""
            role_line = (f'<a href="{e(safe_url(role["url"]))}" target="_blank" rel="noopener">{e(role["title"])}</a> · {e(role["team"])} · {e(role["location"])}'
                         if role else f'<span class="error">{e(fit.get("role_note"))}</span>')
            fit_html = f"""<div class="meter {e(vd)}"><i style="width:{sc}%"></i></div>
<p style="font-size:19px;max-width:760px">{e(fit.get("summary"))}</p><p><b>Role</b> {role_line}</p>
{f'<p class="muted small">{e(rubric)}</p>' if rubric else ""}
<div class="three four"><div><h4>Strengths</h4>{ul(fit.get("strengths"))}</div><div><h4>Gaps</h4>{ul(fit.get("gaps"))}</div>
<div><h4>Flags</h4>{ul(fit.get("flags"))}</div><div><h4>Missing</h4>{ul(fit.get("missing_info"))}</div></div>
{f"<h4>Roles they may fit better</h4><ul>{alts}</ul>" if alts else ""}<p class="muted small" style="margin-top:22px">{engine}</p>"""
        facts = [("Email", f'<a href="mailto:{e(r["email"])}">{e(r["email"])}</a>' if r["email"] else ""),
                 ("LinkedIn", linkedin_link(r["linkedin_url"], r["linkedin_url"])),
                 ("Current", e(" · ".join(x for x in (r["current_title"], r["current_company"]) if x))),
                 ("Experience", e(r["years_exp"])), ("Location", e(r["location"])),
                 ("Expected pay", e(r["expected_pay"])), ("Notice period", e(r["notice_period"])),
                 ("Job link", f'<a href="{e(safe_url(r["job_url"]))}" target="_blank" rel="noopener">{e(r["job_url"])}</a>' if safe_url(r["job_url"]) else ""),
                 ("Resume", f'<a href="/dashboard/r/{rid}/resume">{e(r["resume_name"] or "resume.pdf")}</a>' if r["resume_file"] else "")]
        dl = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts if v)
        if r["candidate_id"]:
            blocked = store.q("SELECT 1 FROM blocks WHERE referrer_id = ? AND candidate_id = ?", (u["id"], r["candidate_id"]), one=True)
            block_form = (f'<form method="post" action="/dashboard/r/{rid}/{"unblock" if blocked else "block"}" style="margin-top:8px">{csrf}'
                          + ('<span class="muted small">You blocked this person. </span><button class="link">Unblock</button>' if blocked else
                             '<button class="link danger">Block this person</button> <span class="muted small">They can\'t send you asks; '
                             'this one is marked declined.</span>') + '</form>')
        else:
            block_form = ""
        opts = "".join(f'<option value="{s}"{" selected" if s == r["status"] else ""}>{s.title()}</option>' for s in STATUSES)
        can_tell = bool(r["candidate_id"] and r["email"])
        if r["status"] == "referred":
            told = (f' {e(first_name(r["name"]))} was emailed {ago(r["told_at"])}.' if r["told_at"] else
                    "" if can_tell else " They asked outside RefSort, so let them know yourself.")
            referred = f'<div class="referred-done"><b>Referred{" " + ago(r["referred_at"]) if r["referred_at"] else ""}.</b>{told}</div>'
        else:
            referred = (f'<form method="post" action="/dashboard/r/{rid}/referred" class="referred-form">{csrf}'
                        f'<button class="btn">I\'ve referred them</button><small>Do this after you submit the referral in your company\'s system. '
                        + (f'RefSort marks the ask referred and emails {e(first_name(r["name"]))} to let them know.' if can_tell else
                           'They asked outside RefSort, so RefSort can\'t email them: let them know yourself.') + '</small></form>')
        src = f'<span class="src" style="opacity:1">{SOURCES[r["source"]]}</span>' if r["source"] in SOURCES else ""
        label = "Checking" if pend else VERDICTS.get(r["verdict"], "")
        body = f"""<a class="back" href="/dashboard">← All asks</a>
<section class="req-head"><div><span class="verdict {e(vd)}">{e(label)}</span><h1 style="margin-top:16px">{e(r["name"])}{src}</h1>
<p class="muted">Asked {ago(r["created_at"])}</p></div>
<div class="big-score {e(score_cls)}">{"…" if pend else sc}<small>fit out of 100</small></div></section>
{fit_html}
<div class="split" style="margin-top:40px"><section class="card"><span class="eyebrow">{"Their message" if r["source"] in SOURCES else "Application"}</span>
{f"<dl>{dl}</dl>" if dl else ""}<div class="letter" style="margin-top:{18 if dl else 0}px">{e(r["cover_letter"]) or '<span class="muted">No cover letter.</span>'}</div></section>
<section class="card"><span class="eyebrow">Your decision</span>{referred}<form method="post" action="/dashboard/r/{rid}/status" class="grid">{csrf}
<label>Status<select name="status">{opts}</select></label>{field("Private note", "note", r["note"], "textarea")}
<div><button class="btn">Save</button></div></form>
<form method="post" action="/dashboard/r/{rid}/recheck" style="margin-top:16px">{csrf}<button class="link">Run the fit check again</button></form>
{block_form}<p class="muted small" style="margin-top:16px">The candidate sees only the status, never the fit check or your note.
RefSort emails them only when you mark them referred. Submit the referral in your company's own system.</p></section></div>"""
        self.send(page(r["name"], body, u, refresh=4 if pend else None, here="/dashboard"))

    def request_action(self, rid, action, f):
        u = self.need_user(f, referrer=True)
        if not u:
            return
        r = store.q("SELECT * FROM requests WHERE id = ? AND referrer_id = ?", (rid, u["id"]), one=True)
        if not r:
            return self.not_found()
        if action == "block" and r["candidate_id"]:
            store.run("INSERT OR IGNORE INTO blocks VALUES (?,?,?)", (u["id"], r["candidate_id"], time.time()))
            store.run("UPDATE requests SET status = 'declined' WHERE referrer_id = ? AND candidate_id = ? AND status IN ('new','reviewing')",
                      (u["id"], r["candidate_id"]))
        elif action == "unblock":
            store.run("DELETE FROM blocks WHERE referrer_id = ? AND candidate_id = ?", (u["id"], r["candidate_id"]))
        elif action == "status" and f.get("status") in STATUSES:
            store.run("UPDATE requests SET status = ?, note = ? WHERE id = ?", (f["status"], f.get("note", "")[:4000], rid))
            if f["status"] == "referred":
                self.mark_referred(u, r)
        elif action == "referred":
            store.run("UPDATE requests SET status = 'referred' WHERE id = ?", (rid,))
            self.mark_referred(u, r)
        elif action == "recheck":
            store.run("UPDATE requests SET fit_state = 'pending' WHERE id = ?", (rid,))
            threading.Thread(target=fitcheck.run, args=(rid,), daemon=True).start()
        self.redirect(f"/dashboard/r/{rid}")

    def mark_referred(self, u, r):
        """Record when the ask was referred, and email the candidate once (only asks sent through RefSort)."""
        store.run("UPDATE requests SET referred_at = COALESCE(referred_at, ?) WHERE id = ?", (time.time(), r["id"]))
        if not (r["candidate_id"] and r["email"]) or r["told_at"]:
            return
        company = u["company"] or "their company"
        mailer.send(r["email"], f'{u["name"]} referred you at {company}',
                    f'Hi {first_name(r["name"])},\n\nGood news: {u["name"]} has referred you for '
                    f'{self.role_name(u["id"], r["role_id"], r["job_url"])} at {company}.\n\n'
                    f"What happens next is up to {company}'s recruiting team, who usually get in touch directly if they want to "
                    "move forward. A referral doesn't guarantee an interview.\n\n"
                    f"See all your asks: {self.base_url()}/me/requests\n\nGood luck!\nRefSort\n")
        store.run("UPDATE requests SET told_at = ? WHERE id = ?", (time.time(), r["id"]))

    # ---------- admin: platform stats (only for ADMIN_EMAILS) ----------
    def company_queue(self, u):
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'

        def people(d, key):
            return [x for x in store.q("SELECT name, handle, work_email, company FROM users WHERE gives_referrals = 1 AND work_email != ''")
                    if store.base_domain(store.email_domain(x["work_email"])) == d and store.company_key(x["company"]) == key]

        def row(x, buttons):
            who = people(x["domain"], x["company_key"])
            names = ", ".join(f'<a href="/@{e(p["handle"])}">{e(p["name"])}</a>' for p in who[:4]) or '<span class="muted">nobody now</span>'
            forms = "".join(
                f'<form method="post" action="/admin/company" class="inline">{csrf}<input type="hidden" name="domain" value="{e(x["domain"])}">'
                f'<input type="hidden" name="key" value="{e(x["company_key"])}"><button class="{cls}" name="do" value="{v}">{label}</button></form> '
                for v, label, cls in buttons)
            return f'<tr><td>{e(x["company"])}</td><td>@{e(x["domain"])}</td><td>{names}</td><td>{forms}</td></tr>'
        pending = store.q("SELECT * FROM domains WHERE status = 'pending' ORDER BY created_at")
        recent = store.q("SELECT * FROM domains WHERE status = 'approved' ORDER BY decided_at DESC LIMIT 15")
        head = '<thead><tr><th>Company</th><th>Domain</th><th>Referrers</th><th></th></tr></thead>'
        p_rows = "".join(row(x, [("approve", "Approve", "btn small"), ("reject", "Reject", "link")]) for x in pending)
        r_rows = "".join(row(x, [("reject", "Reject", "link")]) for x in recent)
        return (f'<section class="admin-group" id="companies"><h2>Companies to check ({len(pending)})</h2>'
                '<p class="muted small">A referrer\'s page stays hidden until their company matches their work email\'s domain. '
                'Approve a pair once and everyone at that domain who names that company goes live. Rejecting emails them to fix it.</p>'
                f'<table class="admin-table wide">{head}<tbody>{p_rows or "<tr><td colspan=4 class=muted>Nothing to check</td></tr>"}</tbody></table>'
                f'<h2 style="margin-top:24px">Recently approved</h2><p class="muted small">Plain name matches are approved on their own; '
                f'reject any that look wrong.</p><table class="admin-table wide">{head}<tbody>'
                f'{r_rows or "<tr><td colspan=4 class=muted>None yet</td></tr>"}</tbody></table></section>')

    def admin_company(self, f):
        u = self.need_user(f, profile=False)
        if not u:
            return
        if not is_admin(u):
            return self.not_found()
        d, key, approve = f.get("domain", ""), f.get("key", ""), f.get("do") == "approve"
        row = store.q("SELECT company FROM domains WHERE domain = ? AND company_key = ?", (d, key), one=True)
        if row:
            for uid in store.decide_company(d, key, approve):
                p = store.q("SELECT * FROM users WHERE id = ?", (uid,), one=True)
                if approve and page_live(p):
                    mailer.send(p["email"], "Your RefSort page is live",
                                f'Hi {first_name(p["name"])},\n\nWe checked that {row["company"]} uses @{d}, so your referral page is live:\n'
                                f'{self.base_url()}/@{p["handle"]}\n\nShare it whenever someone asks you for a referral.\n')
                elif not approve:
                    mailer.send(p["email"], "Check the company on your RefSort page",
                                f'Hi {first_name(p["name"])},\n\nWe couldn\'t match {row["company"]} to your work email at @{d}, so your '
                                f'referral page is hidden for now. Check the company name, or use the work email you have at that company:\n'
                                f'{self.base_url()}/profile#company\n\nIf it is right, write to ' + (CONTACT or 'us through the Contact link on RefSort') + ' and we\'ll fix it.\n')
        self.redirect("/admin#companies")

    def admin_page(self):
        u = self.need_user(profile=False)
        if not u:
            return
        if not is_admin(u):
            return self.not_found()
        now = time.time()
        day = 86400

        def n(sql, args=()):
            return store.q(sql, args, one=True)[0] or 0

        def since(days):
            return now - days * day

        site = "source = 'page'"
        admins = tuple(sorted(ADMIN_EMAILS))
        admin_sql = "(" + (" OR ".join(["LOWER(email) = ?"] * len(admins)) or "0") + ")"
        stats = [
            ("Accounts", [
                ("Sign-ups", n("SELECT COUNT(*) FROM users")),
                ("Email confirmed", n("SELECT COUNT(*) FROM users WHERE email_verified = 1")),
                ("Profile finished", n("SELECT COUNT(*) FROM users WHERE profile_done = 1")),
                ("New in 7 days", n("SELECT COUNT(*) FROM users WHERE created_at > ?", (since(7),))),
                ("New in 30 days", n("SELECT COUNT(*) FROM users WHERE created_at > ?", (since(30),))),
            ]),
            ("Referrers", [
                ("Referrer pages", n("SELECT COUNT(*) FROM users WHERE gives_referrals = 1 AND profile_done = 1")),
                ("Taking requests now", n("SELECT COUNT(*) FROM users WHERE gives_referrals = 1 AND profile_done = 1 AND accepting = 1 "
                                          f"AND email_verified = 1 AND (work_verified = 1 AND company_ok = 1 OR {admin_sql})", admins)),
                ("Work email confirmed", n("SELECT COUNT(*) FROM users WHERE gives_referrals = 1 AND work_verified = 1")),
                ("Waiting on work email", n("SELECT COUNT(*) FROM users WHERE gives_referrals = 1 AND profile_done = 1 "
                                            f"AND work_verified = 0 AND NOT {admin_sql}", admins)),
                ("Waiting on company check", n("SELECT COUNT(*) FROM users WHERE gives_referrals = 1 AND profile_done = 1 "
                                               f"AND work_verified = 1 AND company_ok = 0 AND NOT {admin_sql}", admins)),
                ("With open roles loaded", n("SELECT COUNT(DISTINCT referrer_id) FROM roles")),
                ("Got at least one ask", n(f"SELECT COUNT(DISTINCT referrer_id) FROM requests WHERE {site}")),
                ("Referred someone", n("SELECT COUNT(DISTINCT referrer_id) FROM requests WHERE status = 'referred'")),
                ("Companies", n("SELECT COUNT(DISTINCT LOWER(TRIM(company))) FROM users WHERE gives_referrals = 1 AND company != ''")),
            ]),
            ("Referral asks", [
                ("Asked on RefSort", n(f"SELECT COUNT(*) FROM requests WHERE {site}")),
                ("In 7 days", n(f"SELECT COUNT(*) FROM requests WHERE {site} AND created_at > ?", (since(7),))),
                ("In 30 days", n(f"SELECT COUNT(*) FROM requests WHERE {site} AND created_at > ?", (since(30),))),
                ("People who asked", n(f"SELECT COUNT(DISTINCT candidate_id) FROM requests WHERE {site}")),
                ("Brought in from LinkedIn", n("SELECT COUNT(*) FROM requests WHERE source = 'linkedin'")),
                ("Brought in from Gmail", n("SELECT COUNT(*) FROM requests WHERE source = 'gmail'")),
            ]),
            ("Outcomes", [
                ("Referred", n("SELECT COUNT(*) FROM requests WHERE status = 'referred'")),
                ("Referred in 30 days", n("SELECT COUNT(*) FROM requests WHERE status = 'referred' AND referred_at > ?", (since(30),))),
                ("Declined", n("SELECT COUNT(*) FROM requests WHERE status = 'declined'")),
                ("Waiting on candidate", n("SELECT COUNT(*) FROM requests WHERE status = 'waiting'")),
                ("Not opened yet (new)", n("SELECT COUNT(*) FROM requests WHERE status = 'new'")),
                ("Candidates emailed", n("SELECT COUNT(*) FROM requests WHERE told_at IS NOT NULL")),
            ]),
        ]
        asked = n(f"SELECT COUNT(*) FROM requests WHERE {site}")
        referred_site = n(f"SELECT COUNT(*) FROM requests WHERE {site} AND status = 'referred'")
        rate = f"{100 * referred_site / asked:.0f}% of asks made on RefSort were referred." if asked else ""
        blocks = "".join(
            f'<section class="admin-group"><h2>{e(title)}</h2><div class="stat-grid">'
            + "".join(f'<div class="stat"><b>{v:,}</b><span>{e(k)}</span></div>' for k, v in rows) + "</div></section>"
            for title, rows in stats)
        fits = store.q("SELECT verdict, fit_engine, COUNT(*) c FROM requests WHERE fit_state = 'done' GROUP BY verdict, fit_engine")
        fit_by = defaultdict(int)
        eng = defaultdict(int)
        for x in fits:
            fit_by[x["verdict"] or "needs_info"] += x["c"]
            eng[x["fit_engine"] or "basic"] += x["c"]
        fit_line = " · ".join(f"{VERDICTS.get(k, k)} {fit_by[k]}" for k in VERDICTS if fit_by[k]) or "None yet"
        eng_line = " · ".join(f'{"Claude" if k == "claude" else "Basic match"} {v}' for k, v in eng.items()) or "None yet"
        # last 14 days, newest first
        start = now - 14 * day
        per = defaultdict(lambda: [0, 0, 0])
        for col, sql in ((0, "SELECT created_at t FROM users WHERE created_at > ?"),
                         (1, f"SELECT created_at t FROM requests WHERE {site} AND created_at > ?"),
                         (2, "SELECT referred_at t FROM requests WHERE referred_at > ?")):
            for x in store.q(sql, (start,)):
                per[time.strftime("%Y-%m-%d", time.gmtime(x["t"]))][col] += 1
        days = [time.strftime("%Y-%m-%d", time.gmtime(now - i * day)) for i in range(14)]
        daily = "".join(f'<tr><td>{d}</td><td>{per[d][0]}</td><td>{per[d][1]}</td><td>{per[d][2]}</td></tr>' for d in days)
        top = store.q("SELECT u.name, u.handle, u.company, u.accepting, COUNT(q.id) asks, "
                      "SUM(q.status = 'referred') referred, SUM(q.status = 'new') unopened "
                      f"FROM users u JOIN requests q ON q.referrer_id = u.id AND q.{site} "
                      "GROUP BY u.id ORDER BY asks DESC LIMIT 15")
        top_rows = "".join(
            f'<tr><td><a href="/@{e(t["handle"])}">{e(t["name"])}</a></td><td>{e(t["company"])}</td><td>{t["asks"]}</td>'
            f'<td>{t["referred"] or 0}</td><td>{t["unopened"] or 0}</td><td>{"On" if t["accepting"] else "Off"}</td></tr>' for t in top)
        cos = store.q("SELECT company, COUNT(*) c FROM users WHERE gives_referrals = 1 AND profile_done = 1 AND company != '' "
                      "GROUP BY LOWER(TRIM(company)) ORDER BY c DESC LIMIT 15")
        co_rows = "".join(f'<tr><td>{e(c["company"])}</td><td>{c["c"]}</td></tr>' for c in cos)
        body = f"""<section class="admin"><span class="eyebrow">Admin</span><h1>RefSort in numbers.</h1>
<p class="muted">Live counts from the database. {e(rate)} Times are UTC.</p>{blocks}
<section class="admin-group"><h2>Fit checks</h2><p>{e(fit_line)}</p><p class="muted small">{e(eng_line)}</p></section>
<div class="admin-tables"><section class="admin-group"><h2>Last 14 days</h2><table class="admin-table"><thead><tr><th>Day</th>
<th>Sign-ups</th><th>Asks</th><th>Referred</th></tr></thead><tbody>{daily}</tbody></table></section>
<section class="admin-group"><h2>Companies with referrers</h2><table class="admin-table"><thead><tr><th>Company</th><th>Referrers</th></tr>
</thead><tbody>{co_rows or '<tr><td colspan=2 class="muted">None yet</td></tr>'}</tbody></table></section></div>
{self.company_queue(u)}
<section class="admin-group"><h2>Busiest referrers</h2><table class="admin-table wide"><thead><tr><th>Referrer</th><th>Company</th>
<th>Asks</th><th>Referred</th><th>Unopened</th><th>Taking asks</th></tr></thead><tbody>
{top_rows or '<tr><td colspan=6 class="muted">No asks yet</td></tr>'}</tbody></table></section></section>"""
        self.send(page("Admin", body, u, here="/admin"))


def main():
    ap = argparse.ArgumentParser(description="RefSort referral platform")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8787)))
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    a = ap.parse_args()
    store.db()
    secretbox.check()
    store.reseal_secrets()
    store.confirm_work_emails()
    store.check_companies()
    print(f"RefSort running at http://{a.host}:{a.port}  (data: {store.data_dir()})", flush=True)
    if PUBLIC_URL and os.environ.get("GMAIL_IMPORT") == "1" and imports.gmail_keys_set() and not secretbox.enabled():
        print("Gmail sync is OFF: set TOKEN_KEY so Gmail access is stored encrypted (see README).", flush=True)
    if PUBLIC_URL:
        print(f"Public address: {PUBLIC_URL}" + ("" if mailer.configured() else
              "  WARNING: SMTP_HOST is not set, so confirmation and reset emails only go to this log."), flush=True)
    print("Fit checks use Claude" if fitcheck._claude_available() else
          "Fit checks use the basic keyword match. For Claude: pip install anthropic, then `ant auth login` or set ANTHROPIC_API_KEY.")
    ThreadingHTTPServer((a.host, a.port), App).serve_forever()


if __name__ == "__main__":
    main()
