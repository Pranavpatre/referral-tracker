"""Bring referral asks in from outside the referrer's page: LinkedIn's data export and Gmail.

Both sources are other people's words: they are parsed as data and stored as text, never executed
or followed. Standard library only.
"""
import base64
import csv
import html
import io
import json
import os
import re
import urllib.parse
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone

csv.field_size_limit(10_000_000)

ASK_RE = re.compile(r"\b(refer|referral|referred|referring)\b", re.I)
JOB_URL_RE = re.compile(r"https?://[^\s<>\"')]+(?:greenhouse|lever|ashbyhq|smartrecruiters|workable|myworkdayjobs|/jobs?/|/careers?/)[^\s<>\"')]*", re.I)
MAX_CSV = 150 * 1024 * 1024  # refuse a messages.csv that unpacks larger than this (zip bomb guard)
TEXT_LIMIT = 6000


def clean(text):
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def norm_li(u):
    u = (u or "").strip()
    if not u:
        return ""
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    return u.split("?")[0].rstrip("/")


def _date(s):
    s = (s or "").strip().replace(" UTC", "").replace("T", " ").rstrip("Z")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%y, %I:%M %p", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def _csv(raw):
    lines = raw.decode("utf-8-sig", errors="replace").splitlines(keepends=True)
    for i, line in enumerate(lines[:20]):  # LinkedIn sometimes puts a "Notes:" preamble above the header
        low = line.lower()
        if ("conversation id" in low or "sent at" in low or "direction" in low or low.startswith("first name")) and "," in low:
            return list(csv.DictReader(io.StringIO("".join(lines[i:]))))
    return list(csv.DictReader(io.StringIO("".join(lines))))


def _col(row, *names):
    low = {k.strip().lower(): v for k, v in row.items() if k}
    for n in names:
        if low.get(n):
            return low[n].strip()
    return ""


def split_messages(text):
    """An imported thread as [(date like '13 Nov 2026' or '', message)], in the order it was saved."""
    parts = re.split(r"(?:^|\n\n)\[(\d{1,2} \w{3} \d{4})\] ?", text or "")
    out = [("", parts[0].strip())] if parts[0].strip() else []
    return out + [(d, m.strip()) for d, m in zip(parts[1::2], parts[2::2]) if m.strip()]


def preview(text, limit=140):
    """The line of an imported thread worth showing in a list: the first one that asks for a referral, else the first."""
    lines = [re.sub(r"^\[\d{1,2} \w{3} \d{4}\]\s*", "", ln).strip() for ln in (text or "").splitlines()]
    lines = [ln for ln in lines if ln and ln != "(sent an attachment)"]
    if not lines:
        return ""
    ln = next((x for x in lines if ASK_RE.search(x)), lines[0])
    return ln if len(ln) <= limit else ln[:limit - 1].rsplit(" ", 1)[0] + "…"


# ---------- LinkedIn export ----------

