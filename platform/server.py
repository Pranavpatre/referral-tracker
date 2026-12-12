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
import html
import json
import re
import secrets
import sys
import threading
import time
import unicodedata
import urllib.parse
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
import imports  # noqa: E402
import store  # noqa: E402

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
                        ("symbol.svg", "image/svg+xml"), ("pile.jpg", "image/jpeg")]
}


def page(title, body, user=None, refresh=None, here=""):
    def a(href, text):
        return f'<a href="{href}"{" class=here" if href == here else ""}>{text}</a>'
    if user:
        links = []
        if user["profile_done"] and user["gives_referrals"]:
            links += [a("/dashboard", "Requests to me"), a(f'/@{e(user["handle"])}', "My page")]
        links.append(a("/", "Find referrers"))
        if user["profile_done"]:
            links.append(a("/me/requests", "My asks"))
        links.append(a("/profile", "Profile"))
        links.append(f'<form method="post" action="/logout" class="inline"><input type="hidden" name="csrf" value="{e(user["csrf"])}">'
                     '<button class="link">Log out</button></form>')
        nav = "".join(links)
    else:
        nav = '<a href="/login">Log in</a><a class="btn small" href="/signup">Make my referral page</a>'
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{meta}
<title>{e(title)} · RefSort</title><link rel="icon" type="image/svg+xml" href="/favicon.svg"><style>{CSS}</style></head><body>
<header class="top"><a class="logo" href="/"><img src="/assets/primary.svg" alt="RefSort"></a><nav>{nav}</nav></header>
<main>{body}</main>
<footer><div class="in"><img src="/assets/reversed.svg" alt="RefSort"><span>Local prototype · data stays on this machine</span></div></footer></body></html>"""


def flash(msg="", err=""):
    return (f'<p class="flash ok">{e(msg)}</p>' if msg else "") + (f'<p class="flash error">{e(err)}</p>' if err else "")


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
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; img-src 'self' data:")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to, cookie=None):
        self.send_response(303)
        self.send_header("Location", to)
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

    def need_user(self, f=None, profile=True, referrer=False):
        """Signed-in user, with a finished profile unless profile=False. Sends the response itself if not."""
        u = self.user()
        if not u:
            self.redirect("/login?next=" + urllib.parse.quote(self.path))
            return None
        if f is not None and not secrets.compare_digest(f.get("csrf", ""), u["csrf"]):
            self.send("Bad form token. Go back, reload and try again.", 403, "text/plain")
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
            if path == "/":
                return self.home()
            if path in ("/favicon.svg", "/favicon.ico"):
                path = "/assets/favicon.svg"
            if path.startswith("/assets/") and path[8:] in ASSETS:
                data, ctype = ASSETS[path[8:]]
                return self.send(data, ctype=ctype, headers={"Cache-Control": "public, max-age=86400"})
            if path in ("/signup", "/login"):
                return self.auth_page(path[1:])
            if path == "/profile":
                return self.profile_page()
            if path == "/me/requests":
                return self.my_requests()
            if path == "/dashboard":
                return self.dashboard()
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
        try:
            f, files = self.form(MAX_EXPORT if path == "/import/linkedin" else MAX_UPLOAD)
        except ValueError as ex:
            return self.send(str(ex), 413, "text/plain")
        if path in ("/signup", "/login"):
            return self.auth_submit(path[1:], f)
        if path == "/logout":
            if self.need_user(f, profile=False):
                store.end_session(self.cookie_token())
                self.redirect("/", "sid=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
            return
        if path == "/profile":
            return self.profile_submit(f)
        if path == "/profile/roles":
            return self.roles_refresh(f)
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
        m = re.match(r"^/dashboard/r/(\d+)/(status|recheck)$", path)
        if m:
            return self.request_action(int(m.group(1)), m.group(2), f)
        m = re.match(r"^/@([a-z0-9-]+)/ask$", path)
        if m:
            return self.ask_submit(m.group(1), f, files)
        self.not_found()

    def referrer(self, handle):
        return store.q("SELECT * FROM users WHERE handle = ? AND gives_referrals = 1 AND profile_done = 1",
                       (handle,), one=True)

    # ---------- public pages ----------
    def home(self):
        people = store.q("SELECT handle, name, title, company FROM users WHERE gives_referrals = 1 AND accepting = 1 "
                         "AND profile_done = 1 ORDER BY created_at DESC LIMIT 60")
        cards = "".join(
            f'<a class="person" href="/@{e(p["handle"])}">{avatar(p["name"])}<div><b>{e(p["name"])}</b>'
            f'<span>{e(p["title"])}{" · " if p["title"] and p["company"] else ""}{e(p["company"])}</span></div></a>'
            for p in people) or '<div class="empty">No one is taking referral requests yet. Be the first.</div>'
        u = self.user()
        if not u:
            cta = '<a class="btn" href="/signup">Make my referral page</a><a class="btn ghost" href="#people">Find a referrer</a>'
        elif not u["profile_done"]:
            cta = '<a class="btn" href="/profile">Finish your profile</a>'
        elif u["gives_referrals"]:
            cta = '<a class="btn" href="/dashboard">See your asks</a><a class="btn ghost" href="#people">Find a referrer</a>'
        else:
            cta = '<a class="btn" href="#people">Find a referrer</a>'
        body = f"""<section class="hero"><div><span class="eyebrow">For people who refer</span>
