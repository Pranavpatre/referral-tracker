"""Find a company's careers board from what a referrer told us: the company name and their work email's domain.

1. The company's own site (https://<domain>/careers, /jobs, the home page, careers.<domain>): look for a link to
   one of the five job boards RefSort reads.
2. If none, try the company's name as the board's slug on each of the five boards' public APIs.
3. Only if both find nothing, and FIRECRAWL_API_KEY is set: a Firecrawl web search for the company's careers page.
   A job-board link among the results, or on the pages found, wins; otherwise the company's own careers page is
   offered as it is.

A board counts only if it lists at least one open role. A guess from the name alone is accepted only when the slug
is the whole company name (scaleai, scale-ai), or, for Greenhouse, when the board's own name matches the company.
When a referrer loads roles from a page that isn't a board: its job links are followed to a board (free), and only
then Firecrawl reads the page in a browser (read_page), at most 3 times a day per referrer.
Only public https sites on public addresses are fetched. Standard library only.
"""
import hashlib
import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import fetch_jobs
import store

UA = "Mozilla/5.0 (compatible; RefSort careers finder; +https://refsort.com)"
TIMEOUT = 6
MAX_PAGE = 1_500_000   # a careers web page
MAX_API = 30_000_000   # a board's job list with descriptions (Ashby sends them all)
BOARD_RE = re.compile(
    r"https?://(?:job-boards(?:\.eu)?\.greenhouse\.io|boards(?:\.eu)?\.greenhouse\.io|jobs\.lever\.co|jobs\.ashbyhq\.com|"
    r"(?:careers|jobs)\.smartrecruiters\.com|apply\.workable\.com|[a-z0-9-]+\.workable\.com|[a-z0-9-]+\.wd\d{1,3}\.myworkdayjobs\.com|[a-z0-9-]+\.darwinbox\.(?:in|com)|[a-z0-9-]+\.fa\.[a-z0-9-]+\.oraclecloud\.com)/[^\s\"'<>)\\]*", re.I)
APIS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json&limit=5",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{}/postings?limit=1",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{}",
}
BOARD_URL = {
    "greenhouse": "https://job-boards.greenhouse.io/{}",
    "lever": "https://jobs.lever.co/{}",
    "ashby": "https://jobs.ashbyhq.com/{}",
    "smartrecruiters": "https://careers.smartrecruiters.com/{}",
    "workable": "https://apply.workable.com/{}",
}
SUFFIXES = ("ai", "hq", "inc", "labs", "app", "io", "tech", "careers", "jobs")
SLUG_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,99}")


def _public(host):
    """True if every address the host resolves to is public (no loopback, private, link-local or metadata)."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            return False
    return bool(infos)


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urllib.parse.urlparse(newurl)
        if p.scheme != "https" or not p.hostname or not _public(p.hostname):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirect)


def _get(url, accept="text/html"):
    p = urllib.parse.urlparse(url)
    if p.scheme != "https" or not p.hostname or not _public(p.hostname):
        return ""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    try:
        with _opener.open(req, timeout=TIMEOUT) as r:
            return r.read(MAX_API if "json" in accept else MAX_PAGE).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError):
        return ""


def board_url(ats, slug):
    if ats == "workday":
        tenant, wd, site = slug.split(".", 2)
        return f"https://{tenant}.{wd}.myworkdayjobs.com/{site}"
    if ats == "darwinbox":
        site, _, company = fetch_jobs.darwinbox_parts(slug)
        return f"{site}/ms/candidatev2/{company}/careers/allJobs"
    if ats == "oracle":
        host, site = fetch_jobs.oracle_parts(slug)
        return f"{host}/hcmUI/CandidateExperience/en/sites/{site}/jobs"
    return BOARD_URL[ats].format(slug)


def _key(ats, slug):
    """Board names are compared in lower case, except Workday's and Oracle's site names, which keep their case in the URL."""
    return slug if ats in ("workday", "oracle") else slug.lower()


def _count(ats, slug):
    """Open roles on that board, and the board's own name where the API gives one. (0, '') if none or no board."""
    if ats == "workday":  # never guessed from a name: only found as a link
        if not fetch_jobs.workday_base(slug):
            return 0, ""
        try:
            return int(fetch_jobs.workday_page(slug, 0, 1).get("total") or 0), ""
        except Exception:
            return 0, ""
    if ats == "darwinbox":
        try:
            return int(fetch_jobs.darwinbox_page(slug, 1, 1).get("job_counts") or 0), ""
        except Exception:
            return 0, ""
    if ats == "oracle":  # never guessed from a name either
        try:
            return int(fetch_jobs.oracle_page(slug, 0, 1).get("TotalJobsCount") or 0), ""
        except Exception:
            return 0, ""
    if not SLUG_RE.fullmatch(slug):
        return 0, ""
    raw = _get(APIS[ats].format(urllib.parse.quote(slug)), "application/json")
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        return 0, ""
    if data is None:
        return 0, ""
    if ats == "lever":
        return (len(data), "") if isinstance(data, list) else (0, "")
    if ats == "smartrecruiters":
        return int(data.get("totalFound") or 0), ""
    if ats == "workable":
        return len(data.get("jobs") or []), data.get("name") or ""
    if ats == "greenhouse":
        n = len(data.get("jobs") or [])
        name = ""
        if n:
            meta = _get(f"https://boards-api.greenhouse.io/v1/boards/{urllib.parse.quote(slug)}", "application/json")
            try:
                name = json.loads(meta).get("name", "") if meta else ""
            except ValueError:
                pass
        return n, name
    return len(data.get("jobs") or []), ""


