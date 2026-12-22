#!/usr/bin/env python3
"""Fetch a company's open roles from its public careers board.

Supports the public, unauthenticated job-board APIs of Greenhouse, Lever,
Ashby, SmartRecruiters, Workable, and Workday, Darwinbox and Oracle Recruiting (the feeds their own careers pages use). Writes normalized jobs to jobs.json in the
tracker's data directory and prints a short summary.

Exit codes: 0 ok, 2 unsupported careers URL (caller should fall back to
reading the page and calling `tracker.py save-jobs`), 1 other error.

Standard library only.
"""
import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tracker import data_dir, load_json, save_json  # noqa: E402

UA = "referral-tracker/0.1 (Claude Code plugin)"
DESC_LIMIT = 12000  # full postings: requirements usually come last


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def strip_html(text):
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()[:DESC_LIMIT]


def detect(url):
    """Return (ats, board_token) for a careers URL, or (None, None)."""
    p = urllib.parse.urlparse(url if "://" in url else "https://" + url)
    host = p.netloc.lower()
    parts = [s for s in p.path.split("/") if s]
    q = urllib.parse.parse_qs(p.query)
    if "greenhouse.io" in host:
        if "for" in q:
            return "greenhouse", q["for"][0]
        if parts and parts[0] not in ("embed", "v1"):
            return "greenhouse", parts[0]
    if host.endswith("lever.co") and parts:
        return "lever", parts[0]
    if host.endswith("ashbyhq.com") and parts:
        return "ashby", parts[0]
    if "smartrecruiters.com" in host and parts:
        return "smartrecruiters", parts[0]
    if host == "apply.workable.com" and parts:
        return "workable", parts[0]
    if host.endswith(".workable.com"):
        return "workable", host.split(".")[0]
    if host.endswith(".myworkdayjobs.com"):
        labels = host.split(".")
        site = next((x for x in parts if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}|[a-z]{2}", x)), "")
        if len(labels) == 4 and re.fullmatch(r"wd\d{1,3}", labels[1]) and site and site not in ("job", "wday"):
            return "workday", f"{labels[0]}.{labels[1]}.{site}"
    m = re.fullmatch(r"([a-z0-9-]{1,63})\.darwinbox\.(in|com)", host)
    if m and m[1] not in ("www", "explore", "help", "support", "blog"):
        # /ms/candidatev2/<company>/careers/...: a group can have several companies; "main" is the usual one.
        site = next((a for a, b in zip(parts, parts[1:]) if b == "careers" and re.fullmatch(r"[a-z0-9]{1,40}", a)
                     and a not in ("candidate", "candidatev2")), "main")
        return "darwinbox", f"{m[1]}.{m[2]}.{site}"
    m = re.fullmatch(r"([a-z0-9-]{1,63})\.fa\.([a-z0-9-]{1,20})\.oraclecloud\.com(?::443)?", host)
    if m:  # /hcmUI/CandidateExperience/en/sites/<site>/...: one Oracle customer can run several sites
        site = next((b for a, b in zip(parts, parts[1:]) if a == "sites" and re.fullmatch(r"[A-Za-z0-9_-]{1,60}", b)), "")
        if site:
            return "oracle", f"{m[1]}.{m[2]}.{site}"
    return None, None


def workday_base(token):
    """The Workday board's own API for a token like 'salesforce.wd12.External_Career_Site', or None if it isn't one."""
    m = re.fullmatch(r"([a-z0-9-]{1,63})\.(wd\d{1,3})\.([A-Za-z0-9_-]{1,80})", token or "")
    return f"https://{m[1]}.{m[2]}.myworkdayjobs.com/wday/cxs/{m[1]}/{m[3]}" if m else None


def workday_page(token, offset=0, limit=20):
    """One page of a Workday board's job list (Workday sends at most 20 at a time)."""
    body = json.dumps({"appliedFacets": {}, "limit": limit, "offset": offset, "searchText": ""}).encode()
    req = urllib.request.Request(workday_base(token) + "/jobs", body, method="POST",
                                 headers={"User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_greenhouse(token):
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true")
    out = []
    for j in data.get("jobs", []):
        out.append({
            "id": f"gh-{j['id']}",
            "title": j.get("title", ""),
            "team": ", ".join(d.get("name", "") for d in j.get("departments", []) or []),
            "location": (j.get("location") or {}).get("name", ""),
            "url": j.get("absolute_url", ""),
            "description": strip_html(j.get("content", "")),
        })
    return out


def fetch_lever(token):
    data = get_json(f"https://api.lever.co/v0/postings/{token}?mode=json")
    out = []
    for j in data:
        cats = j.get("categories") or {}
        out.append({
            "id": f"lv-{j['id']}",
            "title": j.get("text", ""),
            "team": cats.get("team", "") or cats.get("department", ""),
            "location": cats.get("location", ""),
            "url": j.get("hostedUrl", ""),
            "description": strip_html(j.get("descriptionPlain") or j.get("description", "")),
        })
    return out


def fetch_ashby(token):
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{token}")
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        out.append({
            "id": f"ab-{j['id']}",
            "title": j.get("title", ""),
            "team": j.get("department", "") or j.get("team", ""),
            "location": j.get("location", ""),
            "url": j.get("jobUrl", ""),
            "description": strip_html(j.get("descriptionPlain") or j.get("descriptionHtml", "")),
        })
    return out


SR_DETAILS = 300  # roles whose full posting is read, one call each; past that only title and team
SR_SECTIONS = ("jobDescription", "qualifications", "additionalInformation")  # the company blurb is the same on every role


def _sr_description(token, posting_id):
    try:
        d = get_json(f"https://api.smartrecruiters.com/v1/companies/{token}/postings/{posting_id}")
    except Exception:  # one role failing keeps the rest
        return ""
    secs = (d.get("jobAd") or {}).get("sections") or {}
    parts = [f"{secs[k].get('title') or ''}\n{secs[k].get('text') or ''}" for k in SR_SECTIONS if (secs.get(k) or {}).get("text")]
    return strip_html("\n".join(parts))


def fetch_smartrecruiters(token):
    from concurrent.futures import ThreadPoolExecutor
    out, offset = [], 0
    while True:
        data = get_json(f"https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100&offset={offset}")
        content = data.get("content", [])
        for j in content:
            loc = j.get("location") or {}
            out.append({
                "id": f"sr-{j['id']}",
                "title": j.get("name", ""),
                "team": (j.get("department") or {}).get("label", ""),
                "location": ", ".join(x for x in (loc.get("city"), loc.get("country")) if x),
                "url": f"https://jobs.smartrecruiters.com/{token}/{j['id']}",
                "description": "",
            })
        offset += len(content)
        if not content or offset >= data.get("totalFound", 0):
            break
    # The list has no descriptions: read each posting, 8 at a time.
    ids = [j["id"][3:] for j in out[:SR_DETAILS] if re.fullmatch(r"[0-9A-Za-z-]{1,64}", j["id"][3:])]
    with ThreadPoolExecutor(8) as pool:
        texts = dict(zip(ids, pool.map(lambda i: _sr_description(token, i), ids)))
    for j in out:
        j["description"] = texts.get(j["id"][3:], "")
    return out


def fetch_workable(token):
    data = get_json(f"https://apply.workable.com/api/v1/widget/accounts/{token}?details=true")
    out = []
    for j in data.get("jobs", []):
        out.append({
            "id": f"wk-{j.get('shortcode') or j.get('id')}",
            "title": j.get("title", ""),
            "team": j.get("department", ""),
            "location": ", ".join(x for x in (j.get("city"), j.get("country")) if x),
            "url": j.get("url") or j.get("shortlink", ""),
            "description": strip_html(j.get("description", "")),
        })
    return out


WD_MAX = 200  # Workday sends 20 roles a call and each description is one more call: keep a load under half a minute


def fetch_workday(token):
    from concurrent.futures import ThreadPoolExecutor
    base = workday_base(token)
    if not base:
        raise ValueError("not a Workday board")
    first = workday_page(token)
    total = min(int(first.get("total") or 0), WD_MAX)
    rows = list(first.get("jobPostings") or [])
    with ThreadPoolExecutor(4) as pool:
        for page in pool.map(lambda o: workday_page(token, o), range(20, total, 20)):
            rows += page.get("jobPostings") or []
    rows = [r for r in rows[:WD_MAX] if re.fullmatch(r"/job/[^?#]{1,300}", r.get("externalPath") or "")]

    def detail(r):
        try:
            return (get_json(base + urllib.parse.quote(r["externalPath"])) or {}).get("jobPostingInfo") or {}
        except Exception:  # one role failing keeps the rest
            return {}
    with ThreadPoolExecutor(10) as pool:
        infos = list(pool.map(detail, rows))
    host = base.split("/wday/")[0]
    site = token.split(".", 2)[2]
    out = []
    for r, i in zip(rows, infos):
        locs = [x for x in [i.get("location") or r.get("locationsText", "")] + list(i.get("additionalLocations") or []) if x]
        out.append({
            "id": "wd-" + (i.get("jobReqId") or (r.get("bulletFields") or [r["externalPath"]])[0]),
            "title": i.get("title") or r.get("title", ""),
            "team": "",
            "location": "; ".join(dict.fromkeys(locs)),
            "url": i.get("externalUrl") or f"{host}/{site}{r['externalPath']}",
            "description": strip_html(i.get("jobDescription", "")),
        })
    return out


DB_MAX = 200  # roles kept from a Darwinbox site; each description is one more call


def darwinbox_parts(token):
    """(site, its candidate API, company) for a token like 'zepto.in.main', or None if it isn't one."""
    m = re.fullmatch(r"([a-z0-9-]{1,63})\.(in|com)\.([a-z0-9]{1,40})", token or "")
    return (f"https://{m[1]}.darwinbox.{m[2]}", f"https://{m[1]}.darwinbox.{m[2]}/ms/candidateapi", m[3]) if m else None


def darwinbox_page(token, page=1, limit=100):
    """One page of a Darwinbox site's public job list. Raises if there is no such site, so an answer with no jobs means none are open."""
    _, api, company = darwinbox_parts(token)
    req = urllib.request.Request(f"{api}/job/alljobs?companyId={company}", json.dumps({"page": page, "limit": limit}).encode(), method="POST",
                                 headers={"User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read().decode("utf-8"))
    if data.get("status") != "success" or not isinstance(data.get("data"), list):
        raise ValueError("no job list")
    return data


def darwinbox_job(token, job_id):
    """One Darwinbox job's description."""
    _, api, company = darwinbox_parts(token)
    return strip_html(get_json(f"{api}/job/{job_id}?companyId={company}")["message"]["job"][0].get("jd") or "")


def fetch_darwinbox(token):
    from concurrent.futures import ThreadPoolExecutor
    if not darwinbox_parts(token):
        raise ValueError("not a Darwinbox site")
    site, _, company = darwinbox_parts(token)
    rows, page = [], 1
    while len(rows) < DB_MAX:
        data = darwinbox_page(token, page)
        rows += data["data"]
        if not data["data"] or len(rows) >= int(data.get("job_counts") or 0):
            break
        page += 1
    rows = list({r["id"]: r for r in rows if re.fullmatch(r"[0-9a-zA-Z]{1,64}", str(r.get("id") or ""))}.values())[:DB_MAX]

    def text(r):
        try:
            return darwinbox_job(token, r["id"])
        except Exception:  # one role failing keeps the rest
            return ""
    with ThreadPoolExecutor(8) as pool:
        texts = list(pool.map(text, rows))
    clean = lambda x: " ".join(str(x or "").split()).replace(" ,", ",")
    return [{
        "id": f"db-{r['id']}",
        "title": clean(r.get("title") or r.get("designation_display_name") or r.get("designation_name")),
        "team": clean(r.get("department_name_only")),
        "location": clean(r.get("locations")),
        "url": f"{site}/ms/candidatev2/{company}/careers/jobDetails/{r['id']}",
        "description": t,
    } for r, t in zip(rows, texts)]


OR_MAX = 500  # roles kept from an Oracle site; each description is one more call


def oracle_parts(token):
    """(host, site) for a token like 'egug.us2.CX_1', or None if it isn't one."""
    m = re.fullmatch(r"([a-z0-9-]{1,63})\.([a-z0-9-]{1,20})\.([A-Za-z0-9_-]{1,60})", token or "")
    return (f"https://{m[1]}.fa.{m[2]}.oraclecloud.com", m[3]) if m else None


def oracle_page(token, offset=0, limit=100):
    """One page of an Oracle careers site's public job list: {"TotalJobsCount": n, "requisitionList": [...]}."""
    host, site = oracle_parts(token)
    return get_json(f"{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
                    f"&finder=findReqs;siteNumber={site},limit={limit},offset={offset},sortBy=POSTING_DATES_DESC")["items"][0]


def oracle_job(token, job_id):
    """(team, description) of one Oracle job."""
    host, site = oracle_parts(token)
    d = get_json(f"{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
                 f"&finder=ById;Id=%22{urllib.parse.quote(str(job_id), safe='')}%22,siteNumber={site}")["items"][0]
    return d.get("Category") or "", strip_html("<br>".join(d.get(k) or "" for k in (
        "ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr")))


def fetch_oracle(token):
    from concurrent.futures import ThreadPoolExecutor
    if not oracle_parts(token):
        raise ValueError("not an Oracle careers site")
    host, site = oracle_parts(token)
    first = oracle_page(token)
    rows = list(first.get("requisitionList") or [])
    with ThreadPoolExecutor(4) as pool:
        for page in pool.map(lambda o: oracle_page(token, o), range(100, min(int(first.get("TotalJobsCount") or 0), OR_MAX), 100)):
            rows += page.get("requisitionList") or []
    rows = list({str(r["Id"]): r for r in rows if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(r.get("Id") or ""))}.values())[:OR_MAX]

    def detail(r):
        try:
            return oracle_job(token, r["Id"])
        except Exception:  # one role failing keeps the rest
            return "", ""
    with ThreadPoolExecutor(12) as pool:
        details = list(pool.map(detail, rows))
    return [{
        "id": f"or-{r['Id']}",
        "title": " ".join((r.get("Title") or "").split()),
        "team": team,
        "location": "; ".join(dict.fromkeys(x for x in [r.get("PrimaryLocation")] + [s.get("Name") for s in r.get("secondaryLocations") or []] if x)),
        "url": f"{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{r['Id']}",
        "description": text,
    } for r, (team, text) in zip(rows, details)]


FETCHERS = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "smartrecruiters": fetch_smartrecruiters,
    "workable": fetch_workable,
    "workday": fetch_workday,
    "darwinbox": fetch_darwinbox,
    "oracle": fetch_oracle,
}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("url", nargs="?", help="Careers page URL (defaults to the one saved by `tracker.py init`)")
    ap.add_argument("--dry-run", action="store_true", help="Print jobs instead of saving them")
    args = ap.parse_args()

    cfg = load_json(os.path.join(data_dir(), "config.json"), {})
    url = args.url or cfg.get("careers_url")
    if not url:
        print("No careers URL given and none saved. Run tracker.py init first.", file=sys.stderr)
        return 1

    ats, token = detect(url)
    if not ats and not args.url:
        # The saved careers page isn't a board, but an earlier run may have found the board behind it.
        prev = load_json(os.path.join(data_dir(), "jobs.json"), {}).get("source") or {}
        if prev.get("ats") in FETCHERS and prev.get("board"):
            ats, token, url = prev["ats"], prev["board"], prev.get("url") or url
    if not ats:
        print(f"UNSUPPORTED: {url} is not a recognized Greenhouse/Lever/Ashby/SmartRecruiters/Workable/Workday/Darwinbox/Oracle board. "
              "Read the page another way and save roles with `tracker.py save-jobs`.", file=sys.stderr)
        return 2
    try:
        jobs = FETCHERS[ats](token)
    except urllib.error.HTTPError as e:
        print(f"ERROR: {ats} board '{token}' returned HTTP {e.code}. Check the board name.", file=sys.stderr)
        return 1
    except Exception as e:  # network errors etc.
        print(f"ERROR: could not fetch {ats} board '{token}': {e}", file=sys.stderr)
        return 1

    payload = {
        "source": {"ats": ats, "board": token, "url": url},
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "jobs": jobs,
    }
    if args.dry_run:
        print(json.dumps(payload, indent=2))
        return 0
    path = os.path.join(data_dir(), "jobs.json")
    save_json(path, payload)
    teams = sorted({j["team"] for j in jobs if j["team"]})
    print(f"Saved {len(jobs)} open roles from {ats}:{token} to {path}")
    if teams:
        print("Teams: " + ", ".join(teams[:25]) + (" ..." if len(teams) > 25 else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