<h1>Your referral asks, best fit first.</h1>
<p>One page for every referral request. Candidates ask there instead of your LinkedIn inbox, each ask is checked
against your company's open roles, and you read the strongest first.</p><div class="ctas">{cta}</div></div>
<figure><img src="/assets/pile.jpg" alt="A stack of envelopes with one vermilion card on top"></figure></section>
<section class="steps"><div><b>01</b><h3>Share one page</h3><p>Your company, your team and the roles you can refer for, at an address made from your LinkedIn.</p></div>
<div><b>02</b><h3>Every ask is checked</h3><p>Resume, note and job link go through a fit check against the real open roles. LinkedIn and Gmail asks join in.</p></div>
<div><b>03</b><h3>Read the best first</h3><p>A short list sorted by fit. The genuine candidate is at the top, not lost on page four of your inbox.</p></div></section>
<section id="people"><span class="eyebrow">Taking referral requests now</span><h2>Find someone at your next company</h2><div class="people">{cards}</div></section>"""
        self.send(page("Referrals", body, u, here="/"))

    def public_page(self, handle):
        r = self.referrer(handle)
        if not r:
            return self.not_found()
        qy = self.query().get("q", "")
        roles = store.roles(r["id"], qy)
        total = len(store.roles(r["id"]))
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
        me = self.user()
        if not role_html:
            role_html = (f'<div class="empty">No roles match that search.</div>' if qy else
                         f'<div class="empty">{first} hasn\'t loaded {e(r["company"] or "the company")}\'s open roles yet. '
                         f'{"You can still ask with a job link." if r["accepting"] else ""}</div>')
        body = f"""<div class="page"><aside class="badge-card"><div class="band"><img src="/assets/symbol.svg" alt=""></div><div class="body">