# An Oracle careers site on the company's own address (careers.acme.com/en/sites/CX_1/jobs) names its Oracle host in its <base> tag.
ORACLE_SITE = re.compile(r"https://[a-z0-9.-]+/(?:[a-z]{2}(?:-[A-Za-z]{2,4})?/)?sites/[A-Za-z0-9_-]{1,60}(?=[/?#\"'\\\s<]|$)")


def _oracle_base(text):
    tag = re.search(r"<base\b[^>]*>", text or "", re.I)
    api = re.search(r'data-apibaseurl="https://([a-z0-9.-]+)(?::443)?/?"', tag.group(0), re.I) if tag else None
    site = re.search(r'data-sitenumber="([A-Za-z0-9_-]{1,60})"', tag.group(0), re.I) if api else None
    ats, slug = fetch_jobs.detect(f"https://{api[1]}/sites/{site[1]}") if site else (None, None)
    return [(ats, slug)] if ats else []


def _boards(text, follow=True):
    """Every job board a page points to, one (ats, board) per link."""
    out = _oracle_base(text)
    for m in BOARD_RE.finditer(text or ""):
        ats, slug = fetch_jobs.detect(m.group(0))
        if ats and slug and slug.lower() not in ("embed", "jobs", "v1"):
            out.append((ats, _key(ats, slug)))
    if not out and follow:
        for link in list(dict.fromkeys(ORACLE_SITE.findall(text or "")))[:2]:
            out += _oracle_base(_get(link))
    return out


def _from_site(domain):
    """Job-board links on the company's own careers pages."""
    pages = [f"https://{domain}/careers", f"https://{domain}/jobs", f"https://www.{domain}/careers",
             f"https://careers.{domain}", f"https://{domain}/"]
    with ThreadPoolExecutor(5) as ex:
        texts = list(ex.map(_get, pages))
    return list(dict.fromkeys(b for t in texts for b in _boards(t)))


def board_in_page(url):
    """(ats, board) for a careers page that lists its jobs from one of the five boards, or None.

    Many companies show roles on their own page (careers.cred.club) and link each one to Lever or Greenhouse."""
    url = url.strip()
    url = "https://" + url.split("://", 1)[-1]
    found = {}
    for b in _boards(_get(url)):
        found[b] = found.get(b, 0) + 1
    for ats, slug in sorted(found, key=lambda k: -found[k])[:3]:  # the board most of the page links to
        if _count(ats, slug)[0]:
            return ats, slug
    return None


PAGE_ROLES = 200       # roles kept from a careers page Firecrawl reads
PAGE_DETAILS = 12      # of those, job pages read for a full description (1 Firecrawl credit each)
ROLES_SCHEMA = {"type": "object", "properties": {"jobs": {"type": "array", "items": {"type": "object", "properties": {
    "title": {"type": "string"}, "team": {"type": "string"}, "location": {"type": "string"}, "url": {"type": "string"},
    "description": {"type": "string"}}, "required": ["title"]}}}, "required": ["jobs"]}
