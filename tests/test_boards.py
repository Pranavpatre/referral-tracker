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
ok(kind == "page" and [j["title"] for j in jobs] == ["Growth Lead"], "only roles with their own job link on the page: made-up, self-linked, unsafe and blank ones left out")
ok(jobs[0]["url"] == "https://acme.test/careers/growth" and jobs[0]["team"] == "Marketing", "relative job links made whole")
ok("Own growth across India" in jobs[0]["description"], "a job's own page gives its description")
careers._firecrawl = lambda body, timeout=90: {}
ok(careers.read_page("https://acme.test/careers") is None, "no key or a failed read: nothing")

# Darwinbox: the feed behind its own careers pages
ok(fetch_jobs.detect("https://acme.darwinbox.in/ms/candidatev2/main/careers/home") == ("darwinbox", "acme.in.main"), "Darwinbox link")
ok(fetch_jobs.detect("https://acme.darwinbox.in/ms/candidate/careers") == ("darwinbox", "acme.in.main"), "older Darwinbox link")
ok(fetch_jobs.detect("https://acme.darwinbox.com/ms/candidatev2/a62d5e/careers/allJobs") == ("darwinbox", "acme.com.a62d5e"), "a company inside a group")
ok(fetch_jobs.detect("https://www.darwinbox.in/careers") == (None, None) and fetch_jobs.detect("https://acme.darwinbox.in.evil.test/x") == (None, None), "Darwinbox's own site and look-alikes aren't a company's board")
ok(fetch_jobs.darwinbox_parts("evil.com/x.in.main") is None and fetch_jobs.darwinbox_parts("acme.in.a/../b") is None, "odd Darwinbox names refused")
row = lambda i: {"id": f"a{i}", "title": f"Role {i}", "department_name_only": "HR", "locations": "Pune, Maharashtra\r, India"}
db = {1: {"data": [row(i) for i in range(100)], "job_counts": 101}, 2: {"data": [row(100), {"id": "../x", "title": "Odd"}], "job_counts": 101}}
fetch_jobs.darwinbox_page = lambda token, page=1, limit=100: db[page]
def db_get(url):
    if "/job/a3?" in url: raise OSError("down")
    return {"message": {"job": [{"jd": "&lt;p&gt;Run &lt;b&gt;payroll&lt;/b&gt;.&lt;/p&gt;"}]}}
fetch_jobs.get_json = db_get
d = fetch_jobs.fetch_darwinbox("acme.in.main")
ok(len(d) == 101 and "Run" in d[0]["description"] and "payroll" in d[0]["description"] and "<" not in d[0]["description"] and "&lt;" not in d[0]["description"], "every page of the list, with descriptions in plain text")
ok(d[0]["id"] == "db-a0" and d[0]["location"] == "Pune, Maharashtra, India" and d[0]["url"] == "https://acme.darwinbox.in/ms/candidatev2/main/careers/jobDetails/a0", "id, place and a link people can open")
ok(d[3]["description"] == "" and not any(j["title"] == "Odd" for j in d), "one failing posting keeps the rest; odd ids left out")

# Finding it by the company's name: a board with nothing on it is told apart from no board
import importlib; importlib.reload(careers)
careers._get = lambda url, accept="text/html": ""
def site(token, page=1, limit=100):
    if token == "acme.in.main": return {"data": [], "job_counts": 0}
    if token == "globex.in.main": return {"data": [row(1)], "job_counts": 7}
    raise OSError("Invalid subdomain")
fetch_jobs.darwinbox_page = site
ok(careers.find("Globex", "a@globex.test") == ("https://globex.darwinbox.in/ms/candidatev2/main/careers/allJobs", "darwinbox", 7, "name"), "found by name, with its roles")
ok(careers.find("Acme", "a@acme.test")[1:] == ("darwinbox", 0, "empty"), "found with no open roles today")
ok(careers.find("Nosuch", "a@nosuch.test") is None, "no such company: nothing")
careers._via_search = lambda c, d: ("https://careers.acme.test/jobs", None, 0, "page")
ok(careers.find("Acme", "a@acme.test")[3] == "empty" and careers.find("Nosuch")[3] == "page", "their board beats a page RefSort can't read")
careers._firecrawl = lambda body, timeout=90: {"links": [], "json": {"jobs": []}, "metadata": {"url": "https://acme.darwinbox.in/ms/candidatev2/main/careers/home"}}
ok(careers.read_page("https://www.acme.test/careers") == ("board", "darwinbox", "acme.in.main"), "a careers page that moves on to an empty board leads to it")

