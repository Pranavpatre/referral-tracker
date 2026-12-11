#!/usr/bin/env python3
"""Referral platform, local prototype.

Referrers publish a profile page (/@handle) with their company and open roles.
People ask for a referral there, like a job application (resume, cover letter,
expected pay, job link). Each request gets an automatic fit check, and the
referrer works through them on a dashboard.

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
import store  # noqa: E402

MAX_UPLOAD = 5 * 1024 * 1024
STATUSES = ["new", "reviewing", "waiting", "referred", "declined"]
VERDICTS = {"strong": "Strong fit", "possible": "Possible fit", "needs_info": "Needs info", "no_match": "No match"}
HANDLE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,29}$")
_ask_log = defaultdict(deque)  # ip -> recent submit times


def e(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def safe_url(u):
    u = (u or "").strip()
    return u if re.match(r"^https?://", u, re.I) else ""


def ago(ts):
    d = time.time() - ts
    for n, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if d >= n:
            return f"{int(d // n)}{unit} ago"
    return "just now"


CSS = (HERE / "style.css").read_text()


def page(title, body, user=None, refresh=None):
    nav = ('<a href="/dashboard">Requests</a><a href="/settings">Profile</a>'
           f'<a href="/@{e(user["handle"])}">My page</a>'
           f'<form method="post" action="/logout" class="inline"><input type="hidden" name="csrf" value="{e(user["csrf"])}">'
           '<button class="link">Log out</button></form>') if user else '<a href="/login">Log in</a><a class="btn small" href="/signup">Create your page</a>'
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{meta}
<title>{e(title)} · Referly</title><style>{CSS}</style></head><body>
<header class="top"><a class="logo" href="/">Referly</a><nav>{nav}</nav></header>
<main>{body}</main>
<footer>Local prototype · data stays on this machine</footer></body></html>"""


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