ROLES_PROMPT = ("List every open job on this careers page: its title, team or department, location, the link to the job's own page, "
                "and its description if the page shows one. Only real job openings, not navigation, news or benefits.")


def _firecrawl(body, timeout=90):
    """A Firecrawl scrape's data, or {} without a key or on any failure. Only a careers page's address is sent."""
    key = os.environ.get("FIRECRAWL_API_KEY", "")
    if not key:
        return {}
    req = urllib.request.Request("https://api.firecrawl.dev/v2/scrape", json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(20_000_000)).get("data") or {}
    except (urllib.error.URLError, OSError, ValueError):
        return {}


def read_page(url):
    """Roles on a careers page that isn't one of the boards, read by Firecrawl in a real browser (it costs credits).

    ("board", ats, board) if the page, once its scripts have run, links to a board RefSort reads;
    ("page", jobs) with the roles Firecrawl read off the page; or None."""
    url = "https://" + url.strip().split("://", 1)[-1]
    data = _firecrawl({"url": url, "formats": ["links", {"type": "json", "schema": ROLES_SCHEMA, "prompt": ROLES_PROMPT}],
                       "waitFor": 2000, "onlyMainContent": False, "timeout": 60000})
    if not data:
        return None
    found = {}
    for link in data.get("links") or []:
        ats, slug = fetch_jobs.detect(link) if isinstance(link, str) and BOARD_RE.match(link) else (None, None)
        if ats and slug and slug.lower() not in ("embed", "jobs", "v1"):
            found[(ats, _key(ats, slug))] = found.get((ats, _key(ats, slug)), 0) + 1
    for ats, slug in sorted(found, key=lambda k: -found[k])[:3]:
        if _count(ats, slug)[0]:
            return "board", ats, slug
    base = (data.get("metadata") or {}).get("url") or url
    ats, slug = fetch_jobs.detect(base)
    if ats and slug and _open_but_empty(ats, _key(ats, slug)):  # the page moves on to a board with nothing on it today
        return "board", ats, _key(ats, slug)
    norm = lambda u: u.split("#")[0].rstrip("/").lower()
    # The AI can invent job links: keep only ones on the page, and not the page itself.
    real = {norm(x) for x in data.get("links") or [] if isinstance(x, str)} - {norm(base), norm(url)}
    jobs, seen = [], set()
    for j in ((data.get("json") or {}).get("jobs") or [])[:PAGE_ROLES * 2]:
        if not isinstance(j, dict):
            continue
        title = " ".join(str(j.get("title") or "").split())[:200]
        link = urllib.parse.urljoin(base, str(j.get("url") or "").strip()) if j.get("url") else ""
        link = link if link.startswith("https://") and norm(link) in real else ""
        # A title with no job link of its own on the page is most likely made up (example.com gave five): skip it.
        if not title or not link or (title.lower(), link) in seen:
            continue
        seen.add((title.lower(), link))
        jobs.append({"id": "pg-" + hashlib.sha1(f"{title}|{link}".encode()).hexdigest()[:12], "title": title,
                     "team": " ".join(str(j.get("team") or "").split())[:120],
                     "location": " ".join(str(j.get("location") or "").split())[:200],
                     "url": link, "description": fetch_jobs.strip_html(str(j.get("description") or ""))})
    jobs = jobs[:PAGE_ROLES]
    # Most pages list titles only: read the first job pages for their full text.
    todo = [j for j in jobs if j["url"] != url and norm(j["url"]) in real and len(j["description"]) < 400][:PAGE_DETAILS]
    def page_text(j):
        d = _firecrawl({"url": j["url"], "formats": ["markdown"], "onlyMainContent": True, "timeout": 30000}, timeout=45)
        return fetch_jobs.strip_html(d.get("markdown") or "")
    with ThreadPoolExecutor(6) as ex:
        for j, text in zip(todo, ex.map(page_text, todo)):
            if len(text) > len(j["description"]):
                j["description"] = text
    return ("page", jobs) if jobs else None


