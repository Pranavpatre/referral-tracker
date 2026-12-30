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
import datetime
import hashlib
import hmac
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
import careers  # noqa: E402
import photos
import mailer  # noqa: E402
import secretbox  # noqa: E402
import store  # noqa: E402
import titles  # noqa: E402

# Public deployment settings (all optional for local use; see README, "Deploying").
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")  # e.g. https://refsort.app
SECURE = PUBLIC_URL.startswith("https://")  # cookies only over HTTPS, plus HSTS
TRUST_PROXY = os.environ.get("TRUST_PROXY") == "1"
ADMIN_EMAILS = {x.strip().lower() for x in os.environ.get("ADMIN_EMAILS", "").split(",") if x.strip()}  # who sees /admin  # behind Caddy/Fly: read the client IP from X-Forwarded-For

MAX_UPLOAD = 5 * 1024 * 1024
MAX_EXPORT = 200 * 1024 * 1024  # LinkedIn export zip
SOURCES = {"linkedin": "LinkedIn", "gmail": "Gmail"}
WORK_MODES = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "Onsite"}
# Offered in the city box; anyone can still type another city.
INDIA_CITIES = functions.INDIA_CITIES


def work_modes(text):
    """The ways someone is happy to work, from "remote,hybrid" as it's stored."""
    picked = (text or "").split(",")
    return [k for k in WORK_MODES if k in picked]


def goes_in(modes):
    """Any day at an office, so the city matters."""
    return "hybrid" in modes or "onsite" in modes


def seek_where(u):
    """How a candidate's preference reads on an ask: "Remote", "Remote or Hybrid · Pune"."""
    modes = work_modes(u["work_mode"])
    city = u["seek_location"] or ""
    return " · ".join(x for x in (" or ".join(WORK_MODES[m] for m in modes), city if goes_in(modes) else "") if x) or city
STATUSES = ["new", "reviewing", "waiting", "referred", "declined"]
REFERRER_STATUS = {"new": "New", "reviewing": "Reviewing", "waiting": "Waiting on candidate",
                   "referred": "Referred", "declined": "Declined", "expired": "Expired"}
CANDIDATE_STATUS = {"new": "Sent", "reviewing": "In review", "waiting": "Needs more from you",
                    "referred": "Referred", "declined": "Not referred", "expired": "Expired"}
VERDICTS = {"strong": "Strong fit", "possible": "Possible fit", "needs_info": "Needs info", "no_match": "No match"}
# The referrer's requests, in the order they move through them.
STAGES = {"review": ("To review", ("new", "reviewing")), "waiting": ("Waiting", ("waiting",)),
          "referred": ("Referred", ("referred",)), "declined": ("Declined", ("declined",)), "expired": ("Expired", ("expired",))}
STAGE_EMPTY = {"review": "You're all caught up. Nothing to review.", "waiting": "You're not waiting on anyone.",
               "referred": "You haven't referred anyone yet.", "declined": "You haven't declined anyone.",
               "expired": "Nothing has expired. Asks close when their role leaves your careers page, or after a month with no answer."}
LIST_SHOW = 10  # requests the plain list shows before "Show more"
THREAD_SHOW = 12  # messages shown inside one person's card; their page has all of them
GROUP_SHOW = 5  # rows a group shows before "Show more"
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
    for name, ctype in [("favicon.svg", "image/svg+xml"), ("favicon.ico", "image/x-icon"), ("favicon-96.png", "image/png"),
                        ("favicon-180.png", "image/png"), ("bell.js", "text/javascript; charset=utf-8"), ("party.js", "text/javascript; charset=utf-8"), ("primary.svg", "image/svg+xml"), ("reversed.svg", "image/svg+xml"),
                        ("akt-400.woff2", "font/woff2"), ("akt-500.woff2", "font/woff2"), ("akt-700.woff2", "font/woff2"),
                        ("symbol.svg", "image/svg+xml"), ("pile.jpg", "image/jpeg"),
                        ("jakarta-600.woff2", "font/woff2"), ("inter-400.woff2", "font/woff2"), ("inter-500.woff2", "font/woff2"), ("inter-600.woff2", "font/woff2"), ("plex-500.woff2", "font/woff2"),
                        ("hero.mp4", "video/mp4"), ("hero-poster.webp", "image/webp"), ("og.png", "image/png"), ("home.js", "text/javascript; charset=utf-8"),
                        ("kit.js", "text/javascript; charset=utf-8"), ("careers.js", "text/javascript; charset=utf-8"), ("profile.js", "text/javascript; charset=utf-8"), ("track.js", "text/javascript; charset=utf-8"),
                        ("heat.js", "text/javascript; charset=utf-8"), ("wait.js", "text/javascript; charset=utf-8")]
}


# Browsers keep a tab icon for a long time, so its address changes whenever the drawing does.
_V = hashlib.sha256(ASSETS["favicon.svg"][0]).hexdigest()[:8]
ICON_LINKS = (f'<link rel="icon" type="image/svg+xml" href="/favicon.svg?v={_V}"><link rel="icon" type="image/png" sizes="96x96" href="/assets/favicon-96.png?v={_V}">'
              f'<link rel="apple-touch-icon" href="/assets/favicon-180.png?v={_V}">')

_HV = hashlib.sha256(ASSETS["hero.mp4"][0]).hexdigest()[:8]  # a new video gets a new address, so nobody keeps the old one

CONTACT = os.environ.get("CONTACT_EMAIL", "")
FOOTER = ('<a href="/privacy">Privacy</a> · <a href="/terms">Terms</a>'
          + (' · <a href="/contact">Contact</a>' if CONTACT else ""))


def person_key(r):
    """The same for every request from one person: their LinkedIn profile, else their account, else their email."""
    li = re.sub(r"^https?://([\w-]+\.)*linkedin\.com", "", imports.norm_li(r["linkedin_url"]).lower())
    return li or (f'c{r["candidate_id"]}' if r["candidate_id"] else "") or (r["email"] or "").strip().lower() or f'r{r["id"]}'


def people_in(rows):
    return len({person_key(r) for r in rows})


def thread_of(rows):
    """[(date, text)] of everything these imported requests say, oldest first."""
    said = list(dict.fromkeys(m for r in rows for m in imports.split_messages(r["cover_letter"])))
    when = lambda d: datetime.datetime.strptime(d, "%d %b %Y") if d else datetime.datetime.min
    try:
        return sorted(said, key=lambda m: when(m[0]))
    except ValueError:
        return said


def fit_count(referrer_id):
    """How many of the people who asked this referrer fit a role, decided or not."""
    return people_in(store.q("SELECT id, linkedin_url, candidate_id, email FROM requests WHERE referrer_id = ? AND fit_state = 'done' "
                             "AND verdict IN ('strong', 'possible')", (referrer_id,)))


SITE_DESC = ("Ask for a job referral on the referrer's own RefSort page, not in their LinkedIn DMs. Referrers see every ask "
             "checked against their company's open roles, best fit first.")


def chat_unread(u):
    n = store.q("SELECT COALESCE(SUM(CASE WHEN referrer_id = ? THEN referrer_unread ELSE candidate_unread END), 0) n "
                "FROM conversations WHERE referrer_id = ? OR candidate_id = ?", (u["id"], u["id"], u["id"]), one=True)
    return n["n"] if n else 0


# Pages that belong to one side. Messages and Account serve both, so they keep whichever side was open last.
SIDE_OF = {"/referrals": "refer", "/referrals?tab=posts": "refer", "/find": "seek", "/broadcasts": "seek", "/referrals?tab=sent": "seek"}


def side_of(u):
    """The side a signed-in person is on: the one they last opened, or the one they signed up for."""
    refer = bool(u["gives_referrals"])
    return (u["side"] or "refer") if refer else "seek"


ICONS = {name: f'<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" '
               f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{d}</svg>' for name, d in {
    "inbox": '<path d="M4 13l2.5-8h11L20 13v6H4z"/><path d="M4 13h5l1.2 2.5h3.6L15 13h5"/>',
    "page": '<rect x="4" y="4" width="16" height="16" rx="2.5"/><path d="M8 9h8M8 12.5h8M8 16h4"/>',
    "horn": '<path d="M4 10v4h3.5L17 18.5v-13L7.5 10z"/><path d="M8 14.5l1.2 5h2.6l-1.2-4M20 10v4"/>',
    "chat": '<path d="M4 5h16v11H11l-4.5 3.5V16H4z"/>',
    "person": '<circle cx="12" cy="8.5" r="3.7"/><path d="M4.8 20c.8-3.8 3.6-5.6 7.2-5.6s6.4 1.8 7.2 5.6"/>',
    "search": '<circle cx="11" cy="11" r="6.3"/><path d="M15.7 15.7L20 20"/>',
    "case": '<rect x="3.5" y="7.5" width="17" height="12" rx="2"/><path d="M9 7.5V5h6v2.5M3.5 12.5h17"/>',
    "sent": '<path d="M20.5 3.5L10 14M20.5 3.5L14 20.5 10 14 3.5 10z"/>',
    "bell": '<path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z"/><path d="M10 21h4"/>',
    "chart": '<path d="M5 20V11M12 20V4M19 20v-6"/>'}.items()}


# What the bell and the emails say: (bell line, email subject, email text). {who} is the other person.
NOTICES = {
    "asked": ("asked you for a referral", "", ""),
    "reminded": ("sent a reminder about their request", "", ""),
    "reviewing": ("is looking at your request", "{who} is looking at your referral request",
                  "{who} is looking at your request for {role} at {company}. There's nothing you need to do."),
    "waiting": ("needs more from you", "{who} needs more from you",
                "{who} needs more from you before deciding on your request for {role} at {company}. They may have written to you on RefSort "
                "or by email. If not, send them a message and ask what would help."),
    "referred": ("referred you", "", ""),
    "declined": ("can't refer you this time", "Your referral request to {who}",
                 "{who} can't refer you for {role} at {company} this time. Your other requests are here:\n{base}/referrals?tab=sent"),
    "expired_role": ("no longer has that role open, so your request closed", "Your referral request to {who} has closed",
                     "{role} at {company} is no longer on their careers page, so your request to {who} has closed. It no longer counts "
                     "against your open requests, and you can ask for another role on their page:\n{base}/@{handle}"),
    "expired_age": ("didn't answer within a month, so your request closed", "Your referral request to {who} has closed",
                    "{who} didn't answer your request for {role} at {company} within a month, so it has closed. It no longer counts "
                    "against your open requests. Your other requests are here:\n{base}/referrals?tab=sent"),
}
EXPIRE_DAYS = 30  # an ask sent from a referrer's page closes after this long with no answer
REFERRER_KINDS = ("asked", "reminded")  # notices for the referrer; the rest go to the job seeker
REMIND_MAX = 2            # reminders a job seeker can send about one request
REMIND_GAP = 3 * 86400    # wait this long after asking, and after a reminder, before the next
DRIP_AGE = 3 * 86400      # a strong fit waiting this long goes in a reminder email to the referrer
DRIP_GAP = 4 * 86400      # at most one such email to a referrer in this time
DRIP_MAX = 2              # each request is in at most this many
UNSUB_WHAT = {"asks": ("notify_asks", "new referral requests and reminders"),
              "updates": ("notify_updates", "updates on the referral requests you sent")}


def mask_email(addr):
    name, _, domain = (addr or "").partition("@")
    return (name[:2] + "•••" if len(name) > 2 else name[:1] + "•••") + "@" + domain


def unsub_url(user_id, what, base=""):
    return f"{base or PUBLIC_URL or 'http://127.0.0.1:8787'}/unsubscribe?u={user_id}&w={what}&t={store.sign('unsub', user_id, what)}"


UNDO_WINDOW = 600  # seconds before a status email goes out, so a wrong click can be put right first


def notice(user_id, request_id, kind, emailed=False):
    now = time.time()
    store.run("INSERT INTO notices (user_id, request_id, kind, created_at, emailed_at) VALUES (?,?,?,?,?)",
              (user_id, request_id, kind, now, now if emailed else None))


def status_changed(r, status):
    """Tell the candidate their request moved. r is the request as it was before the change."""
    if not r["candidate_id"] or r["status"] == status:
        return
    # changed again before the email went out: the earlier change never happened, as far as they're concerned
    store.run("DELETE FROM notices WHERE user_id = ? AND request_id = ? AND emailed_at IS NULL", (r["candidate_id"], r["id"]))
    if status in NOTICES:
        notice(r["candidate_id"], r["id"], status, emailed=status == "referred")  # mark_referred sends that one at once


def expire_requests(referrer_id=None, now=None, titles=None):
    """Close open asks sent from a referrer's page: ones whose role is gone from the roles last loaded (only for referrer_id,
    right after a reload; titles: its roles' titles before the reload), and ones with no answer in EXPIRE_DAYS. The job seeker hears why. Imported asks are left alone."""
    now = now or time.time()
    gone = store.q("""SELECT q.*, o.title FROM requests q LEFT JOIN roles o ON o.referrer_id = q.referrer_id AND o.id = q.role_id
                      WHERE q.referrer_id = ? AND q.source = 'page' AND q.status IN ('new','reviewing','waiting') AND q.role_id != ''
                      AND o.id IS NULL AND EXISTS (SELECT 1 FROM roles WHERE referrer_id = q.referrer_id)""",
                   (referrer_id,)) if referrer_id else []
    old = store.q("SELECT * FROM requests WHERE source = 'page' AND status IN ('new','reviewing','waiting') AND created_at < ?",
                  (now - EXPIRE_DAYS * 86400,))
    done = set()
    for why, rows in (("role", gone), ("age", old)):
        for q in rows:
            if q["id"] in done:
                continue
            done.add(q["id"])
            now_role = store.q("SELECT title FROM roles WHERE referrer_id = ? AND id = ?", (q["referrer_id"], q["role_id"]), one=True)
            title = q["role_title"] or (now_role["title"] if now_role else (titles or {}).get(q["role_id"], ""))
            store.run("UPDATE requests SET status = 'expired', expired_why = ?, role_title = ? WHERE id = ? AND status IN ('new','reviewing','waiting')",
                      (why, title or "", q["id"]))
            if q["candidate_id"]:
                notice(q["candidate_id"], q["id"], "expired_" + why)
    return len(done)


RELOAD_EVERY = 86400  # each referrer's roles are re-read from their job board this often
RELOAD_BATCH = 5      # referrers per pass of the once-a-minute loop, so a restart doesn't hit every board at once


def daily_role_reload(now=None):
    """Re-read open roles from each referrer's job board once a day, then close asks whose role is gone. Only job boards
    (Greenhouse, Lever and the rest, directly or found on the careers page): a page RefSort reads with Firecrawl costs credits,
    so those referrers reload by hand. A failed or empty read changes nothing."""
    now = now or time.time()
    due = store.q("""SELECT id, careers_url FROM users WHERE gives_referrals = 1 AND careers_url != ''
                     AND COALESCE(roles_checked_at, 0) < ? AND COALESCE(roles_fetched_at, 0) < ?
                     AND (roles_fetched_at IS NOT NULL OR EXISTS (SELECT 1 FROM roles WHERE referrer_id = users.id)) ORDER BY COALESCE(roles_checked_at, 0) LIMIT ?""",
                  (now - RELOAD_EVERY, now - RELOAD_EVERY, RELOAD_BATCH))
    done = 0
    for u in due:
        store.run("UPDATE users SET roles_checked_at = ? WHERE id = ?", (now, u["id"]))
        try:
            ats, token = fetch_jobs.detect(u["careers_url"])
            if not ats:
                ats, token = careers.board_in_page(u["careers_url"]) or (None, None)
            if not ats or not (re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", token or "") and token.strip(".")):
                continue
            jobs = fetch_jobs.FETCHERS[ats](token)
        except Exception as ex:
            sys.stderr.write(f"roles reload {u['id']} failed: {ex}\n")
            continue
        if not jobs:
            continue
        before = {r["id"]: r["title"] for r in store.roles(u["id"])}
        store.save_roles(u["id"], jobs)
        expire_requests(u["id"], titles=before, now=now)
        if {j["id"] for j in jobs} - set(before):
            fitcheck.refresh(u["id"])
        done += 1
    return done


def send_status_emails(now=None):
    """Email candidates about changes that have stood for UNDO_WINDOW."""
    now = now or time.time()
    rows = store.q("""SELECT n.id, n.kind, n.user_id, c.email, c.name, c.notify_updates, f.name who, f.company, f.handle,
                      COALESCE(o.title, NULLIF(q.role_title, '')) role
                      FROM notices n JOIN requests q ON q.id = n.request_id JOIN users c ON c.id = n.user_id
                      JOIN users f ON f.id = q.referrer_id LEFT JOIN roles o ON o.referrer_id = q.referrer_id AND o.id = q.role_id AND q.role_id != ''
                      WHERE n.emailed_at IS NULL AND n.created_at <= ?""", (now - UNDO_WINDOW,))
    base = PUBLIC_URL or "http://127.0.0.1:8787"
    for r in rows:
        store.run("UPDATE notices SET emailed_at = ? WHERE id = ?", (now, r["id"]))
        if not r["notify_updates"]:
            continue
        _, subject, text = NOTICES[r["kind"]]
        say = {"who": r["who"], "role": r["role"] or "a role", "company": r["company"] or "their company", "base": base,
               "handle": r["handle"] or ""}
        mailer.send(r["email"], subject.format(**say),
                    f"Hi {first_name(r['name'])},\n\n{text.format(**say)}\n\nSee all your requests: {base}/referrals?tab=sent\n\n"
                    f"Unsubscribe: {unsub_url(r['user_id'], 'updates', base)}\n")
    return len(rows)


def bell(user):
    rows = store.q("""SELECT n.kind, n.created_at, n.seen_at, q.id rid, q.name asker, f.name referrer, f.company,
                      COALESCE(o.title, NULLIF(q.role_title, '')) role
                      FROM notices n JOIN requests q ON q.id = n.request_id JOIN users f ON f.id = q.referrer_id
                      LEFT JOIN roles o ON o.referrer_id = q.referrer_id AND o.id = q.role_id AND q.role_id != ''
                      WHERE n.user_id = ? ORDER BY n.created_at DESC, n.id DESC LIMIT 20""", (user["id"],))
    new = store.q("SELECT COUNT(*) n FROM notices n JOIN requests q ON q.id = n.request_id WHERE n.user_id = ? AND n.seen_at IS NULL",
                  (user["id"],), one=True)["n"]
    items = "".join(
        f'<li{"" if r["seen_at"] else " class=new"}><a href="{f"/dashboard/r/{r["rid"]}" if r["kind"] in REFERRER_KINDS else "/referrals?tab=sent"}">'
        f'<span><b>{e(r["asker"] if r["kind"] in REFERRER_KINDS else r["referrer"])}</b> {NOTICES[r["kind"]][0]}</span>'
        f'<small>{e(" · ".join(x for x in (r["role"], "" if r["kind"] in REFERRER_KINDS else r["company"], ago(r["created_at"])) if x))}</small></a></li>'
        for r in rows)
    empty = ("New requests show up here." if side_of(user) == "refer" else "When a referrer acts on your request, it shows up here.")
    csrf = e(user["csrf"])
    return (f'<details class="bell" data-csrf="{csrf}"><summary aria-label="Notifications{f", {new} new" if new else ""}">{ICONS["bell"]}'
            f'{f"<i>{new if new < 100 else "99+"}</i>" if new else ""}</summary><div class="bell-list"><h2>Notifications</h2>'
            f'{f"<ul>{items}</ul>" if items else f"<p>Nothing yet. {empty}</p>"}'
            + (f'<noscript><form method="post" action="/notifications/seen"><input type="hidden" name="csrf" value="{csrf}">'
               f'<button class="link">Mark all as read</button></form></noscript>' if new else "")
            + '</div></details><script src="/assets/bell.js" defer></script>')


def shell(user, body, here, side=""):
    """The menu around a signed-in page: down the side, or along the bottom on phones. It shows one side at a time;
    people change sides under Account."""
    side = side or SIDE_OF.get(here)
    if side and side != user["side"] and (side == "seek" or user["gives_referrals"]):
        store.run("UPDATE users SET side = ? WHERE id = ?", (side, user["id"]))
    side = side or side_of(user)
    count = lambda sql: store.q("SELECT COUNT(*) n FROM requests WHERE " + sql, (user["id"],), one=True)["n"]
    if side == "refer" and not user["gives_referrals"]:  # still making the page
        links = [("/profile?as=referrer", "Set up my page", "page", 0)]
    elif side == "refer":
        links = [("/referrals", "Requests", "inbox", people_in(store.q(
                     "SELECT id, linkedin_url, candidate_id, email FROM requests WHERE referrer_id = ? AND status = 'new'", (user["id"],)))),
                 ("/referrals?tab=posts", "Broadcast role", "horn", 0)]
    else:
        links = [("/referrals?tab=sent", "My requests", "sent", count("candidate_id = ? AND status = 'waiting'"))]
    links += [("/referrals?tab=messages", "Messages", "chat", chat_unread(user)), ("/account", "Account", "person", 0)]
    if is_admin(user):
        links.append(("/admin", "Admin", "chart", 0))
    nav = "".join(f'<a href="{href}"{" class=here aria-current=page" if href == here else ""}>{ICONS[icon]}<span>{text}{f" <i>{n}</i>" if n else ""}</span></a>'
                  for href, text, icon, n in links)
    at = " at ".join(x for x in (user["title"], user["company"]) if x) if user["gives_referrals"] else user["title"] or user["seeking"] or ""
    return f"""<header class="sidebar"><a class="logo" href="/"><img src="/assets/reversed.svg" alt="RefSort"></a><nav aria-label="Main">{nav}</nav>
<a class="me" href="/account">{avatar(user["name"], user["photo_file"], user["li_name"])}<span><b>{e(user["name"])}</b><small>{e(at)}</small></span></a></header>
<div class="stage"><div class="topbar">{bell(user)}</div><main>{body}</main></div>"""


def page(title, body, user=None, refresh=None, here="", bar=True, desc=None, index=False, side="", hide=False):
    """index=True: a public page search engines may list, with a description and canonical link. Others are noindex.
    hide=True: keeps the link preview but asks search engines not to list it (a private referral page)."""
    if user:  # still setting up: no menu to wander into, only a way out
        nav = (f'<form method="post" action="/logout" class="inline"><input type="hidden" name="csrf" value="{e(user["csrf"])}">'
               '<button class="link">Log out</button></form>')
    else:
        nav = '<a href="/login">Log in</a><a class="btn small" href="/signup">Sign up</a>'
        if 'id="join"' in body:  # a referrer's page: stay with this referrer
            nav = f'<a href="/login?next={urllib.parse.quote(here)}">Log in</a><a class="btn small" href="#join">Sign up</a>'
        if here == "/":
            nav = ('<span class="hp-links"><a href="#how">How it works</a><a href="#referrers">For referrers</a><a href="#seekers">For job seekers</a>'
                   '<a href="#faq">FAQ</a></span><a href="/login">Log in</a><a class="btn small" href="/signup?next=/dashboard">Make my free page</a>')
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    d = e(desc or SITE_DESC)
    meta += f'<meta name="description" content="{d}">'
    if index and not user:
        url = PUBLIC_URL + (here or "/")
        meta += (f'<link rel="canonical" href="{e(url)}"><meta property="og:type" content="website">'
                 f'<meta property="og:site_name" content="RefSort"><meta property="og:title" content="{e(title)}">'
                 f'<meta property="og:description" content="{d}"><meta property="og:url" content="{e(url)}">'
                 + (f'<meta property="og:image" content="{e(PUBLIC_URL)}/assets/og.png?v={_HV}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">'
                    '<meta name="twitter:card" content="summary_large_image">' if here == "/" else '<meta name="twitter:card" content="summary">'))
    if hide or not index:
        meta += '<meta name="robots" content="noindex">'
    if bar and user and not user["email_verified"]:
        nav_note = (f'<div class="verify-bar">Confirm your email: we sent a link to <b>{e(user["email"])}</b>. '
                    f'Until then you can\'t send requests, and your page stays hidden. '
                    f'<form method="post" action="/verify/resend" class="inline"><input type="hidden" name="csrf" value="{e(user["csrf"])}">'
                    f'<button class="link">Send it again</button></form></div>')
        body = nav_note + body
    mark = '<img class="mark" src="/assets/symbol.svg" alt="">' if 'class="homepage' in body else ""  # the R above the name
    inner = shell(user, body, here, side) if user and user["profile_done"] else f"""<header class="top{" signed" if user else ""}"><a class="logo" href="/">{mark}<img src="/assets/primary.svg" alt="RefSort"></a><nav>{nav}</nav></header>
<main>{body}</main>""" + (f"""
<footer><div class="in"><span class="sign"><img src="/assets/reversed.svg" alt="RefSort">© {time.gmtime().tm_year} RefSort</span><span>{FOOTER}</span></div></footer>""" if here == "/" else "")
    theme = f' data-theme="{e(user["theme"])}"' if user and user["profile_done"] and user["theme"] in ("dark", "auto") else ""
    return f"""<!doctype html><html lang="en"{theme}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{meta}
<title>{e(title)} · RefSort</title>{ICON_LINKS}<style>{CSS}</style></head><body{" class=app" if user and user["profile_done"] else ""}>
{inner}
<script src="/assets/track.js" defer></script></body></html>"""


# Screens for usage counts: one name per kind of page, so /@ann and /@bob both count as /@:handle.
SCREENS = {"/", "/refer", "/get-referred", "/signup", "/login", "/check-email", "/verify", "/verify-work", "/forgot", "/reset",
           "/profile", "/start", "/me/requests", "/dashboard", "/dashboard/reply-kit", "/privacy", "/terms",
           "/referrals", "/account", "/emails", "/contact"}
BOT_RE = re.compile(r"bot|crawl|spider|slurp|preview|curl|wget|python|headless|facebookexternalhit|monitor|fly-", re.I)


def screen_of(path):
    """(screen, handle) for a page path, or (None, "") for anything not counted."""
    if path in SCREENS:
        return path, ""
    if re.match(r"^/dashboard/r/\d+$", path):
        return "/dashboard/r/:id", ""
    m = re.match(r"^/@([a-z0-9-]+)(/ask|/thanks)?$", path)
    if m:
        return "/@:handle" + (m.group(2) or ""), m.group(1)
    return None, ""


def is_admin(u):
    return bool(u and u["email_verified"] and u["email"].lower() in ADMIN_EMAILS)


PRIVATE_PATHS = ("/account", "/profile", "/start", "/referrals", "/dashboard", "/messages", "/me/", "/admin", "/find", "/emails", "/import",
                 "/gmail", "/login", "/signup", "/forgot", "/reset", "/verify", "/check-email", "/auth", "/unsubscribe")


def robots_txt(base):
    return ("User-agent: *\n" + "".join(f"Disallow: {p}\n" for p in PRIVATE_PATHS)
            + "Disallow: /@*/ask\nDisallow: /@*/thanks\n" + f"\nSitemap: {base}/sitemap.xml\n")


def sitemap_xml(base):
    """The homepage, the legal pages, and every referrer page that is taking requests and has a confirmed work email."""
    pages = [("/", None), ("/privacy", None), ("/terms", None)]
    for u in store.q("SELECT handle, work_verified, work_email FROM users WHERE gives_referrals = 1 AND email_verified = 1 "
                     "AND accepting = 1 AND handle != '' AND who_asks = 'open' ORDER BY id"):
        if works_there(u):  # a page nobody has checked stays out of search
            pages.append((f"/@{u['handle']}", None))
    items = "".join(f"<url><loc>{e(base + p)}</loc>"
                    + (f"<lastmod>{time.strftime('%Y-%m-%d', time.gmtime(ts))}</lastmod>" if ts else "") + "</url>"
                    for p, ts in pages)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + items + "</urlset>\n")


# For a referrer whose page has no roles: doing nothing is fine.
NO_ROLES_OK = "You don't have to do anything: people can still ask you for a specific job, with its link or description."


def works_there(u):
    """A confirmed work email that isn't a personal address: RefSort's only check that someone works where they say."""
    return bool(u["work_verified"] and u["work_email"] and not store.personal_email(u["work_email"]))


def unverified_note(r):
    """What candidates see on a page whose owner hasn't confirmed a work email."""
    if works_there(r):
        return ""
    co, who = e(r["company"] or "the company"), e(first_name(r["name"]) or "this person")
    if verified(r):  # LinkedIn confirms the name, never the employer
        return (f'<p class="notice unverified"><b>Name confirmed with LinkedIn.</b> RefSort hasn\'t confirmed {who} works at {co} yet. '
                'Share your resume only if you\'re comfortable.</p>')
    return (f'<p class="notice unverified"><b>Not yet verified.</b> RefSort hasn\'t confirmed {who} '
            f'works at {co}. Share your resume only if you\'re comfortable.</p>')


def an(ats):
    return ("an " if ats[0] in "aeiou" else "a ") + ats.title()


def job_link_ok(u, url):
    """A posted role's link must be a real job post: on a job board, LinkedIn Jobs, or the referrer's company's own site
    (the domain of their work email or careers page). Anything else, like example.com, isn't shown as a role."""
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    if not host:
        return False
    if fetch_jobs.detect(url)[0] or host.endswith("myworkdayjobs.com"):
        return True
    if store.base_domain(host) == "linkedin.com" and p.path.startswith("/jobs/"):
        return True
    if not works_there(u):  # no confirmed work email: nothing says which company site is theirs
        return False
    own = {store.base_domain(d) for d in (store.email_domain(u["work_email"]), urllib.parse.urlparse(u["careers_url"] or "").hostname or "") if d}
    return store.base_domain(host) in own


def posted_open(r):
    """Roles a referrer added themselves that are still up. Ones whose link isn't a real job post stay hidden."""
    rows = store.q("SELECT * FROM broadcasts WHERE user_id = ? AND closed = 0 AND created_at > ? ORDER BY created_at DESC",
                   (r["id"], time.time() - 60 * 86400))
    return [b for b in rows if job_link_ok(r, b["job_url"])]


FOUND_ON = {"company": "Company careers page", "linkedin": "LinkedIn", "board": "Job board (Indeed, Naukri, Glassdoor...)",
            "person": "Someone sent it to me", "other": "Somewhere else"}
FOUND_SHORT = {**FOUND_ON, "board": "Job board"}


LI_GATE = ("Before you can ask for a referral, you'll confirm your LinkedIn. It proves you're a real person, and your name needs to match. "
           "It takes a minute, and you can do it now or later.")


def FIT_HOW():
    """How a request is checked, in the words a referrer reads above their list: true to whether the AI check is on."""
    if fitcheck._claude_available():
        return ("Fit is assessed by AI (Claude) from the resume and the job post, not name, photo or LinkedIn. You make the final call.")
    return ("Fit is checked automatically by matching the resume against the job post, not name, photo or LinkedIn. You make the final call.")


def _sample(kind, label, score, name, role, fits, gaps, unknown):
    li = lambda xs: "".join(f"<li>{x}</li>" for x in xs)
    return (f'<details class="card sample"><summary><span class="verdict {kind}">{label}</span><b>{name}</b> <span class="muted">· {role}</span>'
            f'<span class="score">{score}</span></summary><div class="demo-cols"><div><h4>What fits</h4><ul>{li(fits)}</ul></div>'
            f'<div><h4>What doesn\'t</h4><ul>{li(gaps)}</ul></div></div><p class="demo-next"><b>We couldn\'t tell</b> {unknown}</p>'
            '<div class="actions"><button class="btn small" disabled>I\'ve referred them</button><button class="btn ghost small" disabled>Not a fit</button></div>'
            '<p class="small muted">On a real request, "I\'ve referred them" records that you put them forward in your company\'s referral tool '
            '(RefSort doesn\'t submit it for you) and tells them. "Not a fit" closes it; they hear only that you can\'t refer them.</p></details>')


SAMPLES = ('<section class="samples"><h2>Sample requests</h2><p class="muted">This is what a real one looks like. Nothing here is a real person.</p>'
           + _sample("strong", "Strong fit", 86, "Asha N.", "Senior Backend Engineer, Payments",
                     ["6 years in backend, 3 on payment systems", "Uses Go and Postgres, both must-haves", "Already in Bengaluru, where the team is"],
                     ["No sign of leading a team, which the role prefers"], "Notice period. Ask before you refer.")
           + _sample("possible", "Possible fit", 61, "Ravi K.", "Data Analyst",
                     ["4 years of SQL and dashboards", "Has worked with product teams"],
                     ["Role asks for Python; the resume shows only Excel and SQL", "One level more junior than the role"], "Whether they can work from Pune.")
           + _sample("weak", "Not a fit yet", 32, "Jo M.", "Engineering Manager",
                     ["Strong individual engineer"], ["Has never managed people, which the role requires", "Wants remote; the role is onsite"],
                     "Nothing else: the gaps decide it.")
           + "</section>")
TAKING = {"on": "Your page is taking referral requests again.", "off": "Paused. Your page shows it isn't taking requests, and the Ask button is gone."}


def page_live(u):
    """A referrer page is public once the account email is confirmed. A confirmed work email, and a company that matches
    its domain, add a badge but never hold a page back."""
    return bool(u["email_verified"])


def google_signin():
    return bool(os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET"))


GOOGLE_LOGO = ('<svg viewBox="0 0 48 48" aria-hidden="true"><path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"/>'
               '<path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"/>'
               '<path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"/>'
               '<path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"/></svg>')
LINKEDIN_LOGO = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#0A66C2" d="M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046'
                 'c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433a2.062 2.062 0 1 1 0-4.125 2.062 2.062 0 0 1 0 4.125zM7.119 20.452H3.555V9h3.564v11.452z'
                 'M22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z"/></svg>')


def linkedin_signin():
    return bool(os.environ.get("LINKEDIN_CLIENT_ID") and os.environ.get("LINKEDIN_CLIENT_SECRET"))


def flash(msg="", err=""):
    return (f'<p class="flash ok">{e(msg)}</p>' if msg else "") + (f'<p class="flash error">{e(err)}</p>' if err else "")


def session_cookie(token, max_age=14 * 86400):
    return f"sid={token}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax" + ("; Secure" if SECURE else "")


def make_handle(linkedin_url, name, user_id, private=False):
    """Page address from the LinkedIn profile slug (else the name), made unique. private=True ends it in 6 random
    characters, so knowing someone's name isn't enough to find their page."""
    slug = (linkedin_url or "").rstrip("/").rsplit("/", 1)[-1] if "/in/" in (linkedin_url or "") else ""
    base = re.sub(r"-+", "-", re.sub(r"[^a-z0-9-]", "", unicodedata.normalize("NFKD", urllib.parse.unquote(slug or name or "")).encode("ascii", "ignore").decode().lower().replace(" ", "-")))
    base = base.strip("-")[:26].strip("-") or "me"
    base = base if len(base) >= 2 else base + "-page"
    rand = lambda: base + "-" + "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
    h, n = rand() if private else base, 2
    while store.q("SELECT 1 FROM users WHERE handle = ? AND id != ?", (h, user_id), one=True):
        h, n = rand() if private else f"{base}-{n}", n + 1
    return h


OPEN_STATUSES = ("new", "reviewing", "waiting")
OPEN_DAYS = 14      # an unanswered ask stops counting against the asker after this
OPEN_MAX = 3        # asks a job seeker can have open at once
OPEN_MAX_LOW = 1    # ...once 3 of their asks were declined in the last 30 days
COMPANY_MAX = 2     # referrers at one company a job seeker can have open asks with
JD_MIN = 200        # characters in a pasted job description


def verified(u):
    """Confirmed with LinkedIn: the name LinkedIn gave matches the name on RefSort. Only they can ask or message."""
    return bool(u and tick(u["name"], u["li_name"]))


def week_count(r):
    """Requests a referrer got through RefSort in the last 7 days (imports don't count)."""
    return store.q("SELECT COUNT(*) n FROM requests WHERE referrer_id = ? AND created_at > ? AND COALESCE(source, '') NOT IN ("
                   + ", ".join("?" * len(SOURCES)) + ")", (r["id"], time.time() - 7 * 86400, *SOURCES), one=True)["n"]


def week_full(r):
    return bool(r["ask_limit"]) and week_count(r) >= r["ask_limit"]


