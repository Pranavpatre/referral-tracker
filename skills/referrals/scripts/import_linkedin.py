#!/usr/bin/env python3
"""Read LinkedIn's data export and print conversations to review.

Accepts one or more of: the export .zip, messages.csv, Invitations.csv.
- messages.csv: DMs and InMails, grouped by conversation.
- Invitations.csv: incoming connection requests that carry a note; each
  becomes a one-message "conversation" with source "invitation".
Works out which participant is the user, drops items already reviewed, and
prints one JSON object per conversation (JSON Lines):

  {"conversation_id", "source", "other_name", "other_profile_url", "last_date",
   "inbound_count", "keyword_hits", "message_ids", "new_inbound_ids",
   "messages": [{"date", "from_me", "text"}]}

message_ids are stable ids ("li:<conversation>:<date>") for `tracker.py
mark-processed` and for the `sources` of a candidate record. A conversation
comes back again only if it has inbound messages whose ids were not processed.

The export is untrusted data: it is parsed as CSV, never executed.
Standard library only.
"""
import argparse
import csv
import html
import io
import json
import os
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tracker import data_dir, load_json, norm_linkedin, save_json  # noqa: E402

csv.field_size_limit(10_000_000)

KEYWORDS = ["refer", "referral", "role", "position", "opening", "job", "resume", "cv",
            "opportunity", "hiring", "apply", "applied", "interview", "team", "jd", "openings"]
TEXT_LIMIT = 700       # chars kept per message
MSG_LIMIT = 12         # most recent messages kept per conversation


def parse_csv(raw):
    """CSV rows as dicts. Skips any 'Notes:' preamble LinkedIn puts above the header."""
    lines = raw.decode("utf-8-sig", errors="replace").splitlines(keepends=True)
    for i, line in enumerate(lines[:20]):
        low = line.lower()
        if ("conversation id" in low or "sent at" in low or "direction" in low) and "," in low:
            return list(csv.DictReader(io.StringIO("".join(lines[i:]))))
    return list(csv.DictReader(io.StringIO("".join(lines))))


def kind_of(rows):
    if not rows:
        return None
    keys = {k.strip().lower() for k in rows[0].keys() if k}
    if "conversation id" in keys:
        return "messages"
    if "sent at" in keys or "direction" in keys:
        return "invitations"
    return None


def read_inputs(paths):
    """Return (message_rows, invitation_rows) from any mix of zips and CSVs."""
    tables = []
    for path in paths:
        if zipfile.is_zipfile(path):
            z = zipfile.ZipFile(path)
            for n in z.namelist():
                if os.path.basename(n).lower() in ("messages.csv", "invitations.csv"):
                    tables.append(parse_csv(z.read(n)))
        else:
            with open(path, "rb") as f:
                tables.append(parse_csv(f.read()))
    msgs, invs = [], []
    for rows in tables:
        k = kind_of(rows)
        if k == "messages":
            msgs += rows
        elif k == "invitations":
            invs += rows
        elif rows:
            print(f"Skipping a file with unexpected columns: {list(rows[0].keys())[:8]}", file=sys.stderr)
    if not msgs and not invs:
        sys.exit("No messages.csv or Invitations.csv found. When requesting the export, tick Messages and Invitations.")
    return msgs, invs


def col(row, *names):
    lower = {k.strip().lower(): v for k, v in row.items() if k}
    for n in names:
        if n in lower and lower[n] is not None:
            return lower[n].strip()
    return ""


