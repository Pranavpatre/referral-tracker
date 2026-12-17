#!/usr/bin/env python3
"""Local store for referral requests: config, open roles, candidates, dashboard.

All data lives in one folder on the user's machine (default ~/.referral-tracker,
override with REFERRAL_TRACKER_HOME). Standard library only.

Subcommands:
  init --company NAME [--careers-url URL] [--my-team TEXT]
  status                       summary of config, roles and candidates
  seen                         JSON: processed message ids + last sync time
  mark-processed ID [ID ...]   remember messages that were not referral asks
  mark-synced                  record that a sync just finished
  upsert FILE|-                merge candidate records (JSON list) into the tracker
  save-jobs FILE|-             save roles found by hand (JSON list) as jobs.json
  set-status WHO STATUS [--note TEXT]
  list [--status S] [--verdict V] [--json]
  show WHO
  roles [--search KW ...] [--id ID ...]   compact role list, or full details by id
  dashboard [--open]           write dashboard.html (and open it)
"""
import argparse
import hashlib
import json
import os
import re
import webbrowser
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

STATUSES = ["new", "reviewing", "waiting", "referred", "declined"]
VERDICTS = ["strong", "possible", "needs_info", "no_match", "not_a_request"]
LIST_FIELDS = ["skills", "requested_roles", "job_links", "missing_info"]
SCALAR_FIELDS = ["name", "linkedin_url", "email", "headline", "current_company",
                 "location", "years_experience", "verdict", "summary"]
# Fit rubric weights (references/fit-rubric.md). Each dimension is scored 0-3; fit is out of 100.
WEIGHTS = {"function": 35, "must_haves": 30, "level": 20, "domain": 10, "location": 5}
KNOCKOUT_CAP = 40
STRETCH_CAP = 74  # a level short, or from a neighbouring job: possible, never strong


# ---------- storage helpers ----------

def data_dir():
    d = os.environ.get("REFERRAL_TRACKER_HOME") or os.path.join(os.path.expanduser("~"), ".referral-tracker")
    os.makedirs(d, exist_ok=True)
    return d


def p(name):
    return os.path.join(data_dir(), name)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(path, obj):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_input(arg):
    raw = sys.stdin.read() if arg == "-" else open(arg, encoding="utf-8").read()
    data = json.loads(raw)
    return data if isinstance(data, list) else [data]


# ---------- identity / merging ----------

def norm_linkedin(url):
    if not url:
        return ""
    m = re.search(r"linkedin\.com/in/([^/?#\s]+)", url, re.I)
    return f"https://www.linkedin.com/in/{m.group(1).lower()}" if m else ""


def norm_name(name):
    return re.sub(r"[^a-z ]", "", (name or "").lower()).strip()


def keys_for(c):
    keys = []
    if c.get("linkedin_url"):
        keys.append("li:" + c["linkedin_url"])
    if c.get("email"):
        keys.append("em:" + c["email"].lower())
    if norm_name(c.get("name")):
        keys.append("nm:" + norm_name(c["name"]))
    return keys


def make_id(c):
    base = norm_name(c.get("name")) or c.get("email") or c.get("linkedin_url") or "unknown"
    slug = re.sub(r"\s+", "-", base)[:30] or "person"
    return f"{slug}-{hashlib.sha1((keys_for(c) or [base])[0].encode()).hexdigest()[:6]}"


def find_existing(cands, c):
    want = set(keys_for(c))
    # Prefer strong identifiers; fall back to name only if neither side has a stronger one.
    for e in cands:
        ek = set(keys_for(e))
        strong = {k for k in want & ek if not k.startswith("nm:")}
        if strong:
            return e
    for e in cands:
        ek = set(keys_for(e))
        if (want & ek) and not (e.get("linkedin_url") and c.get("linkedin_url")):
            return e
    return None


def merge(e, c):
    for f in SCALAR_FIELDS:
        if c.get(f) not in (None, "", []):
            e[f] = c[f]
    for f in LIST_FIELDS:
        cur = e.get(f) or []
        for v in c.get(f) or []:
            if v not in cur:
                cur.append(v)
        e[f] = cur
    if c.get("matched_jobs") is not None:
        e["matched_jobs"] = c["matched_jobs"]
    if c.get("resume_attached"):
        e["resume_attached"] = True
    seen = {s.get("message_id") for s in e.get("sources", [])}
    new_msgs = 0
    for s in c.get("sources") or []:
        if s.get("message_id") not in seen:
            e.setdefault("sources", []).append(s)
            new_msgs += 1
    if new_msgs and e.get("status") in ("referred", "declined", "waiting"):
        e["has_new_message"] = True
    dates = [s.get("date") for s in e.get("sources", []) if s.get("date")]
    if dates:
        e["first_seen"], e["last_seen"] = min(dates), max(dates)
    e["updated_at"] = now()
    return e