def ask_block(u, r, role_id="", job_url=""):
    """Why this job seeker can't ask this referrer now, or ''."""
    first = first_name(r["name"])
    if week_full(r):
        return f"{first} takes {r['ask_limit']} new requests a week, and this week is full. Try again in a few days."
    now = time.time()
    mine = store.q("SELECT q.*, r.company AS ref_company FROM requests q JOIN users r ON r.id = q.referrer_id WHERE q.candidate_id = ?",
                   (u["id"],))
    key = store.company_key(r["company"] or "")
    same_co = [q for q in mine if key and store.company_key(q["ref_company"] or "") == key]
    norm = lambda x: (x or "").split("?")[0].rstrip("/").lower()
    if (role_id and any(q["role_id"] == role_id for q in same_co)) or (job_url and any(norm(q["job_url"]) == norm(job_url) for q in same_co)):
        return "You've already asked for this role. See where it stands under My requests."
    open_ = [q for q in mine if q["status"] in OPEN_STATUSES and q["created_at"] > now - OPEN_DAYS * 86400]
    declined = sum(1 for q in mine if q["status"] == "declined" and q["created_at"] > now - 30 * 86400)
    cap = OPEN_MAX_LOW if declined >= 3 else OPEN_MAX
    if len(open_) >= cap:
        return (f"You have {len(open_)} open request{'s' if len(open_) != 1 else ''}, the most you can have at once"
                + (" after several were declined" if cap == OPEN_MAX_LOW else "")
                + f". One opens up when a referrer answers, or {OPEN_DAYS} days after you asked.")
    co_refs = {q["referrer_id"] for q in open_ if key and store.company_key(q["ref_company"] or "") == key}
    if r["id"] not in co_refs and len(co_refs) >= COMPANY_MAX:
        return (f"You already have open requests with {COMPANY_MAX} people at {r['company']}. "
                "Wait for one of them to answer before asking someone else there.")
    return ""


def toggle(u, back):
    on = bool(u["accepting"])
    return (f'<form method="post" action="/profile/accepting" class="toggle-form"><input type="hidden" name="csrf" value="{e(u["csrf"])}">'
            f'<input type="hidden" name="back" value="{e(back)}">'
            f'<button class="toggle{" on" if on else ""}" role="switch" aria-checked="{"true" if on else "false"}">'
            f'<span class="knob"></span>Taking referral requests <b>{"On" if on else "Off"}</b></button></form>')


def notify_toggle(u, back, what="asks"):
    """Turn emails on or off: what="asks" for a referrer's new requests, "updates" for a candidate's own requests."""
    on = bool(u["notify_" + what])
    label = "Email me about new requests and reminders" if what == "asks" else "Email me when my request moves"
    return (f'<form method="post" action="/profile/notify" class="toggle-form"><input type="hidden" name="csrf" value="{e(u["csrf"])}">'
            f'<input type="hidden" name="back" value="{e(back)}"><input type="hidden" name="what" value="{what}">'
            f'<button class="toggle{" on" if on else ""}" role="switch" aria-checked="{"true" if on else "false"}">'
            f'<span class="knob"></span>{label} <b>{"On" if on else "Off"}</b></button></form>')


def clean_tag(v):
    """A shared link's name, safe in a URL: lower case letters, digits and dashes."""
    return re.sub(r"[^a-z0-9]+", "-", (v or "").lower()).strip("-")[:40].strip("-")


def first_name(name):
    return (name or "").split()[0] if (name or "").split() else "there"


def same_name(a, b):
    """The same person's name, allowing for accents, case, word order and a middle name left out."""
    a, b = (set(re.findall(r"\w+", "".join(c for c in unicodedata.normalize("NFKD", x or "") if not unicodedata.combining(c)).lower())) for x in (a, b))
    small, big = sorted((a, b), key=len)
    return bool(small) and small <= big and (len(small) > 1 or len(big) == 1)


def tick(name, li_name):
    """The verified mark: they signed in with LinkedIn and the name it gave us is the one shown. Change the name and it goes."""
    return ('<i class="tick" role="img" aria-label="Name confirmed with LinkedIn" title="Name confirmed with LinkedIn">'
            '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.6 6.3 5 8.7l4.4-5" fill="none" stroke="currentColor" stroke-width="1.9" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg></i>') if same_name(name, li_name) else ""


def avatar(name, photo="", li_name=""):
    if photo:
        face = f'<img class="avatar" src="/photos/{e(photo)}" alt="" width="44" height="44" loading="lazy">'
    else:
        initials = "".join(w[0] for w in (name or "?").split()[:2]).upper()
        face = f'<div class="avatar">{e(initials)}</div>'
    mark = tick(name, li_name)
    return f'<div class="av">{face}{mark}</div>' if mark else face


def field(label, name, value="", kind="text", req=False, hint="", attrs=""):
    r = " required" if req else ""
    if kind == "textarea":
        inp = f'<textarea name="{name}" rows="6"{r} {attrs}>{e(value)}</textarea>'
    else:
        inp = f'<input type="{kind}" name="{name}" value="{e(value)}"{r} {attrs}>'
    h = f'<small>{e(hint)}</small>' if hint else ""
    return f'<label>{e(label)}{" *" if req else ""}{inp}{h}</label>'


# What a full profile has on each side, in the order worth filling in: (column, what to do next). The work email and the portfolio
# link aren't counted: not everyone has one.
PROFILE_PARTS = {  # (column, what to do, weight): what earns trust counts most and comes first; the photo counts least and comes last
    "candidate": [("name", "add your name", 1), ("resume", "add your resume", 3), ("linkedin", "confirm your LinkedIn (needed to ask)", 3),
                  ("seeking", "pick the role you want", 2), ("linkedin_url", "add your LinkedIn link", 1), ("title", "add your job title", 1),
                  ("years_exp", "add your years of experience", 1), ("notice_period", "add your notice period", 1), ("brief", "write a short intro", 1),
                  ("photo", "add a photo", 1)],
    "referrer": [("name", "add your name", 1), ("company", "add your company", 2), ("work", "confirm your work email, so candidates know you work there", 3),
                 ("roles", "load your company's open roles", 3), ("title", "add your job title", 1), ("careers_url", "add your careers page", 1),
                 ("linkedin_url", "add your LinkedIn link", 1), ("refer_for", "say who you can refer", 1), ("bio", "write a line about you", 1),
                 ("work_note", "say what it's like to work there", 1), ("location", "add your location", 1), ("photo", "add a photo", 1)]}


COMPANY_NEEDED = "Add the name of the company you work at. Job seekers ask you for its roles, so your page can't go up without it."


def profile_parts(u, side):
    """(percent, [(column, what to do, done)]) for one side of someone's profile."""
    def done(k):
        if k == "resume":
            return bool(u["resume_file"]) and (store.data_dir() / "resumes" / u["resume_file"]).exists()
        if k == "linkedin":
            return verified(u)
        if k == "work":
            return works_there(u)
        if k == "company":
            return store.real_company(u["company"])
        if k == "roles":
            return bool(store.roles(u["id"]) or u["roles_fetched_at"])  # an empty job board is still loaded
        return bool((u["photo_file" if k == "photo" else k] or "").strip())
    parts = [(k, todo, done(k), w) for k, todo, w in PROFILE_PARTS[side]]
    return 100 * sum(x[3] for x in parts if x[2]) // sum(x[3] for x in parts), parts


