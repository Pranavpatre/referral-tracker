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