# Sites whose terms don't allow reading them by machine: their job posts are never opened.
NO_READ = ("linkedin.com", "indeed.com", "naukri.com", "glassdoor.com", "glassdoor.co.in", "ziprecruiter.com", "monster.com", "foundit.in", "instahyre.com")


def job_id_in(url):
    """The job's own number in a job link, or ''."""
    p = urllib.parse.urlparse(url or "")
    q = urllib.parse.parse_qs(p.query)
    for k in ("currentJobId", "gh_jid", "jk", "jobId", "job_id", "jobid"):
        if q.get(k) and re.fullmatch(r"[A-Za-z0-9_-]{4,60}", q[k][0]):
            return q[k][0]
    path = urllib.parse.unquote(p.path)
    m = re.search(r"[0-9a-f]{8}-[0-9a-f-]{27}", path, re.I) or re.search(r"(?<![A-Za-z0-9])(?:[A-Z]{1,4}-?)?\d{5,}(?![A-Za-z0-9])", path)
    return m.group(0) if m else ""


def read_post(url):
    """A job post's description from its public link, or '' when it can't be read. Free: the page's own job data, or its board's."""
    url = (url or "").strip()
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme != "https" or any(host == d or host.endswith("." + d) for d in NO_READ):
        return ""
    ats, slug = fetch_jobs.detect(url)
    text = "" if ats in ("oracle", "darwinbox", "greenhouse") else _get(url)
    if not ats and "/job/" in p.path:
        ats, slug = (_oracle_base(text) or [(None, None)])[0]
    try:
        if ats == "oracle":
            m = re.search(r"/job/([A-Za-z0-9_-]{1,40})", p.path)
            return fetch_jobs.oracle_job(slug, m[1])[1] if m else ""
        if ats == "greenhouse":
            m = re.search(r"/jobs/(\d{1,20})", p.path)
            raw = _get(APIS["greenhouse"].format(urllib.parse.quote(slug, safe="")) + f"/{m[1]}", "application/json") if m else ""
            return fetch_jobs.strip_html(json.loads(raw).get("content") or "") if raw else ""
        if ats == "darwinbox":
            m = re.search(r"/jobDetails/([0-9a-zA-Z]{1,64})", p.path)
            return fetch_jobs.darwinbox_job(slug, m[1]) if m else ""
    except Exception:
        return ""
    for raw in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", text, re.S | re.I)[:10]:
        try:
            data = json.loads(raw, strict=False)
        except ValueError:
            continue
        items = data if isinstance(data, list) else data.get("@graph") or [data] if isinstance(data, dict) else []
        for x in items if isinstance(items, list) else []:
            if isinstance(x, dict) and "JobPosting" in str(x.get("@type")) and isinstance(x.get("description"), str):
                return fetch_jobs.strip_html(x["description"])
    return ""


def _open_but_empty(ats, slug):
    """A job board that answers and lists nothing: the company's, with no public openings today. Only Darwinbox
    and Oracle tell this apart from a name that doesn't exist."""
    if ats not in ("darwinbox", "oracle"):
        return False
    try:
        if ats == "oracle":
            return not int(fetch_jobs.oracle_page(slug, 0, 1)["TotalJobsCount"])
        return not int(fetch_jobs.darwinbox_page(slug, 1, 1).get("job_counts") or 0)
    except Exception:
        return False


def _slugs(company, domain):
    words = [w for w in store._words(company) if w not in ("inc", "llc", "ltd", "corp", "co", "the", "pvt", "limited")]
    whole = ["".join(words), "-".join(words), "_".join(words)] if words else []
    label = store._label(domain) if domain else ""
    stems = [x for x in dict.fromkeys([label, "".join(words), words[0] if words else ""]) if x]
    # Boards are often named with a suffix: Scale -> scaleai, Notion -> notionhq.
    loose = [x for x in stems + [st + suf for st in stems for suf in SUFFIXES] if x not in whole]
    dedupe = lambda xs: list(dict.fromkeys(x for x in xs if x and SLUG_RE.fullmatch(x)))
    return dedupe(whole), dedupe(loose)