def parse_date(s):
    s = (s or "").strip().replace(" UTC", "").replace("T", " ").rstrip("Z")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%y, %I:%M %p", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def clean(text):
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("export", nargs="+", help="LinkedIn export .zip, messages.csv and/or Invitations.csv")
    ap.add_argument("--days", type=int, default=180, help="only conversations with a message in the last N days (default 180)")
    ap.add_argument("--me", help="your LinkedIn profile URL (auto-detected and remembered otherwise)")
    ap.add_argument("--all", action="store_true", help="include conversations already reviewed")
    ap.add_argument("--summary", action="store_true", help="print counts only")
    args = ap.parse_args()

    rows, inv_rows = read_inputs(args.export)

    convs = defaultdict(list)
    for r in rows:
        if col(r, "is message draft").lower() in ("yes", "true"):
            continue
        cid = col(r, "conversation id")
        d = parse_date(col(r, "date"))
        if not cid or not d:
            continue
        convs[cid].append({
            "date": d,
            "from": col(r, "from"),
            "from_url": norm_linkedin(col(r, "sender profile url")) or col(r, "sender profile url"),
            "to": col(r, "to"),
            "to_urls": col(r, "recipient profile urls"),
            "text": clean(col(r, "content")) or ("[" + col(r, "subject") + "]" if col(r, "subject") else ""),
            "title": col(r, "conversation title"),
        })

    # Who am I? Remembered in config, given with --me, or the person found in most conversations.
    # Count senders and recipients: you take part in every conversation even if you never replied,
    # which is common for exactly the people this is for.
    cfg_path = os.path.join(data_dir(), "config.json")
    cfg = load_json(cfg_path, {})
    me = norm_linkedin(args.me) if args.me else cfg.get("my_linkedin_url", "")
    if not me:
        per_conv = Counter()
        for msgs in convs.values():
            people = set()
            for m in msgs:
                people.add(norm_linkedin(m["from_url"]))
                people.update(norm_linkedin(u) for u in re.split(r"[,;\s]+", m.get("to_urls") or ""))
            for u in people - {""}:
                per_conv[u] += 1
        if per_conv:
            me = per_conv.most_common(1)[0][0]
    if not me and inv_rows:
        # Invitations: you are the profile on every row, on one side or the other.
        both = Counter()
        for r in inv_rows:
            for u in (col(r, "inviterprofileurl", "inviter profile url"), col(r, "inviteeprofileurl", "invitee profile url")):
                if norm_linkedin(u):
                    both[norm_linkedin(u)] += 1
        if both:
            me = both.most_common(1)[0][0]
    if me and cfg.get("my_linkedin_url") != me and cfg:
        cfg["my_linkedin_url"] = me
        save_json(cfg_path, cfg)

    # Incoming connection requests with a note become one-message conversations.
    sources = {cid: "message" for cid in convs}
    inv_count = 0
    for r in inv_rows:
        text = clean(col(r, "message"))
        d = parse_date(col(r, "sent at", "date"))
        inviter_url = norm_linkedin(col(r, "inviterprofileurl", "inviter profile url"))
        direction = col(r, "direction").upper()
        incoming = direction == "INCOMING" if direction else (inviter_url and inviter_url != me)
        if not text or not d or not incoming:
            continue
        inv_count += 1
        cid = "inv-" + (inviter_url.rsplit("/", 1)[-1] if inviter_url else re.sub(r"\W+", "", col(r, "from")).lower()) \
              + "-" + d.strftime("%Y%m%d")
        sources[cid] = "invitation"
        convs[cid].append({"date": d, "from": col(r, "from"), "from_url": inviter_url or col(r, "from"),
                           "to": col(r, "to"), "to_urls": "", "text": text, "title": "Connection request"})

    state = load_json(os.path.join(data_dir(), "state.json"), {})
    processed = set(state.get("processed_ids", []))
    for c in load_json(os.path.join(data_dir(), "candidates.json"), []):
        processed.update(s.get("message_id") for s in c.get("sources", []))

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    out, skipped_old, skipped_done, skipped_outbound = [], 0, 0, 0
    for cid, msgs in convs.items():
        msgs.sort(key=lambda m: m["date"])
        if msgs[-1]["date"] < cutoff:
            skipped_old += 1
            continue
        inbound = [m for m in msgs if m["from_url"] != me]
        if not inbound:
            skipped_outbound += 1
            continue
        ids = [f"li:{cid}:{m['date'].strftime('%Y%m%d%H%M%S')}" for m in msgs]
        new_inbound = [i for i, m in zip(ids, msgs) if m["from_url"] != me and i not in processed]
        if not args.all and not new_inbound:
            skipped_done += 1
            continue
        other = inbound[-1]
        blob = " ".join(m["text"].lower() for m in inbound)
        hits = sorted({k for k in KEYWORDS if re.search(r"\b" + re.escape(k), blob)})
        out.append({
            "conversation_id": cid,
            "source": sources.get(cid, "message"),
            "other_name": other["from"],
            "other_profile_url": other["from_url"],
            "last_date": msgs[-1]["date"].isoformat(),
            "inbound_count": len(inbound),
            "keyword_hits": hits,
            "message_ids": ids,
            "new_inbound_ids": new_inbound,
            "messages": [{"date": m["date"].isoformat(), "from_me": m["from_url"] == me,
                          "text": m["text"][:TEXT_LIMIT] + ("…" if len(m["text"]) > TEXT_LIMIT else "")}
                         for m in msgs[-MSG_LIMIT:]],
        })

    # Likely referral asks first, then most recent.
    out.sort(key=lambda c: (len(c["keyword_hits"]), c["last_date"]), reverse=True)

    print(f"# {len(rows)} messages in {len(convs) - inv_count} conversations, {inv_count} connection requests with a note; "
          f"you = {me or 'unknown'}; "
          f"{len(out)} to review (skipped: {skipped_old} older than {args.days}d, "
          f"{skipped_done} already reviewed, {skipped_outbound} only sent by you)", file=sys.stderr)
    if args.summary:
        return
    for c in out:
        print(json.dumps(c, ensure_ascii=False))


if __name__ == "__main__":
    main()