# Oracle Recruiting (American Express and other large employers), often on the company's own address
OR = "https://pod1.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1"
ok(fetch_jobs.detect(OR + "/job/26012200") == ("oracle", "pod1.us2.CX_1") and fetch_jobs.detect(OR.replace(".com/", ".com:443/")) == ("oracle", "pod1.us2.CX_1"), "Oracle link")
ok(fetch_jobs.detect("https://pod1.fa.us2.oraclecloud.com/") == (None, None) and fetch_jobs.detect("https://pod1.fa.us2.oraclecloud.com.evil.test/en/sites/CX_1") == (None, None), "no site named, or a look-alike: not a board")
ok(fetch_jobs.oracle_parts("evil.com/x.us2.CX_1") is None, "odd Oracle names refused")
def or_get(url):
    if "Details?" in url:
        if "%2226000003%22" in url: raise OSError("down")
        return {"items": [{"Category": "Risk", "ExternalDescriptionStr": "<p>Lead &amp; plan.</p>", "ExternalQualificationsStr": "<p>5+ years</p>"}]}
    off = int(re.search(r"offset=(\d+)", url)[1])
    return {"items": [{"TotalJobsCount": 102, "requisitionList": [{"Id": str(26000000 + i), "Title": f"Role {i}", "PrimaryLocation": "Pune, India",
            "secondaryLocations": [{"Name": "Gurugram, India"}]} for i in range(off, min(off + 100, 102))]}]}
import re
fetch_jobs.get_json = or_get
d = fetch_jobs.fetch_oracle("pod1.us2.CX_1")
ok(len(d) == 102 and d[0]["description"] == "Lead & plan.\n 5+ years" and d[0]["team"] == "Risk" and d[0]["location"] == "Pune, India; Gurugram, India", "every page, with team, places and description")
ok(d[0]["id"] == "or-26000000" and d[0]["url"] == OR + "/job/26000000" and d[3]["description"] == "" and d[3]["title"] == "Role 3", "id and link; one failing role keeps the rest")
BASE = '<base href="/en/sites/CX_1" data-apibaseurl="https://pod1.fa.us2.oraclecloud.com:443" data-sitenumber="CX_1"/>'
web = {"https://www.acme.test/careers": '<a href="https://careers.acme.test/en/sites/CX_1/jobs?x=1">Jobs</a> https://pod1.fa.us2.oraclecloud.com/', "https://careers.acme.test/en/sites/CX_1/jobs": BASE,
       "https://careers.acme.test/en/sites/CX_1": BASE, "https://careers.acme.test/en/sites/CX_1/job/26000001": BASE}
importlib.reload(careers); careers._get = lambda url, accept="text/html": web.get(url.split("?")[0], "")
ok(careers.board_in_page("https://careers.acme.test/en/sites/CX_1/jobs") == ("oracle", "pod1.us2.CX_1"), "Oracle site on the company's own address")
ok(careers.board_in_page("https://www.acme.test/careers") == ("oracle", "pod1.us2.CX_1"), "a careers page that links to it")
ok(careers.board_url("oracle", "pod1.us2.CX_1") == OR + "/jobs", "its address")

# Reading one job post from its link
ok(careers.read_post("https://careers.acme.test/en/sites/CX_1/job/26000001").startswith("Lead & plan."), "a post on an Oracle site")
web["https://acme.test/jobs/9"] = '<script type="application/ld+json">{"@type":"JobPosting","description":"<p>Build things</p>"}</script>'
ok(careers.read_post("https://acme.test/jobs/9") == "Build things" and careers.read_post("https://acme.test/jobs/10") == "", "a post that carries its job data; one that doesn't is left unread")
asked = []; careers._get = lambda url, accept="": asked.append(url) or ""
ok(careers.read_post("https://www.linkedin.com/jobs/view/1") == "" and careers.read_post("https://in.indeed.com/viewjob?jk=1") == "" and careers.read_post("http://acme.test/1") == "" and not asked, "LinkedIn, Indeed and plain http are never opened")
ok([careers.job_id_in(u) for u in ("https://www.linkedin.com/jobs/view/pm-at-acme-4012345678/", "https://www.linkedin.com/jobs/search/?currentJobId=4012345678", "https://x.test/job/Pune/PM_JR363330", "https://acme.test/careers/pm")]
   == ["4012345678", "4012345678", "JR363330", ""], "job ID taken from the link")