def as_list(v):
    """Free text ("Senior Backend Engineer, Payments") becomes a one-item list; lists stay lists."""
    if v is None or v == "":
        return []
    if isinstance(v, (list, tuple)):
        return [x for x in v if x not in (None, "")]
    return [v]


def _score(v):
    """A 0-3 score, or None when they didn't say."""
    if isinstance(v, dict):
        v = v.get("score")
    if v is None or v == "":
        return None
    try:
        return max(0.0, min(3.0, float(v)))
    except (TypeError, ValueError):
        return None


def _must_have_cap(musts, function):
    """The highest fit the must-haves allow, so one that's missing can't be averaged away by the rest."""
    if function == 0:
        return KNOCKOUT_CAP  # a different line of work
    cap = 100
    for r in musts if isinstance(musts, list) else []:
        v = _score(r)
        dealbreaker = isinstance(r, dict) and r.get("dealbreaker")
        if v == 0 and (dealbreaker or (function is not None and function <= 1)):
            return KNOCKOUT_CAP
        if v == 0 or (dealbreaker and (v is None or v < 3)):
            cap = STRETCH_CAP
    return cap


def score_match(m):
    """Fit from the rubric scores (see references/fit-rubric.md). Returns (fit, coverage) or None."""
    s = m.get("scores")
    if not isinstance(s, dict):
        return None
    got, known = 0.0, 0
    for dim, w in WEIGHTS.items():
        v = s.get(dim)
        if dim == "must_haves" and isinstance(v, list):
            vals = [x for x in (_score(r) for r in v) if x is not None]
            v = sum(vals) / len(vals) if vals else None
        else:
            v = _score(v)
        if v is not None:
            got += w * v / 3
            known += w
    fit = round(got)
    function = _score(s.get("function"))
    if any(v is not None and v <= 2 for v in (_score(s.get("level")), function)):
        fit = min(fit, STRETCH_CAP)
    if not m.get("rough"):  # a keyword guess can't tell that something is missing, so only evidence read properly is capped
        fit = min(fit, _must_have_cap(s.get("must_haves"), function))
    if m.get("knockout"):
        fit = min(fit, KNOCKOUT_CAP)
    return fit, known


def _must_haves_unknown(m):
    """The right kind of work, a low score, and not one must-have known: that's too little to say no."""
    s = m.get("scores") or {}
    musts, function = s.get("must_haves"), _score(s.get("function"))
    return (not m.get("rough") and m["fit"] < 50 and function is not None and function >= 2
            and isinstance(musts, list) and bool(musts) and all(_score(r) is None for r in musts))


def apply_rubric(c):
    """Compute fit for scored matches, sort best first, and set the verdict from the best one."""
    ms = c.get("matched_jobs") or []
    scored = []
    for m in ms:
        r = score_match(m)
        if r:
            m["fit"], m["evidence_coverage"] = r
            for f in ("strengths", "gaps", "flags"):
                m[f] = as_list(m.get(f))
            scored.append(m)
    if not scored:
        return c
    ms.sort(key=lambda m: -(m.get("fit") or 0))
    best = ms[0]
    if best.get("knockout"):
        c["verdict"] = "no_match"
    elif best.get("evidence_coverage", 100) < 50 or _must_haves_unknown(best):
        c["verdict"] = "needs_info"
    elif best["fit"] >= 75:
        c["verdict"] = "strong"
    elif best["fit"] >= 50:
        c["verdict"] = "possible"
    else:
        c["verdict"] = "no_match"
    return c


def normalize(c):
    c = dict(c)
    c["linkedin_url"] = norm_linkedin(c.get("linkedin_url"))
    for f in LIST_FIELDS:
        if f in c:
            c[f] = as_list(c[f])
    if c.get("matched_jobs") is not None and not isinstance(c["matched_jobs"], list):
        c["matched_jobs"] = as_list(c["matched_jobs"])
    if c.get("verdict") and c["verdict"] not in VERDICTS:
        c["verdict"] = "needs_info"
    if c.get("verdict") != "not_a_request":
        apply_rubric(c)
    return c