def linkedin_asks(zip_bytes, me_url=""):
    """Referral asks found in a LinkedIn export zip, one per conversation (or connection note).

    Returns (asks, info). Each ask: external_id, name, linkedin_url, date (epoch), text, job_url."""
    try:
        z = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile:
        raise ValueError("That file isn't a zip. Upload the .zip LinkedIn emailed you, unchanged.")
    msgs, invs, conns = [], [], []
    for zi in z.infolist():
        base = os.path.basename(zi.filename).lower()
        if base not in ("messages.csv", "invitations.csv", "connections.csv"):
            continue
        if zi.file_size > MAX_CSV:
            raise ValueError(f"{base} in the zip is too large to read.")
        rows = _csv(z.read(zi))
        {"messages.csv": msgs, "invitations.csv": invs, "connections.csv": conns}[base].extend(rows)
    # The user's own connections list: each person's current title and company, and their email if they share it.
    people = {}
    for r in conns:
        url = norm_li(_col(r, "url", "profile url"))
        if url:
            email = _col(r, "email address", "email")
            people[url] = {"current_title": _col(r, "position")[:200], "current_company": _col(r, "company")[:200],
                           "email": email[:200] if "@" in email else ""}
    if not msgs and not invs:
        raise ValueError("No messages.csv or Invitations.csv in that zip. When you request the export, tick Connections, Messages and Invitations.")

    convs = defaultdict(list)
    for r in msgs:
        if _col(r, "is message draft").lower() in ("yes", "true"):
            continue
        cid, d = _col(r, "conversation id"), _date(_col(r, "date"))
        if not (cid and d):
            continue
        subject, body = clean(_col(r, "subject")), clean(_col(r, "content"))
        # InMails and sponsored messages carry a subject line apart from the body: keep both.
        text = f"{subject}\n{body}" if subject and body and subject.lower() not in body.lower() else (body or subject)
        if not text and _col(r, "attachments"):
            text = "(sent an attachment)"
        if text:
            convs[cid].append({"date": d, "from": _col(r, "from"), "url": norm_li(_col(r, "sender profile url")),
                               "text": text, "subject": subject, "title": clean(_col(r, "conversation title"))})

    me = norm_li(me_url)
    if not me or not any(m["url"] == me for ms in convs.values() for m in ms):
        per_conv = Counter(u for ms in convs.values() for u in {m["url"] for m in ms if m["url"]})
        me = per_conv.most_common(1)[0][0] if per_conv else me

    for r in invs:  # incoming connection requests that carry a note
        text, d = clean(_col(r, "message")), _date(_col(r, "sent at", "date"))
        inviter = norm_li(_col(r, "inviterprofileurl", "inviter profile url"))
        direction = _col(r, "direction").upper()
        incoming = direction == "INCOMING" if direction else (inviter and inviter != me)
        seen = inviter and any(m["url"] == inviter and text in m["text"] for ms in convs.values() for m in ms)
        if text and d and incoming and not seen:  # LinkedIn often files the note as a message too
            cid = "inv-" + (inviter.rsplit("/", 1)[-1] if inviter else re.sub(r"\W+", "", _col(r, "from")).lower()) + d.strftime("-%Y%m%d")
            convs[cid].append({"date": d, "from": _col(r, "from"), "url": inviter, "text": text})

    asks = []
    for cid, ms in convs.items():
        ms.sort(key=lambda m: m["date"])
        inbound = [m for m in ms if m["url"] != me]
        blob = "\n".join(m["text"] for m in inbound)
        if not inbound or not ASK_RE.search(blob):
            continue
        job = JOB_URL_RE.search(blob)
        subject = next((m[k] for m in ms for k in ("subject", "title") if m.get(k)), "")
        asks.append({
            "external_id": cid, "name": inbound[-1]["from"] or "LinkedIn member", "linkedin_url": inbound[-1]["url"],
            "subject": subject[:300], **people.get(inbound[-1]["url"], {}),
            "date": inbound[-1]["date"].timestamp(), "job_url": job.group(0) if job else "",
            "text": "\n\n".join(f"[{m['date']:%d %b %Y}] {m['text']}" for m in inbound)[-TEXT_LIMIT:],
        })
    info = {"conversations": len(convs), "me": me, "connections": len(people),
            "known": sum(1 for a in asks if a.get("current_title") or a.get("current_company"))}
    return asks, info


# ---------- Gmail ----------
# Needs a Google OAuth client (type "Web application") with this redirect URI:
#   http://127.0.0.1:8787/gmail/callback   (or GOOGLE_REDIRECT_URI)
# Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET before starting the server. Read-only scope.

GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_QUERY = "(refer OR referral OR referred) -from:me -category:promotions -category:social newer_than:180d"