<h1>{e(r["name"])}</h1><p class="role">{e(r["title"])}{" at " if r["title"] and r["company"] else ""}<b>{e(r["company"])}</b>{" · " + e(r["team"]) if r["team"] else ""}</p>
{linkedin_link(r["linkedin_url"])}
{f'<p class="who" style="border:0;padding:0">{e(r["bio"])}</p>' if r["bio"] else ""}
{f'<p class="who"><b>Who I can refer</b><br>{e(r["refer_for"])}</p>' if r["refer_for"] else ""}
{closed}{ask_btn}<p class="foot">Ask me on RefSort</p></div></aside>
<section><div class="roles-head"><div><span class="eyebrow">Open roles · {total}</span><h2>Roles at {e(r["company"] or "the company")}</h2></div>
<form class="search"><input name="q" value="{e(qy)}" placeholder="Search roles, teams, places"><button class="btn dark small">Search</button></form></div>
{role_html}</section></div>"""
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
        self.redirect(f"/@{handle}/thanks")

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
                f'{"".join(items) or "<div class=empty>You haven&#x27;t asked anyone yet. <a href=/#people>Find someone at your next company</a>.</div>"}'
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
            other = f'<span class="muted">New here?</span> <a href="/signup{q}">Sign up</a>'
            intro = ""
        side = ("Make your referral page." if kind == "signup" else "Your asks, sorted.")
        self.send(page(title, f'<section class="auth"><div class="side"><img src="/assets/symbol.svg" alt=""><div class="d">{side}</div></div>'
                       f'<div class="main"><h1>{title}</h1>{intro}{flash(err=err)}<form method="post" class="grid">'
                       f'{hidden}{fields}<button class="btn">{button}</button></form><p style="margin-top:22px">{other}</p></div></section>'),
                  400 if err else 200)

    def auth_submit(self, kind, f):
        email = f.get("email", "").lower()
        nxt = safe_next(f.get("next", ""))
        if kind == "login":
            r = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
            if not r or not store.check_pw(f.get("password", ""), r["pw_hash"]):
                return self.auth_page("login", "Wrong email or password.", f)
        else:
            if len(f.get("password", "")) < 8:
                return self.auth_page("signup", "Password must be at least 8 characters.", f)
            if not f.get("name") or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
                return self.auth_page("signup", "Please enter your name and a valid email.", f)
            if store.q("SELECT 1 FROM users WHERE email = ?", (email,), one=True):
                return self.auth_page("signup", "That email already has an account. Log in instead.", f)
            store.run("INSERT INTO users (email, pw_hash, name, created_at) VALUES (?,?,?,?)",
                      (email, store.hash_pw(f["password"]), f["name"], time.time()))
            r = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
        token = store.new_session(r["id"])
        if not r["profile_done"]:
            to = "/profile" + ("?next=" + urllib.parse.quote(nxt) if nxt else "")
        else:
            to = nxt or ("/dashboard" if r["gives_referrals"] else "/")
        self.redirect(to, f"sid={token}; Path=/; Max-Age={14 * 86400}; HttpOnly; SameSite=Lax")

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
                   "Your page address comes from your LinkedIn link.</p>")
        else:
            share = f'http://{e(self.headers.get("Host", "localhost"))}/@{e(u["handle"])}'
            top = (f'<div class="row"><h1>Your profile</h1>{toggle(u, "/profile") if has_page else ""}</div>'
                   + (f'<p class="muted">Your page: <a href="/@{e(u["handle"])}">{share}</a></p>' if has_page else ""))
        page_fields = "" if asker else f"""<fieldset><legend>Your page</legend>
{field("About you, for your page", "bio", v("bio"), "textarea", hint="What you work on, in a few lines.")}
{field("Who you can refer", "refer_for", v("refer_for"), "textarea", hint="e.g. Engineering roles in the US; I know the infra and ML teams best.")}
{field("Careers page URL", "careers_url", v("careers_url"), "url", hint="Greenhouse, Lever, Ashby, SmartRecruiters or Workable board, e.g. https://job-boards.greenhouse.io/yourcompany")}
</fieldset>"""
        body = f"""<section class="card narrow">{top}{note}