class App(BaseHTTPRequestHandler):
    server_version = "Referly/0.1"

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

    def query(self):
        return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}

    def form(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD + 200_000:
            raise ValueError("Upload too large (5 MB max).")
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

    def need_user(self, f=None):
        u = self.user()
        if not u:
            self.redirect("/login")
            return None
        if f is not None and not secrets.compare_digest(f.get("csrf", ""), u["csrf"]):
            self.send("Bad form token. Go back, reload and try again.", 403, "text/plain")
            return None
        return u

    # ---------- routing ----------
    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        try:
            if path == "/":
                return self.home()
            if path in ("/signup", "/login"):
                return self.auth_page(path[1:])
            if path == "/settings":
                return self.settings()
            if path == "/dashboard":
                return self.dashboard()
            m = re.match(r"^/dashboard/r/(\d+)(/resume)?$", path)
            if m:
                return self.request_detail(int(m.group(1)), bool(m.group(2)))
            m = re.match(r"^/@([a-z0-9-]+)(/ask|/thanks)?$", path)
            if m:
                return {None: self.profile, "/ask": self.ask_form, "/thanks": self.thanks}[m.group(2)](m.group(1))
            return self.not_found()
        except BrokenPipeError:
            pass

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        try:
            f, files = self.form()
        except ValueError as ex:
            return self.send(str(ex), 413, "text/plain")
        if path in ("/signup", "/login"):
            return self.auth_submit(path[1:], f)
        if path == "/logout":
            if self.need_user(f):
                store.end_session(self.cookie_token())
                self.redirect("/", "sid=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
            return
        if path == "/settings":
            return self.settings_submit(f)
        if path == "/settings/roles":
            return self.roles_refresh(f)
        m = re.match(r"^/dashboard/r/(\d+)/(status|recheck)$", path)
        if m:
            return self.request_action(int(m.group(1)), m.group(2), f)
        m = re.match(r"^/@([a-z0-9-]+)/ask$", path)
        if m:
            return self.ask_submit(m.group(1), f, files)
        self.not_found()

    # ---------- public pages ----------
    def home(self):
        people = store.q("SELECT handle, name, title, company FROM referrers WHERE accepting = 1 ORDER BY created_at DESC LIMIT 30")
        cards = "".join(
            f'<a class="person" href="/@{e(p["handle"])}">{avatar(p["name"])}<div><b>{e(p["name"])}</b>'
            f'<span>{e(p["title"])}{" · " if p["title"] and p["company"] else ""}{e(p["company"])}</span></div></a>'
            for p in people) or '<p class="muted">No one has a page yet. Be the first.</p>'
        body = f"""<section class="hero"><h1>Ask the right person for a referral.</h1>
<p>Employees share a page with their company and open roles. You apply for a referral like a job application,
and they get an instant read on whether you fit.</p>
<a class="btn" href="/signup">I give referrals: create my page</a></section>
<section><h2>People taking referral requests</h2><div class="people">{cards}</div></section>"""
        self.send(page("Referrals", body, self.user()))

    def profile(self, handle):
        r = store.q("SELECT * FROM referrers WHERE handle = ?", (handle,), one=True)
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
            f'<h4>{e(t)} <span class="muted">({len(xs)})</span></h4><ul class="roles">'
            + "".join(role_li(x) for x in xs) + "</ul>"
            for t, xs in sorted(teams.items()))
        li = safe_url(r["linkedin_url"])
        closed = "" if r["accepting"] else '<p class="notice">Not taking new referral requests right now.</p>'
        body = f"""<section class="card profile">{avatar(r["name"])}<div>
<h1>{e(r["name"])}</h1><p class="headline">{e(r["title"])}{" at " if r["title"] and r["company"] else ""}<b>{e(r["company"])}</b>{" · " + e(r["team"]) if r["team"] else ""}</p>
{f'<p>{e(r["bio"])}</p>' if r["bio"] else ""}
{f'<p class="muted"><b>Who I can refer:</b> {e(r["refer_for"])}</p>' if r["refer_for"] else ""}
{f'<p><a href="{e(li)}" target="_blank" rel="noopener">LinkedIn profile</a></p>' if li else ""}
{closed}{'' if not r["accepting"] else f'<a class="btn" href="/@{e(handle)}/ask">Ask {e(r["name"].split()[0])} for a referral</a>'}
<p class="muted small">Have a job link? Paste it in the form; you don't need to find the role below.</p></div></section>
<section class="card"><div class="row"><h2>Open roles at {e(r["company"] or "the company")} <span class="muted">({total})</span></h2>
<form class="search"><input name="q" value="{e(qy)}" placeholder="Search roles, teams, locations"><button>Search</button></form></div>
{role_html or '<p class="muted">No roles listed' + (' match that search' if qy else ' yet') + '.</p>'}</section>"""
        self.send(page(r["name"], body, self.user()))

    def ask_form(self, handle, errors="", f=None):
        r = store.q("SELECT * FROM referrers WHERE handle = ?", (handle,), one=True)
        if not r:
            return self.not_found()
        if not r["accepting"]:
            return self.send(page("Closed", f'<section class="card"><h1>{e(r["name"])} isn\'t taking requests right now.</h1></section>', self.user()))
        f = f or {}
        role_id = f.get("role_id") or self.query().get("role", "")
        opts = '<option value="">I\'ll paste a job link instead</option>' + "".join(
            f'<option value="{e(x["id"])}"{" selected" if x["id"] == role_id else ""}>{e(x["title"])} — {e(x["location"])}</option>'
            for x in store.roles(r["id"]))
        err = f'<p class="error">{e(errors)}</p>' if errors else ""
        body = f"""<section class="card narrow"><p><a href="/@{e(handle)}">← {e(r["name"])}</a></p>
<h1>Ask {e(r["name"])} for a referral</h1>
<p class="muted">to {e(r["company"])}. {e(r["name"].split()[0])} sees your answers and resume, plus an automatic check of how well you match the role.</p>{err}
<form method="post" enctype="multipart/form-data" class="grid">
<fieldset><legend>The role</legend>
<label>Role at {e(r["company"])}<select name="role_id">{opts}</select></label>
{field("Job link", "job_url", f.get("job_url", ""), "url", hint="Paste the job post URL if you found the role elsewhere.")}
</fieldset>
<fieldset><legend>About you</legend>
{field("Full name", "name", f.get("name", ""), req=True)}
{field("Email", "email", f.get("email", ""), "email", req=True)}
{field("LinkedIn profile", "linkedin_url", f.get("linkedin_url", ""), "url")}
{field("Current title", "current_title", f.get("current_title", ""))}
{field("Current company", "current_company", f.get("current_company", ""))}
{field("Years of experience", "years_exp", f.get("years_exp", ""))}
{field("Location", "location", f.get("location", ""))}
{field("Work authorization", "work_auth", f.get("work_auth", ""), hint="e.g. US citizen, needs H-1B sponsorship")}
{field("Expected pay", "expected_pay", f.get("expected_pay", ""), hint="Optional")}
{field("Notice period", "notice_period", f.get("notice_period", ""), hint="Optional")}
</fieldset>
<fieldset><legend>Application</legend>
<label>Resume (PDF, max 5 MB) *<input type="file" name="resume" accept="application/pdf,.pdf" required></label>
{field("Cover letter / why you", "cover_letter", f.get("cover_letter", ""), "textarea", hint="Optional, but it helps.")}
<label class="hp">Website<input name="website" tabindex="-1" autocomplete="off"></label>
<label class="check"><input type="checkbox" name="consent" value="1" required> I agree that {e(r["name"])} can see this information and that it is checked automatically against the role, including by an AI model.</label>
</fieldset>
<button class="btn">Send request</button></form></section>"""
        self.send(page("Ask for a referral", body, self.user()), 400 if errors else 200)

    def ask_submit(self, handle, f, files):
        r = store.q("SELECT * FROM referrers WHERE handle = ?", (handle,), one=True)
        if not r or not r["accepting"]:
            return self.not_found()
        if f.get("website"):  # honeypot
            return self.redirect(f"/@{handle}/thanks")
        ip = self.client_address[0]
        log = _ask_log[ip]
        while log and log[0] < time.time() - 3600:
            log.popleft()
        if len(log) >= 10:
            return self.send("Too many requests from this address. Try again later.", 429, "text/plain")
        err = ""
        if not f.get("name") or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", f.get("email", "")):
            err = "Please enter your name and a valid email."
        elif not f.get("role_id") and not safe_url(f.get("job_url")):
            err = "Pick a role from the list or paste a job link."
        elif f.get("job_url") and not safe_url(f["job_url"]):
            err = "The job link must start with http:// or https://."
        elif "resume" not in files or not files["resume"][1].startswith(b"%PDF"):
            err = "Please attach your resume as a PDF."
        elif len(files["resume"][1]) > MAX_UPLOAD:
            err = "The resume is larger than 5 MB."
        elif not f.get("consent"):
            err = "Please tick the consent box."
        if err:
            return self.ask_form(handle, err, f)
        log.append(time.time())
        fname, data = files["resume"]
        stored = f"{secrets.token_hex(12)}.pdf"
        (store.data_dir() / "resumes" / stored).write_bytes(data)
        cols = ["name", "email", "linkedin_url", "current_title", "current_company", "years_exp", "location",
                "work_auth", "expected_pay", "notice_period", "job_url", "role_id", "cover_letter"]
        vals = [f.get(c, "")[:8000] for c in cols]
        if vals[2] and not safe_url(vals[2]):
            vals[2] = ""
        rid = store.run(
            f"INSERT INTO requests (referrer_id, created_at, {', '.join(cols)}, resume_file, resume_name) "
            f"VALUES (?, ?, {', '.join('?' * len(cols))}, ?, ?)",
            [r["id"], time.time(), *vals, stored, Path(fname).name[:200]])
        threading.Thread(target=fitcheck.run, args=(rid,), daemon=True).start()
        self.redirect(f"/@{handle}/thanks")

    def thanks(self, handle):
        r = store.q("SELECT name FROM referrers WHERE handle = ?", (handle,), one=True)
        if not r:
            return self.not_found()
        self.send(page("Sent", f'<section class="card narrow"><h1>Request sent</h1><p>{e(r["name"])} will review it. '
                       'If they refer you, the company\'s recruiting team usually reaches out by email.</p>'
                       f'<p><a href="/@{e(handle)}">Back to {e(r["name"])}\'s page</a></p></section>', self.user()))

    # ---------- accounts ----------
    def auth_page(self, kind, err="", f=None):
        f = f or {}
        if kind == "signup":
            fields = (field("Your name", "name", f.get("name", ""), req=True) +
                      field("Email", "email", f.get("email", ""), "email", req=True) +
                      field("Page address", "handle", f.get("handle", ""), req=True,
                            hint="Lowercase letters, numbers and dashes. Your page will be /@address.") +
                      field("Company", "company", f.get("company", ""), req=True) +
                      field("Password", "password", "", "password", req=True, attrs='minlength="8"'))
            title, other = "Create your referral page", '<p class="muted">Have an account? <a href="/login">Log in</a></p>'
        else:
            fields = field("Email", "email", f.get("email", ""), "email", req=True) + field("Password", "password", "", "password", req=True)
            title, other = "Log in", '<p class="muted">New here? <a href="/signup">Create your page</a></p>'
        err = f'<p class="error">{e(err)}</p>' if err else ""
        self.send(page(title, f'<section class="card narrow"><h1>{title}</h1>{err}<form method="post" class="grid">'
                       f'{fields}<button class="btn">{title.split(" ")[0]}</button></form>{other}</section>'), 400 if err else 200)

    def auth_submit(self, kind, f):
        email = f.get("email", "").lower()
        if kind == "login":
            r = store.q("SELECT * FROM referrers WHERE email = ?", (email,), one=True)
            if not r or not store.check_pw(f.get("password", ""), r["pw_hash"]):
                return self.auth_page("login", "Wrong email or password.", f)
        else:
            handle = f.get("handle", "").lower()
            if not HANDLE_RE.match(handle):
                return self.auth_page("signup", "Page address: 2-30 lowercase letters, numbers or dashes.", f)
            if len(f.get("password", "")) < 8:
                return self.auth_page("signup", "Password must be at least 8 characters.", f)
            if not f.get("name") or not f.get("company") or "@" not in email:
                return self.auth_page("signup", "Please fill in every field.", f)
            if store.q("SELECT 1 FROM referrers WHERE handle = ? OR email = ?", (handle, email), one=True):
                return self.auth_page("signup", "That page address or email is already taken.", f)
            store.run("INSERT INTO referrers (handle, email, pw_hash, name, company, created_at) VALUES (?,?,?,?,?,?)",
                      (handle, email, store.hash_pw(f["password"]), f["name"], f["company"], time.time()))
            r = store.q("SELECT * FROM referrers WHERE email = ?", (email,), one=True)
        token = store.new_session(r["id"])
        self.redirect("/settings" if kind == "signup" else "/dashboard",
                      f"sid={token}; Path=/; Max-Age={14 * 86400}; HttpOnly; SameSite=Lax")

    def settings(self, msg="", err=""):
        u = self.need_user()
        if not u:
            return
        n = len(store.roles(u["id"]))
        fetched = f'{n} roles, updated {ago(u["roles_fetched_at"])}' if u["roles_fetched_at"] else "No roles loaded yet."
        note = (f'<p class="ok">{e(msg)}</p>' if msg else "") + (f'<p class="error">{e(err)}</p>' if err else "")
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        body = f"""<section class="card narrow"><h1>Your profile</h1>{note}
<p class="muted">This is what people see on <a href="/@{e(u["handle"])}">/@{e(u["handle"])}</a>.</p>
<form method="post" action="/settings" class="grid">{csrf}
{field("Name", "name", u["name"], req=True)}
{field("Title", "title", u["title"], hint="e.g. Senior Software Engineer")}
{field("Company", "company", u["company"], req=True)}
{field("Team", "team", u["team"])}
{field("About you", "bio", u["bio"], "textarea", hint="What you work on, in a few lines.")}
{field("Who you can refer", "refer_for", u["refer_for"], "textarea", hint="e.g. Engineering roles in the US; I know the infra and ML teams best.")}
{field("LinkedIn profile URL", "linkedin_url", u["linkedin_url"], "url")}
{field("Careers page URL", "careers_url", u["careers_url"], "url", hint="Greenhouse, Lever, Ashby, SmartRecruiters or Workable board, e.g. https://job-boards.greenhouse.io/yourcompany")}
<label class="check"><input type="checkbox" name="accepting" value="1"{" checked" if u["accepting"] else ""}> Taking referral requests</label>
<button class="btn">Save profile</button></form></section>
<section class="card narrow"><h2>Open roles</h2><p>{e(fetched)}</p>
<form method="post" action="/settings/roles">{csrf}<button class="btn secondary">Load roles from careers page</button></form></section>"""
        self.send(page("Profile", body, u), 400 if err else 200)

    def settings_submit(self, f):
        u = self.need_user(f)
        if not u:
            return
        if not f.get("name") or not f.get("company"):
            return self.settings(err="Name and company are required.")
        for k in ("linkedin_url", "careers_url"):
            if f.get(k) and not safe_url(f[k]):
                return self.settings(err="Links must start with https://.")
        store.run("UPDATE referrers SET name=?, title=?, company=?, team=?, bio=?, refer_for=?, linkedin_url=?, "
                  "careers_url=?, accepting=? WHERE id=?",
                  (f["name"], f.get("title", ""), f["company"], f.get("team", ""), f.get("bio", "")[:2000],
                   f.get("refer_for", "")[:1000], f.get("linkedin_url", ""), f.get("careers_url", ""),
                   1 if f.get("accepting") else 0, u["id"]))
        self._user = store.session(self.cookie_token())
        self.settings(msg="Saved.")

    def roles_refresh(self, f):
        u = self.need_user(f)
        if not u:
            return
        if not u["careers_url"]:
            return self.settings(err="Add your careers page URL first.")
        ats, token = fetch_jobs.detect(u["careers_url"])
        if not ats:
            return self.settings(err="That careers page isn't a supported job board. Look for a Greenhouse, Lever, "
                                     "Ashby, SmartRecruiters or Workable link on it and use that instead.")
        try:
            jobs = fetch_jobs.FETCHERS[ats](token)
        except Exception as ex:
            return self.settings(err=f"Couldn't load roles from {ats}: {ex}")
        store.save_roles(u["id"], jobs)
        self._user = store.session(self.cookie_token())
        self.settings(msg=f"Loaded {len(jobs)} open roles from {ats}.")

    # ---------- referrer dashboard ----------
    def dashboard(self):
        u = self.need_user()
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
        rows = store.q(sql + " ORDER BY (status = 'new') DESC, COALESCE(fit_score, -1) DESC, created_at DESC", args)
        counts = {s: 0 for s in STATUSES}
        for c in store.q("SELECT status, COUNT(*) n FROM requests WHERE referrer_id = ? GROUP BY status", (u["id"],)):
            counts[c["status"]] = c["n"]
        pending = any(r["fit_state"] == "pending" for r in rows)

        def chip(key, val, label):
            active = " active" if qy.get(key) == val else ""
            other = {k: v for k, v in qy.items() if k != key}
            if not active:
                other[key] = val
            return f'<a class="chip{active}" href="/dashboard?{urllib.parse.urlencode(other)}">{e(label)}</a>'

        filters = "".join(chip("status", s, f"{s.title()} ({counts[s]})") for s in STATUSES) + \
            '<span class="sep"></span>' + "".join(chip("verdict", v, l) for v, l in VERDICTS.items())
        items = []
        for r in rows:
            fit = json.loads(r["fit_json"]) if r["fit_json"] else {}
            role = (fit.get("role") or {}).get("title") or ("Job link" if r["job_url"] else "No role")
            badge = ('<span class="badge pending">Checking…</span>' if r["fit_state"] == "pending" else
                     f'<span class="badge {e(r["verdict"])}">{e(VERDICTS.get(r["verdict"], r["verdict"]))} · {e(r["fit_score"])}</span>')
            items.append(
                f'<a class="req" href="/dashboard/r/{r["id"]}"><div><b>{e(r["name"])}</b>'
                f'<span class="muted">{e(r["current_title"])}{" · " + e(r["current_company"]) if r["current_company"] else ""}</span>'
                f'<span>→ {e(role)}</span></div><div class="right">{badge}<span class="status {e(r["status"])}">{e(r["status"])}</span>'
                f'<span class="muted small">{ago(r["created_at"])}</span></div></a>')
        share = f'http://{e(self.headers.get("Host", "localhost"))}/@{e(u["handle"])}'
        empty = (f'<div class="empty"><p>No requests{" match these filters" if qy else " yet"}.</p>'
                 f'<p>Share your page: <code>{share}</code></p></div>')
        body = f"""<section><div class="row"><h1>Referral requests</h1><span class="muted">Your page: <a href="/@{e(u["handle"])}">{share}</a></span></div>
<div class="filters">{filters}{' <a class="chip" href="/dashboard">Clear</a>' if qy else ''}</div>
<div class="list">{"".join(items) or empty}</div></section>"""
        self.send(page("Requests", body, u, refresh=5 if pending else None))

    def request_detail(self, rid, resume=False):
        u = self.need_user()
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

        if r["fit_state"] == "pending":
            fit_html = '<p class="badge pending">Checking fit… this page refreshes itself.</p>'
        else:
            alts = "".join(f'<li><b>{e(a["title"])}</b> · {e(a["fit"])} — {e(a["reason"])}</li>' for a in fit.get("alternatives", []))
            engine = ("Checked by Claude." if r["fit_engine"] == "claude" else
                      "Basic keyword match (Claude isn't connected; see README to turn it on).")
            role_line = (f'<a href="{e(safe_url(role["url"]))}" target="_blank" rel="noopener">{e(role["title"])}</a> · {e(role["team"])} · {e(role["location"])}'
                         if role else f'<span class="error">{e(fit.get("role_note"))}</span>')
            fit_html = f"""<div class="fit"><span class="badge {e(r["verdict"])} big">{e(VERDICTS.get(r["verdict"], ""))} · {e(r["fit_score"])}/100</span>
<p>{e(fit.get("summary"))}</p><p><b>Role:</b> {role_line}</p>
<div class="cols"><div><h4>Strengths</h4>{ul(fit.get("strengths"))}</div><div><h4>Gaps</h4>{ul(fit.get("gaps"))}</div>
<div><h4>Missing</h4>{ul(fit.get("missing_info"))}</div></div>
{f"<h4>Better-fitting roles</h4><ul>{alts}</ul>" if alts else ""}<p class="muted small">{engine}</p></div>"""
        facts = [("Email", f'<a href="mailto:{e(r["email"])}">{e(r["email"])}</a>'),
                 ("LinkedIn", f'<a href="{e(safe_url(r["linkedin_url"]))}" target="_blank" rel="noopener">profile</a>' if safe_url(r["linkedin_url"]) else ""),
                 ("Current", e(" · ".join(x for x in (r["current_title"], r["current_company"]) if x))),
                 ("Experience", e(r["years_exp"])), ("Location", e(r["location"])), ("Work authorization", e(r["work_auth"])),
                 ("Expected pay", e(r["expected_pay"])), ("Notice period", e(r["notice_period"])),
                 ("Job link", f'<a href="{e(safe_url(r["job_url"]))}" target="_blank" rel="noopener">{e(r["job_url"])}</a>' if safe_url(r["job_url"]) else ""),
                 ("Resume", f'<a href="/dashboard/r/{rid}/resume">{e(r["resume_name"] or "resume.pdf")}</a>' if r["resume_file"] else "")]
        dl = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts if v)
        opts = "".join(f'<option{" selected" if s == r["status"] else ""}>{s}</option>' for s in STATUSES)
        body = f"""<p><a href="/dashboard">← All requests</a></p>
<section class="card"><div class="row"><h1>{e(r["name"])}</h1><span class="muted">{ago(r["created_at"])}</span></div>{fit_html}</section>
<section class="card"><h2>Application</h2><dl>{dl}</dl>
<h4>Cover letter</h4><div class="letter">{e(r["cover_letter"]) or '<span class="muted">None</span>'}</div></section>
<section class="card"><h2>Your decision</h2><form method="post" action="/dashboard/r/{rid}/status" class="grid">{csrf}
<label>Status<select name="status">{opts}</select></label>{field("Private note", "note", r["note"], "textarea")}
<button class="btn">Save</button></form>
<form method="post" action="/dashboard/r/{rid}/recheck" class="inline">{csrf}<button class="link">Run the fit check again</button></form>
<p class="muted small">Referly never contacts the candidate. Reply by email, and submit the referral in your company's own system.</p></section>"""
        self.send(page(r["name"], body, u, refresh=4 if r["fit_state"] == "pending" else None))

    def request_action(self, rid, action, f):
        u = self.need_user(f)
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
    print(f"Referly running at http://{a.host}:{a.port}  (data: {store.data_dir()})")
    print("Fit checks use Claude" if fitcheck._claude_available() else
          "Fit checks use the basic keyword match. For Claude: pip install anthropic, then `ant auth login` or set ANTHROPIC_API_KEY.")
    ThreadingHTTPServer((a.host, a.port), App).serve_forever()


if __name__ == "__main__":
    main()