def gmail_keys_set():
    return bool(os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET"))


def gmail_configured():
    """Gmail import is on when GMAIL_IMPORT=1 and Google's keys are set, and, on a public site, Gmail access can be stored
    encrypted. The same keys also run Sign in with Google, which never touches Gmail, so the import needs its own switch."""
    if os.environ.get("GMAIL_IMPORT") != "1":
        return False
    if os.environ.get("PUBLIC_URL") and not os.environ.get("TOKEN_KEY"):
        return False
    return gmail_keys_set()


def gmail_redirect_uri(base_url):
    return os.environ.get("GOOGLE_REDIRECT_URI") or f"{base_url}/gmail/callback"


def gmail_auth_url(base_url, state):
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": os.environ["GOOGLE_CLIENT_ID"], "redirect_uri": gmail_redirect_uri(base_url),
        "response_type": "code", "scope": GMAIL_SCOPE + " email", "access_type": "offline",
        "prompt": "consent", "state": state})


def _post(url, data):
    req = urllib.request.Request(url, urllib.parse.urlencode(data).encode(), method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def _get(url, token):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def gmail_exchange(base_url, code):
    """Code from the callback -> (refresh_token, email)."""
    t = _post("https://oauth2.googleapis.com/token", {
        "code": code, "client_id": os.environ["GOOGLE_CLIENT_ID"], "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
        "redirect_uri": gmail_redirect_uri(base_url), "grant_type": "authorization_code"})
    prof = _get("https://gmail.googleapis.com/gmail/v1/users/me/profile", t["access_token"])
    return t.get("refresh_token", ""), prof.get("emailAddress", "")


def _access(refresh):
    return _post("https://oauth2.googleapis.com/token", {
        "refresh_token": refresh, "client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "grant_type": "refresh_token"})["access_token"]


def _body(payload):
    """Plain text of a Gmail message payload (text/plain preferred, else stripped HTML)."""
    plain, htm = [], []

    def walk(p):
        mt, data = p.get("mimeType", ""), (p.get("body") or {}).get("data")
        if data:
            txt = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
            (plain if mt == "text/plain" else htm if mt == "text/html" else []).append(txt)
        for c in p.get("parts") or []:
            walk(c)
    walk(payload)
    return clean("\n".join(plain) if plain else "\n".join(htm))


def gmail_asks(refresh, my_email="", limit=60):
    token = _access(refresh)
    listing = _get("https://gmail.googleapis.com/gmail/v1/users/me/messages?" +
                   urllib.parse.urlencode({"q": GMAIL_QUERY, "maxResults": limit}), token)
    by_thread = {}
    for m in listing.get("messages", []):
        msg = _get(f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{m['id']}?format=full", token)
        hdr = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
        sender = hdr.get("from", "")
        name, addr = (re.match(r'^\s*"?([^"<]*)"?\s*<([^>]+)>', sender) or re.match(r"()(.+)", sender)).groups()
        if my_email and addr.strip().lower() == my_email.lower():
            continue
        text = _body(msg.get("payload", {})) or msg.get("snippet", "")
        blob = hdr.get("subject", "") + "\n" + text
        if not ASK_RE.search(blob):
            continue
        li = re.search(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/[A-Za-z0-9_%-]+", text)
        job = JOB_URL_RE.search(text)
        ts = int(msg.get("internalDate", "0")) / 1000
        t = by_thread.setdefault(msg["threadId"], {
            "external_id": msg["threadId"], "name": (name or addr).strip(), "email": addr.strip(),
            "linkedin_url": norm_li(li.group(0)) if li else "", "job_url": job.group(0) if job else "",
            "date": ts, "subject": hdr.get("subject", "")[:300], "parts": []})
        t["parts"].append((ts, f"[{datetime.fromtimestamp(ts):%d %b %Y}] {hdr.get('subject', '')}\n{text}"))
        t["date"] = max(t["date"], ts)
    asks = []
    for t in by_thread.values():
        t["text"] = "\n\n".join(p for _, p in sorted(t.pop("parts")))[-TEXT_LIMIT:]
        asks.append(t)
    return asks