def role_select(value, other="", basis=""):
    """The role someone wants. basis: their current title, so the list is roles in their own field with the level in the name.
    Without it, every role. A box to type in covers the rest (shown by profile.js)."""
    groups = titles.suggest(basis) or titles.ROLES
    pick = next((r for _, rs in groups for r in rs if r.lower() == (value or "").lower()), "")
    typed = not pick and bool(value)
    if typed and value.lower() != "other":
        other = value
    options = "".join(f'<optgroup label="{e(g)}">' + "".join(f'<option{" selected" if r == pick else ""}>{e(r)}</option>' for r in rs) + "</optgroup>"
                      for g, rs in groups)
    hint = f"Based on {basis}. Looking for something different? Pick Other." if groups is not titles.ROLES else "Add your resume above and this list narrows to roles at your level."
    return (f'<label>Role you want next *<select name="seeking" id="seeking" required><option value="">Pick a role</option>{options}'
            f'<option value="other"{" selected" if typed else ""}>Other: type it in</option></select><small id="seeking_hint">{e(hint)}</small></label>'
            f'<div id="seeking_other">{field("Type the role", "seeking_other", other, attrs="maxlength=100 list=all-roles autocomplete=off")}'
            f'<datalist id="all-roles">{"".join(f"<option>{e(r)}</option>" for _, rs in titles.ROLES for r in rs)}</datalist></div>')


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

    def framed(self):
        """An admin's heatmap preview: this page may sit in a frame on /admin/heatmap and isn't counted."""
        return "heatmap_frame=1" in (urllib.parse.urlsplit(self.path).query or "") and is_admin(self.user())

    def link_tag(self):
        """The name on a link we shared, e.g. refsort.com/refer?via=linkedin-post-1 (utm_campaign works too)."""
        qy = self.query()
        return clean_tag(qy.get("via") or qy.get("utm_campaign"))

    def note_source(self, email):
        """Remember what brought a new account: the first shared link this visitor opened today, else the first other site."""
        try:
            seen = store.q("SELECT link, source FROM events WHERE visitor = ? AND kind = 'view' AND (link != '' OR source != '') ORDER BY t",
                           (store.visitor_id(self.client_ip(), self.headers.get("User-Agent", "")),))
            store.run("UPDATE users SET signup_link = ?, signup_source = ? WHERE email = ?",
                      (next((x["link"] for x in seen if x["link"]), ""), next((x["source"] for x in seen if x["source"]), ""), email))
        except Exception:
            pass  # counting must never break a sign-up

    def tell_admins_signup(self, email, how, nxt):
        """Email the admins (ADMIN_EMAILS) as soon as an account is made. In the background, and never in the way of a sign-up.
        Only what the privacy policy names: not the site or link they came from, nor whose page they were on."""
        try:
            u = store.q("SELECT name FROM users WHERE email = ?", (email,), one=True)
            path = urllib.parse.urlsplit(nxt).path
            want = ("to refer people" if path in ("/dashboard", "/refer", "/referrals") else
                    "to get referred" if path == "/get-referred" or path.startswith("/@") else "not said yet")
            lines = [f"Email: {email}", f"Signed up with: {how}", f"Here: {want}"]
            if u["name"]:
                lines.insert(0, f"Name: {' '.join(u['name'].split())}")
            total = store.q("SELECT COUNT(*) AS n FROM users", one=True)["n"]
            for to in sorted(ADMIN_EMAILS - {email}):
                mailer.send(to, f"New RefSort sign-up: {email}", "\n".join(lines) +
                            f"\n\nAccounts so far: {total}\n{self.base_url()}/admin\n")
        except Exception as ex:
            sys.stderr.write(f"sign-up alert failed: {type(ex).__name__}\n")

    def count_view(self, body):
        """Count a page view and tag the page with its screen name, for the click recorder. Admins and bots aren't counted."""
        if self.command != "GET" or not isinstance(body, str) or self.framed():
            return body
        screen, handle = screen_of(urllib.parse.urlsplit(self.path).path)
        agent = self.headers.get("User-Agent", "")
        u = self.user()
        if not screen or not agent or BOT_RE.search(agent) or is_admin(u):
            return body
        ref = urllib.parse.urlsplit(self.headers.get("Referer", "")).hostname or ""
        own = urllib.parse.urlsplit(self.base_url()).hostname or ""
        source = "" if not ref or ref == own or ref.endswith("." + own) or ref in ("127.0.0.1", "localhost") else ref.removeprefix("www.")
        try:
            store.log_event(store.visitor_id(self.client_ip(), agent), u["id"] if u else None, "view", screen, handle,
                            device="mobile" if re.search(r"Mobi|Android|iPhone", agent) else "desktop", source=source, link=self.link_tag())
        except Exception:
            pass  # counting must never break a page
        return body.replace("<body>", f'<body data-screen="{e(screen)}">', 1)

    def send_asset(self, data, ctype):
        """A brand file. Safari only plays a video from a server that answers byte ranges, so one simple range works."""
        head = {"Cache-Control": "public, max-age=86400", "Accept-Ranges": "bytes"}
        m = re.match(r"^bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if m and (m[1] or m[2]):
            size = len(data)
            start = int(m[1]) if m[1] else max(0, size - int(m[2]))
            end = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
            if start >= size or start > end:
                return self.send(b"", 416, ctype, {**head, "Content-Range": f"bytes */{size}"})
            return self.send(data[start:end + 1], 206, ctype, {**head, "Content-Range": f"bytes {start}-{end}/{size}"})
        self.send(data, ctype=ctype, headers=head)

    def send(self, body, status=200, ctype="text/html; charset=utf-8", headers=None):
        if status == 200 and ctype.startswith("text/html") and self.command != "HEAD":
            body = self.count_view(body)
        data = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        frame = ctype.startswith("text/html") and self.framed()
        self.send_header("X-Frame-Options", "SAMEORIGIN" if frame else "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; img-src 'self' data:; "
                                                    "form-action 'self' https://accounts.google.com https://www.linkedin.com; frame-ancestors "
                                                    + ("'self'" if frame else "'none'") + "; base-uri 'none'")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if SECURE:
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":  # HEAD gets the same headers, no body (uptime monitors use it)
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
        self.send(page("Not found", '<section class="card"><h1>Not found</h1><p><a href="/">Back to RefSort</a></p></section>',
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
                    text = payload.decode("utf-8", "replace")
                    fields[name] = fields[name] + "," + text if name == "work_mode" and name in fields else text
        else:
            fields = {k: ",".join(v) if k == "work_mode" else v[0] for k, v in urllib.parse.parse_qs(raw.decode("utf-8", "replace")).items()}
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
            self.redirect("/profile?as=referrer")
            return None
        return u

    def to_signup(self, nxt):
        """Signed-out visitors see the homepage and sign-up, nothing else. Keeps the shared link's name, so it still counts."""
        tag = self.link_tag()
        self.redirect("/signup?" + urllib.parse.urlencode({"next": nxt, **({"via": tag} if tag else {})}, safe="/"))

    # ---------- routing ----------
    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        try:
            if path == "/healthz":
                store.q("SELECT 1")
                return self.send("ok", ctype="text/plain")
            if path == "/":
                return self.home()
            if path in ("/broadcasts", "/find"):  # gone: people ask on a page whose link they were given, never from a directory
                return self.redirect("/referrals?tab=sent" if self.user() else "/")
            if path in ("/refer", "/get-referred") and not self.user():
                return self.to_signup("/dashboard" if path == "/refer" else path)
            if path == "/refer":
                return self.refer_page()
            if path == "/get-referred":
                return self.redirect("/referrals?tab=sent")
            if path == "/referrals":
                return self.referrals()
            if path == "/emails":
                return self.emails_page()
            if path == "/unsubscribe":
                return self.unsubscribe()
            if path == "/account":
                return self.profile_page()
            if path == "/profile/resume":
                return self.own_resume()
            if path == "/profile/careers/suggest":
                return self.careers_suggest()
            if path in ("/favicon.svg", "/favicon.ico"):
                path = "/assets" + path
            if path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
                path = "/assets/favicon-180.png"
            if path.startswith("/assets/") and path[8:] in ASSETS:
                data, ctype = ASSETS[path[8:]]
                return self.send_asset(data, ctype)
            if path.startswith("/photos/"):
                return self.photo(path[8:])
            if path in ("/signup", "/login"):
                return self.auth_page(path[1:])
            if path == "/verify":
                return self.verify()
            if path == "/check-email":
                return self.check_email()
            if path == "/check-email/status":  # wait.js asks this until the link is clicked
                u = self.user()
                nxt = "" if not u or not u["email_verified"] else (
                    "/profile" + ("?next=" + urllib.parse.quote(safe_next(u["signup_next"] or "")) if safe_next(u["signup_next"] or "") else "")
                    if not u["profile_done"] else "/referrals")
                return self.send(json.dumps({"next": nxt}).encode(), ctype="application/json")
            if path == "/verify-work":
                return self.verify_work()
            if path == "/admin/li-ok":
                return self.manual_ok()
            if path == "/admin":
                return self.admin_page()
            if path == "/contact" and CONTACT:
                return self.contact_page()
            if path in ("/privacy", "/terms"):
                return self.legal(path[1:])
            if path == "/robots.txt":
                return self.send(robots_txt(self.base_url()), 200, "text/plain; charset=utf-8")
            if path == "/sitemap.xml":
                return self.send(sitemap_xml(self.base_url()), 200, "application/xml; charset=utf-8")
            if path == "/admin/insights":
                return self.insights_page()
            if path == "/admin/heatmap":
                return self.heatmap_page()
            if path == "/auth/google":
                return self.google_start()
            if path == "/auth/google/callback":
                return self.google_callback()
            if path == "/auth/linkedin":
                return self.linkedin_start()
            if path == "/auth/linkedin/callback":
                return self.linkedin_callback()
            if path == "/forgot":
                return self.forgot_page()
            if path == "/reset":
                return self.reset_page()
            if path == "/profile":
                return self.profile_page()
            if path == "/start":
                return self.onboard()
            if path == "/go":  # a pasted referrer link, with or without the site's address
                m = re.search(r"@([a-z0-9-]{1,60})", (self.query().get("link") or "").lower())
                return self.redirect(f"/@{m.group(1)}" if m else "/referrals?tab=sent")
            if path == "/account/export":
                return self.export_data()
            if path == "/me/requests":
                return self.redirect("/referrals?tab=sent")
            if path == "/dashboard":
                qs = {k: v for k, v in self.query().items() if k in ("status", "verdict")}
                return self.redirect("/referrals?" + urllib.parse.urlencode({"tab": "requests", **qs}))
            if path == "/dashboard/reply-kit":
                return self.reply_kit()
            if path == "/gmail/connect":
                return self.gmail_connect()
            if path == "/gmail/callback":
                return self.gmail_callback()
            m = re.match(r"^/messages/(\d+)$", path)
            if m:
                return self.thread(int(m.group(1)))
            if path == "/messages":
                return self.redirect("/referrals?tab=messages")
            m = re.match(r"^/dashboard/r/(\d+)(/resume)?$", path)
            if m:
                return self.request_detail(int(m.group(1)), bool(m.group(2)))
            m = re.match(r"^/@([a-z0-9-]+)(/ask|/thanks)?$", path)
            if m:
                return {None: self.public_page, "/ask": self.ask_form, "/thanks": self.thanks}[m.group(2)](m.group(1))
            return self.not_found()
        except BrokenPipeError:
            pass

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/import/linkedin" and not self.user():
            return self.send("Log in first.", 401, "text/plain", headers={"Connection": "close"})
        if path == "/t":
            return self.click()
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
            return self.profile_submit(f, files)
        if path == "/start":
            return self.onboard_submit(f, files)
        if path == "/verify/manual":
            return self.manual_check(f)
        if path == "/profile/photo/linkedin":
            u = self.need_user(f, profile=False)
            if u and f.get("verify") and HANDLE_RE.fullmatch(f.get("to", "")):  # from an ask form: come back to it
                return self.linkedin_start(photo="verify-at-" + f["to"])
            return self.linkedin_start(photo=("verify" if f.get("verify") else "photo") + ("-ask" if f.get("as") == "candidate" else "")) if u else None
        if path == "/broadcasts":
            return self.broadcast_submit(f)
        m = re.match(r"^/broadcasts/(\d+)/close$", path)
        if m:
            return self.broadcast_close(int(m.group(1)), f)
        if path == "/profile/resume/delete":
            u = self.need_user(f, profile=False)
            if u:
                if u["resume_file"] and not store.q("SELECT 1 FROM requests WHERE resume_file = ?", (u["resume_file"],), one=True):
                    (store.data_dir() / "resumes" / u["resume_file"]).unlink(missing_ok=True)
                store.run("UPDATE users SET resume_file = '', resume_name = '' WHERE id = ?", (u["id"],))
                self.redirect("/account?resume=deleted#settings")
            return
        if path == "/account/delete":
            u = self.need_user(f, profile=False, verified=False)
            if not u:
                return
            ok = (store.check_pw(f.get("password", ""), u["pw_hash"]) if u["has_password"]
                  else f.get("confirm_email", "").lower() == u["email"].lower())
            if limited("delete", u["id"], 5, 3600) or not ok:
                return (self.profile_page if u["email_verified"] else self.check_email)(
                    err=("That password isn't right" if u["has_password"] else "That email doesn't match your account") + ", so nothing was deleted.")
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
        if path == "/feedback":
            return self.feedback_submit(f)
        if path == "/profile/theme":
            return self.theme_submit(f)
        if path == "/profile/resume/roles":
            return self.resume_roles(f, files)
        if path == "/contact" and CONTACT:
            return self.contact_submit(f)
        if path == "/profile/notify":
            u = self.need_user(f)
            if u:
                col = "notify_updates" if f.get("what") == "updates" else "notify_asks"
                store.run(f"UPDATE users SET {col} = 1 - {col} WHERE id = ?", (u["id"],))
                self.redirect(safe_next(f.get("back", "")) or "/referrals")
            return
        m = re.match(r"^/me/requests/(\d+)/remind$", path)
        if m:
            return self.remind(int(m.group(1)), f)
        if path == "/unsubscribe":
            return self.unsubscribe(post=True)
        if path == "/notifications/seen":
            u = self.need_user(f)
            if u:
                store.run("UPDATE notices SET seen_at = ? WHERE user_id = ? AND seen_at IS NULL", (time.time(), u["id"]))
                self.redirect("/referrals")
            return
        if path == "/profile/ask-limit":
            u = self.need_user(f, referrer=True)
            if u:
                n = int(f["ask_limit"]) if f.get("ask_limit") in ("0", "5", "10", "20", "50") else 10
                store.run("UPDATE users SET ask_limit = ? WHERE id = ?", (n, u["id"]))
                self.redirect("/account#settings")
            return
        if path == "/profile/who-asks":
            return self.who_asks_submit(f)
        if path == "/profile/accepting":
            u = self.need_user(f, referrer=True)
            if u:
                store.run("UPDATE users SET accepting = 1 - accepting WHERE id = ?", (u["id"],))
                back = safe_next(f.get("back", "")) or "/referrals"
                self.redirect(back + ("&" if "?" in back else "?") + ("taking=off" if u["accepting"] else "taking=on"))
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
        m = re.match(r"^/messages/(\d+)(/block)?$", path)
        if m:
            return (self.thread_block if m.group(2) else self.thread_send)(int(m.group(1)), f)
        m = re.match(r"^/@([a-z0-9-]+)/message$", path)
        if m:
            return self.chat_start(m.group(1), f)
        m = re.match(r"^/dashboard/r/(\d+)/message$", path)
        if m:
            return self.chat_from_ask(int(m.group(1)), f)
        m = re.match(r"^/dashboard/r/(\d+)/(status|recheck|block|unblock|referred|role)$", path)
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
    EXAMPLE = """<section class="demo" aria-labelledby="demo-h"><div class="demo-text"><span class="eyebrow">What you see</span>
<h2 id="demo-h">Every request, checked and explained.</h2>
<p>Not just a score. You see what fits, what doesn't and what to ask next, so deciding takes a minute.</p>
<p class="small muted">{FIT} A score only sorts the list: it never refers or turns down anyone.</p></div>
<div class="demo-card"><p class="demo-tag">Example with a made-up candidate</p>
<div class="demo-head"><div><span class="verdict strong">Strong fit</span><h3>Asha N.</h3>
<p>Asking about Senior Backend Engineer, Payments</p></div><div class="demo-score">86<small>out of 100</small></div></div>
<div class="meter strong"><i style="width:86%"></i></div>
<div class="demo-cols"><div><h4>What fits</h4><ul><li>6 years in backend, 3 of them on payment systems</li>
<li>Uses Go and Postgres, both must-haves for the role</li><li>Already in Bengaluru, where the team is</li></ul></div>
<div><h4>What doesn't</h4><ul><li>No sign of leading a team, which the role prefers</li><li>Kafka isn't on the resume</li></ul></div></div>
<p class="demo-next"><b>We couldn't tell</b> Notice period. Ask before you refer.</p></div></section>"""
    # ---------- home page ----------
    # Every number here has a source on the page. Everything it says the site does, it does: check before adding a claim.
    HOME = """<div class="homepage"><section class="hp-hero"><div class="hp-in">
<div class="hp-copy"><p class="hp-eye">Your referral assistant</p>
<h1>Turn messy referral DMs into a <span>fit-sorted</span> shortlist.</h1>
<p class="hp-sub">One link brings every ask into one place, checked against the job description and tracked to action. Refer the right people in minutes, and stop leaving bonuses on the table.</p>
<p class="hp-ctas"><a class="hp-btn" href="{REFER}">Make my free referral page →</a><a class="hp-btn line" href="{SEEK}">Get referred</a></p>
<p class="hp-micro">Free · Only people I know by default · Cap, pause or pass anytime · Submit in your own company portal</p></div>
<figure class="hp-video"><video id="hero-video" autoplay loop muted playsinline preload="auto" width="1200" height="900" poster="/assets/hero-poster.webp?v={V}" aria-label="Scattered messages asking for referrals move into one list at refsort.com/@you, each gets a fit score, and the list sorts itself with the 98% fit on top. The referrer marks that person as referred."><source src="/assets/hero.mp4?v={V}" type="video/mp4"></video>
<button type="button" id="hero-pause" hidden><i></i></button><figcaption>Example with made-up people</figcaption></figure></div></section>

<section class="hp-stats" aria-labelledby="hp-why"><div class="hp-in"><header><p class="hp-eye">Why refer</p><h2 id="hp-why">A referral pays off for both of you.</h2></header>
<div><b>Up to ₹75k</b><p>Referral bonus for one successful hire in India. The amount depends on your company and the role.</p></div>
<div><b>7×</b><p>Referred candidates are 7 times more likely to be hired than job board applicants.</p><small><a href="https://www.pinpointhq.com/insights/referrals-are-7x-more-likely-to-be-hired-than-job-board-candidates" target="_blank" rel="noopener">Pinpoint, 4.5 million applications</a></small></div>
<div><b>+40%</b><p>Referred candidates are 40% more likely to get an offer once interviewed than job board applicants.</p><small><a href="https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr568.pdf" target="_blank" rel="noopener">New York Fed study of one US company</a></small></div>
</div></section>

<section class="hp-band" id="how"><div class="hp-in"><p class="hp-eye">How it works</p><h2>Collate. Sort. Track.</h2>
<div class="hp-three">
<article><div class="hp-pic hp-funnel" role="img" aria-label="LinkedIn DMs, InMails and emails all lead to one link, refsort.com/@you"><span>DM</span><span>InMail</span><span>Email</span>
<svg viewBox="0 0 240 44" preserveAspectRatio="none" aria-hidden="true"><path d="M40 0v10q0 14 14 14h52q14 0 14 14v6M120 0v44M200 0v10q0 14-14 14h-52q-14 0-14 14v6"/></svg><b>refsort.com/@you</b></div>
<p class="hp-eye">Collate</p><h3>One link instead of DMs</h3><p>Share your link. Every ask lands in the same shape, with a resume, a note and the job.</p></article>
<article><div class="hp-pic hp-bars" role="img" aria-label="A 98% fit, with five checks: function, must-haves, seniority, domain and location"><p><span class="hp-pill mint">Strong fit</span><b>98%</b></p>
<ul><li style="--w:100%">Function</li><li style="--w:100%">Must-haves</li><li style="--w:100%">Seniority</li><li style="--w:82%">Domain</li><li style="--w:100%">Location</li></ul></div>
<p class="hp-eye">Sort</p><h3>Checked against the job</h3><p>See strengths, gaps and a match score across five checks. The best fit is always on top.</p></article>
<article><div class="hp-pic hp-log" role="img" aria-label="Three asks: one referred, one that needs more information, one declined"><p><b>A.V.</b><small>Senior PM</small><span class="hp-pill mint">Referred ✓</span></p>
<p><b>M.K.</b><small>Product Lead</small><span class="hp-pill amber">Needs info</span></p><p><b>R.N.</b><small>Data Analyst</small><span class="hp-pill">Declined</span></p></div>
<p class="hp-eye">Track</p><h3>Act once, lose nothing</h3><p>Know who you've referred, who needs to send more and who's closed. Unanswered asks close after 30 days.</p></article></div>
<p class="hp-foot">You refer the strong fits in your own company portal. If they're hired, your employer pays the bonus under its own rules.</p></div></section>

<section class="hp-band white" id="referrers"><div class="hp-in hp-split">
<div><p class="hp-eye">For referrers</p><h2>Refer strong fits, not whoever pings loudest.</h2>
<ul class="hp-ticks"><li><b>People you know first.</b> Your link is private to begin with. Open it to anyone when you're ready.</li>
<li><b>Limits built in.</b> 10 asks a week to start, an instant pause, and a pass that takes one click.</li>
<li><b>Old asks welcome.</b> Bring in past requests from your LinkedIn data export.</li></ul>
<p><a class="hp-btn" href="{REFER}">Make my free referral page →</a></p><p class="hp-note">You always make the final call. Nothing is referred automatically.</p></div>
<div class="hp-frame" role="img" aria-label="Example settings and request: only people I know is on, 10 asks a week, and a Senior Product Manager ask at 98% fit with its strengths and gaps">
<div class="hp-card row"><span class="hp-switch"><b>Only people I know</b><i>Open to anyone</i></span><span class="hp-pill">10 a week</span></div>
<div class="hp-card"><p class="hp-head"><span><b>Senior Product Manager</b><small>A.V. · asked 2 days ago</small></span><strong>98%</strong></p>
<dl><dt>Strengths</dt><dd>6 years in B2B SaaS, scaled checkout flows</dd><dt>Gaps</dt><dd>None found in the must-haves</dd></dl>
<p class="hp-acts"><span class="on">I've referred them</span><span>Need more</span><span>Not a fit</span></p></div></div></div></section>

<section class="hp-band" id="seekers"><div class="hp-in hp-split flip">
<div class="hp-frame mint" role="img" aria-label="Example ask: a resume and a target role, sent, now in review">
<div class="hp-card"><p class="hp-head"><span><b>Ask Maya for a referral</b><small>Senior Product Manager</small></span></p>
<p class="hp-file"><span>Resume_AV.pdf</span><span class="hp-pill mint">Added ✓</span></p><p class="hp-field">Add a quick note, or how we met if it's been a while</p><p class="hp-acts"><span class="on">Send ask</span></p></div>
<div class="hp-card"><ol class="hp-path"><li class="done"><b>Sent</b><small>Today</small></li><li class="done"><b>In review</b><small>Reminder available from day 3</small></li><li><b>Referred</b><small>Once it's in the company portal</small></li></ol></div></div>
<div><p class="hp-eye">For job seekers</p><h2>Show why you fit, and get seen.</h2>
<ul class="hp-ticks"><li><b>One profile.</b> Upload your resume once and use it with any referrer's link.</li>
<li><b>Best fits come first.</b> Strong matches rise to the top of the referrer's list.</li>
<li><b>No guessing.</b> See when your ask is in review, referred or closed.</li></ul>
<p><a class="hp-btn line" href="{SEEK}">Set up my profile →</a></p><p class="hp-note">There's no public list of referrers. Every ask starts from a referrer's own link.</p></div></div></section>

<section class="hp-band white" id="faq"><div class="hp-in"><p class="hp-co"><b>For companies:</b> better hires, matched to the role's must-haves and vouched for by employees who know them. Team workspaces are coming later.</p>
<div class="hp-faq"><h2>Questions people ask first</h2>
<details><summary>Is RefSort free?</summary><p>Yes. Making your referral page and sending a request through someone's link are both free. RefSort never handles money for referrals.</p></details>
<details><summary>Does this conflict with my company's referral policy?</summary><p>No money changes hands on RefSort. You decide who to refer, and submit each person in your own company portal as usual. Follow your employer's referral rules. RefSort isn't affiliated with any employer, and bonuses are paid by your employer under its own policy.</p></details>
<details><summary>Who can ask me? Won't I get flooded?</summary><p>New pages start on "Only people I know": the link can't be guessed from your name, and search engines are asked not to list it. Share it in DMs, or in a LinkedIn Featured post only your connections can see. You also get a limit of 10 asks a week, a pause switch, a one-click link reset if it gets passed around, and a decline that doesn't need a reply from you.</p></details>
<details><summary>How does the fit check work? Can candidates see their score?</summary><p>Each ask is checked against the job's function, must-haves, seniority, domain and location, with strengths and gaps written out, so you make the final call. Photos and LinkedIn links aren't part of the check. Candidates never see their score or your private notes.</p></details>
<details><summary>What happens to my resume and data?</summary><p>An ask is private: only the referrer you sent it to can see it, its resume and your note. You can download your data, delete the resume on your profile, or delete your account at any time. More on our <a href="/privacy">privacy page</a>.</p></details></div></div></section>

<section class="hp-close"><div class="hp-in"><p class="hp-eye">Your referral assistant</p><h2>Every referral ask in one place, best fit first.</h2>
<p>Set up your free referral page in a few minutes. Keep control of who can ask.</p><a class="hp-btn light" href="{REFER}">Make my free referral page →</a>
<small>Free for referrers · Built for LinkedIn DMs, not mass job blasts</small></div></section></div><script src="/assets/home.js" defer></script>"""

    def home(self):
        u = self.user()
        if self.framed():  # the click map shows the homepage visitors clicked on
            u = None
        if u and u["profile_done"]:
            return self.redirect("/referrals?tab=requests" if side_of(u) == "refer" else "/referrals?tab=sent")
        refer, seek = (("/profile?as=referrer", "/profile?as=candidate&amp;next=/get-referred") if u else
                       ("/signup?next=/dashboard", "/signup?next=/get-referred"))
        body = self.HOME.replace("{REFER}", refer).replace("{SEEK}", seek).replace("{V}", _HV)
        self.send(page("Your referral assistant", body, u, here="/", index=True))

    def refer_page(self):
        u = self.user()
        if not u["profile_done"]:
            cta = '<a class="btn" href="/profile">Finish your profile</a>'
        elif u["gives_referrals"]:
            cta = '<a class="btn" href="/referrals?tab=requests">See your requests</a>'
        else:
            cta = '<a class="btn" href="/profile?as=referrer">Make my referral page</a>'
        body = f"""<section class="hero"><div>
<h1>Refer the right people. Earn your company's bonus.</h1>
<p>RefSort turns the referral asks piling up in your LinkedIn inbox into one list, sorted by fit. The candidates who fit get seen,
you refer them in minutes and collect your company's referral bonus, and your company hires people already checked against the real role.</p>
<div class="ctas">{cta}</div></div>
<figure><img src="/assets/pile.jpg" alt="A stack of envelopes with one green card on top"></figure></section>
{self.EXAMPLE}
<section class="steps" id="how"><div><b>Step 1</b><h3>Share one page</h3><p>Your company, your team and the roles you can refer for, at an address made from your LinkedIn.
Asks already in your LinkedIn DMs come in too.</p></div>
<div><b>Step 2</b><h3>Every request is checked</h3><p>Resume, note and job link are scored on the role's must-haves, seniority and location, with the evidence shown.</p></div>
<div><b>Step 3</b><h3>Refer the best first</h3><p>A short list sorted by fit. The genuine candidate is at the top, so the right person gets the job
and you get your company's bonus.</p></div></section>"""
        self.send(page("Refer the right people", body, u, here="/refer", side="refer" if u["gives_referrals"] else ""))

    def public_page(self, handle):
        r = self.referrer(handle)
        if not r:
            return self.not_found()
        qs = self.query()
        qy, show_all = qs.get("q", ""), qs.get("all") == "1"
        roles = store.roles(r["id"], qy)
        total = len(store.roles(r["id"]))
        me = self.user()
        own = bool(me and me["id"] == r["id"])
        if not own and not (me and me["profile_done"]):
            return self.page_door(r, handle, me, total)
        # A visitor sees the roles that fit their profile first and the rest below. The owner sees the plain list.
        fit_note, best, others, where, mine = "", [], roles, "", None
        if own and total:
            fit_note = '<p class="role-filter">Each candidate sees the roles that fit them first.</p>'
        elif total:
            # Someone who'd move for the right role isn't held to their city.
            where = "" if me["relocate"] == "yes" else (me["seek_location"] or me["location"] or "").strip()
            mine, best, others = functions.fitting_roles(roles, me["seeking"] or me["title"], me["team"] if not me["seeking"] else "", where)
            what, edit = e(functions.label(mine)), '<a href="/account">Edit your profile</a>'
            if best:
                fit_note = f'Chosen from your profile: {what}{", " + e(where) if where else ""}. '
                if where and not any(functions.near(where, x["location"]) for x in best):
                    fit_note += f'None of these are in {e(where)} right now. '
                elif not where and me["relocate"] == "yes":
                    fit_note += 'You\'re open to moving, so every city counts. '
                elif not where:
                    fit_note += 'Add your location to see the ones near you first. '
            elif mine and not qy:
                fit_note = f'No {what} roles are open right now, so here are all of them. '
            elif not mine:
                fit_note = 'Add your job title to see the roles that fit you first. '
            fit_note = f'<p class="role-filter">{fit_note}{edit}</p>' if fit_note else ""
        teams = defaultdict(list)
        for x in others:
            teams[x["team"] or "Other"].append(x)
        can_ask = r["accepting"] and not own and not week_full(r)

        def role_li(x, team=False):
            u = safe_url(x["url"])
            post = f'<a href="{e(u)}" target="_blank" rel="noopener">Job post</a>' if u else ""
            ask = (f'<a class="btn small" href="/@{e(handle)}/ask?role={urllib.parse.quote(x["id"])}">Ask for referral</a>'
                   if can_ask else "")
            near_you = bool(where and functions.near(where, x["location"]))
            here = ' <em class="near">Your location</em>' if near_you else ""
            why = (f'<small class="why">Matches what you want next: {e(functions.label(mine))}{", near you" if near_you else ""}</small>'
                   if team and mine else "")
            return (f'<li><div><b>{e(x["title"])}</b><span class="muted">{e(x["team"]) + " · " if team and x["team"] else ""}{e(x["location"])}{here}</span>{why}</div>'
                    f'<div class="actions">{post}{ask}</div></li>')

        role_html = "".join(
            f'<h4>{e(t)} · {len(xs)}</h4><ul class="roles">'
            + "".join(role_li(x) for x in xs) + "</ul>"
            for t, xs in sorted(teams.items()))
        if best:
            role_html = (f'<h3 class="role-part">Suggested for you · {len(best)}</h3>{fit_note}<ul class="roles">'
                         + "".join(role_li(x, team=True) for x in best) + "</ul>"
                         + (f'<details class="other-roles"{" open" if qy or show_all else ""}><summary>Other roles · {len(others)}</summary>{role_html}</details>'
                            if others else ""))
            fit_note = ""
        first = e(r["name"].split()[0])
        closed = ('<p class="notice">Not taking new referral requests right now.</p>' if not r["accepting"] else
                  f'<p class="notice">{first} takes {r["ask_limit"]} new requests a week, and this week is full. Try again in a few days.</p>'
                  if not own and week_full(r) else "")
        ask_btn = (f'<a class="btn" href="/@{e(handle)}/ask">Ask {first} for a referral</a>'
                   f'<p class="muted small" style="margin:10px 0 0">Role not listed? Ask here with the job link.</p>'
                   if can_ask else "")
        added = posted_open(r)
        if own and not role_html and not qy:
            text, acts = self.no_roles(me)
            role_html = f'<div class="empty">{text}<div class="ctas" style="justify-content:center;margin-top:12px">{acts}</div></div>'
        if not role_html:
            role_html = (f'<div class="empty">No roles match that search.</div>' if qy else "" if added else
                         f'<div class="empty"><b>No roles are listed here right now.</b><br>'
                         + (f'Found one at {e(r["company"] or "the company")}, on LinkedIn or its careers page? Ask {first} with the job link.'
                            f'<div class="ctas" style="justify-content:center;margin-top:12px"><a class="btn" href="/@{e(handle)}/ask">Ask with a job link</a></div>'
                            if can_ask else "") + '</div>')
        hidden = self.work_note(me) if me and me["id"] == r["id"] else ""
        if own:
            hidden = (f'<div class="own-bar"><span><b>This is your page.</b> Candidates also get an Ask button.</span><div class="copy"><input id="page-link" '
                      f'value="{e(self.base_url())}/@{e(handle)}" aria-label="Your page link" readonly><button type="button" class="btn dark small" data-copy="page-link">Copy link</button></div>'
                      f'<a href="/account">Edit</a></div><script src="/assets/kit.js" defer></script>') + hidden
        body = hidden + f"""<div class="page"><aside class="badge-card{" has-photo" if r["photo_file"] else ""}"><div class="band"><img src="/assets/symbol.svg" alt=""></div><div class="body">
{self.face(r)}
<h1>{e(r["name"])}{"" if r["photo_file"] else tick(r["name"], r["li_name"])}</h1><p class="role">{e(r["title"])}{" at " if r["title"] and r["company"] else ""}<b>{e(r["company"])}</b>{" · " + e(r["team"]) if r["team"] else ""}</p>
{self.badge(r)}{unverified_note(r)}
{linkedin_link(r["linkedin_url"])}
{f'<p class="who" style="border:0;padding:0">{e(r["bio"])}</p>' if r["bio"] else ""}
{f'<p class="who"><b>Who I can refer</b><br>{e(r["refer_for"])}</p>' if r["refer_for"] else ""}
{closed}{ask_btn}{self.chat_box(r, handle)}<p class="foot">Ask me on RefSort</p></div></aside>
<section><div class="roles-head"><div><span class="eyebrow">Open roles{f" · {self.open_count(r)}" if self.open_count(r) else ""}</span><h2>Roles at {e(r["company"] or "the company")}</h2></div>
<form class="search">{'<input type="hidden" name="all" value="1">' if show_all else ""}<input name="q" value="{e(qy)}" placeholder="Search roles, teams, places"><button class="btn dark small">Search</button></form></div>
{self.posted_roles(r, handle, can_ask)}{fit_note}{role_html}{self.company_box(r)}</section></div>"""
        at = " at ".join(x for x in (r["title"] or "", r["company"] or "") if x)
        self.send(page(r["name"], body, me, here=f"/@{handle}", index=True, hide=r["who_asks"] == "known",
                       desc=f"Ask {r['name']}{', ' + at + ',' if at else ''} for a referral on RefSort. See open roles and ask with your resume and the job link."))

    def posted_roles(self, r, handle, can_ask):
        """Roles the referrer broadcast: the ones they most want to refer for, first on their page."""
        rows = posted_open(r)
        if not rows:
            return ""
        li = "".join(
            f'<li><div><b>{e(b["title"])}</b><span class="muted">{e(b["location"])}{" · " if b["location"] and b["note"] else ""}{e(b["note"])}</span></div>'
            f'<div class="actions"><a href="{e(safe_url(b["job_url"]))}" target="_blank" rel="noopener nofollow">Job post</a>'
            + (f'<a class="btn small" href="/@{e(handle)}/ask?job={urllib.parse.quote(b["job_url"], safe="")}">Ask for referral</a>' if can_ask else "")
            + '</div></li>' for b in rows)
        return f'<h3 class="role-part">{e(first_name(r["name"]))} is looking for · {len(rows)}</h3><ul class="roles">{li}</ul>'

    def page_door(self, r, handle, me, total):
        """What someone without a profile gets on a referrer's page: the sign-up form naming whose page it is, or, once
        signed up, the way to finish. Their profile is what puts the roles that fit them first."""
        if not me:
            return self.auth_page("signup", f={"next": f"/@{handle}"}, door=r)
        self.seeker_page(r, f'''<h2>Finish your profile to ask {e(first_name(r["name"]))}</h2><p class="hp-note">You do this once. After that, asking anyone on RefSort takes a role and a short note.</p>
<a class="hp-btn" href="/profile?next={urllib.parse.quote(f"/@{handle}")}">Finish my profile</a>''', me, "Finish my profile")

    def seeker_page(self, r, join, me=None, button="Sign up to ask"):
        """A referrer's page for someone without a profile. They came for a referral, so it speaks to job seekers: whose page it is,
        what asking here does for them, and signing up once for every later ask. `join` is the form or button in the hero."""
        first, co = e(first_name(r["name"])), e(r["company"] or "")
        total = self.open_count(r)
        at = f'{e(r["title"])}{" at " if r["title"] and co else ""}{f"<b>{co}</b>" if co else ""}'
        roles = f'<a class="hp-pill mint" href="#join">{total} open role{"s" if total != 1 else ""}</a>' if total else ""
        head = (f"Ask {first} for a referral, and get seen." if r["accepting"] else f"{first} isn't taking requests right now.")
        sub = (f"Send your resume and the role you want in one place. {first} sees why you fit, and you see where your request stands."
               if r["accepting"] else "Set up your profile now, and you're ready to ask when requests open again.")
        img = (f'<img class="face" src="/photos/{e(r["photo_file"])}" alt="{e(r["name"])}" width="64" height="64">' if r["photo_file"] else
               f'<span class="hp-ini" aria-hidden="true">{e("".join(w[0] for w in r["name"].split()[:2]).upper())}</span>')
        body = f"""<div class="homepage hp-door"><section class="hp-hero"><div class="hp-in">
<div class="hp-copy"><p class="hp-eye">Get referred</p><h1>{head}</h1><p class="hp-sub">{sub}</p>
<div class="hp-who">{img}<div><b>{e(r["name"])}{tick(r["name"], r["li_name"])}</b><span>{at}</span>{roles}</div></div>
{self.badge(r)}{unverified_note(r)}{f'<p class="hp-refer"><b>Who {first} can refer</b> {e(r["refer_for"])}</p>' if r["refer_for"] else ""}</div>
<div class="hp-join" id="join">{join}</div></div></section>

<section class="hp-stats two" aria-labelledby="hp-why"><div class="hp-in"><header><p class="hp-eye">Why ask for a referral</p><h2 id="hp-why">Referred candidates get further.</h2></header>
<div><b>7×</b><p>Referred candidates are 7 times more likely to be hired than job board applicants.</p><small><a href="https://www.pinpointhq.com/insights/referrals-are-7x-more-likely-to-be-hired-than-job-board-candidates" target="_blank" rel="noopener">Pinpoint, 4.5 million applications</a></small></div>
<div><b>+40%</b><p>Referred candidates are 40% more likely to get an offer once interviewed than job board applicants.</p><small><a href="https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr568.pdf" target="_blank" rel="noopener">New York Fed study of one US company</a></small></div>
</div></section>

<section class="hp-band"><div class="hp-in"><p class="hp-eye">Why ask here</p><h2>Seen, not lost in a busy inbox.</h2>
<div class="hp-three">
<article><h3>Your fit speaks for you</h3><p>Your resume is checked against the job. {first} sees what matches, written out, and the strongest fits come first.</p></article>
<article><h3>You know where you stand</h3><p>See when your request is in review, referred or closed. No answer after 3 days? Send a reminder in one click.</p></article>
<article><h3>Your details stay private</h3><p>Only {first} sees your resume and note. Your email isn't shown until they reply.</p></article></div>
<p class="hp-foot">A referral helps you get noticed. It doesn't guarantee an interview.</p></div></section>

<section class="hp-band white"><div class="hp-in hp-split flip">
<div class="hp-frame mint" role="img" aria-label="Example: a saved profile and resume, reused for a second referral request">
<div class="hp-card"><p class="hp-head"><span><b>Your profile</b><small>Set up once</small></span><span class="hp-pill mint">Saved ✓</span></p><p class="hp-file"><span>Resume.pdf</span><span class="hp-pill mint">Added ✓</span></p></div>
<div class="hp-card hp-log"><p><b>First ask</b><small>Product Manager</small><span class="hp-pill mint">Referred ✓</span></p><p><b>Next ask</b><small>Senior PM</small><span class="hp-pill">In review</span></p></div></div>
<div><p class="hp-eye">For every ask after this one</p><h2>Set up once. Ask anyone in a minute.</h2>
<ul class="hp-ticks"><li><b>No retyping.</b> Your resume and details go with every request you send.</li>
<li><b>Roles that fit, first.</b> Open any referrer's link and see their company's roles matched to you.</li>
<li><b>One list.</b> Every request you've sent, and what happened to it, in one place.</li></ul>
<p><a class="hp-btn" href="#join">{button}{f" {first}" if button == "Sign up to ask" else ""} →</a></p><p class="hp-note">Free for job seekers.</p></div></div></section></div>"""
        self.send(page(r["name"], body, me, here=f'/@{r["handle"]}', index=True, hide=r["who_asks"] == "known", desc=self.door_desc(r)))

    def face(self, r):
        return (f'<div class="av face-av"><img class="face" src="/photos/{e(r["photo_file"])}" alt="{e(r["name"])}" width="104" height="104">{tick(r["name"], r["li_name"])}</div>' if r["photo_file"] else "")

    def whose(self, r, total, tag="h1"):
        """Whose page it is, for someone who can't open it yet."""
        first, co = e(first_name(r["name"])), e(r["company"] or "the company")
        what = (f"{co} has {total} open role{'s' if total != 1 else ''}. " if total else "") + (
            "Tell us what you do and where, and you'll see the ones that fit you first." if total else
            f"Tell us what you do, so {first} knows who's asking.")
        closed = "" if r["accepting"] else '<p class="notice">Not taking new referral requests right now.</p>'
        return f"""{self.face(r)}<{tag}>{e(r["name"])}{"" if r["photo_file"] else tick(r["name"], r["li_name"])}</{tag}><p class="role">{e(r["title"])}{" at " if r["title"] and r["company"] else ""}<b>{e(r["company"])}</b></p>
{self.badge(r)}{unverified_note(r)}
{f'<p class="who"><b>Who I can refer</b><br>{e(r["refer_for"])}</p>' if r["refer_for"] else ""}{closed}<p>{what}</p>"""

    def door_desc(self, r):
        at = " at ".join(x for x in (r["title"] or "", r["company"] or "") if x)
        return f"Ask {r['name']}{', ' + at + ',' if at else ''} for a referral on RefSort. See the open roles that fit you and ask with your resume and the job link."

    def company_box(self, r):
        """What it's like to work there: the referrer's own words, and links to read reviews elsewhere."""
        co = (r["company"] or "").strip()
        if not co:
            return ""
        q = urllib.parse.quote(co)
        note = (f'<blockquote>{e(r["work_note"])}<cite>{e(r["name"])}, {e(r["title"] or "works here")}</cite></blockquote>'
                if r["work_note"] else "")
        if not (works_there(r) and r["company_ok"]):  # review links would vouch for a company nobody has checked
            return (f'<section class="company-box"><span class="eyebrow">About working here</span><h3>What it\'s like at {e(co)}</h3>{note}</section>'
                    if note else "")
        return (f'<section class="company-box"><span class="eyebrow">About working here</span><h3>What it\'s like at {e(co)}</h3>{note}'
                f'<p class="small">Read what employees say: '
                f'<a href="https://www.glassdoor.co.in/Search/results.htm?keyword={q}" target="_blank" rel="noopener nofollow">Glassdoor reviews</a> · '
                f'<a href="https://www.google.com/search?q={urllib.parse.quote(co + " reviews site:ambitionbox.com")}" target="_blank" '
                f'rel="noopener nofollow">AmbitionBox reviews</a></p></section>')

    # ---------- asking for a referral ----------
    def ask_form(self, handle, errors="", f=None):
        r = self.referrer(handle)
        if not r:
            return self.not_found()
        if not self.user():
            return self.to_signup(self.path)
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
        if not verified(u):
            return self.verify_card(r, handle, u)
        f = f or {}
        role_id = f.get("role_id", self.query().get("role", ""))
        job_q = safe_url(self.query().get("job", "")) if not f else ""
        if not role_id and job_q:  # from a broadcast: the job post may be one of the company's listed roles
            hit = store.q("SELECT id FROM roles WHERE referrer_id = ? AND url = ?", (r["id"], job_q), one=True)
            role_id = hit["id"] if hit else ""
            f = {"job_url": job_q} if not hit else f
        role = store.q("SELECT * FROM roles WHERE referrer_id = ? AND id = ?", (r["id"], role_id), one=True) if role_id else None
        blk = ask_block(u, r, role["id"] if role else "", "" if role else f.get("job_url", ""))
        if blk:
            return self.send(page("Not right now", f'<a class="back" href="/@{e(handle)}">← {e(r["name"])}</a><section class="card narrow">'
                                  f'<h1>You can\'t ask {e(first_name(r["name"]))} right now</h1><p>{e(blk)}</p>'
                                  '<div class="ctas"><a class="btn" href="/referrals?tab=sent">See my requests</a></div></section>', u))
        jd_box = field("The job description", "job_desc", f.get("job_desc", ""), "textarea", req=True,
                       hint=f"Copy the whole job post and paste it here, so {first_name(r['name'])} and the fit check can read what the role needs.")
        if role:
            u_post = safe_url(role["url"])
            role_html = f"""<fieldset><legend>The role</legend>
<input type="hidden" name="role_id" value="{e(role["id"])}">
<div class="picked"><b>{e(role["title"])}</b><span class="muted">{e(role["team"])} · {e(role["location"])}</span>
{f'<a href="{e(u_post)}" target="_blank" rel="noopener">Job post</a>' if u_post else ""}</div>
<p class="small"><a href="/@{e(handle)}">Choose a different role</a></p>
{jd_box if len(role["description"] or "") < fitcheck.SHORT_DESC else ""}</fieldset>"""
        elif added := next((b for b in posted_open(r) if b["job_url"] == f.get("job_url")), None):
            role_html = f"""<fieldset><legend>The role</legend>
<input type="hidden" name="job_url" value="{e(added["job_url"])}"><input type="hidden" name="job_title" value="{e(added["title"])}">
<div class="picked"><b>{e(added["title"])}</b><span class="muted">{e(added["location"])}</span>
<a href="{e(safe_url(added["job_url"]))}" target="_blank" rel="noopener nofollow">Job post</a></div>
<p class="small"><a href="/@{e(handle)}">Choose a different role</a></p>
{jd_box if len(added["description"] or "") < JD_MIN else ""}</fieldset>"""
        else:
            role_html = f"""<fieldset><legend>The role</legend>
{field("Job link", "job_url", f.get("job_url", ""), "url", req=True, hint=f"Paste the link to the job post. To pick from {r['company']}'s open roles instead, go back to {r['name'].split()[0]}'s page.")}
{field("Job title", "job_title", f.get("job_title", ""), req=True, hint="As the job post names it.")}
<label>Where did you find it? *<select name="found_on" required><option value="">Pick one</option>{"".join(f'<option value="{k}"{" selected" if f.get("found_on") == k else ""}>{v}</option>' for k, v in FOUND_ON.items())}</select></label>
{field("Job ID", "job_id", f.get("job_id", ""), hint="The number on the job post, also called Req ID or Requisition number. On LinkedIn it's in the link, so you can leave this empty.", attrs='maxlength="60"')}
{field("The job description", "job_desc", f.get("job_desc", ""), "textarea", hint=f"Paste the whole job post if you can. Some links can't be read, LinkedIn's included, and then {first_name(r['name'])} can't see how well you fit.")}
</fieldset>"""
        # Prefill from the candidate's own profile.
        def v(k, prof=None):
            return f.get(k, u[prof or k] if (prof or k) in u.keys() else "")
        err = flash(err=errors) if errors else flash("Confirmed with LinkedIn. You can ask now." if self.query().get("li") == "verified" else "")
        have_cv = u["resume_file"] and (store.data_dir() / "resumes" / u["resume_file"]).exists()
        cv_input = (f'<label>Resume (PDF, max 5 MB)<input type="file" name="resume" accept="application/pdf,.pdf">'
                    f'<small>Your profile resume ({e(u["resume_name"] or "resume.pdf")}) goes with this. Upload a PDF only to send a different one.</small></label>'
                    if have_cv else
                    '<label>Resume (PDF, max 5 MB) *<input type="file" name="resume" accept="application/pdf,.pdf" required></label>')
        yrs = (u["years_exp"] or "").strip()
        sends = [e(u["name"]), e(u["title"]), e(f"{yrs} years" if yrs.isdigit() else yrs), e(u["email"]), linkedin_link(u["linkedin_url"]),
                 e(u["resume_name"] or "resume.pdf") if have_cv else "", "your photo" if u["photo_file"] else ""]
        body = f"""<a class="back" href="/@{e(handle)}">← {e(r["name"])}</a><section class="card narrow"><span class="eyebrow">Referral request</span>
<h1>Ask {e(r["name"])} for a referral</h1>
<p class="muted">to {e(r["company"])}.</p>
<details class="preview"><summary>What {e(first_name(r["name"]))} will see</summary><ul>
<li>Your name, photo (if you added one), job title, years of experience, location and notice period</li>
<li>Your resume and your LinkedIn profile link</li><li>The role, and the note you write below</li>
<li>An automatic check of how well you match the role, with what fits and what doesn't. You don't see the score.</li></ul>
<p class="small">Not shown: your email address, until they reply.</p></details>{unverified_note(r)}{err}
<form method="post" enctype="multipart/form-data" class="grid">
<input type="hidden" name="csrf" value="{e(u["csrf"])}">
{role_html}
<fieldset><legend>Your request</legend>
{"" if have_cv else cv_input}
{field(f"Why you? A short note to {first_name(r['name'])}", "cover_letter", f.get("cover_letter", u["brief"] or ""), "textarea", hint="Optional, but it helps. Two or three lines on why you fit this role.")}
<div class="sends"><b>Sent from your profile</b><span>{" · ".join(x for x in sends if x)}</span></div>
<details class="more-fields"{" open" if errors else ""}><summary>Change something for this request</summary><div class="grid">
{cv_input if have_cv else ""}
{field("Current job title", "current_title", v("current_title", "title"))}
{field("Years of experience", "years_exp", v("years_exp"))}
{field("Where you want to work", "location", f.get("location", seek_where(u)), hint="e.g. Remote, Hybrid, or Onsite · Pune")}
{field("Expected pay", "expected_pay", f.get("expected_pay", u["expected_pay"] or ""))}
{field("Notice period", "notice_period", v("notice_period"))}
{field("GitHub or portfolio link", "portfolio_url", v("portfolio_url"), "url")}
<p class="small muted">Your name and LinkedIn come from <a href="/profile">your account</a>.</p></div></details>
<label class="check"><input type="checkbox" name="consent" value="1" required> I agree that {e(r["name"])} can see this information and that it is checked automatically against the role, including by an AI model.</label>
</fieldset>
<div><button class="btn">Send request</button></div></form></section>"""
        self.send(page("Ask for a referral", body, u), 400 if errors else 200)

    def verify_card(self, r, handle, u):
        """Asking needs a LinkedIn-confirmed name: one step, then back to the form."""
        first = e(r["name"])
        why = {"other-name": self.mismatch_help(u, f"/@{handle}/ask?li=other-name"),
               "taken": "That LinkedIn account already confirmed another RefSort account.",
               "failed": "LinkedIn didn't answer. Try again.",
               "cancelled": "You cancelled on LinkedIn. Try again when you're ready."}.get(self.query().get("li", ""), "")
        btn = (f'<form method="post" action="/profile/photo/linkedin"><input type="hidden" name="csrf" value="{e(u["csrf"])}">'
               f'<input type="hidden" name="verify" value="1"><input type="hidden" name="to" value="{e(handle)}">'
               f'<button class="btn google">{LINKEDIN_LOGO}Confirm with LinkedIn</button></form>' if linkedin_signin() else
               '<p class="notice">Confirming with LinkedIn isn\'t working right now. Please try again later.</p>')
        body = f"""<a class="back" href="/@{e(handle)}">← {e(r["name"])}</a><section class="card narrow"><span class="eyebrow">One step first</span>
<h1>Confirm your LinkedIn to ask {first}</h1>
<p>Only people who confirm their LinkedIn can send referral requests or messages on RefSort. It keeps referrers' requests to real people.</p>
<p class="muted">LinkedIn tells us your name, and we check it matches the name on your RefSort profile. Nothing is posted to LinkedIn, and we don't see your connections or messages.</p>
{f'<div class="flash error">{why}</div>' if why else ""}{btn}</section>"""
        self.send(page("Confirm your LinkedIn", body, u))

    def mismatch_help(self, u, back):
        """A LinkedIn name that isn't the one on RefSort: change either, or ask a person to look."""
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}"><input type="hidden" name="back" value="{e(back)}">'
        seen = f' (LinkedIn says <b>{e(u["li_seen_name"])}</b>, your profile says <b>{e(u["name"])}</b>)' if u["li_seen_name"] else ""
        ask = ('<p class="small">We\'ve got your request for a manual check and will email you.</p>' if u["li_check_at"] else
               f'<form method="post" action="/verify/manual" class="inline">{csrf}<button class="link">Request a manual check</button></form>'
               if u["li_seen_name"] else "")
        return (f"<p>Your LinkedIn name doesn't match your profile name{seen}. Update either one, or request a manual check: "
                f'name changes and different spellings are fine.</p><p class="small"><a href="/account">Change my name on RefSort</a></p>{ask}')

    def manual_check(self, f):
        """Someone whose LinkedIn name differs asks a person to confirm it's them: the admins get the two names and a link."""
        u = self.need_user(f, profile=False)
        if not u:
            return
        back = safe_next(f.get("back") or "") or "/profile"
        if u["li_seen_name"] and not u["li_check_at"] and not limited("licheck", u["id"], 3, 86400):
            store.run("UPDATE users SET li_check_at = ? WHERE id = ?", (time.time(), u["id"]))
            link = f'{self.base_url()}/admin/li-ok?u={u["id"]}&t={store.sign("li-ok", u["id"], u["li_seen_sub"])}'
            for to in sorted(ADMIN_EMAILS):
                mailer.send(to, f'Name check: {u["name"]}',
                            f'{u["name"]} ({u["email"]}) confirmed a LinkedIn account named "{u["li_seen_name"]}", which doesn\'t match.\n'
                            f'If it\'s the same person, open this while signed in as an admin to accept it:\n{link}\n')
        self.redirect(back)

    def manual_ok(self):
        """An admin accepts a LinkedIn name that differs: it counts as confirmed, and the person hears so."""
        me = self.user()
        qy = self.query()
        if not is_admin(me):
            return self.not_found()
        u = store.q("SELECT * FROM users WHERE id = ?", (qy.get("u", "0") if qy.get("u", "").isdigit() else 0,), one=True)
        if not u or not u["li_seen_sub"] or not hmac.compare_digest(qy.get("t", ""), store.sign("li-ok", u["id"], u["li_seen_sub"])):
            return self.not_found()
        if store.q("SELECT 1 FROM users WHERE id != ? AND (li_proof = ? OR linkedin_sub = ?)", (u["id"], u["li_seen_sub"], u["li_seen_sub"]), one=True):
            return self.send(page("Name check", '<section class="card narrow"><h1>That LinkedIn account already confirmed someone else.</h1></section>', me))
        # The name on RefSort becomes the LinkedIn one, so the tick (which needs the two to match) shows.
        store.run("UPDATE users SET li_proof = ?, li_name = ?, name = ?, li_check_at = 0 WHERE id = ?",
                  (u["li_seen_sub"], u["li_seen_name"], u["li_seen_name"], u["id"]))
        mailer.send(u["email"], "Your LinkedIn is confirmed on RefSort",
                    f'We checked your LinkedIn by hand, and you can now ask for referrals. Your name on RefSort is now "{u["li_seen_name"]}", '
                    f"as on LinkedIn. You can change it in Account, but it has to match LinkedIn to keep the tick.\n\n{self.base_url()}/profile\n")
        self.send(page("Name check", f'<section class="card narrow"><h1>Done.</h1><p>{e(u["li_seen_name"])} is confirmed.</p></section>', me))

    def ask_submit(self, handle, f, files):
        r = self.referrer(handle)
        if not r or not r["accepting"]:
            return self.not_found()
        u = self.need_user(f)
        if not u:
            return
        if u["id"] == r["id"]:
            return self.redirect(f"/@{handle}")
        if not u["email_verified"] or not verified(u) or store.q("SELECT 1 FROM blocks WHERE referrer_id = ? AND candidate_id = ?",
                                                                 (r["id"], u["id"]), one=True):
            return self.redirect(f"/@{handle}/ask")
        log = _ask_log[u["id"]]
        while log and log[0] < time.time() - 3600:
            log.popleft()
        if len(log) >= 10:
            return self.send("Too many requests in the last hour. Try again later.", 429, "text/plain")
        role_ok = f.get("role_id") and store.q("SELECT * FROM roles WHERE referrer_id = ? AND id = ?",
                                               (r["id"], f["role_id"]), one=True)
        job_id = " ".join(f.get("job_id", "").split())[:60]
        added = None if role_ok else next((b for b in posted_open(r) if b["job_url"] == f.get("job_url")), None)
        if not role_ok and not added and safe_url(f.get("job_url")):  # the link, or the ID on it, may be a role that's on the page
            role_ok = fitcheck.resolve_role(r["id"], "", f["job_url"])[0] or (len(job_id) >= 5 and next(
                (x for x in store.roles(r["id"]) if x["id"].split("-", 1)[-1].lower() == job_id.lower()), None))
            if role_ok:
                f["role_id"] = role_ok["id"]
        if ask_block(u, r, f["role_id"] if role_ok else "", "" if role_ok else f.get("job_url", "")):
            return self.ask_form(handle, f={"role_id": f["role_id"] if role_ok else "", "job_url": f.get("job_url", "")})
        need_jd = not role_ok or len(role_ok["description"] or "") < fitcheck.SHORT_DESC
        jd = re.sub(r"\n{3,}", "\n\n", (f.get("job_desc") or "").replace("\r", "")).strip()
        if added:  # a role the referrer added: its title, and its job post when they pasted one
            f["job_title"] = added["title"]
            if len(added["description"] or "") >= JD_MIN:
                jd = added["description"]
        err = ""
        if not role_ok and not safe_url(f.get("job_url")):
            err = "Paste a job link that starts with http:// or https://." if f.get("job_url") or not f.get("role_id") \
                else "That role is no longer listed. Go back and pick another, or paste a job link."
        elif "resume" not in files and u["resume_file"] and (store.data_dir() / "resumes" / u["resume_file"]).exists():
            files["resume"] = (u["resume_name"] or "resume.pdf", (store.data_dir() / "resumes" / u["resume_file"]).read_bytes())
        if err:
            pass
        elif f.get("portfolio_url") and not safe_url(f["portfolio_url"]):
            err = "The GitHub or portfolio link must start with https://."
        elif "resume" not in files or not files["resume"][1].startswith(b"%PDF"):
            err = "Please attach your resume as a PDF."
        elif len(files["resume"][1]) > MAX_UPLOAD:
            err = "The resume is larger than 5 MB."
        elif not role_ok and not f.get("job_title", "").strip():
            err = "Add the job title, as the job post names it."
        elif not role_ok and not added and f.get("found_on") not in FOUND_ON:
            err = "Pick where you found the job."
        elif not role_ok and not added and jd and len(jd) < JD_MIN:
            err = "Paste the whole job description, or leave it empty."
        elif not role_ok and not added:
            job_id = job_id or careers.job_id_in(f["job_url"])
            jd = jd or careers.read_post(f["job_url"])
            jd = jd if len(jd) >= JD_MIN else ""
            if not jd and not job_id:
                err = f"We couldn't read that job post. Add its job ID or paste the job description, so {first_name(r['name'])} knows which job you mean."
        elif need_jd and len(jd) < JD_MIN:
            err = "Paste the whole job description: what the role does and what it needs."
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
            "cover_letter": f.get("cover_letter", ""), "portfolio_url": f.get("portfolio_url", ""),
        }
        vals = {k: v[:8000] for k, v in vals.items()}
        vals["job_desc"] = jd[:20000] if need_jd else ""
        vals["job_title"] = "" if role_ok else f.get("job_title", "").strip()[:200]
        vals["found_on"] = f.get("found_on", "") if f.get("found_on") in FOUND_ON and not added else ""
        vals["job_id"] = "" if added else job_id
        rid = store.run(
            f"INSERT INTO requests (referrer_id, candidate_id, created_at, {', '.join(vals)}, resume_file, resume_name) "
            f"VALUES (?, ?, ?, {', '.join('?' * len(vals))}, ?, ?)",
            [r["id"], u["id"], time.time(), *vals.values(), stored, Path(fname).name[:200]])
        threading.Thread(target=fitcheck.run, args=(rid,), daemon=True).start()
        notice(r["id"], rid, "asked", emailed=True)
        if r["notify_asks"]:
            who = " at ".join(x for x in (vals["current_title"], vals["current_company"]) if x)
            mailer.send(r["email"], f'New referral request from {u["name"]}',
                        f'Hi {first_name(r["name"])},\n\n{u["name"]}{f" ({who})" if who else ""} asked you for a referral for '
                        f'{self.role_name(r["id"], vals["role_id"], vals["job_url"], vals["job_title"])}{f" (job ID {vals['job_id']})" if vals["job_id"] else ""}.\n\n'
                        + ("RefSort is checking their resume against the role. " if role_ok or jd else "RefSort couldn't read that job post. ") +
                        f'See their request and fit score:\n{self.base_url()}/dashboard/r/{rid}\n\n'
                        f'Unsubscribe: {unsub_url(r["id"], "asks", self.base_url())}\n')
        self.redirect(f"/@{handle}/thanks")

    def role_name(self, referrer_id, role_id, job_url, title=""):
        role = store.q("SELECT title FROM roles WHERE referrer_id = ? AND id = ?", (referrer_id, role_id), one=True) if role_id else None
        return role["title"] if role else title or ("the role at " + job_url if job_url else "a role")

    def thanks(self, handle):
        if not self.user():
            return self.to_signup(f"/@{handle}")
        r = self.referrer(handle)
        if not r:
            return self.not_found()
        first, co = e(first_name(r["name"])), e(r["company"] or "the company")
        self.send(page("Sent", f'''<section class="card narrow"><span class="eyebrow">Done</span><h1>Request sent.</h1>
<h2 class="next-h">What happens next</h2><ol class="next"><li><b>{first} looks at it.</b> They see your resume, your note and how well you match the role.</li>
<li><b>We email you when {first} responds.</b> It also shows under the bell at the top. They may message you first if they need something.
No answer after 3 days? You can send {first} a reminder from My requests, twice at most.</li>
<li><b>{co}'s recruiting team takes it from there.</b> They usually email you directly. A referral helps, but doesn't guarantee an interview.</li></ol>
<div class="ctas"><a class="btn" href="/referrals?tab=sent">See my requests</a></div></section>'''
                       + self.feedback_box(self.user(), "ask_sent", "How easy was it to ask for a referral here?", f"/@{handle}/thanks"),
                       self.user()))

    def my_requests(self):
        u = self.need_user()
        if not u:
            return
        rows = store.q("SELECT q.*, r.name AS ref_name, r.handle, r.company FROM requests q JOIN users r ON r.id = q.referrer_id "
                       "WHERE q.candidate_id = ? ORDER BY q.created_at DESC", (u["id"],))
        store.run("UPDATE notices SET seen_at = ? WHERE user_id = ? AND kind NOT IN ('asked', 'reminded') AND seen_at IS NULL", (time.time(), u["id"]))
        items = []
        for q in rows:
            role = store.q("SELECT title FROM roles WHERE referrer_id = ? AND id = ?", (q["referrer_id"], q["role_id"]), one=True) \
                if q["role_id"] else None
            what = e(role["title"]) if role else e(q["role_title"]) if q["role_title"] else (f'<a href="{e(safe_url(q["job_url"]))}" target="_blank" rel="noopener">{e(q["job_title"]) or "job link"}</a>'
                                                  if safe_url(q["job_url"]) else "a role")
            hint = (f'<span class="hint">Check your email or Messages: {e(first_name(q["ref_name"]))} may have written to you.</span>'
                    if q["status"] == "waiting" else
                    '<span class="hint">The role is no longer on their careers page.</span>' if q["status"] == "expired" and q["expired_why"] == "role" else
                    '<span class="hint">No answer within a month.</span>' if q["status"] == "expired" else "")
            conv = store.q("SELECT id FROM conversations WHERE referrer_id = ? AND candidate_id = ?", (q["referrer_id"], u["id"]), one=True)
            hint += (f'<a class="hint" href="/messages/{conv["id"]}">Open your messages with {e(first_name(q["ref_name"]))}</a>' if conv else
                     f'<a class="hint" href="/@{e(q["handle"])}#message">Message {e(first_name(q["ref_name"]))}</a>')
            items.append(f'<div class="ask"><div class="bar{" fit" if q["status"] == "referred" else ""}"><div class="who">'
                         f'<b><i>You asked</i> {e(q["ref_name"])} ({e(q["company"])})</b><span>{what}</span>{hint}</div></div>'
                         f'<div class="meta"><span class="st {e(q["status"])}">{e(CANDIDATE_STATUS.get(q["status"], q["status"]))}</span>'
                         f'<span>Sent {ago(q["created_at"])}</span>{self.remind_button(u, q)}</div></div>')
        msg = {"sent": "Reminder sent.", "early": "You can't send a reminder yet.", "max": "You've sent both reminders for that request."
               }.get(self.query().get("reminded", ""), "")
        empty = ('<div class="empty"><b>Profile ready.</b> Paste a referrer\'s RefSort link to ask them.'
                 '<form method="get" action="/go" class="go-link"><input name="link" placeholder="refsort.com/@name" aria-label="A referrer\'s RefSort link" required>'
                 '<button class="btn small">Open</button></form>'
                 '<span class="small">There\'s no list of referrers to browse: each one chooses who gets their link. When someone offers to refer you, '
                 'or shares their page on LinkedIn, open it and pick a role.</span></div>')
        body = (f'<section><h1>My requests</h1>'
                f'<p class="muted">Where each one stands. We tell you when a referrer acts on one.</p>{flash(msg if msg == "Reminder sent." else "", "" if msg == "Reminder sent." else msg)}<div class="bars">'
                f'{"".join(items) or empty}</div></section>')
        if any(q["status"] == "referred" for q in rows):
            body += self.feedback_box(u, "referred", "You were referred. How did RefSort help?", "/referrals?tab=sent")
        if self.query().get("ready") == "1" and not rows:  # just finished setting up: a moment to celebrate, once
            body += ('<dialog class="party" id="party" aria-labelledby="party-title"><div class="party-card"><h2 id="party-title">Your profile is ready</h2>'
                     '<p class="muted">It goes with every request you send. Next: open a referrer\'s RefSort link and pick a role.</p>'
                     '<form method="dialog"><button class="btn">Got it</button></form></div></dialog><script src="/assets/party.js?v=3" defer></script>')
        self.send(page("My requests", body, u, here="/referrals?tab=sent"))

    def remind_button(self, u, q):
        """Up to REMIND_MAX reminders per open request, REMIND_GAP apart, starting REMIND_GAP after asking."""
        if q["status"] not in ("new", "reviewing"):
            return ""
        first = e(first_name(q["ref_name"]))
        left = REMIND_MAX - (q["reminders"] or 0)
        if left <= 0:
            return '<span class="muted">Reminded twice</span>'
        wait = max(q["created_at"], q["reminded_at"] or 0) + REMIND_GAP - time.time()
        if wait > 0:
            days = max(1, round(wait / 86400))
            return f'<span class="muted">You can remind {first} in {days} day{"s" if days != 1 else ""}</span>'
        return (f'<form method="post" action="/me/requests/{q["id"]}/remind" class="inline"><input type="hidden" name="csrf" value="{e(u["csrf"])}">'
                f'<button class="btn ghost small">Remind {first}</button></form>'
                f'<span class="muted small">{left} reminder{"s" if left != 1 else ""} left</span>')

    def remind(self, rid, f):
        u = self.need_user(f)
        if not u:
            return
        q = store.q("SELECT q.*, r.name ref_name, r.email ref_email, r.notify_asks FROM requests q JOIN users r ON r.id = q.referrer_id "
                    "WHERE q.id = ? AND q.candidate_id = ?", (rid, u["id"]), one=True)
        if not q or q["status"] not in ("new", "reviewing"):
            return self.redirect("/referrals?tab=sent")
        if (q["reminders"] or 0) >= REMIND_MAX:
            return self.redirect("/referrals?tab=sent&reminded=max")
        if max(q["created_at"], q["reminded_at"] or 0) + REMIND_GAP > time.time():
            return self.redirect("/referrals?tab=sent&reminded=early")
        store.run("UPDATE requests SET reminders = COALESCE(reminders, 0) + 1, reminded_at = ? WHERE id = ?", (time.time(), rid))
        notice(q["referrer_id"], rid, "reminded", emailed=True)
        if q["notify_asks"]:
            fit = json.loads(q["fit_json"]) if q["fit_json"] else {}
            score = f" Fit score: {q['fit_score']}." if q["fit_state"] == "done" and q["fit_score"] else ""
            mailer.send(q["ref_email"], f"{u['name']} is waiting on their referral request",
                        f"Hi {first_name(q['ref_name'])},\n\n{u['name']} sent you a reminder about their request for "
                        f"{self.role_name(q['referrer_id'], q['role_id'], q['job_url'], q['job_title'])}, sent {ago(q['created_at'])}.{score}\n\n"
                        f"A quick answer helps, even if it's no:\n{self.base_url()}/dashboard/r/{rid}\n\n"
                        f"Unsubscribe: {unsub_url(q['referrer_id'], 'asks', self.base_url())}\n")
        self.redirect("/referrals?tab=sent&reminded=sent")

    # ---------- accounts ----------
    def auth_page(self, kind, err="", f=None, door=None):
        """The sign-up or log-in form. Someone on their way to a referrer's page (`door` when it's shown at that page's own
        address) sees whose page it is above the form."""
        f = f or {}
        nxt = safe_next(f.get("next") or self.query().get("next", ""))
        hidden = f'<input type="hidden" name="next" value="{e(nxt)}">' if nxt else ""
        q = "?next=" + urllib.parse.quote(nxt) if nxt else ""
        if kind == "signup":
            # no name here: the profile step right after asks for it
            fields = (field("Email", "email", f.get("email", ""), "email", req=True) +
                      field("Password", "password", "", "password", req=True, attrs='minlength="8"', hint="At least 8 characters."))
            title = button = "Sign up"
            other = f'<span class="muted">Have an account?</span> <a href="/login{q}">Log in</a>'
            m = re.match(r"^/@([a-z0-9-]+)", nxt)
            r = door or (self.referrer(m.group(1)) if m else None)
            intro = '<p class="muted">Next you\'ll set up your page or your profile.</p>'
            if r:
                first = first_name(r["name"])
                title = f"Sign up to ask {first} for a referral" if r["accepting"] else f"Sign up to see {first}'s page"
                intro = (f'<div class="door-who">{self.whose(r, len(store.roles(r["id"])), "h2")}</div>'
                         + (f'<p class="muted small">{LI_GATE}</p>' if linkedin_signin() else ""))
            elif nxt == "/dashboard":
                title, intro = "Sign up to refer people", '<p class="muted">Next you\'ll set up your referral page.</p>'
            elif nxt == "/get-referred":
                title, intro = "Sign up to get referred", ('<p class="muted">Next you\'ll set up your profile. Then you\'ll see who can refer you.</p>'
                                                           + (f'<p class="muted small">{LI_GATE}</p>' if linkedin_signin() else ""))
        else:
            fields = field("Email", "email", f.get("email", ""), "email", req=True) + field("Password", "password", "", "password", req=True)
            title, button = "Log in", "Log in"
            other = (f'<span class="muted">New here?</span> <a href="/signup{q}">Sign up</a>'
                     f' <span class="muted">·</span> <a href="/forgot">Forgot your password?</a>')
            intro = ""
        side = "Your referral assistant."
        google = ((f'<a class="btn google" href="/auth/google{q}">{GOOGLE_LOGO}Continue with Google</a>' if google_signin() else "")
                  + (f'<a class="btn google" href="/auth/linkedin{q}">{LINKEDIN_LOGO}Continue with LinkedIn</a>' if linkedin_signin() else ""))
        google += '<div class="or"><span>or</span></div>' if google else ""
        if kind == "signup":
            other += ('<p class="muted small">By signing up you agree to the <a href="/terms">Terms</a> and the '
                      '<a href="/privacy">Privacy policy</a>.</p>')
        if door:  # the form posts to /signup by name: this page lives at the referrer's address
            first = first_name(door["name"])
            return self.seeker_page(door, f'''<h2>{e(title)}</h2>{google}<form method="post" action="/signup" class="grid">{hidden}{fields}
<button class="btn">{button}</button></form><p>{other}</p>{f'<p class="muted small">{LI_GATE}</p>' if linkedin_signin() else ""}''',
                                    button="Sign up to ask" if door["accepting"] else "Set up my profile")
        self.send(page(title, f'<section class="auth"><div class="side"><img src="/assets/symbol.svg" alt=""><div class="d">{side}</div></div>'
                       f'<div class="main"><h1>{e(title)}</h1>{intro}{flash(err=err)}{google}<form method="post" class="grid">'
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
            if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
                return self.auth_page("signup", "Please enter a valid email.", f)
            if store.q("SELECT 1 FROM users WHERE email = ?", (email,), one=True):
                return self.auth_page("signup", "That email already has an account. Log in instead.", f)
            store.run("INSERT INTO users (email, pw_hash, name, created_at, email_verified, signup_next) VALUES (?,?,'',?,0,?)",
                      (email, store.hash_pw(f["password"]), time.time(), nxt))
            r = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
            self.note_source(email)
            self.tell_admins_signup(email, "email and password (address not confirmed yet)", nxt)
            self.send_verify(r)
        token = store.new_session(r["id"])
        if not r["email_verified"]:
            to = "/check-email"
        elif not r["profile_done"]:
            to = "/profile" + ("?next=" + urllib.parse.quote(nxt) if nxt else "")
        else:
            to = nxt or ("/referrals" if r["gives_referrals"] else "/")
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
        self.sign_in_with("google", sub, email, claims.get("name"), nxt)

    def sign_in_with(self, provider, sub, email, name, nxt, picture=""):
        """Sign in (or sign up) someone whose email the provider has confirmed. provider is google or linkedin."""
        col = provider + "_sub"
        r = store.q(f"SELECT * FROM users WHERE {col} = ?", (sub,), one=True)
        if not r:
            r = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
            if r and not r["email_verified"]:
                # Someone may have signed up with this address without owning it: the provider proves the owner, so their password goes.
                store.run("UPDATE users SET pw_hash = ?, has_password = 0 WHERE id = ?", (store.hash_pw(secrets.token_urlsafe(32)), r["id"]))
                store.end_all_sessions(r["id"])
            if r:
                store.run(f"UPDATE users SET {col} = ?, email_verified = 1, name = CASE WHEN name = '' THEN ? ELSE name END WHERE id = ?",
                          (sub, (name or "")[:200], r["id"]))
            else:
                if limited("signup-ip", self.client_ip(), 5, 3600):
                    return self.auth_page("signup", "Too many sign-ups from this network. Try again in an hour.")
                name = (name or email.split("@")[0])[:200]
                store.run(f"INSERT INTO users (email, pw_hash, name, created_at, email_verified, {col}, has_password) "
                          "VALUES (?,?,?,?,1,?,0)", (email, store.hash_pw(secrets.token_urlsafe(32)), name, time.time(), sub))
                self.note_source(email)
                self.tell_admins_signup(email, {"google": "Google", "linkedin": "LinkedIn"}[provider], nxt)
            store.confirm_work_emails()  # a company account confirms the work email too
            r = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
        if provider == "linkedin":
            store.run("UPDATE users SET li_proof = '', li_name = '' WHERE li_proof = ? AND id != ?", (sub, r["id"]))
            store.run("UPDATE users SET li_proof = ?, li_name = ? WHERE id = ?", (sub, (name or "")[:200], r["id"]))
        if picture and not r["profile_done"] and not r["photo_file"]:
            photos.from_linkedin(r["id"], picture)  # filled in on the profile form, where they can keep, change or remove it
        token = store.new_session(r["id"])
        to = (("/profile" + ("?next=" + urllib.parse.quote(nxt) if nxt else "")) if not r["profile_done"] else
              nxt or ("/referrals" if r["gives_referrals"] else "/"))
        self.send_response(303)
        self.send_header("Location", to)
        self.send_header("Set-Cookie", session_cookie(token))
        self.send_header("Set-Cookie", f'{provider[0]}si=; Path=/auth/{provider}; Max-Age=0; HttpOnly; SameSite=Lax{"; Secure" if SECURE else ""}')
        if SECURE:
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---------- Sign in with LinkedIn (OpenID Connect: name, email and photo; nothing else from LinkedIn) ----------
    def linkedin_start(self, photo=""):
        """Sign in, or (photo) someone already signed in fetching their LinkedIn photo, or (verify) confirming their name; -ask returns to
        the job seeker's form."""
        if not linkedin_signin():
            return self.redirect("/login")
        state = secrets.token_urlsafe(24)
        nxt = safe_next(self.query().get("next", ""))
        url = "https://www.linkedin.com/oauth/v2/authorization?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": os.environ["LINKEDIN_CLIENT_ID"],
            "redirect_uri": self.base_url() + "/auth/linkedin/callback", "scope": "openid profile email", "state": state})
        val = state + "." + (photo or base64.urlsafe_b64encode(nxt.encode()).decode().rstrip("=") or "-")
        self.redirect(url, f'lsi={val}; Path=/auth/linkedin; Max-Age=600; HttpOnly; SameSite=Lax{"; Secure" if SECURE else ""}')

    def linkedin_callback(self):
        qy = self.query()
        c = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        parts = c["lsi"].value.split(".") if "lsi" in c else []
        if len(parts) != 2 or not secrets.compare_digest(qy.get("state", ""), parts[0]):
            return self.auth_page("login", "That LinkedIn sign-in expired. Try again.")
        to = parts[1][len("verify-at-"):] if len(parts) == 2 and parts[1].startswith("verify-at-") else ""
        to = to if HANDLE_RE.fullmatch(to) else ""
        me, side = None, "candidate" if parts[1].endswith("-ask") or to else "referrer"
        own = parts[1] in ("photo", "photo-ask", "verify", "verify-ask") or bool(to)
        if own:
            me = self.need_user(profile=False)
            if not me:
                return
            if "code" not in qy:
                return self.photo_done(me, "cancelled", side, to)
        nxt = "" if own or parts[1] == "-" else safe_next(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)).decode())
        if "code" not in qy:
            return self.auth_page("login", "LinkedIn sign-in was cancelled.")
        try:
            body = urllib.parse.urlencode({
                "grant_type": "authorization_code", "code": qy["code"], "client_id": os.environ["LINKEDIN_CLIENT_ID"],
                "client_secret": os.environ["LINKEDIN_CLIENT_SECRET"],
                "redirect_uri": self.base_url() + "/auth/linkedin/callback"}).encode()
            req = urllib.request.Request("https://www.linkedin.com/oauth/v2/accessToken", body, method="POST",
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=20) as r:
                tok = json.load(r)
            # Ask LinkedIn itself who this is, with the token it just gave us, instead of reading the ID token.
            req = urllib.request.Request("https://api.linkedin.com/v2/userinfo",
                                         headers={"Authorization": "Bearer " + tok["access_token"]})
            with urllib.request.urlopen(req, timeout=20) as r:
                info = json.load(r)
        except Exception:
            if me:
                return self.photo_done(me, "failed", side, to)
            return self.auth_page("login", "Couldn't finish signing in with LinkedIn. Try again.")
        if me:  # only the photo and the name: the rest of what LinkedIn sent is dropped, and who is signed in doesn't change
            proof = self.prove_name(me, str(info.get("sub", "")), str(info.get("name") or ""))
            if parts[1].startswith("verify"):
                if proof == "verified" and info.get("picture") and not me["photo_file"]:
                    photos.from_linkedin(me["id"], info["picture"])
                return self.photo_done(me, proof, side, to)
            return self.photo_done(me, "none" if not info.get("picture") else
                                   "saved" if photos.from_linkedin(me["id"], info["picture"]) else "failed", side)
        email, sub = (info.get("email") or "").lower(), str(info.get("sub", ""))
        if not email or not sub or info.get("email_verified") not in (True, "true"):
            return self.auth_page("login", "Your LinkedIn account has no confirmed email. Sign up with email and a password instead.")
        self.sign_in_with("linkedin", sub, email, info.get("name"), nxt, info.get("picture"))

    def prove_name(self, u, sub, name):
        """Keep LinkedIn's name for someone as proof, when it is the name on their profile. One LinkedIn account proves one person here."""
        if not u["name"] and name:  # nothing filled in yet, so LinkedIn's name is the one to start from, as at sign-up
            store.run("UPDATE users SET name = ? WHERE id = ?", (name[:200], u["id"]))
            u = self.reload_user()
        if not sub or not same_name(name, u["name"]):
            if sub and name:  # kept so they can ask for a manual check: name changes and other spellings are fine
                store.run("UPDATE users SET li_seen_sub = ?, li_seen_name = ? WHERE id = ?", (sub, name[:200], u["id"]))
            return "other-name"
        if store.q("SELECT 1 FROM users WHERE id != ? AND (li_proof = ? OR linkedin_sub = ?)", (u["id"], sub, sub), one=True):
            return "taken"
        store.run("UPDATE users SET li_proof = ?, li_name = ? WHERE id = ?", (sub, name[:200], u["id"]))
        return "verified"

    def photo_done(self, u, how, side="referrer", to=""):
        if to:
            return self.redirect(f"/@{to}/ask?li={how}")
        self.redirect(f"/profile?as={side}&photo={how}" if side == "candidate" or not u["profile_done"] else f"/account?photo={how}")

    def photo(self, name):
        """A photo, for its owner, anyone who can open their live page, and the people they asked for a referral or wrote to."""
        r = store.q("SELECT * FROM users WHERE photo_file = ?", (name,), one=True) if photos.NAME_RE.fullmatch(name) else None
        me = self.user()
        if not r or not ((r["gives_referrals"] and r["profile_done"] and page_live(r)) or (me and (me["id"] == r["id"] or store.q(
                "SELECT 1 FROM requests WHERE referrer_id = ? AND candidate_id = ? UNION SELECT 1 FROM conversations WHERE referrer_id = ? AND candidate_id = ?",
                (me["id"], r["id"]) * 2, one=True)))):
            return self.not_found()
        p = photos.folder() / name
        if not p.exists():
            return self.not_found()
        self.send(p.read_bytes(), ctype="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    # ---------- a candidate's own profile resume ----------
    def own_resume(self):
        u = self.need_user(profile=False)
        if not u:
            return
        p = store.data_dir() / "resumes" / (u["resume_file"] or "")
        if not u["resume_file"] or not p.exists():
            return self.not_found()
        safe = re.sub(r"[^\w.-]", "_", u["resume_name"] or "resume.pdf")
        self.send(p.read_bytes(), ctype="application/pdf", headers={"Content-Disposition": f'attachment; filename="{safe}"'})

    # ---------- broadcasts: referrers tell candidates which roles they can refer for ----------
    def broadcast_card(self, u):
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        mine = store.q("SELECT * FROM broadcasts WHERE user_id = ? AND closed = 0 ORDER BY created_at DESC", (u["id"],))
        rows = "".join(
            f'<li><b>{e(b["title"])}</b> <span class="muted">· {ago(b["created_at"])}</span>'
            f'<form method="post" action="/broadcasts/{b["id"]}/close" class="inline">{csrf}<button class="link">Close</button></form></li>'
            for b in mine)
        return f"""<section class="card" id="broadcast">{f'<h2>Your open broadcasts</h2><ul class="mine">{rows}</ul><h2 style="margin-top:26px">Broadcast another</h2>' if rows else "<h2>What can you refer for?</h2>"}
<form method="post" action="/broadcasts" class="grid">{csrf}
{field("Role", "title", "", req=True, hint="e.g. Senior Backend Engineer, Payments")}
{field("Job post link", "job_url", "", "url", req=True, hint="The public job post, so candidates can read it first. A LinkedIn job link works.")}
{field("Location", "location", "", hint="Optional. e.g. Bangalore or Remote (India)")}
{field("Job description", "description", "", "textarea", hint="Optional, but it helps. Copy the whole job post here once, so nobody who asks has to, and each resume is checked against it.")}
{field("A note for candidates", "note", "", "textarea", hint="Optional. Who you'd love to hear from.")}
<div><button class="btn dark">Broadcast this role</button></div></form></section>"""

    def broadcast_submit(self, f):
        u = self.need_user(f, referrer=True)
        if not u:
            return
        if not f.get("title") or not safe_url(f.get("job_url")):
            return self.posts_page(err="Add the role and a job post link that starts with https://.")
        if not job_link_ok(u, f["job_url"]):
            co = u["company"] or "your company"
            return self.posts_page(err=f"That link doesn't look like a job post from {co}. Use the posting on {co}'s own site, "
                                       "its job board (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday, Darwinbox, Oracle) or LinkedIn Jobs.")
        if limited("broadcast", u["id"], 10, 86400):
            return self.posts_page(err="That's 10 roles posted today. Try again tomorrow.")
        if store.q("SELECT COUNT(*) FROM broadcasts WHERE user_id = ? AND closed = 0", (u["id"],), one=True)[0] >= 20:
            return self.posts_page(err="You have 20 roles posted. Close one first.")
        jd = re.sub(r"\n{3,}", "\n\n", (f.get("description") or "").replace("\r", "")).strip()
        if jd and len(jd) < JD_MIN:
            return self.posts_page(err="Paste the whole job description, or leave it empty.")
        store.run("INSERT INTO broadcasts (user_id, title, job_url, location, note, description, created_at) VALUES (?,?,?,?,?,?,?)",
                  (u["id"], f["title"][:200], f["job_url"][:1000], f.get("location", "")[:120], f.get("note", "")[:1000], jd[:20000], time.time()))
        self.redirect("/referrals?tab=posts#broadcast")

    def broadcast_close(self, bid, f):
        u = self.need_user(f, referrer=True)
        if u:
            store.run("UPDATE broadcasts SET closed = 1 WHERE id = ? AND user_id = ?", (bid, u["id"]))
            self.redirect("/referrals?tab=posts#broadcast")

    def contact_page(self, f=None, err="", sent=False):
        """A form that sends from the site itself."""
        u, f = self.user(), f or {}
        if sent:
            body = ('<section class="card narrow"><h1>Message sent.</h1><p class="muted">Thanks for writing. We\'ll reply to the email address you gave.</p>'
                    '<p><a class="btn ghost" href="/">Back to RefSort</a></p></section>')
        else:
            csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">' if u else ""
            body = f"""<section class="card narrow"><h1>Contact us</h1>{flash("", err)}
<p class="muted">A question, a problem or something you'd like changed? Write it here.</p>
<form method="post" action="/contact" class="grid">{csrf}{field("Your email", "email", f.get("email", u["email"] if u else ""), "email", req=True, hint="So we can reply.")}
{field("Message", "message", f.get("message", ""), "textarea", req=True, attrs="maxlength=4000")}
<div class="hp" aria-hidden="true">{field("Leave this empty", "website", attrs="tabindex=-1 autocomplete=off")}</div>
<div><button class="btn">Send message</button></div></form></section>"""
        self.send(page("Contact", body, u, here="/contact", index=True, desc="How to reach the people behind RefSort."), 400 if err else 200)

    def contact_submit(self, f):
        u = self.user()
        if u and not self.need_user(f, profile=False, verified=False):
            return
        email, text = f.get("email", ""), f.get("message", "")[:4000]
        if f.get("website"):  # a bot filled in the hidden box
            return self.contact_page(sent=True)
        if not re.fullmatch(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+", email) or len(email) > 200:
            return self.contact_page(f, "Check your email address, so we can reply.")
        if len(text) < 5:
            return self.contact_page(f, "Write your message first.")
        if limited("contact", self.client_ip(), 5, 3600) or limited("contact-all", "", 60, 3600):
            return self.contact_page(f, "Too many messages for now. Try again in an hour.")
        who = f"Signed in as {u['name'] or 'no name yet'}, account {u['id']}." if u else "Not signed in."
        if not mailer.send_now(CONTACT, "Message from the RefSort contact form", f"{text}\n\n---\nFrom: {email}\n{who}\n", reply_to=email):
            return self.contact_page(f, "That didn't send. Your message is still below; try again in a few minutes.")
        self.contact_page(sent=True)

    # ---------- privacy policy and terms ----------
    def legal(self, kind):
        contact = '<a href="/contact">contact form</a>' if CONTACT else "Contact link on the homepage"
        if kind == "privacy":
            title = "Privacy policy"
            body = f"""<p class="muted">Last updated 29 December 2026.</p>
<p>RefSort lets employees take referral requests on a page of their own, and lets candidates ask them there. This page says what
we keep, who sees it, and how to remove it. The short version: an ask goes only to the person you send it to; we don't sell data,
show ads or use tracking cookies, and the usage counts we keep never leave RefSort.</p>
<h2>What we keep</h2>
<ul><li><b>Posted roles:</b> a role a referrer posts is shown first on their public page, until they close it or for 60 days.</li>
<li><b>Your profile resume:</b> if you're asking for referrals, the resume (we read your current job title from it, which you can change), GitHub or portfolio link, brief and the role you want
on your profile. They are sent only with the asks you choose to send, never shown publicly.</li>
<li><b>Your account:</b> name and email. When you make an account, RefSort's operator gets an email with your name, your email address, how
you signed up and whether you came to refer people or get referred. Your password is stored only as a salted hash. If you sign in with Google, we receive
your name, email and Google account ID, and nothing from your Gmail, Drive or contacts. If you sign in with LinkedIn, we receive
your name, email, LinkedIn account ID and profile photo, and nothing else from LinkedIn: not your connections or messages. If that name
matches your profile, your photo shows a tick that means "name confirmed with LinkedIn". You can also add the tick from your account page.</li>
<li><b>Your photo:</b> optional. It comes from your LinkedIn sign-in or your own upload, and you can change or remove it under
Account. If you refer people, it's public on your page. If you ask for referrals, only the people you ask or write to see it. It's never
part of the fit check. We keep a small copy without the location or camera details a photo file can carry.</li>
<li><b>Your profile:</b> LinkedIn link, title, company, team and location. Referrers can add a work email, which we use once
to confirm where they work.</li>
<li><b>Referral asks:</b> what a candidate sends with an ask: resume, note, expected pay, notice period, job link and contact
details, plus the fit check RefSort writes about it and the referrer's status and notes.</li>
<li><b>Imported asks:</b> if a referrer uploads their LinkedIn data export, we keep only the conversations that mention a referral.
The rest of the file is read and discarded, never stored.</li>
<li><b>Usage counts:</b> which pages are opened, where on a page people click (the position and the link or button
label, never anything typed), whether someone moved the mouse, touched, scrolled or pressed a key (a yes or no, to tell people from
bots), the kind of device, and the site or RefSort link that brought the visitor. RefSort records this itself, without cookies,
under an anonymous ID that changes every day. When you're signed in, it's linked to your account so we can see whether people come
back. It's kept for 90 days and never shared. If you make an account, we
keep the site or link that brought you with it.</li>
<li><b>Messages to us:</b> what you write in the contact form, and the email address you give, reach us by email.</li>
<li><b>Ratings:</b> if you answer a one-tap "how was it?" question, your rating and comment.</li>
<li><b>Server logs:</b> the page address of each request, kept briefly to keep the site running.</li></ul>
<h2>Who sees it</h2>
<ul><li><b>A referrer's page is public:</b> name, photo, title, company, team, the text they write and their company's open roles. The
work email itself is never shown, only its domain, like @acme.com.</li>
<li><b>An ask is private:</b> only the referrer you sent it to, and you, can see it, its resume and your photo.</li>
<li><b>RefSort's operator</b> can reach the database to run and fix the service, and sees overall counts. Apart from
the email about each new account, we look at individual records only to fix a problem, stop abuse or answer you.</li>
<li><b>Services we use to run RefSort,</b> each only for its job:
<ul><li>Fly.io hosts the site and the database, on encrypted disks.</li>
<li>Resend sends our emails.</li>
<li>Google handles "Sign in with Google", and LinkedIn handles "Sign in with LinkedIn".</li>
<li>Anthropic, when the fit check uses Claude, reads the ask, its resume and the open roles to score the fit. Under Anthropic's API
terms, that data isn't used to train its models.</li></ul></li></ul>
<p>We never sell your data or share it for advertising.</p>
<h2>Emails</h2>
<p>We send emails to confirm your address, reset a password, tell a referrer about a new ask, tell a candidate when a referrer
acts on their ask, and say when you have unread messages. You can turn off the emails about asks under Account.</p>
<h2>Cookies</h2>
<p>One cookie keeps you signed in, and short-lived ones protect "Sign in with Google" and "Sign in with LinkedIn". There are no advertising or tracking cookies.</p>
<h2>How long we keep it, and deleting it</h2>
<p>We keep your data while you have an account. "Delete my account" at the bottom of your profile, there from the moment you sign up, removes your profile, your page,
every ask you sent or received and their resumes, straight away. Daily backups are kept for 5 days, so deleted data is gone from
them within 5 days.</p>
<h2>Your rights</h2>
<p>You can see and correct your profile at any time, and delete everything yourself. For a copy of your data, or any other
privacy question, use the {contact}.</p>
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
<li>If you take referrals, you must work at the company you name. If you add a work email, it must be yours.</li></ul>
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
aren't a hiring decision. When AI reads a resume, people who already fit get a small plus for some colleges and employers that select
hard. It only affects the order: it never decides whether someone fits, and nobody loses points for going elsewhere.</p>
<h2>Ending things</h2>
<p>You can delete your account at any time from your profile. We may hide a page or close an account that breaks these terms or
misstates who someone works for.</p>
<h2>No guarantees</h2>
<p>RefSort is provided as it is, without warranties, and we may change or stop it. As far as the law allows, we aren't liable for
indirect losses, or for decisions referrers, candidates or companies make.</p>
<h2>Changes and contact</h2>
<p>If these terms change in a way that matters, we'll email account holders first. Questions: use the {contact}.</p>"""
        self.send(page(title, f'<section class="card legal"><span class="eyebrow">RefSort</span><h1>{title}</h1>{body}</section>', self.user(),
                       here=f"/{kind}", index=True))

    # ---------- email confirmation and password reset ----------
    def send_verify(self, u):
        link = f'{self.base_url()}/verify?t={store.new_token(u["id"], "verify", 48)}'
        mailer.send(u["email"], "Confirm your email for RefSort",
                    f'Hi {first_name(u["name"])},\n\nConfirm your email to start using RefSort:\n{link}\n\n'
                    "The link works for 48 hours. If you didn't sign up, ignore this email.\n")

    def verify(self):
        uid = store.use_token(self.query().get("t", ""), "verify")
        if not uid:
            return self.send(page("Link expired", '<section class="card narrow"><h1>That link has expired or was already used.</h1>'
                                  '<p>Log in and use "Send it again" at the top of the page for a new one.</p></section>', self.user()), 400)
        store.run("UPDATE users SET email_verified = 1 WHERE id = ?", (uid,))
        u = self.reload_user()
        if not u or not u["profile_done"]:
            sn = safe_next(u["signup_next"] or "") if u else ""
            nxt = "/profile" + ("?next=" + urllib.parse.quote(sn) if sn else "")
        else:
            nxt = "/referrals" if u["gives_referrals"] else "/"
        if u and not u["profile_done"]:  # straight on to the form, not a page whose only job is a Continue button
            return self.redirect(nxt + ("&" if "?" in nxt else "?") + "confirmed=1")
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
        msg = ("Your page now shows a verified badge with your company." if live else
               "Your page now shows a verified badge with this email's domain.")
        self.send(page("Work email confirmed", '<section class="card narrow"><span class="eyebrow">Done</span><h1>Work email confirmed.</h1>'
                       f'<p>{e(msg)}</p><p><a class="btn" href="{"/profile#company" if u and not live else "/referrals" if u else "/login"}">Continue</a></p></section>', u))

    def verify_work_resend(self, f):
        u = self.need_user(f, referrer=True)
        if not u:
            return
        if u["work_email"] and not u["work_verified"] and not limited("work-resend", u["id"], 3, 3600):
            self.send_work_verify(u)
            return self.dashboard(msg=f'Sent a new link to {u["work_email"]}.')
        self.dashboard(err="You've asked for 3 emails this hour. Check your spam folder, or try again later.")

    def badge(self, r):
        """What a referrer's page shows about where they work: nothing unconfirmed, the work email's domain once it is
        confirmed, and the company too when it matches that domain."""
        if not works_there(r):
            return ""
        dom = e(store.email_domain(r["work_email"]))
        if r["company_ok"]:
            return f'<p class="verified">✓ Works at {e(r["company"])} · verified @{dom} email</p>'
        return f'<p class="verified">✓ Verified work email · @{dom}</p>'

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
            pick = (f'<p><b>Which company are you at?</b> People with an @{e(domain)} email are listed at '
                    f'<b>{e(", ".join(known[:5]))}</b>.</p>'
                    f'<form method="post" action="/profile/company" class="actions">{csrf}{buttons}</form>'
                    f'<p class="muted small">Or keep <b>{e(u["company"])}</b>; your page stays live either way.</p>')
        if row and row["status"] == "rejected":
            return (f'<div class="work-note" id="company"><b>{e(u["company"])} doesn\'t seem to use @{e(domain)}.</b> Your page is live, '
                    'and shows your verified email domain without the company. Check the company name below, '
                    'or use the work email you have at that company.' + pick + '</div>')
        if pick:
            return f'<div class="work-note" id="company">{pick}</div>'
        return ""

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
        """A tip for referrers without a confirmed work email: confirming one adds a badge candidates trust."""
        if not u["gives_referrals"] or u["work_verified"] or is_admin(u):
            return ""
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        if not u["work_email"]:
            return ('<div class="work-note"><b>Add your work email.</b> Until you confirm one, candidates see '
                    '"Not yet verified" on your page, and it stays out of search. '
                    '<a href="/profile#work">Add your work email</a></div>')
        return (f'<div class="work-note"><b>Confirm your work email to remove the "Not yet verified" label.</b> We sent a link to '
                f'<b>{e(u["work_email"])}</b>. <form method="post" action="/verify-work/resend" class="inline">{csrf}'
                '<button class="link">Send it again</button></form> · <a href="/profile#work">Change it</a></div>')

    def check_email(self, err=""):
        """Where new accounts wait until they click the link in their confirmation email."""
        u = self.user()
        if not u:
            return self.redirect("/login")
        if u["email_verified"]:
            return self.redirect("/profile" if not u["profile_done"] else "/referrals" if u["gives_referrals"] else "/")
        sent = self.query().get("sent")
        note = (flash("Sent. The new link replaces the old one.") if sent == "1" else
                flash(err="You've asked for 3 emails this hour. Check your spam folder, or try again later.") if sent == "limit" else flash(err=err) if err else "")
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        side = self.profile_mode(u, safe_next(u["signup_next"] or ""), {})
        then = {"candidate": "your profile", "referrer": "your referral page"}.get(side, "your profile or your referral page")
        body = f"""<section class="card narrow check-email"><span class="eyebrow">Step 2 of 3</span>
<h1>Check your email.</h1>{note}
<p>We sent a link to <b>{e(u["email"])}</b>. Click it and you'll go straight to setting up {then}.</p>
<p class="muted small">It can take a minute. Not there? Check your spam or promotions folder. The link works for 48 hours.</p>
<div class="actions"><form method="post" action="/verify/resend">{csrf}<button class="btn dark">Send it again</button></form>
<form method="post" action="/logout">{csrf}<button class="link">Wrong email? Log out and sign up again</button></form></div>
<p class="muted small">Leave this page open: it moves on by itself once you've clicked the link.</p></section>
<script src="/assets/wait.js" defer></script>""" + self.delete_box(u, quiet=True, err=err)
        self.send(page("Check your email", body, u, bar=False), 400 if err else 200)

    def forgot_page(self, msg="", err=""):
        self.send(page("Reset password", f'<section class="card narrow"><h1>Reset your password</h1>{flash(msg, err)}'
                       '<p class="muted">We\'ll email you a link to choose a new one.</p>'
                       f'<form method="post" action="/forgot" class="grid">{field("Email", "email", (self.user() or {"email": ""})["email"], "email", req=True)}'
                       '<div><button class="btn">Email me a link</button></div></form></section>', self.user()))

    def forgot_submit(self, f):
        email = f.get("email", "").lower()
        if limited("forgot-ip", self.client_ip(), 5, 3600) or limited("forgot-email", email, 3, 3600):
            return self.forgot_page(err="Too many requests. Try again in an hour.")
        u = store.q("SELECT * FROM users WHERE email = ?", (email,), one=True)
        if u:
            link = f'{self.base_url()}/reset?t={store.new_token(u["id"], "reset", 1)}'
            mailer.send(u["email"], "Reset your RefSort password",
                        f'Hi {first_name(u["name"])},\n\nChoose a new password here:\n{link}\n\n'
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
        self.redirect("/referrals", session_cookie(store.new_session(uid)))

    # ---------- profile (first step after sign-up) ----------
    def profile_mode(self, u, nxt, f):
        """candidate (asks for referrals), referrer (has a page), or '' when a new person hasn't said yet."""
        want = f.get("as") or self.query().get("as", "")
        if want in ("candidate", "referrer"):
            return want
        if nxt.startswith(("/@", "/get-referred", "/me", "/find", "/referrals?tab=sent")):
            return "candidate"
        if nxt.startswith(("/dashboard", "/referrals")):
            return "referrer"
        if u["profile_done"]:
            return "referrer" if side_of(u) == "refer" else "candidate"
        return ""

    def side_card(self, u, asker):
        """Which side they're on, and the one button that changes it. It stays on Account; the menu and pages change."""
        if asker:
            now, why, to, go = ("Get referred", "Find people who can refer you, and follow your requests.", "referrer", "Switch to Refer people")
        elif u["gives_referrals"]:
            now, why, to, go = ("Refer people", "Read the requests people send you, best fit first.", "candidate", "Switch to Get referred")
        else:
            now, why, to, go = ("Refer people", "Fill this in to get a page where people can ask you for a referral.", "candidate", "Back to Get referred")
        return (f'<section class="card narrow side-card"><div><span class="eyebrow">You\'re using RefSort to</span><h2>{now}</h2><p class="muted">{why}</p></div>'
                f'<a class="btn dark" href="/profile?as={to}">{go}</a></section>')

    def settings_card(self, u, asker):
        now = u["theme"] if u["theme"] in ("dark", "auto") else "light"
        look = "".join(f'<button name="theme" value="{k}"{" class=active aria-pressed=true" if k == now else " aria-pressed=false"}>{label}</button>'
                       for k, label in (("light", "Light"), ("dark", "Dark"), ("auto", "Match my device")))
        mails = f'<div class="setting"><b>Emails</b>{notify_toggle(u, "/account", "updates" if asker or not u["gives_referrals"] else "asks")}</div>'
        if u["gives_referrals"] and not asker:
            opts = "".join(f'<option value="{n}"{" selected" if (u["ask_limit"] or 0) == n else ""}>{label}</option>'
                           for n, label in ((5, "5 a week"), (10, "10 a week"), (20, "20 a week"), (50, "50 a week"), (0, "No limit")))
            known = u["who_asks"] == "known"
            pick = "".join(f'<button name="who" value="{k}"{" class=active aria-pressed=true" if on else " aria-pressed=false"}>{label}</button>'
                           for k, label, on in (("known", "Only people I know", known), ("open", "Open to anyone", not known)))
            token = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
            mails += (f'<div class="setting" id="who-asks"><b>Who can ask me</b><form method="post" action="/profile/who-asks" class="switch">{token}{pick}</form>'
                      + ('<small>Your link ends in random characters, so nobody can guess it from your name, and search engines are asked not to list it. '
                         'Anyone you give it to can ask. If it gets passed around, reset it: the old link stops working straight away.</small>'
                         f'<form method="post" action="/profile/who-asks" class="inline">{token}<button class="link" name="who" value="reset">Reset my link</button></form>'
                         if known else
                         '<small>Search engines can list your page. Switching to "Only people I know" gives you a new private link, and your current link stops working.</small>')
                      + '</div>')
            mails += (f'<div class="setting"><b>New requests</b><form method="post" action="/profile/ask-limit" class="inline">'
                      f'<input type="hidden" name="csrf" value="{e(u["csrf"])}"><select name="ask_limit" aria-label="New requests a week">{opts}</select> '
                      f'<button class="btn small dark">Save</button></form><small>When a week is full, your page asks people to come back later. '
                      f'{week_count(u)} in the last 7 days.</small></div>')
        data = ('<div class="setting"><b>Your data</b><span><a href="/account/export">Download my data</a> (profile, requests and messages, as a file)'
                + ('</span><form method="post" action="/profile/resume/delete" class="inline">'
                   f'<input type="hidden" name="csrf" value="{e(u["csrf"])}"><button class="link">Delete just my resume</button></form>'
                   '<small>Removes the resume on your profile. Requests you already sent keep the copy that went with them, until you delete your account.</small>'
                   if asker and u["resume_file"] else "</span>") + '</div>')
        mails += data
        return (f'<section class="card narrow" id="settings"><h2>Settings</h2><div class="setting"><b>Appearance</b><form method="post" action="/profile/theme" class="switch">'
                f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">{look}</form></div>{mails}<div class="setting"><b>Help</b><span>{FOOTER}</span></div></section>')

    def who_asks_submit(self, f):
        """Only people I know / Open to anyone, or a new private link. Going private or resetting replaces the link;
        opening up keeps it, so links already shared go on working."""
        u = self.need_user(f, referrer=True)
        if not u:
            return
        who = f.get("who")
        if who == "open":
            store.run("UPDATE users SET who_asks = 'open' WHERE id = ?", (u["id"],))
        elif who == "reset" or who == "known" and u["who_asks"] != "known":
            store.run("UPDATE users SET who_asks = 'known', handle = ? WHERE id = ?",
                      (make_handle(u["linkedin_url"], u["name"], u["id"], private=True), u["id"]))
            return self.redirect("/account?link=new#settings")
        self.redirect("/account#settings")

    def export_data(self):
        """Everything RefSort holds about someone, as one JSON file: no passwords, tokens or other people's private notes about them."""
        u = self.need_user(profile=False)
        if not u:
            return
        hidden = {"pw_hash", "csrf", "gmail_token", "li_proof", "linkedin_sub", "google_sub", "li_seen_sub"}
        clean = lambda r: {k: r[k] for k in r.keys() if k not in hidden}
        sent = store.q("SELECT q.created_at, q.status, q.job_url, q.cover_letter, q.expected_pay, q.notice_period, r.name AS referrer, r.company "
                       "FROM requests q JOIN users r ON r.id = q.referrer_id WHERE q.candidate_id = ?", (u["id"],))
        got = store.q("SELECT * FROM requests WHERE referrer_id = ?", (u["id"],))
        convs = store.q("SELECT * FROM conversations WHERE referrer_id = ? OR candidate_id = ?", (u["id"], u["id"]))
        msgs = store.q("SELECT m.conversation_id, m.sender_id = ? AS from_me, m.body, m.created_at FROM messages m JOIN conversations c "
                       "ON c.id = m.conversation_id WHERE c.referrer_id = ? OR c.candidate_id = ? ORDER BY m.created_at", (u["id"], u["id"], u["id"]))
        out = {"exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "profile": clean(u),
               "requests_sent": [dict(x) for x in sent], "requests_received": [clean(x) for x in got],
               "broadcasts": [dict(x) for x in store.q("SELECT * FROM broadcasts WHERE user_id = ?", (u["id"],))],
               "conversations": [dict(x) for x in convs], "messages": [dict(x) for x in msgs]}
        self.send(json.dumps(out, indent=1, default=str).encode(), ctype="application/json",
                  headers={"Content-Disposition": 'attachment; filename="refsort-my-data.json"', "Cache-Control": "no-store"})

    def theme_submit(self, f):
        u = self.need_user(f)
        if u:
            store.run("UPDATE users SET theme = ? WHERE id = ?", (f.get("theme") if f.get("theme") in ("dark", "auto") else "", u["id"]))
            self.redirect("/account#settings")

    def delete_box(self, u, quiet=False, err=""):
        """Delete my account. quiet: a closed line under the sign-up steps, for people who haven't finished."""
        confirm = (field("Type your password to confirm", "password", "", "password", req=True) + '<p class="small"><a href="/forgot">Forgot your password?</a></p>'
                   if u["has_password"] else field("Type your email to confirm", "confirm_email", "", "email", req=True, hint=u["email"]))
        form = (f'<form method="post" action="/account/delete" class="grid"><input type="hidden" name="csrf" value="{e(u["csrf"])}">{confirm}'
                '<div><button class="btn danger">Delete my account and data</button></div></form>')
        if quiet:
            opened = " open" if err.endswith("nothing was deleted.") else ""
            return (f'<section class="narrow quiet-delete" id="delete"><details{opened}><summary>Changed your mind? Delete my account</summary>'
                    f'<p class="muted">Removes your account and anything you\'ve added. This can\'t be undone.</p>{form}</details></section>')
        return ('<section class="card narrow danger-zone" id="delete"><span class="eyebrow">Your data</span><h2>Delete my account</h2>'
                '<p class="muted">Removes your profile, your page and its roles, every ask you sent or received with their resumes, '
                f'and your Gmail link. This can\'t be undone.</p>{form}</section>')

    def profile_page(self, msg="", err="", f=None, party=False):
        u = self.need_user(profile=False)
        if not u:
            return
        f = f or {}

        def v(k):
            return f.get(k, u[k] or "")
        first = not u["profile_done"]
        nxt = safe_next(f.get("next") or self.query().get("next", "") or (u["signup_next"] if first else "") or "")
        if not msg and not err:
            how = self.query().get("photo")
            msg = TAKING.get(self.query().get("taking", "")) or ("Resume deleted." if self.query().get("resume") == "deleted" else "Your page has a new private link. The old one no longer works." if self.query().get("link") == "new" else "") or ("Your LinkedIn photo is added." if how == "saved" else "Verified. Your photo now has a tick." if how == "verified" else "Email confirmed." if first and self.query().get("confirmed") else "")
            err = {"none": "LinkedIn didn't share a photo. It may be missing or hidden on your LinkedIn profile. You can upload one instead.",
                   "failed": "Couldn't get your photo from LinkedIn. Try again, or upload one.",
                   "other-name": "The name on that LinkedIn account isn't the one on your profile. Change your name here to match it and save, then verify again.",
                   "taken": "That LinkedIn account already verifies someone else on RefSort.",
                   "cancelled": "LinkedIn was cancelled, so nothing changed."}.get(how, "")
        note = flash(msg, err)
        if not msg and not err and self.query().get("photo") == "other-name":
            note = f'<div class="flash error">{self.mismatch_help(u, "/profile?as=" + ("candidate" if self.query().get("as") == "candidate" else "referrer") + "&photo=other-name")}</div>'
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        has_page = u["gives_referrals"] and u["handle"] and u["profile_done"]
        # Someone who came here to ask for a referral needs a profile, not a page.
        mode = self.profile_mode(u, nxt, f)
        asker = mode == "candidate"
        if first and not mode:
            return self.send(page("Welcome", f"""<section class="card narrow"><span class="eyebrow">Almost there</span>
<h1>What brings you to RefSort?</h1>{note}<div class="choose-role">
<a class="side" href="/start?as=candidate"><b>I want to get referred</b><span>Make a profile to ask employees for referrals.</span></a>
<a class="side" href="/start?as=referrer"><b>I want to refer people</b><span>Make a page where candidates ask you, sorted by fit.</span></a>
</div><p class="muted small">You can do both: switch any time under Account.</p></section>{self.delete_box(u, quiet=True, err=err)}""", u, here="/account"), 400 if err else 200)
        if first and mode and self.command == "GET" and not f and not self.query().get("all"):
            keep = {k: x for k, x in self.query().items() if k in ("photo", "confirmed")}
            return self.redirect("/start?" + urllib.parse.urlencode({"as": mode, **({"next": nxt} if nxt else {}), **keep}))
        if first and asker:
            top = "<span class=\"eyebrow\">Your profile</span><h1>Create your profile</h1><p class=\"muted\">You fill this in once. It goes with every referral request you send, and only the people you ask see it.</p>"
        elif first:
            top = ("<span class=\"eyebrow\">Your referral page</span><h1>Make your referral page</h1><p class=\"muted\">This is the page you send to anyone who "
                   "asks you for a referral. They add their resume and the role there, and you get one list, sorted by fit.</p>")
        else:
            own = has_page and not asker
            share = f'{e(self.base_url())}/@{e(u["handle"])}'
            top = (f'<p class="muted small">Signed in as <b>{e(u["email"])}</b></p><div class="row"><span class="eyebrow">Your account</span><div class="acct-actions">{toggle(u, "/account") if own else ""}'
                   f'<form method="post" action="/logout" class="inline"><input type="hidden" name="csrf" value="{e(u["csrf"])}">'
                   f'<button class="btn ghost small">Log out</button></form></div></div>'
                   + (f'<p class="muted">Your page: <a href="/@{e(u["handle"])}">{share}</a></p>' if own else ""))
        personal = store.personal_email(u["email"])
        known = store.domain_companies(u["work_email"] or ("" if personal else u["email"]))
        suggested = known[0] if len(known) == 1 and not asker else ""  # the one company already confirmed for this domain
        work_val = f.get("work_email", u["work_email"] or ("" if personal else u["email"]))
        work_hint = ("Until you confirm one, candidates see \"Not yet verified\" on your page. We email a link to confirm it; your page shows only the domain, like @acme.com. "
                     "Personal addresses (Gmail, Outlook, Yahoo and so on) can't confirm where you work.")
        if u["work_verified"]:
            work_hint = "Confirmed. Changing it means confirming the new one."
        work_field = "" if asker else (f'<div id="work">{field("Work email", "work_email", work_val, "email", hint=work_hint)}</div>')
        have_cv = u["resume_file"] and (store.data_dir() / "resumes" / u["resume_file"]).exists()
        cv_hint = (f"Yours now: {u['resume_name'] or 'resume.pdf'}. Upload a new one to replace it." if have_cv else
                   "PDF, up to 5 MB. It goes with every request you send. You can use a different one for a single request.")
        cv_hint += (" Only the people you ask see it. It's checked automatically against the role" + (", by AI (Claude)" if fitcheck._claude_available() else "")
                    + "; it's never used to train AI models. We keep it while you have an account; delete it, or your whole account, any time.")
        cv_link = '<p class="small"><a href="/profile/resume">Download the resume on your profile</a></p>' if have_cv else ""
        # A new person sees only what's needed; the rest is one click away, and open when they come back to edit.
        more = lambda label, inner: (f'<details class="more-fields"{"" if first and not err else " open"}><summary>{label}</summary>'
                                     f'<div class="grid">{inner}</div></details>')
        cv_field = "" if not asker else (
            f'<fieldset><legend>Your resume</legend>{"" if have_cv else "<p class=small>Upload your resume first: we suggest roles from it. You can change everything after.</p>"}'
            f'<label>Resume (PDF){" *" if not have_cv else ""}<input type="file" name="resume" accept="application/pdf,.pdf"{" required" if not have_cv else ""}><small>{e(cv_hint)}</small></label>{cv_link}<p class="small"><a href="/privacy" target="_blank">How we handle your resume</a></p></fieldset>')
        seek_fields = "" if not asker else f"""<fieldset><legend>What you're looking for</legend>
{role_select(v("seeking"), f.get("seeking_other", ""), v("title") or u["seeking"] or "")}
<div class="picks" role="group" aria-labelledby="work-label"><span id="work-label">How you want to work</span><div>{"".join(
    f'<label><input type="checkbox" name="work_mode" value="{k}"{" checked" if k in work_modes(f.get("work_mode") if f else u["work_mode"]) else ""}><span>{l}</span></label>'
    for k, l in WORK_MODES.items())}</div><small>Pick all that suit you.</small></div>
<div id="seek_city">{field("City", "seek_location", v("seek_location"), attrs='list="india-cities" autocomplete="off"',
    hint="Pick a city, or type any other.")}<datalist id="india-cities">{"".join(f'<option value="{c}">' for c in INDIA_CITIES)}</datalist></div>
{more("Add more (optional): notice period, portfolio, a short intro",
      field("Notice period", "notice_period", v("notice_period"), hint="e.g. 30 days, or Immediately")
      + field("GitHub or portfolio link", "portfolio_url", v("portfolio_url"), "url", hint="e.g. https://github.com/your-name")
      + field("A short intro", "brief", v("brief"), "textarea", hint="Two or three lines on what you've done and what you're best at. It starts the note on every request."))}
</fieldset>"""
        questions = (f'<label class="check"><input type="checkbox" name="questions_on" id="questions_on" value="1"{" checked" if (f.get("questions_on") if f else u["questions_on"] and not first) else ""}>'
                     ' Let candidates message me with questions (one message each until I reply)</label>'
                     '<small>Off by default. Turn it on if you\'d like questions before a request; you can change it any time.</small>')
        # The LinkedIn button belongs to its own small form, so pressing Enter in the profile form never leaves the page.
        photo_hint = ("Optional. Only the people you ask or write to see it, and it's never part of the fit check."
                      + (" It's also on your referral page." if has_page else "") if asker else
                      "Optional. Shown on your page, so candidates know who they're asking.")
        # Photo, name and how complete the profile is: the first thing in the form. profile.js keeps the bar moving as they type.
        pct, parts = profile_parts(u, mode or "candidate")
        todo = next((x for x in parts if not x[2]), None)
        proven = bool(tick(u["name"], u["li_name"]))
        at = " at ".join(x for x in (u["title"], u["company"] if not asker or has_page else "") if x)
        if asker and u["seeking"]:  # the role they want next is what this profile is for; their current title comes second
            at = f'Looking for: {u["seeking"]}' + (f' · now {at}' if at else "")
        photo_field = (
            f'<div class="me-top" id="photo">{avatar(v("name") or "?", u["photo_file"], u["li_name"])}<div class="me-who">'
            + (f'<h1>{e(v("name") or "Your name")}</h1>' + (f'<p>{e(at)}</p>' if at else "") if not first else f'<b>{e(v("name") or "Your photo")}</b>')
            + '<div class="me-photo"><label class="btn ghost small">' + ("Change photo" if u["photo_file"] else "Add a photo")
            + '<input type="file" name="photo" accept="image/jpeg,image/png,image/webp"></label>'
            + ("" if not linkedin_signin() else f'<button class="btn google small" form="li-photo">{LINKEDIN_LOGO}Use my LinkedIn photo</button>' if proven else
               f'<button class="btn google small" form="li-photo" name="verify" value="1">{LINKEDIN_LOGO}Verify with LinkedIn</button>')
            + ('<label class="check"><input type="checkbox" name="photo_remove" value="1"> Remove my photo</label>' if u["photo_file"] else "")
            + f'</div><small>{photo_hint} {("Needed before you can ask for a referral: it confirms your name and adds a tick." if asker else "Verifying confirms your name and adds a tick.") if linkedin_signin() and not proven else ""}</small></div></div>'
            f'<div class="complete{" full" if pct == 100 else ""}" id="complete" data-parts="{e(json.dumps(parts))}"{" data-party" if party else ""}>'
            f'<div class="progress" role="progressbar" aria-label="Profile complete" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{pct}"><i style="width:{pct}%"></i></div>'
            f'<p><b>{pct}% complete</b> <span>{"Nicely done. Your profile has everything." if not todo else "Next: " + e(todo[1])}</span></p></div>')
        li_form = "" if not linkedin_signin() else f'<form method="post" action="/profile/photo/linkedin" id="li-photo">{csrf}<input type="hidden" name="as" value="{mode}"></form>'
        page_fields = "" if asker else f"""<fieldset>
{more("Add more (optional): who you can refer, what it's like there",
      field("Who you can refer", "refer_for", v("refer_for"), "textarea", hint="e.g. Engineering roles in the US; I know the infra and ML teams best.")
      + field("About you", "bio", v("bio"), "textarea", hint="What you work on, in a few lines.")
      + field("What's it like to work there?", "work_note", v("work_note"), "textarea", hint="A few honest lines for candidates: the culture, the pace, what you like.")
      + field("Location", "location", v("location")) + questions)}
</fieldset>"""
        gate = (f'<p class="notice">{LI_GATE}</p>' if asker and linkedin_signin() and not proven else "")
        body = ("" if first else self.side_card(u, asker)) + f"""<section class="card narrow">{top}{note}{gate}{li_form}{(self.company_check(u) or self.work_note(u)) if u["profile_done"] else ""}
<form method="post" action="/profile" class="grid" enctype="multipart/form-data">{csrf}<input type="hidden" name="next" value="{e(nxt)}">
<input type="hidden" name="as" value="{mode}">
{photo_field}
{cv_field}
<fieldset><legend>About you</legend>
{field("Name", "name", v("name"), req=True)}
{field("LinkedIn profile URL", "linkedin_url", v("linkedin_url"), "url", req=True, hint=("So the people you ask can see who you are. " if asker else "Your page address comes from this. ") + "e.g. https://www.linkedin.com/in/your-name")}
{"" if first and asker else field("Job title", "title", v("title"), hint="Read from your resume. Change it if it's wrong." if asker and have_cv and v("title") else "e.g. Senior Software Engineer")}
{"" if asker else field("Company", "company", v("company") or suggested, req=True, attrs='list="known-companies"' if known else "",
        hint=("People with your email's domain are at: " + ", ".join(known[:5]) + ". Pick yours, or type it.") if len(known) > 1 else "")}
{('<datalist id="known-companies">' + "".join(f'<option value="{e(c)}">' for c in known) + '</datalist>') if known and not asker else ""}
{"" if asker else field("Careers page", "careers_url", v("careers_url"), "url", attrs='id="careers_url"',
        hint="Your company's public jobs page, so requests can be checked against real roles. We look it up when you fill in your company; check it's right.")}
{work_field}
{field("Years of experience", "years_exp", v("years_exp")) if asker else ""}
</fieldset>
{seek_fields}{page_fields}
<div><button class="btn">{"Make my referral page" if first and not asker else "Create profile" if first else "Save profile"}</button></div></form></section>"""
        if has_page and not asker:
            body += f'<section class="card narrow">{self.import_card(u, wide=True)}</section>'
            n = len(store.roles(u["id"]))
            fetched = (f'{n} roles, updated {ago(u["roles_fetched_at"])}' if n and u["roles_fetched_at"] else
                       f'No open roles on {u["company"] or "your company"}\'s job board, checked {ago(max(u["roles_fetched_at"], u["roles_checked_at"] or 0))}'
                       if u["roles_fetched_at"] else "No roles loaded yet.")
            body += (f'<section class="card narrow" id="roles"><span class="eyebrow">Open roles</span><h2>{e(fetched)}</h2>'
                     + (f'<p class="muted">RefSort checks every ask against these. Add your careers page above, then load them.</p>' if u["careers_url"] else
                        f'<p class="muted">RefSort checks every ask against these. It can look up {e(u["company"] or "your company")}\'s careers page for you, or paste the link above.</p>')
                     + (f'<form method="post" action="/profile/roles">{csrf}<button class="btn dark">Load roles from careers page</button></form></section>'
                        if u["careers_url"] else
                        '<a class="btn dark" href="#careers_url">Find my careers page</a></section>'))
        body += ("" if first else self.settings_card(u, asker)) + self.delete_box(u, quiet=first, err=err)
        body += '<script src="/assets/careers.js?v=2" defer></script><script src="/assets/profile.js?v=4" defer></script>'
        self.send(page("Account", body, u, here="/profile?as=referrer" if mode == "referrer" and not u["gives_referrals"] else "/account",
                       side="seek" if asker else "refer"), 400 if err else 200)

    # ---------- first-time set-up, one question a screen ----------
    def onb_steps(self, u, side):
        """The questions a new person answers, in order. Confirming LinkedIn is asked only when it's on and not done yet."""
        if side == "referrer":
            return ["name", "company", "title", "work", "roles", "who"]
        # Kept once they've reached it, so confirming on that step doesn't make it disappear under them.
        li = linkedin_signin() and (not tick(u["name"], u["li_name"]) or (u["onb_step"] or 0) >= 6)
        return ["resume", "name", "role", "where", "start", "pay"] + (["linkedin"] if li else [])

    def onboard(self, err="", f=None):
        u = self.need_user(profile=False)
        if not u:
            return
        qy = self.query()
        side = qy.get("as") if qy.get("as") in ("candidate", "referrer") else ""
        if u["profile_done"]:
            return self.redirect("/account")
        if not side:
            return self.redirect("/profile")
        steps = self.onb_steps(u, side)
        try:
            n = int((f or {}).get("step") or qy.get("step") or 0)
        except ValueError:
            n = 0
        n = min(max(n or (u["onb_step"] or 0) + 1, 1), len(steps))
        key, f = steps[n - 1], f or {}
        v = lambda k: f.get(k, u[k] or "")
        nxt = safe_next(f.get("next") or qy.get("next", "") or u["signup_next"] or "")
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        optional = key in ("work", "who", "pay", "linkedin")
        cta, extra, files_form = "Continue", "", key == "resume"
        how = qy.get("photo")
        msg = ("Email confirmed." if qy.get("confirmed") else
               "Confirmed. Your photo now has a tick." if how in ("verified", "saved") else "")
        if not err and how == "other-name":
            err = ""
            extra_err = self.mismatch_help(u, f"/start?as={side}&step={n}&photo=other-name")
        else:
            extra_err = ""
            err = err or {"taken": "That LinkedIn account already confirms someone else on RefSort.",
                          "cancelled": "LinkedIn was cancelled, so nothing changed.",
                          "failed": "Couldn't reach LinkedIn. Try again."}.get(how, "")
        if key == "resume":
            have = u["resume_file"] and (store.data_dir() / "resumes" / u["resume_file"]).exists()
            h1, sub = "Start with your resume", "We read your current role from it and suggest the roles to ask for. You can change everything after."
            body = (f'<label class="drop">{"<b>Yours now: " + e(u["resume_name"] or "resume.pdf") + "</b><span>Choose a file to replace it</span>" if have else "<b>Choose your resume</b><span>PDF, up to 5 MB</span>"}'
                    f'<input type="file" name="resume" accept="application/pdf,.pdf"{"" if have else " required"}></label>'
                    '<p class="note">Only the referrers you ask see it. It\'s checked automatically against the role'
                    + (", by AI (Claude)" if fitcheck._claude_available() else "")
                    + '; it\'s never used to train AI models, and you can delete it any time. <a href="/privacy" target="_blank">How we handle your resume</a></p>')
        elif key == "name":
            h1 = "Is this you?" if side == "candidate" else "Let's make your referral page"
            sub = ("Fix anything that's wrong." if side == "candidate" else
                   "One link for everyone who asks you for a referral. First, is this you?")
            body = (field("Your name", "name", v("name"), req=True, attrs="autocomplete=name")
                    + field("LinkedIn profile link", "linkedin_url", v("linkedin_url"), "url", req=True,
                            hint=("So the people you ask can see who you are. " if side == "candidate" else "Your page address comes from it. ")
                            + "e.g. https://www.linkedin.com/in/your-name"))
        elif key == "role":
            h1 = "What role do you want next?"
            sub = (f'Based on your resume: <b>{e(u["title"])}</b>.' if u["title"] else "Pick the closest one, or type it.")
            body = role_select(v("seeking"), f.get("seeking_other", ""), u["title"] or "")
        elif key == "where":
            h1, sub = "Where do you want to work?", "Roles near you, or open to you, show first on a referrer's page."
            modes = work_modes(f.get("work_mode") if f else u["work_mode"])
            moves = f.get("relocate", u["relocate"] or "")
            body = (f'<div class="picks" role="group" aria-labelledby="how-label"><span id="how-label">How</span><div>' + "".join(
                        f'<label><input type="checkbox" name="work_mode" value="{k}"{" checked" if k in modes else ""}><span>{l}</span></label>'
                        for k, l in WORK_MODES.items()) + '</div><small>Pick all that suit you.</small></div>'
                    f'<div id="seek_city">{field("City", "seek_location", v("seek_location"), attrs="list=india-cities autocomplete=off", hint="Pick a city, or type any other.")}'
                    f'<datalist id="india-cities">{"".join(f"<option value=\"{c}\">" for c in INDIA_CITIES)}</datalist>'
                    '<div class="picks big" role="group" aria-labelledby="move-label"><span id="move-label">Open to moving for the right role?</span><div>'
                    + "".join(f'<label><input type="radio" name="relocate" value="{k}"{" checked" if moves == k else ""}><span><b>{a}</b><small>{b}</small></span></label>'
                              for k, a, b in (("no", "No", "Only roles in or near my city"), ("yes", "Yes", "I'd move for the right role")))
                    + '</div></div></div>')
        elif key == "start":
            h1, sub = "How soon could you start?", "Referrers ask this first."
            body = (field("Years of experience", "years_exp", v("years_exp"), attrs="inputmode=decimal maxlength=20")
                    + '<div class="picks" role="group" aria-labelledby="np-label"><span id="np-label">Notice period</span><div>'
                    + "".join(f'<label><input type="radio" name="notice_period" value="{x}"{" checked" if v("notice_period") == x else ""}><span>{x}</span></label>'
                              for x in ("Immediately", "15 days", "30 days", "60 days", "90 days")) + '</div></div>')
        elif key == "pay":
            h1, sub = "What pay are you looking for?", "We fill it in on every request, and you can change it for one. Only the referrers you ask see it."
            body = field("Expected pay", "expected_pay", v("expected_pay"), attrs="maxlength=60 placeholder=\"e.g. 30 LPA, or $140k a year\"",
                         hint="Optional. Leave it blank if you'd rather say it in the conversation.")
        elif key == "linkedin" and tick(u["name"], u["li_name"]):
            h1, sub, body = "LinkedIn confirmed", "Your name matches, and your photo has a tick.", ""
        elif key == "linkedin":
            h1, sub = "Confirm your LinkedIn", LI_GATE.replace(" and you can do it now or later", "")
            body = (f'<p class="center"><button class="btn google" form="li-photo" name="verify" value="1">{LINKEDIN_LOGO}Confirm with LinkedIn</button></p>'
                    f'<p class="note">LinkedIn tells us your name, and we check it matches <b>{e(u["name"])}</b>. Nothing is posted, and we don\'t see your '
                    'connections or messages. You can also do this later, before your first request.</p>')
            extra = f'<form method="post" action="/profile/photo/linkedin" id="li-photo">{csrf}<input type="hidden" name="as" value="candidate"></form>'
        elif key == "company":
            personal = store.personal_email(u["email"])
            known = store.domain_companies(u["work_email"] or ("" if personal else u["email"]))
            h1, sub = "Where do you work?", "Candidates ask you for roles here."
            body = (field("Company", "company", v("company") or (known[0] if len(known) == 1 else ""), req=True,
                          attrs='list="known-companies" autocomplete=organization' if known else "autocomplete=organization",
                          hint=("People with your email's domain are at: " + ", ".join(known[:5]) + ".") if len(known) > 1 else "")
                    + ('<datalist id="known-companies">' + "".join(f'<option value="{e(c)}">' for c in known) + '</datalist>' if known else ""))
        elif key == "title":
            h1, sub = "What's your job title?", "Shown on your page, so candidates know who they're asking."
            body = field("Job title", "title", v("title"), req=True, attrs="autocomplete=organization-title", hint="e.g. Senior Software Engineer")
        elif key == "work":
            personal = store.personal_email(u["email"])
            h1 = f'Confirm your work email'
            sub = f'It\'s how candidates know you really work at {e(u["company"] or "your company")}. Your page shows only the domain, like @acme.com.'
            body = (field("Work email", "work_email", f.get("work_email", u["work_email"] or ("" if personal else u["email"])), "email",
                          attrs="autocomplete=email", hint="We email a link to confirm it.")
                    + '<p class="note warn">Until you confirm one, candidates see <b>"Not yet verified"</b> on your page, and it stays out of search. '
                    'Gmail, Outlook and other personal addresses can\'t confirm where you work.</p>')
            cta = "Send me the link"
        elif key == "roles":
            h1 = f'Find {e(u["company"] or "your company")}\'s open roles'
            sub = "Every request is checked against a real role, so you see who fits first."
            body = (f'<input type="hidden" name="company" value="{e(u["company"] or "")}">'
                    + field("Careers page", "careers_url", v("careers_url"), "url", attrs='id="careers_url"',
                            hint="Your company's public jobs page. We look it up from your company name; check it's right.")
                    + '<p class="note">We load the roles when you finish. No careers page? Leave it empty: people can still ask with a job link.</p>')
        else:  # who
            h1, sub = "Who can you refer?", "A line on your page helps the right people ask. Optional."
            body = (field("Who you can refer", "refer_for", v("refer_for"), "textarea", attrs="rows=3",
                          hint="e.g. Backend, data and platform roles in India and remote.")
                    + f'<label class="check"><input type="checkbox" name="questions_on" value="1"{" checked" if f.get("questions_on") else ""}>'
                    ' Let candidates message me with questions</label><small>Off by default. One message each until you reply. You can turn it on any time.</small>')
            cta = "Make my page"
        if key == ("linkedin" if "linkedin" in steps else "pay") and side == "candidate":
            cta = "Finish"
        pct = int(100 * (n - 1) / len(steps))
        left = len(steps) - n
        cheer = ("Last one. Then you're done." if left == 0 else "Almost there: one more after this." if left == 1 else
                 "Halfway there." if n - 1 >= len(steps) / 2 and n - 2 < len(steps) / 2 else
                 "Takes about 2 minutes." if n == 1 else f"{left + 1} quick questions to go.")
        names = {"resume": "Resume", "name": "You", "role": "Role", "where": "Where", "start": "Start", "pay": "Pay", "linkedin": "LinkedIn",
                 "company": "Company", "title": "Title", "work": "Work email", "roles": "Roles", "who": "Who"}
        dots = "".join(f'<li class="{"done" if i < n else "now" if i == n else ""}"><a href="/start?as={side}&step={i}" '
                       f'{"" if i <= (u["onb_step"] or 0) + 1 else "tabindex=-1 aria-disabled=true "}aria-label="Step {i}: {names[k]}">'
                       f'<i>{"✓" if i < n else i}</i><span>{names[k]}</span></a></li>'
                       for i, k in enumerate(steps, 1))
        preview = self.onb_preview(u, side, key)
        back = f'<a class="back" href="/start?as={side}&step={n - 1}">← Back</a>' if n > 1 else "<span></span>"
        skip = f'<button class="link" name="skip" value="1" formnovalidate>Skip for now</button>' if optional else ""
        scripts = ('<script src="/assets/profile.js?v=4" defer></script>' if key in ("role", "where") else
                   '<script src="/assets/careers.js?v=2" defer></script>' if key == "roles" else "")
        note = flash(msg, err) + (f'<div class="flash error">{extra_err}</div>' if extra_err else "")
        html = (f'<div class="onb-wrap"><section class="onb"><div class="onb-top"><div class="onb-bar" role="progressbar" aria-label="Set-up" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{pct}">'
                f'<i style="--to:{max(pct, 3)}%;--from:{max(int(100 * max(n - 2, 0) / len(steps)), 3)}%"></i></div><span class="onb-pct">{pct}%</span></div>'
                f'<ol class="onb-dots">{dots}</ol>'
                f'<div class="onb-card"><p class="onb-step">Step {n} of {len(steps)} · <b>{cheer}</b></p>'
                f'<h1>{h1}</h1><p class="onb-sub">{sub}</p>{note}{extra}'
                f'<form method="post" action="/start" class="grid"{" enctype=multipart/form-data" if files_form else ""}>{csrf}'
                f'<input type="hidden" name="as" value="{side}"><input type="hidden" name="step" value="{n}"><input type="hidden" name="next" value="{e(nxt)}">'
                f'{body}<div class="onb-foot">{back}<div>{skip}<button class="btn onb-go">{cta} <span aria-hidden="true">→</span></button></div></div></form></div></section>'
                f'{preview}</div>'
                + scripts)
        self.send(page("Set up", html, u, here="/account"), 400 if err else 200)

    def onb_preview(self, u, side, key):
        """What they're making, filling in as they answer: a page for a referrer, the profile a referrer will see for a job seeker."""
        gap = lambda w: f'<i class="gap" style="width:{w}"></i>'
        hit = lambda keys, inner: f'<div class="pv-row{" hot" if key in keys else ""}">{inner}</div>'
        name = e(u["name"]) if u["name"] else gap("60%")
        if side == "referrer":
            at = " at ".join(e(x) for x in (u["title"], u["company"]) if x)
            rows = (hit(("name",), f'<b class="pv-name">{name}</b>')
                    + hit(("title", "company"), f'<span>{at or gap("75%")}</span>')
                    + hit(("work",), '<span class="pv-badge ok">✓ Works at ' + e(u["company"]) + '</span>' if u["work_verified"] else
                          '<span class="pv-badge">Not yet verified</span>')
                    + hit(("who",), f'<span class="pv-small">{e(u["refer_for"]) if u["refer_for"] else gap("90%") + gap("55%")}</span>')
                    + hit(("roles",), f'<span class="pv-small">{"Open roles load from your careers page" if u["careers_url"] else gap("70%")}</span>')
                    + '<span class="pv-btn">Ask ' + (e(first_name(u["name"])) if u["name"] else "me") + ' for a referral</span>')
            title, foot = "Your referral page", f'refsort.com/@{e(make_handle(u["linkedin_url"], u["name"] or "you", u["id"])) if u["linkedin_url"] else "you"}'
        else:
            where = seek_where(u)
            chips = "".join(f'<span class="chip">{e(x)}</span>' for x in (where, u["notice_period"] and "Notice: " + u["notice_period"],
                                                                           u["expected_pay"]) if x)
            rows = (hit(("name",), f'<b class="pv-name">{name}</b>')
                    + hit(("role",), f'<span>{("Looking for: <b>" + e(u["seeking"]) + "</b>") if u["seeking"] else gap("80%")}</span>')
                    + hit(("resume",), f'<span class="pv-small">{("Now: " + e(u["title"])) if u["title"] else gap("50%")}</span>')
                    + hit(("where", "start", "pay"), f'<span class="pv-chips">{chips or gap("40%") + gap("30%")}</span>')
                    + hit(("resume",), f'<span class="pv-file">{"📄 " + e(u["resume_name"]) if u["resume_file"] else gap("45%")}</span>')
                    + hit(("linkedin",), '<span class="pv-badge ok">✓ Name confirmed with LinkedIn</span>' if tick(u["name"], u["li_name"]) else
                          '<span class="pv-badge">LinkedIn not confirmed yet</span>'))
            title, foot = "What a referrer will see", "Only the people you ask see this."
        return (f'<aside class="onb-preview" aria-label="{title}"><span class="eyebrow">{title}</span><div class="pv-card">'
                f'{avatar(u["name"] or "?", u["photo_file"], u["li_name"])}{rows}</div><p class="pv-foot">{foot}</p></aside>')

    def onboard_submit(self, f, files=None):
        u = self.need_user(f, profile=False)
        if not u:
            return
        if u["profile_done"]:
            return self.redirect("/account")
        side = f.get("as") if f.get("as") in ("candidate", "referrer") else ""
        if not side:
            return self.redirect("/profile")
        steps = self.onb_steps(u, side)
        try:
            n = min(max(int(f.get("step") or 1), 1), len(steps))
        except ValueError:
            n = 1
        key, skip = steps[n - 1], bool(f.get("skip"))
        self.path = f"/start?as={side}&step={n}"  # an error re-shows this step
        bad = lambda msg: self.onboard(err=msg, f=f)
        set_ = lambda sql, args: store.run(f"UPDATE users SET {sql} WHERE id = ?", (*args, u["id"]))
        if key == "resume":
            cv = (files or {}).get("resume")
            have = u["resume_file"] and (store.data_dir() / "resumes" / u["resume_file"]).exists()
            if not cv and not have:
                return bad("Add your resume as a PDF.")
            if cv:
                if not cv[1].startswith(b"%PDF"):
                    return bad("Your resume must be a PDF.")
                if len(cv[1]) > MAX_UPLOAD:
                    return bad("The resume is larger than 5 MB.")
                stored = f"p-{secrets.token_hex(12)}.pdf"
                (store.data_dir() / "resumes" / stored).write_bytes(cv[1])
                if have:
                    (store.data_dir() / "resumes" / u["resume_file"]).unlink(missing_ok=True)
                title = titles.from_resume(fitcheck.pdf_text(cv[1]))
                set_("resume_file = ?, resume_name = ?, title = ?", (stored, Path(cv[0]).name[:200], title or u["title"] or ""))
        elif key == "name":
            li = norm_linkedin(f.get("linkedin_url"))
            f["linkedin_url"] = li
            if not (f.get("name") or "").strip():
                return bad("Your name is required.")
            if not LINKEDIN_RE.match(li):
                return bad("Add your LinkedIn profile link, like https://www.linkedin.com/in/your-name.")
            set_("name = ?, linkedin_url = ?", (f["name"].strip()[:120], li))
        elif key == "role":
            want = f.get("seeking", "")
            if want.lower() == "other":
                want = titles.known_role(f.get("seeking_other", "")) or (f.get("seeking_other") or "")[:100]
            if not want.strip():
                return bad("Pick the role you want next, or type it.")
            set_("seeking = ?", (want.strip()[:300],))
        elif key == "where":
            modes = work_modes(f.get("work_mode"))
            if not modes:
                return bad("Pick at least one way you want to work.")
            city = (f.get("seek_location") or "").strip()[:120] if goes_in(modes) else ""
            if goes_in(modes) and not city:
                return bad("Add the city you want to work in.")
            set_("work_mode = ?, seek_location = ?, relocate = ?", (",".join(modes), city, f.get("relocate") if f.get("relocate") in ("yes", "no") else ""))
        elif key == "start":
            if not f.get("notice_period"):
                return bad("Pick your notice period.")
            set_("years_exp = ?, notice_period = ?", ((f.get("years_exp") or "")[:20], f["notice_period"][:60]))
        elif key == "pay" and not skip:
            set_("expected_pay = ?", ((f.get("expected_pay") or "").strip()[:60],))
        elif key == "company":
            if not store.real_company(f.get("company")):
                return bad(COMPANY_NEEDED)
            set_("company = ?", (f["company"].strip()[:120],))
        elif key == "title":
            if not (f.get("title") or "").strip():
                return bad("Add your job title.")
            set_("title = ?", (f["title"].strip()[:120],))
        elif key == "work" and not skip:
            we = (f.get("work_email") or "").strip().lower()
            if we:
                if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", we):
                    return bad("That work email doesn't look right.")
                if store.personal_email(we) and not is_admin(u):
                    return bad("That's a personal address, so it can't show where you work. Use your work email, like you@yourcompany.com, or skip this for now.")
                if we != (u["work_email"] or "").lower():
                    same = we == u["email"].lower() and u["email_verified"]
                    set_("work_email = ?, work_verified = ?", (we, 1 if same else 0))
                    if not same:
                        self.send_work_verify(self.reload_user())
        elif key == "roles":
            url = (f.get("careers_url") or "").strip()
            if url and not safe_url(url):
                return bad("The careers page link must start with https://.")
            set_("careers_url = ?", (url[:500],))
        elif key == "who" and not skip:
            set_("refer_for = ?, questions_on = ?", ((f.get("refer_for") or "")[:1000], 1 if f.get("questions_on") else 0))
        elif key == "who":
            set_("questions_on = 0", ())
        set_("onb_step = MAX(onb_step, ?)", (n,))
        if n < len(steps):
            return self.redirect(f"/start?as={side}&step={n + 1}")
        return self.onboard_finish(self.reload_user(), side, safe_next(f.get("next", "")))

    def onboard_finish(self, u, side, nxt):
        """The last answer is in: the profile is done, and a referrer's page goes up (with its roles, if a careers page was given)."""
        if side == "candidate":
            store.run("UPDATE users SET profile_done = 1, side = 'seek' WHERE id = ?", (u["id"],))
            if nxt and not nxt.startswith(("/dashboard", "/referrals")):
                return self.redirect(nxt)
            return self.redirect("/referrals?tab=sent&ready=1")
        if not store.real_company(u["company"]):  # they jumped past that step
            return self.redirect(f"/start?as=referrer&step={self.onb_steps(u, 'referrer').index('company') + 1}")
        handle = u["handle"] or make_handle(u["linkedin_url"], u["name"], u["id"], private=True)
        if not u["handle"]:
            store.run("UPDATE users SET who_asks = 'known' WHERE id = ?", (u["id"],))
        store.run("UPDATE users SET gives_referrals = 1, handle = ?, profile_done = 1, side = 'refer' WHERE id = ?", (handle, u["id"]))
        self.check_company(u["id"])
        u = self.reload_user()
        self.new_page = True  # Requests opens with the share pop-up, this once
        if u["careers_url"]:
            return self.roles_refresh({"csrf": u["csrf"]}, welcome=True)
        return self.redirect("/referrals?new=1")

    def profile_submit(self, f, files=None):
        files = files or {}
        u = self.need_user(f, profile=False)
        if not u:
            return
        before = {side: profile_parts(u, side)[0] for side in PROFILE_PARTS}
        li = norm_linkedin(f.get("linkedin_url"))
        f["linkedin_url"] = li
        if not f.get("name"):
            return self.profile_page(err="Your name is required.", f=f)
        if not LINKEDIN_RE.match(li):
            return self.profile_page(err="Add your LinkedIn profile link, like https://www.linkedin.com/in/your-name.", f=f)
        asker = self.profile_mode(u, safe_next(f.get("next", "")), f) == "candidate"
        if not asker and not store.real_company(f.get("company")):
            return self.profile_page(err=COMPANY_NEEDED, f=f)
        we = (f.get("work_email") or "").strip().lower()
        if not asker:
            if we and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", we):
                return self.profile_page(err="That work email doesn't look right.", f=f)
            if we and store.personal_email(we) and not is_admin(u):
                return self.profile_page(err="That's a personal address, so it can't show where you work. Use your work email, like "
                                             "you@yourcompany.com, or leave the field empty.", f=f)
        if f.get("careers_url") and not safe_url(f["careers_url"]):
            return self.profile_page(err="The careers page link must start with https://.", f=f)
        if files.get("photo"):
            try:
                photos.save(u["id"], files["photo"][1])
                self.reload_user()
            except ValueError as ex:
                return self.profile_page(err=str(ex), f=f)
        elif f.get("photo_remove"):
            photos.remove(u["id"])
            self.reload_user()
        cv = files.get("resume")
        if asker:
            if f.get("seeking", "").lower() == "other":
                if not f.get("seeking_other"):
                    return self.profile_page(err="Type the role you want next.", f=f)
                f["seeking"] = titles.known_role(f["seeking_other"]) or f["seeking_other"][:100]
            if not f.get("seeking"):
                return self.profile_page(err="Pick the role you want next.", f=f)
            if f.get("portfolio_url") and not safe_url(f["portfolio_url"]):
                return self.profile_page(err="The GitHub or portfolio link must start with https://.", f=f)
            if cv and not cv[1].startswith(b"%PDF"):
                return self.profile_page(err="Your resume must be a PDF.", f=f)
            if cv and len(cv[1]) > MAX_UPLOAD:
                return self.profile_page(err="The resume is larger than 5 MB.", f=f)
            if not cv and not (u["resume_file"] and (store.data_dir() / "resumes" / u["resume_file"]).exists()):
                return self.profile_page(err="Add your resume as a PDF.", f=f)
            f.setdefault("title", u["title"] or "")  # not asked for at sign-up: it comes from the resume
            if cv:
                was_cv = store.data_dir() / "resumes" / (u["resume_file"] or "-")
                # A title they typed or corrected stays. One that came from the last resume, or none, is read from the new one.
                if not f["title"] or (f["title"] == u["title"] and was_cv.exists()
                                      and f["title"] == titles.from_resume(fitcheck.pdf_text(was_cv.read_bytes()))):
                    f["title"] = titles.from_resume(fitcheck.pdf_text(cv[1])) or f["title"]
                stored = f"p-{secrets.token_hex(12)}.pdf"
                (store.data_dir() / "resumes" / stored).write_bytes(cv[1])
                old = u["resume_file"]
                store.run("UPDATE users SET resume_file = ?, resume_name = ? WHERE id = ?", (stored, Path(cv[0]).name[:200], u["id"]))
                if old and (store.data_dir() / "resumes" / old).exists():
                    (store.data_dir() / "resumes" / old).unlink()
            store.run("UPDATE users SET seeking = ?, years_exp = ?, portfolio_url = ?, brief = ?, seek_location = ?, notice_period = ? WHERE id = ?",
                      (f["seeking"][:300], f.get("years_exp", "")[:50], f.get("portfolio_url", "")[:500],
                       f.get("brief", "")[:2000], f.get("seek_location", "")[:120] if goes_in(work_modes(f.get("work_mode"))) else "",
                       f.get("notice_period", "")[:60], u["id"]))
            store.run("UPDATE users SET work_mode = ? WHERE id = ?", (",".join(work_modes(f.get("work_mode"))), u["id"]))
        first, was = not u["profile_done"], u["gives_referrals"]
        gives = bool(f.get("company")) and not asker  # a candidate's current company is just part of their profile
        gives = gives or bool(u["gives_referrals"])  # someone who already has a page keeps it
        handle = u["handle"] or (make_handle(li, f["name"], u["id"], private=True) if gives else None)
        if handle and not u["handle"]:
            store.run("UPDATE users SET who_asks = 'known' WHERE id = ?", (u["id"],))
        # The candidate form has no referrer fields: keep what's there, so someone who does both doesn't lose their page.
        keep = (lambda k, n=None: (u[k] or "") if asker else f.get(k, "")[:n] if n else f.get(k, ""))
        store.run("UPDATE users SET name=?, linkedin_url=?, title=?, company=?, location=?, gives_referrals=?, "
                  "handle=?, team='', bio=?, refer_for=?, careers_url=?, work_note=?, questions_on=?, profile_done=1 WHERE id=?",
                  (f["name"], li, f.get("title", ""), keep("company"), keep("location"), 1 if gives else 0,
                   handle, keep("bio", 2000), keep("refer_for", 1000), keep("careers_url"), keep("work_note", 1500),
                   u["questions_on"] if asker else (1 if f.get("questions_on") else 0), u["id"]))
        if gives and not asker and not we and u["work_email"]:
            store.run("UPDATE users SET work_email = '', work_verified = 0 WHERE id = ?", (u["id"],))
        if gives and not asker and we and we != (u["work_email"] or "").lower():
            same = we == u["email"].lower() and u["email_verified"]
            store.run("UPDATE users SET work_email = ?, work_verified = ? WHERE id = ?", (we, 1 if same else 0, u["id"]))
            if not same:
                self.send_work_verify(self.reload_user())
        if gives and not asker:
            self.check_company(u["id"])
        careers_changed = not asker and (f.get("careers_url", "") or "") != (u["careers_url"] or "")
        u = self.reload_user()
        nxt = safe_next(f.get("next", ""))
        if first and asker and nxt and not nxt.startswith(("/dashboard", "/referrals")):
            return self.redirect(nxt)
        self.new_page = bool(gives and not was)  # Requests opens with the share pop-up, this once
        if self.new_page:  # a page of their own from now on, so show them that side
            store.run("UPDATE users SET side = 'refer' WHERE id = ?", (u["id"],))
            if u["careers_url"]:
                return self.roles_refresh({"csrf": u["csrf"]}, welcome=True)
            return self.redirect("/referrals?new=1")
        if gives and careers_changed and u["careers_url"] and fetch_jobs.detect(u["careers_url"])[0]:
            return self.roles_refresh({"csrf": u["csrf"]}, saved=True)
        if first:
            return self.redirect("/referrals?tab=sent")
        side = "candidate" if asker else "referrer"
        self.profile_page(msg="Saved.", party=profile_parts(u, side)[0] == 100 and before[side] < 100)

    def resume_roles(self, f, files):
        """JSON for the profile form: roles that follow from the resume they just picked. The file is read and dropped."""
        u = self.need_user(f, profile=False)
        if not u:
            return
        cv = files.get("resume")
        title = ""
        if cv and cv[1].startswith(b"%PDF") and len(cv[1]) <= MAX_UPLOAD and not limited("resume-roles", u["id"], 20, 3600):
            title = titles.from_resume(fitcheck.pdf_text(cv[1]))
        self.send(json.dumps({"title": title, "groups": titles.suggest(title)}), ctype="application/json")

    def careers_suggest(self):
        """JSON for the profile form: a careers page for the company typed, for the person to check before saving."""
        u = self.user()
        if not u:
            return self.send(json.dumps({"url": ""}), 401, "application/json")
        qy = self.query()
        company = (qy.get("company") or u["company"] or "").strip()[:120]
        email = (qy.get("email") or u["work_email"] or u["email"] or "").strip()[:200]
        if not company or limited("careers", u["id"], 15, 3600):
            return self.send(json.dumps({"url": ""}), ctype="application/json")
        try:
            hit = careers.find(company, email)
        except Exception:
            hit = None
        if not hit:
            return self.send(json.dumps({"url": "", "note": f"Couldn't find a careers page for {company}. Paste its link here."}),
                             ctype="application/json")
        url, ats, n, how = hit
        note = (f"Found for {company}: {an(ats)} board with no open roles today. Check it's your company's, then save. "
                "RefSort checks it every day, and you can add a role yourself." if how == "empty" else
                f"Found for {company}: {an(ats)} board with {n} open roles. Check it's your company's, then save. "
                "If it isn't, replace it with the right link." if ats else
                f"Found {company}'s careers page. Check it's your company's, then save: RefSort will read the roles on it.")
        self.send(json.dumps({"url": url, "note": note}), ctype="application/json")

    def roles_refresh(self, f, welcome=False, saved=False):
        u = self.need_user(f, referrer=True)
        if not u:
            return
        if not u["careers_url"]:
            return self.profile_page(err="Add your careers page URL first.")
        if limited("roles", u["id"], 10, 3600):
            return self.profile_page(err="Roles were loaded many times this hour. Try again later.")
        welcome = welcome or f.get("welcome") == "1"
        found = f.get("use", "")
        if found and safe_url(found) and fetch_jobs.detect(found)[0]:  # they said the board we found is theirs
            store.run("UPDATE users SET careers_url = ? WHERE id = ?", (found[:500], u["id"]))
            u = self.reload_user()
            self.new_page = self.__dict__.get("new_page", False) or welcome
        # Setting up (or from the set-up list): the answer belongs on Requests, not on the long account form.
        back = self.dashboard if welcome or f.get("back") == "requests" else self.profile_page
        ats, token = fetch_jobs.detect(u["careers_url"])
        if not ats:  # the company's own page: look for the board its job links go to
            ats, token = careers.board_in_page(u["careers_url"]) or (None, None)
        jobs, source = None, ats
        if not ats:  # last resort: Firecrawl reads the page in a browser (costs credits, so a few a day)
            if limited("pageread", u["id"], 3, 86400):
                return back(err="Your careers page was read 3 times today. Try again tomorrow, or paste a link to the job board it uses.")
            hit = careers.read_page(u["careers_url"])
            if hit and hit[0] == "board":
                ats, token = hit[1], hit[2]
                source = ats
            elif hit and hit[1]:
                jobs, source = hit[1], "your careers page"
        # The server only ever calls the boards' own APIs; the board name goes into their URL, so keep it plain.
        if ats and not (re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", token or "") and token.strip(".")):
            ats = None
        if jobs is None and not ats:  # their page can't be read: look for the company's job board by name and on the web
            try:
                hit = careers.find(u["company"], u["work_email"] or "") if u["company"] else None
            except Exception:
                hit = None
            if hit and hit[1]:
                return self.found_board(u, hit, welcome)
            return back(err=f"We couldn't read roles from that page, and couldn't find {u['company'] or 'your company'}'s job board elsewhere. "
                            + NO_ROLES_OK)
        if jobs is None:
            try:
                jobs = fetch_jobs.FETCHERS[ats](token)
            except Exception as ex:
                print(f"roles from {ats} {token} failed: {ex}", flush=True)
                co, code = u["company"] or "Your company", getattr(ex, "code", 0)
                return back(err=(
                    f"{co}'s job board doesn't let RefSort read its roles. " if code in (401, 403, 429) else
                    "We couldn't find a job board at that link. Check your careers page link in Account. " if code in (400, 404, 410) else
                    f"{co}'s job board didn't answer. Try again in a few minutes. ") + NO_ROLES_OK)
        before = {r["id"]: r["title"] for r in store.roles(u["id"])}
        first = not before
        store.save_roles(u["id"], jobs)
        if jobs:  # an empty load proves nothing about which roles closed
            expire_requests(u["id"], titles=before)
        threading.Thread(target=fitcheck.refresh, args=(u["id"], first), daemon=True).start()
        self.reload_user()
        back(msg=("Profile created. " if welcome else "Saved. " if saved else "") + (
            f"Loaded {len(jobs)} open role{'s' if len(jobs) != 1 else ''} from {source.title() if source == ats else source}." if jobs else
            f"{u['company'] or 'Your company'}'s job board has no open roles today. We'll check it every day. {NO_ROLES_OK}"))

    def found_board(self, u, hit, welcome):
        """The careers page they gave can't be read, but a board with their company's name was found: they say if it's theirs."""
        url, ats, n, _ = hit
        co = e(u["company"])
        self.send(page("Is this your company's job board?", f'''<section class="card narrow"><h1>Is this {co}'s job board?</h1>
<p>We couldn't read roles from the careers page you gave, so we looked for {co}'s job board and found this one on {e(ats.title())}. It lists {f"{n} open role{'s' if n != 1 else ''}" if n else "no open roles today"}.</p>
<p><a href="{e(url)}" target="_blank" rel="noopener">{e(url)}</a></p>
<form method="post" action="/profile/roles" class="ctas"><input type="hidden" name="csrf" value="{e(u["csrf"])}"><input type="hidden" name="back" value="requests">
<input type="hidden" name="use" value="{e(url)}">{'<input type="hidden" name="welcome" value="1">' if welcome else ""}
<button class="btn">Yes, use this one</button><a class="btn ghost" href="/referrals{"?new=1" if welcome else ""}">No, it isn't</a></form></section>''', u))

    def no_roles(self, u):
        """What a referrer sees in place of roles when there are none: why, what happens next, and what they can do now."""
        co = e(u["company"] or "Your company")
        if not u["careers_url"]:
            return (f"<b>Your company's open roles aren't here yet.</b><br>Load them so people can pick one, and so every request is checked against it.",
                    self.load_roles_button(u))
        add = '<a class="btn ghost" href="/referrals?tab=posts#broadcast">Add a role</a>'
        if u["roles_fetched_at"]:
            return (f"<b>{co}'s job board has no open roles today.</b><br>{NO_ROLES_OK} We check the board every day and add roles when they appear. "
                    "If you know of an opening, you can add it so people can pick it.", add)
        ghost = self.load_roles_button(u).replace('class="btn"', 'class="btn ghost"')
        return (f"<b>{co}'s open roles aren't loaded.</b><br>{NO_ROLES_OK} You can also try loading the roles, or add the ones you know about.", ghost + add)

    def open_count(self, r):
        """Roles people can pick on a referrer's page: the company's, and ones the referrer added."""
        rows = store.roles(r["id"])
        urls = {x["url"] for x in rows}
        return len(rows) + sum(1 for b in posted_open(r) if b["job_url"] not in urls)

    # ---------- referrer dashboard ----------
    def dashboard(self, msg="", err=""):
        u = self.need_user(referrer=True)
        if not u:
            return
        qy = self.query()
        msg = msg or TAKING.get(qy.get("taking", ""), "")
        everyone = store.q("SELECT * FROM requests WHERE referrer_id = ? "
                           "ORDER BY (fit_state = 'pending'), COALESCE(fit_score, -1) DESC, created_at DESC", (u["id"],))
        total = people_in(everyone)
        counts = {k: people_in(r for r in everyone if r["status"] in sts) for k, (_, sts) in STAGES.items()}
        fits = fit_count(u["id"])
        pending = any(r["fit_state"] == "pending" for r in everyone)
        stage = qy.get("stage")
        if stage not in STAGES:  # links from before the stages existed carry ?status=
            stage = next((k for k, (_, sts) in STAGES.items() if qy.get("status") in sts), "review")
        by = "role" if qy.get("by") == "role" else "fit"
        fit_only = qy.get("fits") == "1"
        find = (qy.get("q") or "").strip()[:80]
        good = lambda r: r["fit_state"] == "done" and r["verdict"] in ("strong", "possible")
        photo = {r["id"]: (r["photo_file"], r["li_name"]) for r in store.q(
            "SELECT id, photo_file, li_name FROM users WHERE id IN (SELECT candidate_id FROM requests WHERE referrer_id = ?)", (u["id"],))}

        def about(r):
            """(the open role they asked for, else the closest one, else '', and what to say when there is none)."""
            fit = json.loads(r["fit_json"]) if r["fit_json"] else {}
            alts = fit.get("alternatives") or []
            return ((fit.get("role") or {}).get("title") or r["job_title"] or "", alts[0]["title"] if alts else "",
                    "Their job link isn't among the open roles" if r["job_url"] else "No role named")

        # A search looks through everyone, whatever was decided about them.
        rows = [r for r in everyone if find.lower() in " ".join(
            [r["name"] or "", r["current_title"] or "", r["current_company"] or "", r["subject"] or "", *about(r)[:2]]).lower()] \
            if find else [r for r in everyone if r["status"] in STAGES[stage][1]]
        nested = {}  # one card per person: their best request in front, the others inside it
        for r in rows:
            nested.setdefault(person_key(r), []).append(r)
        rows = [g[0] for g in nested.values()]
        n_fit = sum(1 for r in rows if good(r))
        if fit_only:
            rows = [r for r in rows if good(r)]
        here = {"tab": "requests", "stage": stage, **({"by": by} if by == "role" else {}), **({"fits": 1} if fit_only else {}), **({"q": find} if find else {})}

        def link(**k):
            return e("/referrals?" + urllib.parse.urlencode({x: v for x, v in {**here, **k}.items() if v}))
        filters = ('<div class="stagebar"><nav class="pills" aria-label="Filter">' + "".join(
            f'<a class="pill{" active" if k == stage and not find else ""}" href="{link(stage=k, q="")}">{label} <i>{counts[k]}</i></a>'
            for k, (label, _) in STAGES.items())
            + f'<a class="pill fits{" active" if fit_only else ""}" href="{link(fits="" if fit_only else 1)}" aria-pressed="{"true" if fit_only else "false"}">Only fits</a>'
            + f'<a class="pill{" active" if by == "role" else ""}" href="{link(by="" if by == "role" else "role")}">By role</a></nav>'
            + f'<form class="search" method="get" action="/referrals" role="search"><input type="hidden" name="tab" value="requests"><input type="hidden" name="stage" value="{stage}">'
            f'<input type="search" name="q" value="{e(find)}" placeholder="Search name or role" aria-label="Search name or role"></form></div>') if total else ""
        if find:
            filters += f'<p class="found">{len(rows)} {"person matches" if len(rows) == 1 else "people match"} “{e(find)}”. <a href="{link(q="")}">Clear search</a></p>'
        elif n_fit and not fit_only and len(rows) > n_fit:
            filters += (f'<div class="startbar"><span><b>{n_fit} {"person here fits" if n_fit == 1 else "people here fit"} an open role.</b> Start there.</span>'
                        f'<a href="{link(fits=1)}">Show only fits →</a></div>')

        def card(r):
            role, near, none = about(r)
            who = " · ".join(x for x in (r["current_title"], r["current_company"]) if x)
            src = f'<span class="src">{SOURCES[r["source"]]}</span>' if r["source"] in SOURCES else ""
            wait = r["fit_state"] == "pending"
            verdict = "pending" if wait else r["verdict"] if r["verdict"] in VERDICTS else "needs_info"
            sc = int(r["fit_score"] or 0)
            score = "…" if wait else sc if sc or verdict != "needs_info" else "–"
            wants = f"Asked for <b>{e(role)}</b>" if role else f"{none} · closest is <b>{e(near)}</b>" if near else none
            if r["source"] in SOURCES:
                line = r["subject"] or imports.preview(r["cover_letter"])
            else:
                line = " ".join((r["cover_letter"] or "").split())
            said = f'<p class="said">“{e(line[:240])}{"…" if len(line) > 240 else ""}”</p>' if line else ""
            show = find or len(STAGES[stage][1]) > 1 and r["status"] != "new"
            rest = nested[person_key(r)][1:]
            thread = thread_of([x for x in (r, *rest) if x["source"] in SOURCES])
            more = ""
            if len(thread) > 1:
                more = (f'<details class="thread"><summary>{len(thread)} messages</summary><ul>'
                        + "".join(f'<li>{f"<time>{e(d)}</time>" if d else ""}{e(m[:300])}{"…" if len(m) > 300 else ""}</li>' for d, m in thread[-THREAD_SHOW:])
                        + "</ul></details>")
            others = [x for x in (r, *rest) if x["source"] not in SOURCES and x is not r]
            if others:
                more += (f'<details class="thread"><summary>{len(others)} more {"request" if len(others) == 1 else "requests"}</summary><ul>'
                         + "".join(f'<li>{self.other_request(x, about(x)[0])}</li>' for x in others) + "</ul></details>")
            state = (f'<span class="st {e(r["status"])}">{e(REFERRER_STATUS[r["status"]])}</span>' if show else
                     '<span class="st new">New</span>' if r["status"] == "new" and not r["opened_at"] else "")
            open_ = r["status"] in ("referred", "declined", "expired")
            acts = (f'<a class="btn small{" ghost" if open_ else ""}" href="/dashboard/r/{r["id"]}">{"Open" if open_ else "Review"}</a>'
                    + (f'<a class="btn ghost small" href="/dashboard/r/{r["id"]}/resume">Resume</a>' if r["resume_file"] else ""))
            return (f'<article class="req">{avatar(r["name"], *photo.get(r["candidate_id"], ("", "")))}<div class="who"><h3><a href="/dashboard/r/{r["id"]}">{e(r["name"])}</a>{src}{state}'
                    f'<time>{ago(r["created_at"])}</time></h3>{f"<p>{e(who)}</p>" if who else ""}<p class="wants">{wants}</p>{said}{more}<div class="acts">{acts}</div></div>'
                    f'<a class="pts {verdict}" href="/dashboard/r/{r["id"]}" tabindex="-1"><b>{score}</b><span>{"Checking" if wait else VERDICTS[verdict]}</span></a></article>')

        def fold(cards, n, key):
            rest = (f'<details class="rest" data-keep="{e(stage)}:{e(key)}:rest"><summary>Show {len(cards) - n} more</summary>{"".join(cards[n:])}</details>'
                    if len(cards) > n else "")
            return "".join(cards[:n]) + rest
        if by == "role" and rows:
            groups = {}  # rows arrive best fit first, so each role's do too
            for r in rows:
                role, near, none = about(r)
                groups.setdefault(role or near or none, []).append(r)
            last = ("Their job link isn't among the open roles", "No role named")  # real roles first
            groups = dict(sorted(groups.items(), key=lambda kv: kv[0] in last))
            # Open where there's someone to refer; the rest stay one line each until wanted.
            opened = set([k for k, g in groups.items() if any(map(good, g))][:3] or list(groups)[:1])
            lists = ""
            for k, g in groups.items():
                n_good = sum(map(good, g))
                lists += (f'<details class="group" data-keep="{e(stage)}:{e(k)}"{" open" if k in opened else ""}><summary><h2>{e(k)}</h2><span class="n">{len(g)}</span>'
                          f'{f"<em>{n_good} fit</em>" if n_good else ""}</summary>{fold([card(r) for r in g], GROUP_SHOW, k)}</details>')
            lists = f'<div class="groups">{lists}</div>'
        elif rows:
            lists = f'<div class="reqs">{fold([card(r) for r in rows], LIST_SHOW, "all")}</div>'
        elif total:
            lists = f'<div class="empty">{"No one here." if find else "No one here fits an open role yet." if fit_only and counts[stage] else STAGE_EMPTY[stage]}</div>'
        else:
            lists = ""
        if total == 0:
            tally = "No one has asked you yet."
        else:
            tally = (f'{total} {"people" if total != 1 else "person"} asked you. '
                     f'{str(fits) + (" fits" if fits == 1 else " fit") + " a role." if fits else "None fit a role yet." if not pending else "Checking fit…"}'
                     f' Best fit for {e(u["company"] or "your company")} first.')
        roles_n = len(store.roles(u["id"]))
        load = "" if roles_n or not total else (
            '<div class="load-roles"><div><b>Load your company\'s open roles to sort these.</b>'
            f'<span>Every request is scored against the real roles. {("Can&#x27;t load them? " + NO_ROLES_OK) if u["careers_url"] else "Without them, RefSort can&#x27;t tell who fits."}</span></div><div class="ctas">{self.load_roles_button(u)}'
            + ('<a class="btn ghost" href="/referrals?tab=posts#broadcast">Add a role yourself</a>' if u["careers_url"] else "") + '</div></div>'
            if not u["roles_fetched_at"] else
            f'<div class="load-roles"><div><b>{e(u["company"] or "Your company")}\'s job board has no open roles today.</b>'
            f'<span>{NO_ROLES_OK} We check the board every day.</span></div>'
            '<a class="btn ghost" href="/referrals?tab=posts#broadcast">Add a role</a></div>')
        start = "" if total else f'<section class="card setup"><h2>Three steps to your first request</h2>{self.setup_steps(u)}</section>'
        how = f'<p class="muted small how-fit">{FIT_HOW()}</p>'
        body = f"""<div class="with-rail"><section><h1>Requests</h1><p class="lead">{tally}</p>{how}
{flash(msg, err)}{start}{self.work_note(u)}{load}{filters}{lists}{"" if total else SAMPLES}</section>{self.requests_rail(u, everyone, roles_n)}</div><script src="/assets/kit.js" defer></script>"""
        if store.q("SELECT COUNT(*) FROM requests WHERE referrer_id = ? AND opened_at IS NOT NULL", (u["id"],), one=True)[0] >= 3:
            body += self.feedback_box(u, "queue", "Is this list saving you time compared with your LinkedIn inbox?", "/referrals?tab=requests")
        party = getattr(self, "new_page", False) or self.query().get("new") == "1"
        if party:
            body += self.share_popup(u)
        self.send(page("Requests", body, u, refresh=5 if pending and not (msg or err or party) else None, here="/referrals"))

    def other_request(self, r, role):
        """One line for another request from the same person."""
        return (f'<time>{ago(r["created_at"])}</time><a href="/dashboard/r/{r["id"]}">{e(role or "No role named")}</a> '
                f'<span class="st {e(r["status"])}">{e(REFERRER_STATUS[r["status"]])}</span>')

    def same_person(self, u, r):
        """Other requests this referrer has from the person behind r: (from the same import, the rest)."""
        key = person_key(r)
        rest = [x for x in store.q("SELECT * FROM requests WHERE referrer_id = ? AND id != ? ORDER BY created_at DESC", (u["id"], r["id"])) if person_key(x) == key]
        joined = [x for x in rest if x["source"] in SOURCES and r["source"] in SOURCES]
        return joined, [x for x in rest if x not in joined]

    def requests_rail(self, u, everyone, roles_n):
        """Beside the requests: the page link and its switch, what's left to set up, and replies to paste."""
        share = f'{e(self.base_url())}/@{e(u["handle"])}'
        link = "" if not everyone else (  # the first-time steps already hold the link
            f'<div class="copy"><input id="page-link" value="{share}" aria-label="Your page link" readonly><button type="button" class="btn small" data-copy="page-link">Copy</button></div>')
        cards = (f'<section class="rcard green"><h2>Your referral page</h2><p>Send this to anyone who asks you for a referral.</p>{link}'
                 f'{toggle(u, "/referrals?tab=requests")}<p class="small">{"Only people I know" if u["who_asks"] == "known" else "Open to anyone"} · <a href="/account#who-asks">Change who can ask</a></p>'
                 f'<p><a href="/@{e(u["handle"])}">See your page</a></p></section>')
        if not everyone:
            return f'<aside class="rail">{cards}</aside>'
        brought = bool(u["synced_at"] or any(r["source"] in SOURCES for r in everyone))
        steps = [(bool(roles_n or u["roles_fetched_at"]), "Load your company's open roles", "/account#roles"), (bool(u["photo_file"]), "Add your photo", "/account#photo"),
                 (any(r["source"] not in SOURCES for r in everyone), "Get a request through your page", "/dashboard/reply-kit"),
                 (brought, "Bring in requests from LinkedIn", "#sync")]
        done = sum(1 for x in steps if x[0])
        if done < len(steps):
            cards += (f'<section class="rcard"><h2>Finish setting up <i>{done} of {len(steps)}</i></h2><div class="progress"><i style="width:{100 * done // len(steps)}%"></i></div><ul class="todo">'
                      + "".join(f'<li{" class=done" if ok else ""}>{text if ok else f"<a href={chr(34)}{to}{chr(34)}>{text}</a>"}</li>' for ok, text, to in steps) + '</ul></section>')
        cards += ('<section class="rcard"><h2>Ready-made replies</h2><p>Paste one when someone asks you in LinkedIn or by email. It sends them to your page.</p>'
                  f'<p><a href="/dashboard/reply-kit">Get the replies</a></p></section><section class="rcard">{self.import_card(u)}</section>')
        return f'<aside class="rail">{cards}</aside>'

    def load_roles_button(self, u):
        if not u["careers_url"]:
            return '<a class="btn" href="/account#careers_url">Add my careers page</a>'
        if not fetch_jobs.detect(u["careers_url"])[0]:  # trying the same link again wouldn't help
            return '<a class="btn" href="/account#careers_url">Change my careers page link</a>'
        return (f'<form method="post" action="/profile/roles"><input type="hidden" name="csrf" value="{e(u["csrf"])}">'
                '<input type="hidden" name="back" value="requests"><button class="btn">Load my company\'s roles</button></form>')

    def linkedin_post(self, u):
        """A post in the referrer's own voice, for them to edit and publish."""
        return (f"I'm happy to refer people at {u['company'] or 'my company'}.\n\n"
                "My DMs fill up fast and I don't want to miss anyone, so I now take every referral request in one place:\n"
                f'{self.base_url()}/@{u["handle"]}\n\n'
                "Pick the role you want, add your resume and a short note about why you fit. I can see how each request matches our open roles, "
                "and you can follow what happens to yours.\n\n"
                "Know someone who's looking? Please send this their way.")

    def share_popup(self, u):
        """Right after someone makes their page: party poppers, the line for their LinkedIn bio, and a post. party.js opens it."""
        bio = re.sub(r"https?://", "", f'Share referral requests here - {self.base_url()}/@{u["handle"]}')
        text = self.linkedin_post(u)
        post = "https://www.linkedin.com/feed/?" + urllib.parse.urlencode({"shareActive": "true", "text": text}, quote_via=urllib.parse.quote)
        if u["who_asks"] == "known":  # a private link in a public bio wouldn't stay private
            reply = f'Happy to help! Please send me your request here, with your resume and the role you want: {self.base_url()}/@{u["handle"]}'
            return ('<dialog class="party" id="party" aria-labelledby="party-title"><div class="party-card"><h2 id="party-title">Your referral page is live</h2>'
                    '<p>Your link is private: only people you give it to can find your page.</p>'
                    '<section><h3>Reply with it</h3><small>Paste this when someone you know asks you for a referral.</small>'
                    f'<textarea id="share-bio" rows="3" aria-label="Reply with your link">{e(reply)}</textarea>'
                    '<a class="btn" data-share="share-bio" autofocus href="https://www.linkedin.com/messaging/" target="_blank" rel="noopener">Copy and open my messages</a></section>'
                    '<section><h3>Or post it for your connections</h3><small>On LinkedIn, choose "Connections only" before you post. You can then add the post to Featured on your profile.</small>'
                    f'<textarea id="share-post" rows="5" aria-label="Post">{e(text)}</textarea>'
                    f'<a class="btn ghost" id="party-post" data-share="share-post" href="{e(post)}" target="_blank" rel="noopener">Post on LinkedIn</a></section>'
                    '<p class="small"><a href="/account#who-asks">Let anyone ask me instead</a></p>'
                    '<form method="dialog"><button class="link">Not now</button></form></div></dialog><script src="/assets/party.js?v=3" defer></script>')
        return (f'<dialog class="party" id="party" aria-labelledby="party-title"><div class="party-card"><h2 id="party-title">Your referral page is live</h2>'
                '<p>Tell people on LinkedIn, so they ask you there and not in your DMs.</p>'
                '<section><h3>Add it to your bio</h3><small>Copy this, then paste it into your headline or About section.</small>'
                f'<textarea id="share-bio" rows="2" aria-label="Line for your bio">{e(bio)}</textarea>'
                f'<a class="btn" data-share="share-bio" autofocus href="{e(u["linkedin_url"])}" target="_blank" rel="noopener">Copy and open my profile</a></section>'
                '<section><h3>Or write a post</h3><small>Edit it so it sounds like you.</small>'
                f'<textarea id="share-post" rows="5" aria-label="Post">{e(text)}</textarea>'
                f'<a class="btn ghost" id="party-post" data-share="share-post" href="{e(post)}" target="_blank" rel="noopener">Post on LinkedIn</a></section>'
                '<form method="dialog"><button class="link">Not now</button></form></div></dialog><script src="/assets/party.js?v=3" defer></script>')

    def setup_steps(self, u):
        """What a new referrer does, in order, until the first request arrives."""
        n = store.q("SELECT COUNT(*) n FROM roles WHERE referrer_id = ?", (u["id"],), one=True)["n"]
        co = e(u["company"] or "your company")
        step = lambda done, i, title, text, act: (f'<li{" class=done" if done else ""}><span class="num">{"✓" if done else i}</span><div><b>{title}</b>'
                                                   f'<p>{text}</p>{act}</div></li>')
        added = len(posted_open(u))
        if n:
            first = step(True, 1, f"{co}'s {n} open {'role is' if n == 1 else 'roles are'} loaded", "Every request is checked against these.", "")
        elif added:
            first = step(True, 1, f"You added {added} role{'s' if added != 1 else ''}", "People can pick from these on your page.",
                         '<p class="small"><a href="/referrals?tab=posts#broadcast">Add another</a></p>')
        elif u["roles_fetched_at"]:
            first = step(True, 1, f"{co}'s job board has no open roles today", NO_ROLES_OK + " We check the board every day and add roles when they appear.",
                         '<p class="small"><a href="/referrals?tab=posts#broadcast">Add a role you know about</a> (optional)</p>')
        else:
            first = step(False, 1, f"Load {co}'s open roles", "So every request can be checked against a real job. Without them, we can't tell who fits.",
                         self.load_roles_button(u) + (' <a href="/referrals?tab=posts#broadcast">or add a role yourself</a>'
                                                       f'<p class="small">Can\'t load them? {NO_ROLES_OK}</p>' if u["careers_url"] else ""))
        return ('<ol class="setup-steps">'
                + first
                + step(False, 2, "Share your page link", "Send it whenever someone asks you for a referral" + (". It's private: only people you give it to can find your page." if u["who_asks"] == "known" else ", or put it on your LinkedIn profile."),
                       f'<div class="copy"><input id="page-link" value="{e(self.base_url())}/@{e(u["handle"])}" aria-label="Your page link" readonly>'
                       '<button type="button" class="btn dark small" data-copy="page-link">Copy link</button></div>'
                       f'<p class="small"><a href="/@{e(u["handle"])}">See your page</a> · <a href="/dashboard/reply-kit">Get a ready-made reply to paste</a></p>')
                + step(False, 3, "Bring in people who already asked you", "Upload your LinkedIn messages and we'll pick out the referral requests. LinkedIn takes up to a day to send you the file.",
                       self.import_card(u))
                + '</ol>')

    # ---------- messages between candidates and referrers ----------
    MSG_MAX = 1000

    def chat_state(self, me, r):
        """For a visitor on referrer r's page: ('open', conv) | ('can', None) | (reason, None)."""
        if not me:
            return "login", None
        if me["id"] == r["id"]:
            return "self", None
        conv = store.q("SELECT * FROM conversations WHERE referrer_id = ? AND candidate_id = ?", (r["id"], me["id"]), one=True)
        if conv:
            return "open", conv
        if not r["questions_on"]:
            return "off", None
        if store.q("SELECT 1 FROM blocks WHERE referrer_id = ? AND candidate_id = ?", (r["id"], me["id"]), one=True):
            return "blocked", None
        has_cv = me["resume_file"] and (store.data_dir() / "resumes" / me["resume_file"]).exists()
        if not (me["profile_done"] and has_cv and me["email_verified"]):
            return "profile", None
        if not verified(me):
            return "verify", None
        return "can", None

    def chat_box(self, r, handle):
        """The 'ask a question' box on a referrer's page."""
        me = self.user()
        state, conv = self.chat_state(me, r)
        first = e(first_name(r["name"]))
        if state in ("self", "off", "blocked"):
            return ""
        if state == "login":
            return (f'<div class="chatbox"><b>Have a question first?</b><p class="small"><a href="/login?next=/@{e(handle)}%23message">'
                    f'Log in</a> to ask {first} about the team or the company.</p></div>')
        if state == "open":
            return (f'<div class="chatbox"><b>Your conversation with {first}</b><p class="small">'
                    f'<a href="/messages/{conv["id"]}">Open it</a></p></div>')
        if state == "verify":
            return (f'<div class="chatbox"><b>Have a question first?</b><p class="small"><a href="/@{e(handle)}/ask">Confirm your LinkedIn</a> '
                    f'to message {first}.</p></div>')
        if state == "profile":
            return (f'<div class="chatbox"><b>Have a question first?</b><p class="small"><a href="/profile?as=candidate">Finish your profile '
                    f'with your resume</a> to message {first}.</p></div>')
        return (f'<details class="chatbox" id="message"><summary>Ask {first} a question first</summary>'
                f'<form method="post" action="/@{e(handle)}/message" class="grid"><input type="hidden" name="csrf" value="{e(me["csrf"])}">'
                f'<textarea name="body" rows="4" maxlength="{self.MSG_MAX}" required placeholder="Ask about the team or the company, '
                f'or say what you have worked on."></textarea>'
                f'<small>{first} sees your profile and resume with it. You can send one message, then wait for a reply.</small>'
                f'<div><button class="btn dark small">Send</button></div></form></details>')

    def _post_message(self, conv, me, body):
        side = "r" if conv["referrer_id"] == me["id"] else "c"
        now = time.time()
        store.run("INSERT INTO messages (conversation_id, sender_id, body, created_at) VALUES (?,?,?,?)", (conv["id"], me["id"], body, now))
        other = "candidate_unread" if side == "r" else "referrer_unread"
        store.run(f"UPDATE conversations SET last_from = ?, updated_at = ?, {other} = {other} + 1 WHERE id = ?", (side, now, conv["id"]))

    def _clean_body(self, f):
        body = re.sub(r"\n{3,}", "\n\n", (f.get("body") or "").replace("\r", "")).strip()
        return body[:self.MSG_MAX]

    def chat_start(self, handle, f):
        me = self.need_user(f)
        if not me:
            return
        r = self.referrer(handle)
        if not r:
            return self.not_found()
        state, conv = self.chat_state(me, r)
        if state == "open":
            return self.thread_send(conv["id"], f)
        if state != "can":
            return self.redirect(f"/@{handle}")
        body = self._clean_body(f)
        if not body:
            return self.redirect(f"/@{handle}#message")
        if limited("chat-start", me["id"], 5, 86400):
            return self.send(page("Slow down", '<section class="card narrow"><h1>That\'s a lot of new conversations today.</h1>'
                                  '<p>Try again tomorrow.</p></section>', me), 429)
        now = time.time()
        cid = store.run("INSERT OR IGNORE INTO conversations (referrer_id, candidate_id, created_at, updated_at) VALUES (?,?,?,?)",
                        (r["id"], me["id"], now, now))
        conv = store.q("SELECT * FROM conversations WHERE referrer_id = ? AND candidate_id = ?", (r["id"], me["id"]), one=True)
        self._post_message(conv, me, body)
        self.redirect(f"/messages/{conv['id']}")

    def chat_from_ask(self, rid, f):
        """A referrer starts (or opens) a conversation with someone who asked them through RefSort."""
        u = self.need_user(f, referrer=True)
        if not u:
            return
        r = store.q("SELECT candidate_id FROM requests WHERE id = ? AND referrer_id = ?", (rid, u["id"]), one=True)
        if not r or not r["candidate_id"]:
            return self.not_found()
        now = time.time()
        store.run("INSERT OR IGNORE INTO conversations (referrer_id, candidate_id, created_at, updated_at) VALUES (?,?,?,?)",
                  (u["id"], r["candidate_id"], now, now))
        conv = store.q("SELECT id FROM conversations WHERE referrer_id = ? AND candidate_id = ?", (u["id"], r["candidate_id"]), one=True)
        self.redirect(f"/messages/{conv['id']}")

    def _conv_for(self, cid, u):
        return store.q("SELECT * FROM conversations WHERE id = ? AND (referrer_id = ? OR candidate_id = ?)", (cid, u["id"], u["id"]), one=True)

    def thread(self, cid, err=""):
        u = self.need_user()
        if not u:
            return
        conv = self._conv_for(cid, u)
        if not conv:
            return self.not_found()
        mine = "referrer_unread" if conv["referrer_id"] == u["id"] else "candidate_unread"
        store.run(f"UPDATE conversations SET {mine} = 0 WHERE id = ?", (cid,))
        as_ref = conv["referrer_id"] == u["id"]
        other = store.q("SELECT * FROM users WHERE id = ?", (conv["candidate_id"] if as_ref else conv["referrer_id"],), one=True)
        oname = other["name"] if other else "Someone"
        ofirst = e(first_name(oname))
        msgs = store.q("SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at", (cid,))
        bubbles = "".join(
            f'<div class="msg{" me" if m["sender_id"] == u["id"] else ""}"><p>{e(m["body"])}</p><span>{ago(m["created_at"])}</span></div>'
            for m in msgs) or f'<p class="muted">No messages yet. Write the first one to {ofirst}.</p>'
        blocked = store.q("SELECT 1 FROM blocks WHERE referrer_id = ? AND candidate_id = ?", (conv["referrer_id"], conv["candidate_id"]), one=True)
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'
        if as_ref and other:
            ask = store.q("SELECT id FROM requests WHERE referrer_id = ? AND candidate_id = ? ORDER BY created_at DESC LIMIT 1",
                          (u["id"], other["id"]), one=True)
            where = seek_where(other)
            ctx = " · ".join(x for x in (e(other["title"] or ""), e(other["seeking"] and "Wants: " + other["seeking"] or ""), e(where)) if x)
            links = [linkedin_link(other["linkedin_url"])]
            if ask:
                links.append(f'<a href="/dashboard/r/{ask["id"]}">Their referral ask</a>')
            head = f'<h1>{e(oname)}</h1><p class="muted">{ctx}</p><p class="small">{" · ".join(x for x in links if x)}</p>'
        else:
            head = (f'<h1>{e(oname)}</h1><p class="muted">{e(other["title"] or "") if other else ""}'
                    f'{" at " if other and other["title"] and other["company"] else ""}{e(other["company"] or "") if other else ""}</p>'
                    + (f'<p class="small"><a href="/@{e(other["handle"])}">Their page and open roles</a></p>' if other and other["handle"] else ""))
        if blocked:
            form = f'<p class="notice">{"You blocked " + ofirst + "." if as_ref else "You can\'t send messages here."}</p>'
        elif not as_ref and conv["last_from"] == "c":
            form = f'<p class="notice">Sent. Wait for {ofirst} to reply before you write again.</p>'
        else:
            form = (f'<form method="post" action="/messages/{cid}" class="grid reply">{csrf}'
                    f'<textarea name="body" rows="3" maxlength="{self.MSG_MAX}" required placeholder="Write to {ofirst}"></textarea>'
                    f'<div><button class="btn dark small">Send</button></div></form>')
        block = (f'<form method="post" action="/messages/{cid}/block" class="block-form">{csrf}'
                 f'<button class="link danger">Block {ofirst}</button> <span class="muted small">They can\'t message or ask you again.</span></form>'
                 if as_ref and not blocked else "")
        body = (f'<a class="back" href="/referrals?tab=messages">← Messages</a>'
                f'<section class="card thread">{head}<div class="msgs">{bubbles}</div>{flash(err=err)}{form}{block}</section>')
        self.send(page(f"Messages · {oname}", body, u, here="/referrals?tab=messages", side="refer" if as_ref else "seek"))

    def thread_send(self, cid, f):
        u = self.need_user(f)
        if not u:
            return
        conv = self._conv_for(cid, u)
        if not conv:
            return self.not_found()
        if store.q("SELECT 1 FROM blocks WHERE referrer_id = ? AND candidate_id = ?", (conv["referrer_id"], conv["candidate_id"]), one=True):
            return self.thread(cid)
        if conv["candidate_id"] == u["id"] and conv["last_from"] == "c":
            return self.thread(cid, err="Wait for a reply before you write again.")
        body = self._clean_body(f)
        if not body:
            return self.redirect(f"/messages/{cid}")
        if limited("chat", u["id"], 40, 3600):
            return self.thread(cid, err="That's a lot of messages for one hour. Try again later.")
        self._post_message(conv, u, body)
        self.redirect(f"/messages/{cid}")

    def thread_block(self, cid, f):
        u = self.need_user(f)
        if not u:
            return
        conv = self._conv_for(cid, u)
        if not conv or conv["referrer_id"] != u["id"]:
            return self.not_found()
        store.run("INSERT OR IGNORE INTO blocks VALUES (?,?,?)", (u["id"], conv["candidate_id"], time.time()))
        self.redirect(f"/messages/{cid}")

    def messages_page(self):
        u = self.need_user()
        if not u:
            return
        convs = store.q("SELECT c.*, CASE WHEN c.referrer_id = ? THEN c.referrer_unread ELSE c.candidate_unread END AS unread, "
                        "u.name AS oname, u.company AS ocompany, u.photo_file AS ophoto, u.li_name AS oli, "
                        "(SELECT body FROM messages m WHERE m.conversation_id = c.id ORDER BY created_at DESC LIMIT 1) AS last "
                        "FROM conversations c JOIN users u ON u.id = CASE WHEN c.referrer_id = ? THEN c.candidate_id ELSE c.referrer_id END "
                        "WHERE c.referrer_id = ? OR c.candidate_id = ? ORDER BY c.updated_at DESC", (u["id"],) * 4)
        rows = []
        for c in convs:
            as_ref = c["referrer_id"] == u["id"]
            label = "wrote to you" if as_ref else f'({e(c["ocompany"] or "")})' if c["ocompany"] else ""
            rows.append(f'<a class="convo{" unread" if c["unread"] else ""}" href="/messages/{c["id"]}">{avatar(c["oname"], c["ophoto"], c["oli"])}<div><b>{e(c["oname"])} '
                        f'<i class="v">{label}</i></b><span>{e((c["last"] or "No messages yet")[:140])}</span></div>'
                        f'<div class="meta">{f"<i>{c["unread"]}</i>" if c["unread"] else ""}<span>{ago(c["updated_at"])}</span></div></a>')
        empty = ('<div class="empty">No messages yet. ' + (("Candidates can ask you questions from your page." if u["questions_on"] else
                  'Candidates can\'t message you: messages are off. <a href="/account#questions_on">Turn them on</a>.') if side_of(u) == "refer" else
                 'Open a referrer\'s page from their link to ask them a question.') + '</div>')
        body = (f'<section><div class="dash-head"><div><h1>Messages</h1>'
                f'<p class="muted">Questions between candidates and referrers. Candidates send one message, then wait for a reply.</p>'
                f'</div></div><div class="convos">{"".join(rows) or empty}</div></section>')
        self.send(page("Messages", body, u, here="/referrals?tab=messages"))

    def referrals(self):
        u = self.need_user()
        if not u:
            return
        if not u["profile_done"]:
            return self.redirect("/profile")
        tab = self.query().get("tab")
        if tab == "inbox":  # its name until December 2026; old emails link to it
            tab = "requests"
        if tab == "messages":
            return self.messages_page()
        if tab not in ("requests", "sent", "posts") or (tab != "sent" and not u["gives_referrals"]):
            tab = "requests" if u["gives_referrals"] else "sent"
        return {"requests": self.dashboard, "sent": self.my_requests, "posts": self.posts_page}[tab]()

    def unsubscribe(self, post=False):
        """From the link in an email, no sign-in: the signed link is the proof. A click shows a button (so mail scanners
        that open links change nothing); the button, or a mail app's one-click unsubscribe, turns the emails off."""
        qy = self.query()
        uid, what = qy.get("u", ""), qy.get("w", "")
        ok = (uid.isdigit() and what in UNSUB_WHAT and secrets.compare_digest(qy.get("t", ""), store.sign("unsub", uid, what)))
        u = store.q("SELECT * FROM users WHERE id = ?", (int(uid),), one=True) if ok else None
        if not u:
            return self.send(page("Unsubscribe", '<section class="card narrow"><h1>That link doesn\'t work</h1><p>It may have been '
                                  'copied only in part. You can turn emails off in <a href="/emails">your email settings</a>.</p></section>',
                                  self.user()), 400)
        col, about = UNSUB_WHAT[what]
        if post:
            store.run(f"UPDATE users SET {col} = 0 WHERE id = ?", (u["id"],))
            body = (f'<section class="card narrow"><h1>You\'re unsubscribed</h1><p>RefSort won\'t email you about {about} any more. '
                    f'You still see them when you sign in.</p><p class="muted">Changed your mind? Turn them back on in '
                    f'<a href="/emails">your email settings</a>.</p></section>')
            return self.send(page("Unsubscribed", body, self.user()))
        body = (f'<section class="card narrow"><h1>Unsubscribe</h1><p>Stop emails to {e(mask_email(u["email"]))} about {about}?</p>'
                f'<form method="post" action="/unsubscribe?u={u["id"]}&amp;w={what}&amp;t={e(qy["t"])}">'
                f'<button class="btn">Unsubscribe</button></form></section>')
        self.send(page("Unsubscribe", body, self.user()))

    def emails_page(self):
        """Where the "Stop these emails" link in a new-ask email leads."""
        u = self.need_user()
        if u:
            asks = (f'<h2>When someone asks you</h2><p class="muted">We email you when someone asks you for a referral.</p>{notify_toggle(u, "/emails")}'
                    if u["gives_referrals"] else "")
            self.send(page("Emails", f'<section class="card narrow"><h1>Emails</h1>{asks}<h2>When you ask someone</h2>'
                           f'<p class="muted">We email you when a referrer acts on your request.</p>{notify_toggle(u, "/emails", "updates")}</section>', u))

    def posts_page(self, err=""):
        u = self.need_user(referrer=True)
        if not u:
            return
        body = f"""<section><h1>Broadcast a role</h1><p class="lead">Tell people which roles you can refer for. They show at the top of your page,
so the people you share your link with see them first.</p>{flash("", err)}</section>{self.broadcast_card(u)}"""
        self.send(page("Broadcast a role", body, u, here="/referrals?tab=posts"))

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
                      f"your request is checked against the open roles, so it doesn't get lost in my inbox.\n\nBest,\n{u["name"] or first}"),
            "headline": f"Referral requests: {bare}",
            "about": (f"Asking for a referral at {company}? Please send it through my page rather than a DM: {link} "
                      f"I see every request there with your resume and the role."),
            "post": self.linkedin_post(u),
            "featured": f"Ask me for a referral at {company}",
            "filter": '(referral OR "refer me") -from:linkedin.com -category:promotions',
        }

        def box(key, rows=3, label="Copy"):
            return (f'<div class="copy"><textarea id="kit-{key}" rows="{rows}" spellcheck="false">{e(texts[key])}</textarea>'
                    f'<button type="button" class="btn dark small" data-copy="kit-{key}">{label}</button></div>')

        body = f"""<section class="kit"><a class="back" href="/referrals">← Requests</a>
<span class="eyebrow">Ready-made replies</span><h1>Answer every referral DM with one link.</h1>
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
<div><h3>Post about it</h3>{box("post", 6)}</div>
<div><h3>Featured link</h3><p class="muted small">{'Your link is private, and Featured is public. Change <a href="/account#who-asks">who can ask you</a> to Open to anyone before you add it. ' if u["who_asks"] == "known" else ""}Profile → Add section → Featured → Add a link. Paste your page, then use this title:</p>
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
        self.send(page("Ready-made replies", body, u, here="/referrals"))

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
        linkedin = ('<p class="small muted">We read the export only to find referral requests. For each one we keep the person\'s name, their '
                    'LinkedIn link, what they wrote and when. Everything else in the file is discarded and never stored.</p>'
                    f'<form method="post" action="/import/linkedin" enctype="multipart/form-data" class="sync-row">{csrf}'
                    f'<label class="file"><span>The .zip file LinkedIn sends you</span><input type="file" name="export" accept=".zip,application/zip" required></label>'
                    f'<button class="btn dark small">Upload</button></form>')
        how = ('<details><summary>How to get the file from LinkedIn</summary><p class="muted small">In LinkedIn: Settings → Data privacy → '
               'Get a copy of your data → tick Connections, Messages and Invitations. LinkedIn emails you a zip, usually within a day. '
               'Upload it as it is; only the referral requests in it are kept.</p></details>')
        where = "LinkedIn and Gmail" if imports.gmail_configured() else "LinkedIn"
        intro = (f"<h2>Bring in the asks already in your inbox.</h2><p class=\"muted\">Referral requests sent to your {where} "
                 "before you had a page get the same fit check and join one sorted list.</p>" if wide else
                 f"<b>Bring in requests from your {where}</b>")
        return (f'<section class="sync{" wide" if wide else ""}" id="sync">{"<span class=\"eyebrow\">Sync</span>" if wide else ""}'
                f'{intro}{linkedin}{gmail}{how}{synced}</section>')

    def save_asks(self, u, source, asks):
        """Store imported asks; returns (new, updated). Re-imports update the text and re-run the fit check."""
        new = updated = 0
        for a in asks:
            old = store.q("SELECT id, cover_letter, subject, current_title, current_company, email FROM requests "
                          "WHERE referrer_id = ? AND source = ? AND external_id = ?", (u["id"], source, a["external_id"]), one=True)
            text, subject = a["text"][:8000], a.get("subject", "")[:300]
            known = {k: (a.get(k) or "")[:200] for k in ("current_title", "current_company", "email")}
            if old:
                fills = {k: v for k, v in known.items() if v and not old[k]}  # never overwrite what's already there
                if old["cover_letter"] == text and (old["subject"] or "") == subject and not fills:
                    continue
                store.run("UPDATE requests SET cover_letter = ?, subject = ?, job_url = COALESCE(NULLIF(?, ''), job_url), fit_state = 'pending', "
                          "current_title = CASE WHEN current_title IS NULL OR current_title = '' THEN ? ELSE current_title END, "
                          "current_company = CASE WHEN current_company IS NULL OR current_company = '' THEN ? ELSE current_company END, "
                          "email = CASE WHEN email IS NULL OR email = '' THEN ? ELSE email END WHERE id = ?",
                          (text, subject, safe_url(a.get("job_url")), known["current_title"], known["current_company"], known["email"], old["id"]))
                rid, updated = old["id"], updated + 1
            else:
                rid = store.run(
                    "INSERT INTO requests (referrer_id, candidate_id, created_at, name, email, linkedin_url, job_url, "
                    "cover_letter, source, external_id, subject, current_title, current_company) VALUES (?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (u["id"], a["date"], a["name"][:200], known["email"], a.get("linkedin_url", "")[:300],
                     safe_url(a.get("job_url"))[:1000], text, source, a["external_id"][:200], subject,
                     known["current_title"], known["current_company"]))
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
        self.dashboard(msg=f"Read {info['conversations']} LinkedIn conversations: {len(asks)} mention a referral"
                           + (f", {info['known']} with a job title from your connections. " if info.get("known") else ". ")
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
        self.redirect("/referrals")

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
        joined, others = self.same_person(u, r)
        for x in (r, *joined):
            if not x["opened_at"]:
                store.run("UPDATE requests SET opened_at = ? WHERE id = ?", (time.time(), x["id"]))
            store.run("UPDATE notices SET seen_at = ? WHERE user_id = ? AND request_id = ? AND seen_at IS NULL", (time.time(), u["id"], x["id"]))
        thread = thread_of([r, *joined]) if r["source"] in SOURCES else []
        letter = ('<ul class="msgs">' + "".join(f'<li>{f"<time>{e(d)}</time>" if d else ""}<div>{e(m)}</div></li>' for d, m in thread) + "</ul>" if len(thread) > 1
                  else f'<div class="letter">{e(r["cover_letter"]) or '<span class="muted">No cover letter.</span>'}</div>')
        also = "" if not others else (
            f'<section class="card"><h2>Also from {e(first_name(r["name"]))}</h2><ul class="msgs">' + "".join(
                f'<li>{self.other_request(x, ((json.loads(x["fit_json"]) if x["fit_json"] else {}).get("role") or {}).get("title"))}</li>' for x in others) + "</ul></section>")
        fit = json.loads(r["fit_json"]) if r["fit_json"] else {}
        role = fit.get("role")
        csrf = f'<input type="hidden" name="csrf" value="{e(u["csrf"])}">'

        def ul(items):
            return "<ul>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>" if items else '<p class="muted">—</p>'

        pend = r["fit_state"] == "pending"
        sc = int(r["fit_score"] or 0)
        vd = "pending" if pend else (r["verdict"] or "needs_info")
        if pend:
            fit_html = '<p class="muted">Checking fit… this page refreshes itself.</p>'
        else:
            alts = "".join(f'<li><b>{e(a["title"])}</b> · {e(a["fit"])}. {e(a["reason"])}</li>' for a in fit.get("alternatives", []))
            engine = ("Read and scored by AI. Read the resume before you decide." if r["fit_engine"] == "claude" else
                      "Scored by comparing the words in the resume with the job post. Read the resume before you decide.")
            # Rubric breakdown (fit checks from before the rubric have no "scores" or "flags": both stay optional).
            rubric = (fitcheck._scores_line(fit["scores"]) + (f' · evidence for {fit["evidence_coverage"]}% of the weight'
                      if fit.get("evidence_coverage") is not None else "")) if isinstance(fit.get("scores"), dict) else ""
            role_line = (f'<a href="{e(safe_url(role["url"]))}" target="_blank" rel="noopener">{e(role["title"])}</a> · {e(role["team"])} · {e(role["location"])}'
                         if role else f'<b>{e(r["job_title"])}</b>. {e(fitcheck.UNREAD)} Open the job link below to see what it needs.' if fit.get("role_note") == fitcheck.UNREAD
                         else f'<span class="error">{e(fit.get("role_note"))}</span>')
            m = store.q("SELECT title, team, location, url FROM roles WHERE referrer_id = ? AND id = ?",
                        (u["id"], fit["match"]), one=True) if fit.get("match") else None
            if m:  # they picked no open role: say which one they were checked against
                role_line = (f'<a href="{e(safe_url(m["url"]))}" target="_blank" rel="noopener">{e(m["title"])}</a> · {e(m["team"])} · {e(m["location"])}'
                             f' <span class="muted">(closest open role, {"their job post couldn’t be read" if r["job_title"] else "their link isn’t open" if r["job_url"] else "they didn’t pick one"})</span>')
            cols = "".join(f"<div><h4>{label}</h4>{ul(fit.get(k))}</div>" for label, k in
                           (("What fits", "strengths"), ("What doesn't", "gaps"), ("Worth checking", "flags"), ("We couldn't tell", "missing_info")) if fit.get(k))
            fit_html = f"""<div class="meter {e(vd)}"><i style="width:{sc}%"></i></div>
<p style="font-size:19px;max-width:760px">{e(fit.get("summary"))}</p><p><b>Role</b> {role_line}</p>{self.role_picker(u, r, csrf)}
<div class="three four">{cols}</div>
{f"<h4>{"Closest open roles" if m else "Roles they may fit better"}</h4><ul>{alts}</ul>" if alts else ""}<p class="muted small" style="margin-top:22px">{engine}</p>{f'<details class="how-scored"><summary>How the score adds up</summary><p class="muted small">{e(rubric)}. Each part is out of 3; ? means nothing on it in the resume.{f" Then {e(fit.get('edge'))}, a small plus that only orders people who already fit." if fit.get("edge") else ""}</p></details>' if rubric else ""}"""
        facts = [("Subject", e(r["subject"] or "")),
                 ("Email", f'<a href="mailto:{e(r["email"])}">{e(r["email"])}</a>' if r["email"] else ""),
                 ("LinkedIn", linkedin_link(r["linkedin_url"], r["linkedin_url"])),
                 ("Current", e(" · ".join(x for x in (r["current_title"], r["current_company"]) if x))),
                 ("Experience", e(r["years_exp"])), ("Location", e(r["location"])),
                 ("Expected pay", e(r["expected_pay"])), ("Notice period", e(r["notice_period"])),
                 ("Job link", f'<a href="{e(safe_url(r["job_url"]))}" target="_blank" rel="noopener">{e(r["job_url"])}</a>' if safe_url(r["job_url"]) else ""),
                 ("Asked about", e(r["job_title"]) if not r["role_id"] else ""), ("Job ID", e(r["job_id"])), ("Found on", e(FOUND_SHORT.get(r["found_on"], ""))),
                 ("GitHub / portfolio", f'<a href="{e(safe_url(r["portfolio_url"]))}" target="_blank" rel="noopener nofollow">{e(r["portfolio_url"])}</a>' if safe_url(r["portfolio_url"]) else ""),
                 ("Resume", f'<a href="/dashboard/r/{rid}/resume">{e(r["resume_name"] or "resume.pdf")}</a>' if r["resume_file"] else "")]
        dl = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts if v)
        if r["candidate_id"]:
            blocked = store.q("SELECT 1 FROM blocks WHERE referrer_id = ? AND candidate_id = ?", (u["id"], r["candidate_id"]), one=True)
            block_form = (f'<form method="post" action="/dashboard/r/{rid}/{"unblock" if blocked else "block"}" style="margin-top:8px">{csrf}'
                          + ('<span class="muted small">You blocked this person. </span><button class="link">Unblock</button>' if blocked else
                             '<button class="link danger">Block this person</button> <span class="muted small">They can\'t send you requests; '
                             'this one is marked declined.</span>') + '</form>')
        else:
            block_form = ""
        if r["candidate_id"]:
            block_form = (f'<form method="post" action="/dashboard/r/{rid}/message" style="margin-top:14px">{csrf}'
                          f'<button class="btn ghost small">Message {e(first_name(r["name"]))}</button></form>') + block_form
        opts = "".join(f'<option value="{s}"{" selected" if s == r["status"] else ""}>{REFERRER_STATUS[s]}</option>' for s in STATUSES)
        can_tell = bool(r["candidate_id"] and r["email"])
        if r["status"] == "referred":
            told = (f' {e(first_name(r["name"]))} was emailed {ago(r["told_at"])}.' if r["told_at"] else
                    "" if can_tell else " They asked outside RefSort, so let them know yourself.")
            referred = f'<div class="referred-done"><b>Referred{" " + ago(r["referred_at"]) if r["referred_at"] else ""}.</b>{told}</div>'
        else:
            referred = (f'<form method="post" action="/dashboard/r/{rid}/referred" class="referred-form">{csrf}'
                        f'<button class="btn">I\'ve referred them</button><small>Do this after you submit the referral in your company\'s system. '
                        + (f'We email {e(first_name(r["name"]))} to let them know.' if can_tell else
                           'They asked outside RefSort, so RefSort can\'t email them: let them know yourself.') + '</small></form>')
        resume_btn = f'<a class="btn ghost" href="/dashboard/r/{rid}/resume">Download resume</a>' if r["resume_file"] else ""
        quick = "" if r["status"] in ("referred", "declined", "expired") else (
            f'<form method="post" action="/dashboard/r/{rid}/status" class="quick">{csrf}<input type="hidden" name="note" value="{e(r["note"])}">'
            + ('' if r["status"] == "waiting" else '<button class="btn ghost small" name="status" value="waiting">Need more from them</button>')
            + '<button class="btn ghost small" name="status" value="declined">Not a fit</button></form>')
        if r["status"] == "expired":
            quick = ('<p class="notice">This ask closed because ' + ("its role is no longer on your careers page" if r["expired_why"] == "role"
                     else f"it had no answer for {EXPIRE_DAYS} days") + '. The job seeker was told. You can still change its status below.</p>')
        src = f'<span class="src">{SOURCES[r["source"]]}</span>' if r["source"] in SOURCES else ""
        label = "Checking" if pend else VERDICTS.get(r["verdict"], "")
        face = store.q("SELECT photo_file, li_name FROM users WHERE id = ?", (r["candidate_id"],), one=True) if r["candidate_id"] else None
        now = " at ".join(x for x in (r["current_title"], r["current_company"]) if x)
        body = f"""<a class="back" href="/referrals?tab=requests">← Requests</a>
<div class="with-rail detail"><div><section class="req-head">{avatar(r["name"], *(face if face else ("", "")))}<div><h1>{e(r["name"])}{src}</h1>
<p class="muted">{e(now) + " · " if now else ""}Asked {ago(r["created_at"])}</p></div>
<div class="pts big {e(vd)}"><b>{"…" if pend else sc if sc or vd != "needs_info" else "–"}</b><span>{e(label)}</span></div></section>
<section class="card">{fit_html}</section>
<section class="card"><span class="eyebrow">{("Their messages" if len(thread) > 1 else "Their message") if r["source"] in SOURCES else "Application"}</span>
{f"<dl>{dl}</dl>" if dl else ""}<div style="margin-top:{18 if dl else 0}px">{letter}</div></section>{also}</div>
<aside class="rail"><section class="card decide"><h2>Your decision</h2>{resume_btn}{referred}{quick}
<details class="more-fields"{" open" if r["note"] else ""}><summary>Status and private note</summary><form method="post" action="/dashboard/r/{rid}/status" class="grid">{csrf}
<label>Status<select name="status">{opts}</select></label>{field("Private note", "note", r["note"], "textarea", hint="Only you see this.")}
<div><button class="btn dark">Save</button></div></form></details>
<form method="post" action="/dashboard/r/{rid}/recheck">{csrf}<button class="link">Run the fit check again</button></form>
{block_form}<p class="muted small">They can see the status, never the score or your note. {"We tell them when you change it. If you pick the wrong one, you have 10 minutes to change it before the email goes, except for Referred, which goes at once." if r["candidate_id"] else ""}</p></section></aside></div>"""
        if r["status"] == "referred":
            body += self.feedback_box(u, "referred_someone", "How easy was it to decide and refer with RefSort?", f"/dashboard/r/{rid}")
        self.send(page(r["name"], body, u, refresh=4 if pend else None, here="/referrals"))

    def role_picker(self, u, r, csrf):
        """An imported ask that named a kind of role: pick the one they meant, with a reply to ask them which."""
        opts = fitcheck.role_options(r)
        if r["source"] not in SOURCES or not opts or (r["role_id"] and not self.query().get("change")):
            if r["source"] in SOURCES and r["role_said"] and r["role_id"]:
                how = (f"Chosen from “{e(r['role_said'])}” in their message." if opts == [r["role_id"]] else
                       f"They asked about “{e(r['role_said'])}”; you chose this role.")
                return f'<p class="muted small">{how} <a href="/dashboard/r/{r["id"]}?change=1#which-role">Change</a></p>'
            return ""
        roles = {x["id"]: x for x in store.roles(u["id"])}
        pick = [roles[i] for i in opts if i in roles]
        if not pick:
            return ""
        if self.query().get("change"):
            pick += [x for i, x in roles.items() if i not in opts]
        radios = "".join(f'<label class="check"><input type="radio" name="role_id" value="{e(x["id"])}"{" checked" if x["id"] == r["role_id"] else ""} '
                         f'required style="width:auto;margin-top:5px"><span><b>{e(x["title"])}</b> <span class="muted">· '
                         f'{e(" · ".join(v for v in (x["team"], x["location"]) if v))}</span></span></label>' for x in pick)
        first = first_name(r["name"])
        titles = "\n".join(f"- {x['title']}" + (f" ({x['location']})" if x["location"] else "") for x in pick[:len(opts)])
        reply = (f"Hi {first}, thanks for reaching out. There are a few {r['role_said']} roles open at {u['company']} right now:\n"
                 f"{titles}\n\nWhich one should I refer you for? If you can, send the job link too.")
        ask = (f'<p class="small" style="margin-top:18px">Not sure which one they mean? Send them this on {"LinkedIn" if r["source"] == "linkedin" else "email"}, then choose it here.</p>'
               f'<div class="copy"><textarea id="which-{r["id"]}" rows="5" spellcheck="false">{e(reply)}</textarea>'
               f'<button type="button" class="btn dark small" data-copy="which-{r["id"]}">Copy</button></div>'
               '<script src="/assets/kit.js" defer></script>') if len(opts) > 1 else ""
        return (f'<section class="card" id="which-role"><h3>Which role?</h3><p>They asked about “{e(r["role_said"])}”. '
                f'{len(opts)} open role{"s" if len(opts) != 1 else ""} fit{"" if len(opts) != 1 else "s"} that.</p>'
                f'<form method="post" action="/dashboard/r/{r["id"]}/role">{csrf}{radios}'
                f'<button class="btn small" style="margin-top:10px">Check them for this role</button></form>{ask}</section>')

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
            for x in (r, *self.same_person(u, r)[0]):  # one person's imported messages are decided together
                store.run("UPDATE requests SET status = ?, note = ? WHERE id = ?", (f["status"], f.get("note", "")[:4000], x["id"]))
                status_changed(x, f["status"])
                if f["status"] == "referred":
                    self.mark_referred(u, x)
        elif action == "referred":
            for x in (r, *self.same_person(u, r)[0]):
                store.run("UPDATE requests SET status = 'referred' WHERE id = ?", (x["id"],))
                status_changed(x, "referred")
                self.mark_referred(u, x)
        elif action == "role" and store.q("SELECT 1 FROM roles WHERE referrer_id = ? AND id = ?", (u["id"], f.get("role_id", "")), one=True):
            store.run("UPDATE requests SET role_id = ?, fit_state = 'pending' WHERE id = ?", (f["role_id"], rid))
            threading.Thread(target=fitcheck.run, args=(rid,), daemon=True).start()
        elif action == "recheck":
            store.run("UPDATE requests SET fit_state = 'pending' WHERE id = ?", (rid,))
            threading.Thread(target=fitcheck.run, args=(rid,), daemon=True).start()
        self.redirect(f"/dashboard/r/{rid}")

    def mark_referred(self, u, r):
        """Record when the ask was referred, and email the candidate once (only asks sent through RefSort)."""
        store.run("UPDATE requests SET referred_at = COALESCE(referred_at, ?) WHERE id = ?", (time.time(), r["id"]))
        if not (r["candidate_id"] and r["email"]) or r["told_at"]:
            return
        to = store.q("SELECT notify_updates FROM users WHERE id = ?", (r["candidate_id"],), one=True)
        if to and not to["notify_updates"]:
            return
        company = u["company"] or "their company"
        mailer.send(r["email"], f'{u["name"]} referred you at {company}',
                    f'Hi {first_name(r["name"])},\n\nGood news: {u["name"]} has referred you for '
                    f'{self.role_name(u["id"], r["role_id"], r["job_url"], r["job_title"])} at {company}.\n\n'
                    f"What happens next is up to {company}'s recruiting team, who usually get in touch directly if they want to "
                    "move forward. A referral doesn't guarantee an interview.\n\n"
                    f"See all your asks: {self.base_url()}/referrals?tab=sent\n\nGood luck!\nRefSort\n\nUnsubscribe: {unsub_url(r["candidate_id"], "updates", self.base_url())}\n")
        store.run("UPDATE requests SET told_at = ? WHERE id = ?", (time.time(), r["id"]))

    # ---------- usage: clicks, feedback ----------
    def click(self):
        """Click beacon from track.js: screen, position, link label. Anonymous; no form token, so it's tightly checked."""
        if limited("click", self.client_ip(), 300, 3600):
            return self.send("", 204, "text/plain")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            d = json.loads(self.rfile.read(min(n, 2000)) or b"{}")
            screen, x, y = str(d.get("s", "")), int(d.get("x", 0)), int(d.get("y", 0))
        except (ValueError, TypeError):
            return self.send("", 204, "text/plain")
        agent = self.headers.get("User-Agent", "")
        u = self.user()
        known = screen in SCREENS or screen in ("/dashboard/r/:id", "/@:handle", "/@:handle/ask", "/@:handle/thanks")
        if not known or not agent or BOT_RE.search(agent) or is_admin(u):
            return self.send("", 204, "text/plain")
        if d.get("here"):
            store.log_here(store.visitor_id(self.client_ip(), agent), u["id"] if u else None, screen)
        elif -2000 <= x <= 2000 and 0 <= y <= 30000:
            store.log_event(store.visitor_id(self.client_ip(), agent), u["id"] if u else None, "click", screen,
                            re.sub(r"\s+", " ", str(d.get("l", "")))[:40], x, y, "mobile" if d.get("m") else "desktop")
        self.send("", 204, "text/plain")

    MOMENTS = {"ask_sent": "candidate", "referred": "candidate", "queue": "referrer", "referred_someone": "referrer"}

    def feedback_box(self, u, moment, question, back):
        """One-tap 1 to 5 rating with an optional comment, asked once per person per moment."""
        if not u or moment not in self.MOMENTS:
            return ""
        if store.q("SELECT 1 FROM feedback WHERE user_id = ? AND moment = ?", (u["id"], moment), one=True):
            return ('<section class="card narrow feedback"><b>Thanks for telling us.</b></section>'
                    if self.query().get("thanks_feedback") == "1" else "")
        faces = "".join(f'<button class="face" name="score" value="{i}" title="{t}">{i}</button>'
                        for i, t in enumerate(["Very hard", "Hard", "Okay", "Easy", "Very easy"], 1))
        return (f'<section class="card narrow feedback"><form method="post" action="/feedback">'
                f'<input type="hidden" name="csrf" value="{e(u["csrf"])}"><input type="hidden" name="moment" value="{moment}">'
                f'<input type="hidden" name="back" value="{e(back)}"><b>{e(question)}</b>'
                '<span class="muted small">1 is very hard, 5 is very easy. Tap one; a comment is optional.</span>'
                '<input name="comment" maxlength="500" placeholder="Anything we should fix? (optional)">'
                f'<div class="faces">{faces}</div></form></section>')

    def feedback_submit(self, f):
        u = self.need_user(f, profile=False)
        if not u:
            return
        moment = f.get("moment", "")
        try:
            score = int(f.get("score", ""))
        except ValueError:
            score = 0
        if moment in self.MOMENTS and 1 <= score <= 5:
            store.run("INSERT OR IGNORE INTO feedback (t, user_id, side, moment, score, comment) VALUES (?,?,?,?,?,?)",
                      (time.time(), u["id"], self.MOMENTS[moment], moment, score, f.get("comment", "")[:500]))
        back = safe_next(f.get("back", "")) or "/"
        self.redirect(back + ("&" if "?" in back else "?") + "thanks_feedback=1")

    # ---------- admin: insights (funnels, drop-off, repeat, response, sentiment) and heatmaps ----------
    def insights_page(self):
        u = self.need_user(profile=False)
        if not u:
            return
        if not is_admin(u):
            return self.not_found()
        try:
            days = max(1, min(90, int(self.query().get("days", "30"))))
        except ValueError:
            days = 30
        now, start = time.time(), time.time() - days * 86400
        q, one = store.q, (lambda sql, a=(): store.q(sql, a, one=True)[0] or 0)
        admins = tuple(sorted(ADMIN_EMAILS))
        not_admin = "NOT (" + (" OR ".join(["LOWER(email) = ?"] * len(admins)) or "0") + ")"

        def pct(a, b):
            return f"{100 * a / b:.0f}%" if b else "–"

        def median(xs):
            xs = sorted(xs)
            return xs[len(xs) // 2] if xs else None

        def hours(h):
            return "–" if h is None else (f"{h * 60:.0f} min" if h < 1 else f"{h:.1f} h" if h < 48 else f"{h / 24:.1f} days")

        def funnel(title, note, steps):
            top = steps[0][1] if steps else 0
            rows, prev = "", None
            for name, n in steps:
                drop = "" if prev is None else (f'<span class="drop">−{pct(prev - n, prev)}</span>' if prev else "")
                width = 100 * n / top if top else 0
                rows += (f'<div class="fstep"><div class="fname">{e(name)}</div><div class="fbar"><i style="width:{width:.1f}%"></i></div>'
                         f'<div class="fnum"><b>{n:,}</b> {pct(n, top)} {drop}</div></div>')
                prev = n
            return f'<section class="admin-group"><h2>{e(title)}</h2><p class="muted small">{e(note)}</p><div class="funnel">{rows}</div></section>'

        # --- screen views, sessions and exits (a session ends after 30 minutes without a page view) ---
        views = q("SELECT visitor, user_id, screen, obj, t, device, source FROM events WHERE kind = 'view' AND t > ? "
                  f"AND visitor IN ({store.PEOPLE}) ORDER BY visitor, t", (start,))
        bots = one(f"SELECT COUNT(DISTINCT visitor) FROM events WHERE kind = 'view' AND t > ? AND visitor NOT IN ({store.PEOPLE})", (start,))
        # The 'here' signal began on 17 December 2026; before that, people who looked and didn't click can't be told from bots.
        first_here, first_view = one("SELECT MIN(t) FROM events WHERE kind = 'here'"), one("SELECT MIN(t) FROM events WHERE kind = 'view' AND t > ?", (start,))
        if first_view and (not first_here or first_view < first_here - 86400):
            since = f"on {time.strftime('%-d %B %Y', time.gmtime(first_here))}" if first_here else "just now"
            low = f" We began checking for mouse, touch and keys {since}; before that only clicks and sign-ins show a person, so earlier counts run low."
        else:
            low = ""
        by_visitor = defaultdict(list)
        for v in views:
            by_visitor[v["visitor"]].append(v)
        sessions = []
        for vs in by_visitor.values():
            cur = [vs[0]]
            for a, b in zip(vs, vs[1:]):
                if b["t"] - a["t"] > 1800:
                    sessions.append(cur)
                    cur = []
                cur.append(b)
            sessions.append(cur)
        stat = defaultdict(lambda: {"views": 0, "visitors": set(), "sessions": 0, "exits": 0, "landings": 0, "phone": 0})
        for sess in sessions:
            seen = set()
            for v in sess:
                st = stat[v["screen"]]
                st["views"] += 1
                st["phone"] += v["device"] == "mobile"
                st["visitors"].add(v["visitor"])
                if v["screen"] not in seen:
                    st["sessions"] += 1
                    seen.add(v["screen"])
            stat[sess[0]["screen"]]["landings"] += 1
            stat[sess[-1]["screen"]]["exits"] += 1
        screen_rows = "".join(
            f'<tr><td><a href="/admin/heatmap?screen={urllib.parse.quote(k)}&days={days}">{e(k)}</a></td><td>{v["views"]:,}</td>'
            f'<td>{len(v["visitors"]):,}</td><td>{pct(v["phone"], v["views"])}</td><td>{v["landings"]:,}</td><td>{v["exits"]:,}</td>'
            f'<td>{pct(v["exits"], v["sessions"])}</td></tr>'
            for k, v in sorted(stat.items(), key=lambda kv: -kv[1]["views"]))
        bounce = sum(1 for sess in sessions if len(sess) == 1)
        phone_visits = sum(1 for sess in sessions if sess[0]["device"] == "mobile")  # a visit counts by the device it started on
        desk_visits = len(sessions) - phone_visits
        sources = defaultdict(int)
        for sess in sessions:
            sources[sess[0]["source"] or "Direct or unknown"] += 1

        # --- links we shared: visits and what became of the accounts they brought ---
        tags = defaultdict(lambda: {"visitors": set(), "refs": 0, "cands": 0, "done": 0, "asks": 0})
        for x in q("SELECT DISTINCT link, visitor FROM events WHERE kind = 'view' AND link != '' AND t > ? "
                   f"AND visitor IN ({store.PEOPLE})", (start,)):
            tags[x["link"]]["visitors"].add(x["visitor"])
        from_site = defaultdict(int)
        for x in q("SELECT signup_link, signup_source, gives_referrals, profile_done, (SELECT COUNT(*) FROM requests r WHERE r.candidate_id = users.id "
                   f"AND r.source = 'page') asks FROM users WHERE created_at > ? AND {not_admin}", (start,) + admins):
            from_site[x["signup_source"] or "Direct or unknown"] += 1
            if x["signup_link"]:
                g = tags[x["signup_link"]]
                g["refs" if x["gives_referrals"] else "cands"] += 1
                g["done"] += bool(x["profile_done"])
                g["asks"] += x["asks"]
        link_rows = "".join(
            f'<tr><td>{e(k)}</td><td>{len(g["visitors"]):,}</td><td>{g["refs"] + g["cands"]:,}</td><td>{g["refs"]:,}</td><td>{g["cands"]:,}</td>'
            f'<td>{g["done"]:,}</td><td>{g["asks"]:,}</td></tr>'
            for k, g in sorted(tags.items(), key=lambda kv: (-(kv[1]["refs"] + kv[1]["cands"]), -len(kv[1]["visitors"])))[:50])
        pages = {"/": "Homepage", "/refer": "For referrers", "/get-referred": "For job seekers", "/broadcasts": "Broadcasts"}
        to = self.query().get("to") if self.query().get("to") in pages else "/refer"
        tag = clean_tag(self.query().get("tag"))
        made = (f'<div class="copy"><input id="made-link" readonly aria-label="Your link" value="{e(self.base_url())}{"" if to == "/" else to}{"/" if to == "/" else ""}?via={e(tag)}">'
                '<button type="button" class="btn dark small" data-copy="made-link">Copy</button></div>' if tag else "")
        link_maker = (f'<form method="get" action="/admin/insights#links" class="link-maker"><input type="hidden" name="days" value="{days}">'
                      f'<label>Sends people to<select name="to">{"".join(f"""<option value="{k}"{" selected" if k == to else ""}>{v}</option>""" for k, v in pages.items())}</select></label>'
                      f'<label>Name for this link<input name="tag" value="{e(tag)}" required maxlength="40" placeholder="linkedin-post-1"></label>'
                      f'<button class="btn small">Make link</button></form>{made}')

        def path_funnel(steps):
            """Visitors who saw each screen in order on the same day (the anonymous ID changes daily)."""
            counts = [0] * len(steps)
            for vs in by_visitor.values():
                i, last = 0, 0.0
                for v in vs:
                    if i < len(steps) and v["screen"] == steps[i] and v["t"] >= last:
                        counts[i] += 1
                        last, i = v["t"], i + 1
            return list(zip(steps, counts))

        # --- account funnels from the database ---
        cohort = (start,) + admins
        refs = q(f"SELECT * FROM users WHERE created_at > ? AND {not_admin} AND gives_referrals = 1", cohort)
        ref_ids = [r["id"] for r in refs]
        handles = {r["handle"]: r["id"] for r in refs if r["handle"]}
        visited = {x["obj"] for x in q("SELECT DISTINCT obj, user_id FROM events WHERE kind = 'view' AND screen = '/@:handle' "
                                          f"AND visitor IN ({store.PEOPLE})")
                   if x["obj"] in handles and x["user_id"] != handles[x["obj"]]}
        req = q("SELECT * FROM requests WHERE source = 'page'")
        got = {x["referrer_id"] for x in req}
        opened = {x["referrer_id"] for x in req if x["opened_at"]}
        referred_by = {x["referrer_id"] for x in req if x["status"] == "referred"}
        signups = one(f"SELECT COUNT(*) FROM users WHERE created_at > ? AND {not_admin}", cohort)
        cands = q(f"SELECT * FROM users WHERE created_at > ? AND {not_admin} AND gives_referrals = 0", cohort)
        asked_by = defaultdict(list)
        for x in req:
            asked_by[x["candidate_id"]].append(x)
        ref_funnel = funnel("Referrer journey", f"Accounts made in the last {days} days that set up a referral page.", [
            ("Made a referral page", len(refs)),
            ("Confirmed their email", sum(1 for r in refs if r["email_verified"])),
            ("Confirmed a work email", sum(1 for r in refs if r["work_verified"])),
            ("Loaded open roles", sum(1 for r in refs if r["roles_fetched_at"])),
            ("Page visited by someone else", sum(1 for r in refs if r["handle"] in visited)),
            ("Received an ask", sum(1 for i in ref_ids if i in got)),
            ("Opened an ask", sum(1 for i in ref_ids if i in opened)),
            ("Referred someone", sum(1 for i in ref_ids if i in referred_by))])
        cand_funnel = funnel("Candidate journey", f"Accounts made in the last {days} days without a referral page.", [
            ("Signed up", len(cands)),
            ("Confirmed their email", sum(1 for c in cands if c["email_verified"])),
            ("Finished their profile", sum(1 for c in cands if c["profile_done"])),
            ("Sent an ask", sum(1 for c in cands if asked_by[c["id"]])),
            ("An ask was opened", sum(1 for c in cands if any(x["opened_at"] for x in asked_by[c["id"]]))),
            ("Got referred", sum(1 for c in cands if any(x["status"] == "referred" for x in asked_by[c["id"]])))])
        visit_ref = funnel("Referrer sign-up, screen by screen", "Visitors who saw each screen in this order on the same day.",
                           path_funnel(["/", "/signup", "/check-email", "/profile", "/referrals"]))
        visit_ask = funnel("Asking, screen by screen", "Visitors who saw each screen in this order on the same day.",
                           path_funnel(["/@:handle", "/@:handle/ask", "/@:handle/thanks"]))

        # --- responses: are referrers answering? ---
        win = [x for x in req if x["created_at"] > start]
        open_h = [(x["opened_at"] - x["created_at"]) / 3600 for x in win if x["opened_at"]]
        ref_h = [(x["referred_at"] - x["created_at"]) / 3600 for x in win if x["referred_at"]]
        old_enough = [x for x in win if now - x["created_at"] > 7 * 86400]
        resp = [("Asks sent on RefSort", f"{len(win):,}"), ("Opened", pct(len(open_h), len(win))),
                ("Time to first open (median)", hours(median(open_h))),
                ("Answered within 7 days", pct(sum(1 for x in old_enough if x["status"] != "new"), len(old_enough))),
                ("Referred", pct(sum(1 for x in win if x["status"] == "referred"), len(win))),
                ("Declined", pct(sum(1 for x in win if x["status"] == "declined"), len(win))),
                ("Time to referral (median)", hours(median(ref_h)))]

        # --- repeat use ---
        askers = defaultdict(int)
        for x in req:
            if x["candidate_id"]:
                askers[x["candidate_id"]] += 1
        active = q("SELECT user_id, COUNT(DISTINCT CAST(t / 86400 AS INT)) d, MAX(t) last FROM events "
                   "WHERE user_id IS NOT NULL AND t > ? GROUP BY user_id", (start,))
        active_ids = {a["user_id"]: a for a in active}
        all_refs = {r["id"] for r in q(f"SELECT id FROM users WHERE gives_referrals = 1 AND profile_done = 1 AND {not_admin}", admins)}
        week = now - 7 * 86400
        came_back = q(f"SELECT u.id FROM users u WHERE u.created_at < ? AND {not_admin.replace('email', 'u.email')} AND EXISTS "
                      "(SELECT 1 FROM events v WHERE v.user_id = u.id AND v.t > u.created_at + 86400)", (now - 86400,) + admins)
        older = one(f"SELECT COUNT(*) FROM users WHERE created_at < ? AND created_at > ? AND {not_admin}", (now - 86400, now - 90 * 86400) + admins)
        repeat = [("Candidates who asked more than once", pct(sum(1 for n in askers.values() if n > 1), len(askers))),
                  ("Asks per candidate (average)", f"{sum(askers.values()) / len(askers):.1f}" if askers else "–"),
                  ("People who came back after their first day", pct(len(came_back), older)),
                  (f"Referrers active on 2+ days (last {days} days)", pct(sum(1 for i in all_refs if i in active_ids and active_ids[i]["d"] >= 2), len(all_refs))),
                  ("Signed-in people active in the last 7 days", f'{sum(1 for a in active if a["last"] > week):,}'),
                  ("Referrers active in the last 7 days", f'{sum(1 for i in all_refs if i in active_ids and active_ids[i]["last"] > week):,}')]

        # --- sentiment ---
        fb = q("SELECT f.*, u.name FROM feedback f JOIN users u ON u.id = f.user_id WHERE f.t > ? ORDER BY f.t DESC", (start,))
        labels = {"ask_sent": "Candidate, after sending an ask", "referred": "Candidate, after being referred",
                  "queue": "Referrer, about their list of asks", "referred_someone": "Referrer, after referring someone"}
        senti = ""
        for m, label in labels.items():
            xs = [x["score"] for x in fb if x["moment"] == m]
            dist = " ".join(f"{i}: {xs.count(i)}" for i in range(1, 6))
            senti += (f'<tr><td>{e(label)}</td><td>{len(xs)}</td><td>{(sum(xs) / len(xs)):.1f} / 5</td><td class="muted small">{dist}</td></tr>'
                      if xs else f'<tr><td>{e(label)}</td><td>0</td><td>–</td><td></td></tr>')
        comments = "".join(f'<li><b>{x["score"]}/5</b> · {e(labels.get(x["moment"], x["moment"]))} · <span class="muted small">{ago(x["t"])}</span>'
                           f'<br>{e(x["comment"])}</li>' for x in fb if x["comment"])[:20000]

        def kv(rows):
            return "".join(f'<div class="stat"><b>{e(v)}</b><span>{e(k)}</span></div>' for k, v in rows)
        source_rows = "".join(f"<tr><td>{e(k)}</td><td>{n:,}</td><td>{pct(n, len(sessions))}</td><td>{from_site[k]:,}</td></tr>"
                              for k, n in sorted(sources.items(), key=lambda kv: (-from_site[kv[0]], -kv[1]))[:15])
        pick = " · ".join(f'<a href="/admin/insights?days={d}"{" class=here" if d == days else ""}>{d} days</a>' for d in (7, 30, 90))
        body = f"""<section class="admin"><span class="eyebrow"><a href="/admin">Admin</a> · Insights</span><h1>Where people drop off.</h1>
<p class="muted">Last {days} days: {pick}. Page views and clicks are recorded by RefSort itself, with no cookies and an anonymous ID that
changes every day. Admins aren't counted, and neither are visitors who never moved the mouse, touched, scrolled, typed, clicked or
signed in, as most are bots.{low} Times are UTC.</p>
<div class="stat-grid">{kv([("Visits", f"{len(sessions):,}"), ("Visitors (daily unique)", f"{len(by_visitor):,}"),
                           ("Set aside as likely bots", f"{bots:,}"),
                           ("Left after one page", pct(bounce, len(sessions))),
                           ("Visits on phones", f"{phone_visits:,} · {pct(phone_visits, len(sessions))}"),
                           ("Visits on desktop", f"{desk_visits:,} · {pct(desk_visits, len(sessions))}"),
                           ("New accounts", f"{signups:,}")])}</div>
<div class="admin-tables">{ref_funnel}{cand_funnel}</div>
<div class="admin-tables">{visit_ref}{visit_ask}</div>
<section class="admin-group" id="links"><h2>Links you shared</h2><p class="muted small">Make a link for each post or message,
then see what it brought. Counts people who sign up the same day, on the same device and browser; others show up without a link.</p>
{link_maker}<table class="admin-table wide"><thead><tr><th>Link</th><th>Visitors</th><th>Signed up</th><th>Referrers</th><th>Job seekers</th>
<th>Finished profile</th><th>Asks sent</th></tr></thead><tbody>{link_rows or '<tr><td colspan=7 class="muted">No visits from your links yet</td></tr>'}</tbody></table></section>
<section class="admin-group"><h2>Are referrers answering?</h2><p class="muted small">Asks sent on RefSort in this period.</p>
<div class="stat-grid">{kv(resp)}</div></section>
<section class="admin-group"><h2>Do people come back?</h2><div class="stat-grid">{kv(repeat)}</div></section>
<section class="admin-group"><h2>How people feel</h2><p class="muted small">One-tap ratings, 1 (very hard) to 5 (very easy), asked once per person at each moment.</p>
<table class="admin-table wide"><thead><tr><th>Moment</th><th>Ratings</th><th>Average</th><th>Spread</th></tr></thead><tbody>{senti}</tbody></table>
<h2 style="margin-top:24px">Comments</h2><ul class="comments">{comments or '<li class="muted">None yet</li>'}</ul></section>
<section class="admin-group"><h2>Screens</h2><p class="muted small">Exit rate: of the visits that reached a screen, how many ended there.
Open a screen for its click heatmap.</p><table class="admin-table wide"><thead><tr><th>Screen</th><th>Views</th><th>Visitors</th>
<th>On phones</th><th>Landed here</th><th>Left from here</th><th>Exit rate</th></tr></thead><tbody>{screen_rows or '<tr><td colspan=7 class="muted">No visits yet</td></tr>'}</tbody></table></section>
<section class="admin-group"><h2>Where visits come from</h2><table class="admin-table"><thead><tr><th>Site</th><th>Visits</th><th>Share</th><th>Signed up</th></tr></thead>
<tbody>{source_rows or '<tr><td colspan=4 class="muted">No visits yet</td></tr>'}</tbody></table></section></section>
<script src="/assets/kit.js" defer></script>"""
        self.send(page("Insights", body, u, here="/admin"))

    def heatmap_page(self):
        u = self.need_user(profile=False)
        if not u:
            return
        if not is_admin(u):
            return self.not_found()
        qs = self.query()
        screen, device = qs.get("screen", "/"), ("mobile" if qs.get("device") == "mobile" else "desktop")
        try:
            days = max(1, min(90, int(qs.get("days", "30"))))
        except ValueError:
            days = 30
        clicks = store.q("SELECT x, y, obj FROM events WHERE kind = 'click' AND screen = ? AND device = ? AND t > ?",
                         (screen, device, time.time() - days * 86400))
        pts = [[int(c["x"]), int(c["y"])] for c in clicks][:5000]
        top = defaultdict(int)
        for c in clicks:
            top[c["obj"] or "(no label: blank space or text)"] += 1
        top_rows = "".join(f"<tr><td>{e(k)}</td><td>{n:,}</td><td>{100 * n / len(clicks):.0f}%</td></tr>"
                           for k, n in sorted(top.items(), key=lambda kv: -kv[1])[:25])
        # A real page to draw on: pages with a handle use the most-visited referrer page.
        src = screen
        if ":handle" in screen:
            h = store.q("SELECT obj, COUNT(*) c FROM events WHERE kind = 'view' AND screen = ? GROUP BY obj ORDER BY c DESC LIMIT 1",
                        (screen,), one=True)
            src = screen.replace(":handle", h["obj"]) if h else None
        if ":id" in screen:
            src = None
        width = 390 if device == "mobile" else 1280
        height = max(1400, max([p[1] for p in pts] or [0]) + 500)
        frame = (f'<div class="heat-wrap" style="width:{width}px;height:{height}px"><iframe id="heat-frame" src="{e(src)}?heatmap_frame=1" '
                 f'style="width:{width}px;height:{height}px" scrolling="no" title="Page preview"></iframe>'
                 f'<canvas id="heat-canvas" data-points="{e(json.dumps(pts))}"></canvas></div>'
                 if src else '<p class="muted">This screen differs for every person, so there\'s no page to draw on. The table shows what was clicked.</p>')
        opts = "".join(f'<option value="{e(k)}"{" selected" if k == screen else ""}>{e(k)}</option>'
                       for k in sorted(SCREENS | {"/dashboard/r/:id", "/@:handle", "/@:handle/ask", "/@:handle/thanks"}))
        body = f"""<section class="admin"><span class="eyebrow"><a href="/admin">Admin</a> · <a href="/admin/insights?days={days}">Insights</a> · Heatmap</span>
<h1>Clicks on {e(screen)}</h1>
<form method="get" class="search heat-pick"><select name="screen">{opts}</select>
<select name="device"><option value="desktop"{" selected" if device == "desktop" else ""}>Desktop</option>
<option value="mobile"{" selected" if device == "mobile" else ""}>Phone</option></select>
<select name="days">{"".join(f'<option value="{d}"{" selected" if d == days else ""}>{d} days</option>' for d in (7, 30, 90))}</select>
<button class="btn dark small">Show</button></form>
<p class="muted">{len(clicks):,} clicks on {device} in the last {days} days. The page below is how it looks to you now, so a click may sit
slightly off if the page has changed or the visitor's screen was a different size.</p>
<section class="admin-group"><h2>Most clicked</h2><table class="admin-table"><thead><tr><th>Link or button</th><th>Clicks</th><th>Share</th></tr></thead>
<tbody>{top_rows or '<tr><td colspan=3 class="muted">No clicks yet</td></tr>'}</tbody></table></section>
<section class="admin-group"><h2>Heatmap</h2><div class="heat-scroll">{frame}</div></section></section>
<script src="/assets/heat.js" defer></script>"""
        self.send(page("Heatmap", body, u, here="/admin"))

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
                '<p class="muted small">Pages are never held back. Approving a pair adds "Works at company" to the badge of everyone '
                'at that domain who names that company; rejecting emails them to check it.</p>'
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
                if approve and p["work_verified"]:
                    mailer.send(p["email"], f'Your RefSort page now shows you work at {row["company"]}',
                                f'Hi {first_name(p["name"])},\n\nWe checked that {row["company"]} uses @{d}, so your page now shows '
                                f'"Works at {row["company"]}" with your verified email:\n{self.base_url()}/@{p["handle"]}\n')
                elif not approve:
                    mailer.send(p["email"], "Check the company on your RefSort page",
                                f'Hi {first_name(p["name"])},\n\nWe couldn\'t match {row["company"]} to your work email at @{d}. Your page '
                                f'stays live, but its badge shows only the email domain. Check the company name, or use the work email '
                                f'you have at that company:\n'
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
                                          "AND email_verified = 1")),
                ("Work email confirmed", n("SELECT COUNT(*) FROM users WHERE gives_referrals = 1 AND work_verified = 1")),
                ("Company matches domain", n("SELECT COUNT(*) FROM users WHERE gives_referrals = 1 AND work_verified = 1 AND company_ok = 1")),
                ("No work email confirmed", n("SELECT COUNT(*) FROM users WHERE gives_referrals = 1 AND profile_done = 1 "
                                              f"AND work_verified = 0 AND NOT {admin_sql}", admins)),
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
<p class="muted">Live counts from the database. {e(rate)} Times are UTC.</p>
<p><a class="btn dark small" href="/admin/insights">Funnels, drop-off, heatmaps and feedback</a></p>{blocks}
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


def message_digest(now=None):
    """At most one email a day to anyone with unread messages that have waited at least 10 minutes."""
    now = now or time.time()
    rows = store.q("""SELECT u.id, u.email, u.name, SUM(CASE WHEN c.referrer_id = u.id THEN c.referrer_unread ELSE c.candidate_unread END) n
                      FROM users u JOIN conversations c ON c.referrer_id = u.id OR c.candidate_id = u.id
                      WHERE u.email_verified = 1 AND COALESCE(u.digest_at, 0) < ? AND c.updated_at < ?
                      GROUP BY u.id HAVING n > 0""", (now - 20 * 3600, now - 600))
    base = PUBLIC_URL or "http://127.0.0.1:8787"
    for r in rows:
        store.run("UPDATE users SET digest_at = ? WHERE id = ?", (now, r["id"]))
        mailer.send(r["email"], f"You have {r['n']} unread {'message' if r['n'] == 1 else 'messages'} on RefSort",
                    f"Hi {first_name(r['name'])},\n\nYou have {r['n']} unread {'message' if r['n'] == 1 else 'messages'} on RefSort.\n\n"
                    f"Read and reply: {base}/referrals?tab=messages\n\nRefSort sends at most one of these a day.\n")
    return len(rows)


def strong_fit_drip(now=None):
    """Remind referrers of strong fits still waiting for an answer: one email at most every DRIP_GAP,
    and each request in at most DRIP_MAX of them."""
    now = now or time.time()
    rows = store.q("""SELECT q.id, q.referrer_id, q.name, q.fit_score, q.role_id, q.job_url, q.created_at, q.fit_json,
                             u.email, u.name ref_name
                      FROM requests q JOIN users u ON u.id = q.referrer_id
                      WHERE q.verdict = 'strong' AND q.fit_state = 'done' AND q.status IN ('new', 'reviewing')
                        AND COALESCE(q.drips, 0) < ? AND q.created_at <= ? AND u.notify_asks = 1 AND u.email_verified = 1
                        AND COALESCE(u.drip_at, 0) <= ?
                      ORDER BY q.referrer_id, q.fit_score DESC, q.created_at""", (DRIP_MAX, now - DRIP_AGE, now - DRIP_GAP))
    base = PUBLIC_URL or "http://127.0.0.1:8787"
    by = defaultdict(list)
    for r in rows:
        by[r["referrer_id"]].append(r)
    for rid, qs in by.items():
        store.run("UPDATE users SET drip_at = ? WHERE id = ?", (now, rid))
        store.run(f"UPDATE requests SET drips = COALESCE(drips, 0) + 1 WHERE id IN ({','.join('?' * len(qs))})", [q["id"] for q in qs])
        show = qs[:5]
        lines = []
        for q in show:
            role = ((json.loads(q["fit_json"]) if q["fit_json"] else {}).get("role") or {}).get("title") or "a role"
            lines.append(f"- {q['name']}, {role} (fit {q['fit_score']}, asked {ago(q['created_at'])}): {base}/dashboard/r/{q['id']}")
        more = f"\n...and {len(qs) - len(show)} more." if len(qs) > len(show) else ""
        n = len(qs)
        mailer.send(qs[0]["email"], f"{n} strong {'fit is' if n == 1 else 'fits are'} waiting for your answer",
                    f"Hi {first_name(qs[0]['ref_name'])},\n\n{'This person fits' if n == 1 else 'These people fit'} one of your company's "
                    f"open roles well and {'is' if n == 1 else 'are'} still waiting to hear from you:\n\n" + "\n".join(lines) + more +
                    f"\n\nRefer them, or let them know it's a no. Either helps.\n\nAll your requests: {base}/referrals\n\n"
                    f"RefSort reminds you about each strong fit twice at most.\n\nUnsubscribe: {unsub_url(rid, 'asks', base)}\n")
    return len(by)


def message_digest_loop():
    while True:
        try:
            daily_role_reload()
            expire_requests()
            send_status_emails()
            message_digest()
            strong_fit_drip()
        except Exception as ex:  # never let the loop die
            sys.stderr.write(f"message digest failed: {ex}\n")
        time.sleep(60)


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
    store.prune_events()
    print(f"RefSort running at http://{a.host}:{a.port}  (data: {store.data_dir()})", flush=True)
    if PUBLIC_URL and os.environ.get("GMAIL_IMPORT") == "1" and imports.gmail_keys_set() and not secretbox.enabled():
        print("Gmail sync is OFF: set TOKEN_KEY so Gmail access is stored encrypted (see README).", flush=True)
    if PUBLIC_URL:
        print(f"Public address: {PUBLIC_URL}" + ("" if mailer.configured() else
              "  WARNING: SMTP_HOST is not set, so confirmation and reset emails only go to this log."), flush=True)
    print("Fit checks use Claude" if fitcheck._claude_available() else
          "Fit checks use the basic keyword match. For Claude: pip install anthropic, then `ant auth login` or set ANTHROPIC_API_KEY.")
    threading.Thread(target=message_digest_loop, daemon=True).start()
    threading.Thread(target=fitcheck.refresh_all, daemon=True).start()
    ThreadingHTTPServer((a.host, a.port), App).serve_forever()


if __name__ == "__main__":
    main()