<form method="post" action="/profile" class="grid">{csrf}<input type="hidden" name="next" value="{e(nxt)}">
<fieldset><legend>About you</legend>
{field("Name", "name", v("name"), req=True)}
{field("LinkedIn profile URL", "linkedin_url", v("linkedin_url"), "url", req=True, hint="e.g. https://www.linkedin.com/in/your-name")}
{field("Title", "title", v("title"), hint="e.g. Senior Software Engineer")}
{field("Company", "company", v("company"), req=not asker)}
{field("Team", "team", v("team"))}
{field("Location", "location", v("location"))}
</fieldset>
{page_fields}
<div><button class="btn">{"Make my referral page" if first and not asker else "Create profile" if first else "Save profile"}</button></div></form></section>"""
        if has_page:
            n = len(store.roles(u["id"]))
            fetched = f'{n} roles, updated {ago(u["roles_fetched_at"])}' if u["roles_fetched_at"] else "No roles loaded yet."
            body += (f'<section class="card narrow" id="roles"><span class="eyebrow">Open roles</span><h2>{e(fetched)}</h2>'
                     f'<p class="muted">RefSort checks every ask against these. Add your careers page above, then load them.</p>'
                     f'<form method="post" action="/profile/roles">{csrf}<button class="btn dark">Load roles from careers page</button></form></section>')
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
        ats, token = fetch_jobs.detect(u["careers_url"])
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
        share = f'http://{e(self.headers.get("Host", "localhost"))}/@{e(u["handle"])}'
        empty = (f'<div class="empty">No asks match these filters. <a href="/dashboard">Show all</a></div>' if qy else
                 f'<div class="empty">No asks yet. Share your page: <code>{share}</code></div>')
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
        body = f"""<section><div class="dash-head"><div><span class="eyebrow">Requests to me</span><h1 class="tally">{tally}</h1></div>{toggle(u, "/dashboard")}</div>
<div class="share">Your page <a href="/@{e(u["handle"])}">{share}</a></div>{flash(msg, err)}{load}
<nav class="tabs">{tabs}</nav><div class="pills">{pills}</div>
<div class="bars">{"".join(items) or empty}</div></section>{self.import_card(u)}"""
        self.send(page("Requests", body, u, refresh=5 if pending and not (msg or err) else None, here="/dashboard"))

    # ---------- bringing in asks from LinkedIn and Gmail ----------
    def import_card(self, u):
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        synced = f' Last synced {ago(u["synced_at"])}.' if u["synced_at"] else ""
        if u["gmail_token"]:
            gmail = (f'<p>Connected as <b>{e(u["gmail_email"])}</b>.{synced}</p><div class="actions">'
                     f'<form method="post" action="/import/gmail">{csrf}<button class="btn dark small">Sync Gmail now</button></form>'
                     f'<form method="post" action="/gmail/disconnect">{csrf}<button class="link">Disconnect</button></form></div>')
        elif imports.gmail_configured():
            gmail = ('<p class="muted small">Read-only. RefSort looks only for emails that mention a referral, '
                     'and never sends or changes anything.</p><a class="btn dark small" href="/gmail/connect">Connect Gmail</a>')
        else:
            gmail = ('<p class="muted small">Not set up on this server yet. Whoever runs it adds a Google OAuth client '
                     '(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET); see the README.</p>')
        return f"""<section class="imports"><span class="eyebrow">Bring in asks from elsewhere</span>
