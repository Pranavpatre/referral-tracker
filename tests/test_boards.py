"""Job boards: SmartRecruiters roles get their descriptions from each posting. No network: the board's answers are made up."""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "skills/referrals/scripts"))
import fetch_jobs

def ok(c, m): print(("PASS " if c else "FAIL ") + m)

calls = []
def fake(url):
    calls.append(url)
    if "/postings?" in url:
        return {"totalFound": 3, "content": [{"id": "111", "name": "Data Analyst", "department": {"label": "Data"}, "location": {"city": "Pune", "country": "in"}},
                                             {"id": "222", "name": "Designer"}, {"id": "../x", "name": "Odd"}]}
    if url.endswith("/111"):
        return {"jobAd": {"sections": {"companyDescription": {"title": "About us", "text": "<p>We are big.</p>"},
                                       "jobDescription": {"title": "Job Description", "text": "<p>Build <b>dashboards</b>.</p>"},
                                       "qualifications": {"title": "Qualifications", "text": "<ul><li>3+ years of SQL</li></ul>"}}}}
    raise OSError("down")
fetch_jobs.get_json = fake
jobs = {j["title"]: j for j in fetch_jobs.fetch_smartrecruiters("acme")}
d = jobs["Data Analyst"]["description"]
ok("Build dashboards" in d and "3+ years of SQL" in d and "Qualifications" in d, "description read from the posting")
ok("We are big" not in d and "<" not in d, "company blurb and markup left out")
ok(jobs["Designer"]["description"] == "" and len(jobs) == 3, "a posting that fails leaves the others")
ok(not any("../x" in c for c in calls), "odd ids are not put in a URL")
ok(jobs["Data Analyst"]["location"] == "Pune, in" and jobs["Data Analyst"]["team"] == "Data", "list fields kept")

# A company's own careers page that links its jobs to a board.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "platform"))
import careers
page = ('<a href="https://jobs.lever.co/acme/1111">A</a><a href="https://jobs.lever.co/acme/2222/apply">B</a>'
        '<a href="https://boards.greenhouse.io/other">partner</a>')
careers._get = lambda url, accept="text/html": page if url == "https://acme.test/jobs" else ""
careers._count = lambda ats, slug: (3, "") if (ats, slug) == ("lever", "acme") else (0, "")
ok(careers.board_in_page("acme.test/jobs") == ("lever", "acme"), "a careers page's job links lead to its board")
ok(careers.board_in_page("http://acme.test/jobs") == ("lever", "acme"), "http links are read over https")
ok(careers.board_in_page("https://empty.test/") is None, "a page with no board links finds nothing")

# Workday: the feed behind its own careers pages
ok(fetch_jobs.detect("https://acme.wd5.myworkdayjobs.com/en-US/Acme_Careers/job/Pune/Analyst_R1") == ("workday", "acme.wd5.Acme_Careers"), "Workday link")
ok(fetch_jobs.detect("https://acme.wd5.myworkdayjobs.com/") == (None, None), "Workday link without a site")
ok(fetch_jobs.workday_base("acme.wd5.Acme_Careers") == "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Acme_Careers", "Workday feed address")
ok(fetch_jobs.workday_base("evil.com/x.wd5.a") is None and fetch_jobs.workday_base("acme.wd5.a/../b") is None, "odd Workday names refused")
pages = {0: {"total": 25, "jobPostings": [{"title": f"Role {i}", "externalPath": f"/job/Pune/Role-{i}_R{i}", "locationsText": "Pune", "bulletFields": [f"R{i}"]} for i in range(20)]},
         20: {"total": 25, "jobPostings": [{"title": f"Role {i}", "externalPath": f"/job/Pune/Role-{i}_R{i}", "locationsText": "Pune", "bulletFields": [f"R{i}"]} for i in range(20, 25)]
              + [{"title": "Bad", "externalPath": "https://evil.test/x"}]}}
fetch_jobs.workday_page = lambda token, offset=0, limit=20: pages[offset]
def wd_get(url):
    if url.endswith("Role-3_R3"): raise OSError("down")
    n = url.rsplit("_R", 1)[1]
    return {"jobPostingInfo": {"title": f"Role {n}", "jobReqId": f"R{n}", "location": "Pune", "additionalLocations": ["Remote"],
                               "jobDescription": "<p>Own the <b>roadmap</b>.</p>", "externalUrl": f"https://acme.wd5.myworkdayjobs.com/Acme_Careers/job/Pune/Role-{n}_R{n}"}}
fetch_jobs.get_json = wd_get
wd = fetch_jobs.fetch_workday("acme.wd5.Acme_Careers")
ok(len(wd) == 25 and "Own the" in wd[0]["description"] and "roadmap" in wd[0]["description"] and "<" not in wd[0]["description"], "every page of the list, with descriptions")
ok(wd[0]["location"] == "Pune; Remote" and wd[0]["id"] == "wd-R0", "locations and ids")
ok(not any(j["title"] == "Bad" for j in wd), "a job path that isn't Workday's is left out")
ok(next(j for j in wd if j["title"] == "Role 3")["description"] == "", "one failing posting keeps the rest")

# Firecrawl reading a page in a browser (stubbed: no key needed, no credits)
careers._count = lambda ats, slug: (3, "") if (ats, slug) in (("lever", "acme"), ("workday", "acme.wd5.Acme_Careers")) else (0, "")
careers._firecrawl = lambda body, timeout=90: {"links": ["https://acme.test/about", "https://acme.wd5.myworkdayjobs.com/Acme_Careers/job/x_R1"]}
ok(careers.read_page("acme.test/careers") == ("board", "workday", "acme.wd5.Acme_Careers"), "links that appear once the page runs lead to the board, case kept")
def fc(body, timeout=90):
    if body["formats"] == ["markdown"]:
        return {"markdown": "# Growth Lead\nOwn growth across India. " + "x" * 500} if body["url"].endswith("/growth") else {}
    return {"metadata": {"url": "https://acme.test/careers/"}, "links": ["https://acme.test/careers/growth/", "https://acme.test/careers/"], "json": {"jobs": [
        {"title": "Made Up", "url": "https://acme.test/careers/made-up-role"}, {"title": "Self", "url": "https://acme.test/careers/"},
        {"title": "Growth Lead", "team": "Marketing", "location": "Bengaluru", "url": "/careers/growth"},
        {"title": "Growth Lead", "url": "/careers/growth"},
        {"title": "Tester", "url": "javascript:alert(1)"},
        {"title": "", "url": "/careers/none"}, "junk"]}}
careers._firecrawl = fc
kind, jobs = careers.read_page("https://acme.test/careers")
ok(kind == "page" and [j["title"] for j in jobs] == ["Made Up", "Self", "Growth Lead", "Tester"], "roles read off the page, repeats and blanks left out")
ok(jobs[0]["url"] == "https://acme.test/careers" and jobs[0]["description"] == "", "a job link not on the page points to the careers page, and isn't read")
ok(jobs[1]["description"] == "", "a link back to the careers page isn't read as a job")
jobs = jobs[2:]
ok(jobs[0]["url"] == "https://acme.test/careers/growth" and jobs[0]["team"] == "Marketing", "relative job links made whole")
ok("Own growth across India" in jobs[0]["description"], "a job's own page gives its description")
ok(jobs[1]["url"] == "https://acme.test/careers", "a link that isn't https points back to the careers page")
careers._firecrawl = lambda body, timeout=90: {}
ok(careers.read_page("https://acme.test/careers") is None, "no key or a failed read: nothing")