def _same(board_name, company):
    """The board's own name is the company's: equal, or the company's name plus a suffix word (Scale / Scale AI)."""
    a, b = store.company_key(board_name).split(), store.company_key(company).split()
    if not a or not b:
        return False
    return a == b or (a[:len(b)] == b and len(a) - len(b) == 1 and a[-1] in SUFFIXES) or \
        (b[:len(a)] == a and len(b) - len(a) == 1 and b[-1] in SUFFIXES)


def _search(query):
    """Result URLs from a Firecrawl web search, or [] without a key or on any failure. Only the company's name is sent."""
    key = os.environ.get("FIRECRAWL_API_KEY", "")
    if not key:
        return []
    req = urllib.request.Request("https://api.firecrawl.dev/v2/search", json.dumps({"query": query, "limit": 8}).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read(5_000_000)).get("data") or {}
    except (urllib.error.URLError, OSError, ValueError):
        return []
    rows = data.get("web", []) if isinstance(data, dict) else data
    return [x.get("url", "") for x in rows if isinstance(x, dict) and x.get("url", "").startswith("https://")]


def _boards_in(urls):
    """(ats, slug) for job-board links among the URLs or on those pages."""
    found = []
    def add(u):
        ats, slug = fetch_jobs.detect(u)
        if ats and slug and slug.lower() not in ("embed", "jobs", "v1") and (ats, _key(ats, slug)) not in found:
            found.append((ats, _key(ats, slug)))
    for u in urls:
        if BOARD_RE.match(u):
            add(u)
    if not found:
        with ThreadPoolExecutor(4) as ex:
            for t in ex.map(_get, urls[:4]):
                found += [b for b in dict.fromkeys(_boards(t)) if b not in found]
    return found


def _via_search(company, domain):
    urls = _search(f"{company} careers open jobs")
    if not urls:
        return None
    for ats, slug in _boards_in(urls):
        n, _ = _count(ats, slug)
        if n:
            return board_url(ats, slug), ats, n, "search"
    # No board RefSort can read: offer the company's own careers page, so at least the link is right.
    label = store._label(domain) if domain else "".join(store._words(company))
    for u in urls:
        host = urllib.parse.urlparse(u).hostname or ""
        if label and label in host.replace("-", "") and re.search(r"career|jobs|join|work-with|hiring", u, re.I):
            return u, None, 0, "page"
    return None


def _free(company, domain, linked=()):
    """The free checks: linked, the boards the company's own site links to, then the company's name on the five boards."""
    for ats, slug in linked:
        n, _ = _count(ats, slug)
        if n:
            return board_url(ats, slug), ats, n, "site"
    if not company:
        return None
    whole, loose = _slugs(company, domain)
    tries = [(ats, s, True) for s in whole for ats in APIS] + [("darwinbox", f"{s}.in.main", True) for s in whole if "_" not in s and "." not in s] + [(ats, s, False) for s in loose for ats in APIS]
    if not tries:
        return None
    with ThreadPoolExecutor(10) as ex:
        results = list(ex.map(lambda t: _count(t[0], t[1]), tries))
    for (ats, slug, is_whole), (n, name) in zip(tries, results):
        if n and (is_whole or (name and _same(name, company))):
            return board_url(ats, slug), ats, n, "name"
    return None


def _empty(company, domain, linked=()):
    """The company's own board when it has no open roles today, or None."""
    found = list(linked) + [
        ("darwinbox", f"{s}.in.main") for s in (_slugs(company, domain)[0] if company else []) if "_" not in s and "." not in s]
    for ats, slug in found:
        if _open_but_empty(ats, slug):
            return board_url(ats, slug), ats, 0, "empty"
    return None


def find(company, email=""):
    """(board_url, ats, open_roles, how) for the company's careers board, or None.

    The free checks run first; the Firecrawl search (which costs credits) only when they find nothing.
    how: "site" (the company's own site links to it), "name" (found by name), "search" (Firecrawl found the board),
    "empty" (the company's board, with no open roles today), or "page" (a careers page that isn't a board RefSort
    reads; ats is None and open_roles 0)."""
    domain = "" if store.personal_email(email) else store.base_domain(store.email_domain(email))
    linked = _from_site(domain) if domain else []
    return _free(company, domain, linked) or _empty(company, domain, linked) or (_via_search(company, domain) if company else None)