# ---------- commands ----------

def cmd_init(a):
    cfg = load_json(p("config.json"), {})
    cfg.update({k: v for k, v in {"company": a.company, "careers_url": a.careers_url,
                                  "my_team": a.my_team}.items() if v})
    cfg.setdefault("created_at", now())
    save_json(p("config.json"), cfg)
    print(f"Saved config to {p('config.json')}:\n" + json.dumps(cfg, indent=2))


def cmd_status(a):
    cfg = load_json(p("config.json"), None)
    jobs = load_json(p("jobs.json"), {"jobs": []})
    cands = load_json(p("candidates.json"), [])
    state = load_json(p("state.json"), {})
    out = {
        "data_dir": data_dir(),
        "configured": bool(cfg),
        "config": cfg,
        "open_roles": len(jobs.get("jobs", [])),
        "roles_fetched_at": jobs.get("fetched_at"),
        "candidates": len(cands),
        "by_status": {s: sum(1 for c in cands if c.get("status") == s) for s in STATUSES},
        "by_verdict": {v: sum(1 for c in cands if c.get("verdict") == v) for v in VERDICTS},
        "with_new_messages": sum(1 for c in cands if c.get("has_new_message")),
        "last_sync": state.get("last_sync"),
    }
    print(json.dumps(out, indent=2))


def cmd_seen(a):
    cands = load_json(p("candidates.json"), [])
    state = load_json(p("state.json"), {})
    ids = set(state.get("processed_ids", []))
    for c in cands:
        ids.update(s.get("message_id") for s in c.get("sources", []) if s.get("message_id"))
    print(json.dumps({"last_sync": state.get("last_sync"), "processed_ids": sorted(i for i in ids if i)}))


def cmd_mark_processed(a):
    state = load_json(p("state.json"), {})
    ids = set(state.get("processed_ids", []))
    ids.update(a.ids)
    state["processed_ids"] = sorted(ids)
    save_json(p("state.json"), state)
    print(f"Marked {len(a.ids)} message(s) processed.")


def cmd_mark_synced(a):
    state = load_json(p("state.json"), {})
    state["last_sync"] = now()
    save_json(p("state.json"), state)
    print(f"last_sync = {state['last_sync']}")


def cmd_upsert(a):
    cands = load_json(p("candidates.json"), [])
    added, updated = [], []
    for raw in read_input(a.file):
        c = normalize(raw)
        if c.get("verdict") == "not_a_request":
            continue
        e = find_existing(cands, c)
        if e:
            merge(e, c)
            updated.append(e["name"] or e["id"])
        else:
            c.setdefault("status", "new")
            c.setdefault("notes", "")
            c["id"] = make_id(c)
            c["created_at"] = now()
            merge(c, {})  # fills first/last seen + updated_at
            cands.append(c)
            added.append(c.get("name") or c["id"])
    save_json(p("candidates.json"), cands)
    print(json.dumps({"added": added, "updated": updated, "total": len(cands)}, indent=2))


def cmd_save_jobs(a):
    jobs = read_input(a.file)
    for i, j in enumerate(jobs):
        j.setdefault("id", f"manual-{i+1}")
        for f in ("title", "team", "location", "url", "description"):
            j.setdefault(f, "")
    cfg = load_json(p("config.json"), {})
    save_json(p("jobs.json"), {"source": {"ats": "manual", "url": cfg.get("careers_url")},
                               "fetched_at": now(), "jobs": jobs})
    print(f"Saved {len(jobs)} roles to {p('jobs.json')}")


def resolve(cands, who):
    w = who.lower()
    exact = [c for c in cands if c["id"] == who or norm_linkedin(who) and c.get("linkedin_url") == norm_linkedin(who)]
    if exact:
        return exact
    return [c for c in cands if w in (c.get("name") or "").lower() or w in (c.get("email") or "").lower()]


def cmd_set_status(a):
    if a.status not in STATUSES:
        sys.exit(f"status must be one of {STATUSES}")
    cands = load_json(p("candidates.json"), [])
    hits = resolve(cands, a.who)
    if len(hits) != 1:
        sys.exit(f"'{a.who}' matched {len(hits)} people: " + ", ".join(f"{c['name']} ({c['id']})" for c in hits)
                 + ". Use the id.")
    c = hits[0]
    c["status"] = a.status
    c["has_new_message"] = False
    if a.note:
        stamp = datetime.now().strftime("%Y-%m-%d")
        c["notes"] = (c.get("notes", "") + f"\n[{stamp}] {a.note}").strip()
    c["updated_at"] = now()
    save_json(p("candidates.json"), cands)
    print(f"{c['name']} -> {a.status}")