<h2>Old asks join the same sorted list.</h2>
<p class="muted" style="max-width:620px">Referral asks that reached you before your page did get the same fit check.</p>
<div class="cols"><div class="card" style="margin:0"><h3>LinkedIn messages</h3>
<p class="muted small">In LinkedIn: Settings → Data privacy → Get a copy of your data → tick Messages and Invitations.
LinkedIn emails you a zip, usually within a day. Upload it here as it is; it's read on this machine.</p>
<form method="post" action="/import/linkedin" enctype="multipart/form-data" class="grid">{csrf}
<input type="file" name="export" accept=".zip,application/zip" required><div><button class="btn dark small">Upload and sync</button></div></form></div>
<div class="card" style="margin:0"><h3>Gmail</h3>{gmail}</div></div></section>"""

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
        if not u["gmail_token"] or not imports.gmail_configured():
            return self.dashboard(err="Connect Gmail first.")
        try:
            asks = imports.gmail_asks(u["gmail_token"], u["gmail_email"])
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
        self.redirect(imports.gmail_auth_url(self.headers.get("Host", "127.0.0.1:8787"), u["csrf"]))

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
            token, email = imports.gmail_exchange(self.headers.get("Host", "127.0.0.1:8787"), qy["code"])
        except Exception as ex:
            return self.dashboard(err=f"Couldn't finish connecting Gmail: {ex}")
        if not token:
            return self.dashboard(err="Google didn't return lasting access. Remove RefSort at myaccount.google.com/permissions and connect again.")
        store.run("UPDATE users SET gmail_token = ?, gmail_email = ? WHERE id = ?", (token, email, u["id"]))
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
        opts = "".join(f'<option value="{s}"{" selected" if s == r["status"] else ""}>{s.title()}</option>' for s in STATUSES)
        src = f'<span class="src" style="opacity:1">{SOURCES[r["source"]]}</span>' if r["source"] in SOURCES else ""
        label = "Checking" if pend else VERDICTS.get(r["verdict"], "")
        body = f"""<a class="back" href="/dashboard">← All asks</a>
<section class="req-head"><div><span class="verdict {e(vd)}">{e(label)}</span><h1 style="margin-top:16px">{e(r["name"])}{src}</h1>
<p class="muted">Asked {ago(r["created_at"])}</p></div>
<div class="big-score {e(score_cls)}">{"…" if pend else sc}<small>fit out of 100</small></div></section>
{fit_html}
<div class="split" style="margin-top:40px"><section class="card"><span class="eyebrow">{"Their message" if r["source"] in SOURCES else "Application"}</span>
{f"<dl>{dl}</dl>" if dl else ""}<div class="letter" style="margin-top:{18 if dl else 0}px">{e(r["cover_letter"]) or '<span class="muted">No cover letter.</span>'}</div></section>
<section class="card"><span class="eyebrow">Your decision</span><form method="post" action="/dashboard/r/{rid}/status" class="grid">{csrf}
<label>Status<select name="status">{opts}</select></label>{field("Private note", "note", r["note"], "textarea")}
<div><button class="btn">Save</button></div></form>
<form method="post" action="/dashboard/r/{rid}/recheck" style="margin-top:16px">{csrf}<button class="link">Run the fit check again</button></form>
<p class="muted small" style="margin-top:16px">The candidate sees only the status, never the fit check or your note.
RefSort never messages them. Reply by email, and submit the referral in your company's own system.</p></section></div>"""
        self.send(page(r["name"], body, u, refresh=4 if pend else None, here="/dashboard"))

    def request_action(self, rid, action, f):
        u = self.need_user(f, referrer=True)
        if not u:
            return
        r = store.q("SELECT id FROM requests WHERE id = ? AND referrer_id = ?", (rid, u["id"]), one=True)
        if not r:
            return self.not_found()
        if action == "status" and f.get("status") in STATUSES:
            store.run("UPDATE requests SET status = ?, note = ? WHERE id = ?", (f["status"], f.get("note", "")[:4000], rid))
        elif action == "recheck":
            store.run("UPDATE requests SET fit_state = 'pending' WHERE id = ?", (rid,))
            threading.Thread(target=fitcheck.run, args=(rid,), daemon=True).start()
        self.redirect(f"/dashboard/r/{rid}")


def main():
    ap = argparse.ArgumentParser(description="Referral platform (local prototype)")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    store.db()
    print(f"RefSort running at http://{a.host}:{a.port}  (data: {store.data_dir()})")
    print("Fit checks use Claude" if fitcheck._claude_available() else
          "Fit checks use the basic keyword match. For Claude: pip install anthropic, then `ant auth login` or set ANTHROPIC_API_KEY.")
    ThreadingHTTPServer((a.host, a.port), App).serve_forever()


if __name__ == "__main__":
    main()