def cmd_list(a):
    cands = load_json(p("candidates.json"), [])
    rows = [c for c in cands if (not a.status or c.get("status") == a.status)
            and (not a.verdict or c.get("verdict") == a.verdict)]
    rows.sort(key=lambda c: (VERDICTS.index(c.get("verdict", "needs_info")) if c.get("verdict") in VERDICTS else 9,
                             -(max([m.get("fit", 0) for m in c.get("matched_jobs") or []] or [0]))))
    if a.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return
    for c in rows:
        best = (c.get("matched_jobs") or [{}])[0]
        flag = " *new msg*" if c.get("has_new_message") else ""
        print(f"[{c.get('status','new'):9}] {c.get('verdict','?'):10} {c.get('name','?'):28} "
              f"{(best.get('title') or '-')[:40]:40} fit={best.get('fit','-')}  id={c['id']}{flag}")
    print(f"{len(rows)} people")


def cmd_roles(a):
    jobs = load_json(p("jobs.json"), {"jobs": []}).get("jobs", [])
    if a.id:
        hits = [j for j in jobs if j["id"] in a.id]
        print(json.dumps(hits, indent=2, ensure_ascii=False))
        return
    terms = [t.lower() for t in (a.search or [])]
    rows = [j for j in jobs if not terms or any(t in f"{j['title']} {j['team']} {j['location']}".lower() for t in terms)]
    for j in rows:
        print(f"{j['id']}\t{j['title']}\t{j['team']}\t{j['location']}")
    print(f"# {len(rows)} of {len(jobs)} roles", file=sys.stderr)


def cmd_show(a):
    hits = resolve(load_json(p("candidates.json"), []), a.who)
    print(json.dumps(hits, indent=2, ensure_ascii=False))


def cmd_dashboard(a):
    cfg = load_json(p("config.json"), {})
    jobs = load_json(p("jobs.json"), {"jobs": []})
    cands = load_json(p("candidates.json"), [])
    for c in cands:  # repair records saved before list fields were normalized
        for f in LIST_FIELDS:
            c[f] = as_list(c.get(f))
    data = {"company": cfg.get("company", ""), "generated_at": now(),
            "roles": len(jobs.get("jobs", [])), "roles_fetched_at": jobs.get("fetched_at"),
            "candidates": cands}
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    tpl_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_template.html")
    with open(tpl_path, encoding="utf-8") as f:
        page = f.read().replace("/*__DATA__*/null", blob)
    out = p("dashboard.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    print(out)
    if a.open:
        try:
            webbrowser.open(Path(out).resolve().as_uri())
        except Exception:
            pass  # headless machine: the path printed above is enough


def main():
    ap = argparse.ArgumentParser(description="Referral tracker store")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init"); s.add_argument("--company", required=True)
    s.add_argument("--careers-url"); s.add_argument("--my-team"); s.set_defaults(fn=cmd_init)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("seen").set_defaults(fn=cmd_seen)
    s = sub.add_parser("mark-processed"); s.add_argument("ids", nargs="+"); s.set_defaults(fn=cmd_mark_processed)
    sub.add_parser("mark-synced").set_defaults(fn=cmd_mark_synced)
    s = sub.add_parser("upsert"); s.add_argument("file"); s.set_defaults(fn=cmd_upsert)
    s = sub.add_parser("save-jobs"); s.add_argument("file"); s.set_defaults(fn=cmd_save_jobs)
    s = sub.add_parser("set-status"); s.add_argument("who"); s.add_argument("status")
    s.add_argument("--note"); s.set_defaults(fn=cmd_set_status)
    s = sub.add_parser("list"); s.add_argument("--status"); s.add_argument("--verdict")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_list)
    s = sub.add_parser("show"); s.add_argument("who"); s.set_defaults(fn=cmd_show)
    s = sub.add_parser("roles"); s.add_argument("--search", nargs="+", help="keywords (any match) in title/team/location")
    s.add_argument("--id", nargs="+", help="print full details for these role ids"); s.set_defaults(fn=cmd_roles)
    s = sub.add_parser("dashboard"); s.add_argument("--open", action="store_true"); s.set_defaults(fn=cmd_dashboard)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
