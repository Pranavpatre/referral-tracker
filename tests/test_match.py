"""Someone who picked no open role is checked against the closest one; a level short or a neighbouring job is never a strong fit."""
import http.client, os, sys, threading, time
os.environ["REFERRAL_PLATFORM_HOME"] = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import fitcheck, store, server
from http.server import ThreadingHTTPServer
from tracker import score_match
def ok(c, m): print(("PASS " if c else "FAIL ") + m)
def scores(f=3, l=3, m=3, loc=3):
    d = lambda v: {"score": v, "evidence": "said so"}
    return dict(function=d(f), level=d(l), domain=d(3), location=d(loc), must_haves=[{"requirement": "x", **d(m)}])
ok(score_match({"scores": scores()})[0] == 100, "full match scores 100")
ok(score_match({"scores": scores(l=2)})[0] == 74, "a level short: possible at most")
ok(score_match({"scores": scores(f=2)})[0] == 74, "a neighbouring job: possible at most")
ok(score_match({"scores": scores(l=None)})[0] == 80, "level not said: no cap, just fewer points")
def judged(f=3, need=None, got=3, deal=False, **k):
    s = scores(f=f); s["must_haves"] = [{"requirement": "a", "score": 3}, {"requirement": "b", "score": 3}, {"requirement": "c", "score": got, "dealbreaker": deal}]
    return score_match({"scores": s, **k})[0]
ok(judged(f=0) == 40, "a different line of work is never a fit")
ok(judged(got=0) == 74, "right job, one must-have missing: possible at most")
ok(judged(f=1, got=0) == 40, "neighbouring job and a must-have missing: no fit")
ok(judged(got=0, deal=True) == 40, "a missing dealbreaker isn't averaged away")
ok(judged(got=None, deal=True) == 74, "a dealbreaker they didn't mention: possible at most")
ok(judged(f=0, rough=True) > 40, "the keyword match keeps its old limits")

F = fitcheck
job = lambda a, b, full=True, rel=True, co="Acme": dict(company=co, title="t", start=a, end=b, full_time=full, relevant=rel)
ok(F._years_worked([job("2018-01", "2019-12"), job("2019-01", "2020-12")]) == (3, True), "overlapping jobs count once")
ok(F._years_worked([job("2018", "2021"), job("2021-01", "2022-01", full=False), job("2010", "2017", rel=False)]) == (3, True), "internships and other work don't count")
ok(F._years_worked([job("", "2020")]) == (0, False) and F._years_worked([job("2022", "2019")]) == (0, False), "dates that don't work: don't guess")
ok(F._years_worked([job("2020-01", "Present")])[0] > 5, "a current job runs to today")
y = lambda need, *j: F._years_must_have(dict(years_needed=need, jobs=list(j)))
ok([y(n, job("2016-01", "2019-12"))[0]["score"] for n in (4, 5, 10, 20)] == [3, 2, 1, 0], "years: met, a little short, well short, far short")
ok(y(None, job("2016", "2019")) == [] and y(5)[0]["score"] is None, "no years asked, or no jobs listed")
ok(y(5, job("", "", rel=False))[0]["score"] is None and y(5, job("2015", "2020", rel=False))[0]["score"] == 0, "a bare job title is unknown, not zero years; dated other work is zero")
thin = scores(f=2, l=2, m=None, loc=None); thin["domain"]["score"] = None
ok(F._verdict([{"scores": thin}]) == "needs_info", "right work, nothing known about the must-haves: ask, don't reject")
ok(F._verdict([{"scores": {**thin, "function": {"score": 0, "evidence": "x"}, "domain": {"score": 0, "evidence": "x"}}}]) == "no_match", "the wrong work is still a no")
some = dict(years_needed=5, jobs=[job("2014-01", "2019-12"), job("", "")])
ok(F._years_must_have(some)[0]["score"] == 3, "a job with no dates doesn't undo the dated ones that are enough")
some["jobs"][0] = job("2018-01", "2019-12")
ok([F._years_must_have(some, n)[0]["score"] for n in (None, 7, 3)] == [None, 3, 2], "dated jobs fall short and one has no dates: go by the years they gave, if any")

E = F.edge
sc = lambda n, full=True: [dict(name=n, full_degree=full)]
for kind, n, want in (("management", "IIM Ahmedabad", 3), ("management", "Indian Institute of Management, Bangalore", 3), ("management", "IIM Bodh Gaya", 0), ("management", "XLRI Jamshedpur", 3),
                      ("management", "SP Jain School of Global Management", 0), ("management", "S.P. Jain Institute of Management", 3), ("management", "IIT Bombay", 0),
                      ("software", "Indian Institute of Technology, Delhi", 3), ("software", "IIIT Hyderabad", 3), ("engineering", "IIIT Hyderabad", 0), ("engineering", "NIT Trichy", 3),
                      ("engineering", "NIT Hamirpur", 0), ("software", "Birla Institute of Technology and Science, Pilani", 3), ("software", "Birla Institute of Technology, Mesra", 0), ("other", "IIT Delhi", 0)):
    ok(E.find(kind, sc(n), [])[0] == want, f"college plus: {n} for {kind}: {want}")
for kind, n, deg, want in (("management", "MDI Gurgaon", "PGDM", 1), ("management", "MDI Murshidabad", "PGDM", 0), ("management", "Indian Institute of Foreign Trade, New Delhi", "MBA", 1),
                           ("management", "IIFT Kolkata", "MBA", 0), ("management", "NITIE Mumbai", "", 1), ("management", "IIM Mumbai", "MBA", 1), ("management", "IIM Indore", "PGP", 3),
                           ("management", "IIT Bombay", "B.Tech, Civil", 0), ("management", "IIT Bombay", "MBA", 1), ("management", "SJMSOM, IIT Bombay", "", 1), ("management", "IIT Delhi", "M.B.A.", 1),
                           ("management", "IIT Delhi", "B.Tech", 0), ("management", "IIT Kanpur", "MBA", 0), ("software", "IIT Delhi", "B.Tech", 3),
                           ("engineering", "NIT Patna", "", 1), ("engineering", "VNIT Nagpur", "", 1), ("software", "MNNIT Allahabad", "", 1), ("software", "Dr. B R Ambedkar National Institute of Technology, Jalandhar", "", 1),
                           ("software", "Delhi Technological University", "", 1), ("software", "DTU, Lyngby, Denmark", "", 0), ("software", "VIT Vellore", "", 1), ("software", "VIT Pune", "", 0),
                           ("engineering", "Institute of Chemical Technology, Mumbai", "", 1), ("engineering", "ICT", "", 1), ("engineering", "ICT Academy of Kerala", "", 0),
                           ("engineering", "Thapar Institute of Engineering and Technology", "", 1), ("engineering", "Veermata Jijabai Technological Institute", "", 1), ("engineering", "College of Engineering, Pune", "", 1), ("engineering", "Government College of Engineering, Pune", "", 1), ("engineering", "Modern College of Engineering, Pune", "", 0),
                           ("engineering", "Manipal Institute of Technology", "", 1), ("engineering", "MIT, Manipal", "", 1), ("engineering", "MIT Pune", "", 0), ("software", "SRM Institute of Science and Technology", "", 1), ("management", "SRM University", "MBA", 0)):
    ok(E.find(kind, [dict(name=n, degree=deg, full_degree=True)], [])[0] == want, f"college tiers: {n} {deg} for {kind}: {want}")
for kind, want, names in (
        ("software", 3, "Massachusetts Institute of Technology|MIT, Cambridge, MA|Stanford University|Carnegie Mellon University|University of California, Berkeley|UC Berkeley|Caltech|University of Oxford|"
                        "Cambridge University|Imperial College London|ETH Zürich|National University of Singapore"),
        ("engineering", 1, "Purdue University, Indianapolis|Georgia Institute of Technology|University of Illinois at Urbana-Champaign|UIUC|University of Michigan, Ann Arbor|The University of Texas at Austin|"
                           "University of Waterloo|University of Toronto|Nanyang Technological University"),
        ("software", 0, "MIT|MIT World Peace University, Pune|Madras Institute of Technology|Berkeley College, New York|University of California, Davis|Oxford Brookes University|The Oxford College of Engineering|"
                        "Cambridge Institute of Technology, Ranchi|Cambridge International Examinations|Imperial College of Engineering, Pune|EPFL, Swiss Federal Institute of Technology, Lausanne|Purdue University Global|"
                        "Georgia State University|University of Illinois at Chicago|Michigan State University|University of Michigan-Dearborn|University of Texas at Dallas|Toronto Metropolitan University|National Taiwan University (NTU)|"
                        "Millikin University|Harvard Business School"),
        ("management", 3, "Harvard Business School|Stanford Graduate School of Business|The Wharton School|University of Chicago Booth School of Business|Kellogg School of Management|MIT Sloan|Columbia Business School|INSEAD|London Business School"),
        ("management", 1, "Ross School of Business|Fuqua School of Business|Darden School of Business|UC Berkeley, Haas|NYU Stern|Yale School of Management|Tuck School of Business at Dartmouth|HEC Paris"),
        ("management", 0, "Stanford University|Columbia University|Yale University|University of Michigan|Ross University|Kellogg Community College|HEC Montreal|LBS Institute, Delhi|Harvard Business School Online|University of British Columbia")):
    for n in names.split("|"):
        ok(E.find(kind, sc(n), [])[0] == want, f"colleges elsewhere: {n} for {kind}: {want}")
for n, deg, want in (("Stanford University", "MBA", 3), ("University of Pennsylvania", "MBA", 3), ("Indiana University of Pennsylvania", "MBA", 0), ("Harvard University", "AB, Economics", 0), ("Harvard Extension School", "Master of Management", 0),
                     ("Columbia University", "M.B.A.", 3), ("University of British Columbia", "MBA", 0), ("University of Michigan", "MBA", 1), ("Yale University", "BA, History", 0), ("University of Massachusetts Dartmouth", "MBA", 0), ("Duke University", "MBA", 1)):
    ok(E.find("management", [dict(name=n, degree=deg, full_degree=True)], [])[0] == want, f"MBA colleges elsewhere: {n} {deg}: {want}")
for want, names in ((3, "Google India Pvt Ltd|Microsoft Corporation|Amazon.com, Inc.|Amazon Web Services|Meta (Facebook)|Uber Technologies Inc|NVIDIA Corp.|The Goldman Sachs Group, Inc.|J.P. Morgan|JPMorgan Chase & Co.|Morgan Stanley"),
                    (0, "Applebee's|Metadata Labs|Morgan & Sons|Amazon Reseller Hub|Google Ads agency|Stripes Cafe")):
    for n in names.split("|"):
        ok(E.find("other", [], [job("", "", co=n)])[0] == want, f"employers elsewhere: {n}: {want}")
for kind, want, names in (
        ("design", 3, "National Institute of Design, Ahmedabad|NID|IDC School of Design, IIT Bombay|IIT Guwahati/B.Des|Royal College of Art|Central Saint Martins|Parsons School of Design|RISD|Pratt Institute|MIT, Cambridge/MS, Media Arts and Design"),
        ("design", 1, "National Institute of Design, Haryana|NIFT Delhi|National Institute of Fashion Technology, Mumbai|ArtCenter College of Design|TU Delft/MSc, Interaction Design"),
        ("design", 0, "IIT Bombay/B.Tech, Computer Science|IIT Delhi/M.Tech, VLSI Design|MIT International Institute of Design, Pune|NIFT Patna|Pearl Academy, Delhi|SRCC/B.Com|University of Delhi/B.Com"),
        ("finance", 3, "Shri Ram College of Commerce|Hindu College, University of Delhi/B.Com (Hons)|ICAI/Chartered Accountant|Institute of Chartered Accountants of India|/CA|IIM Ahmedabad/PGDM|London School of Economics/MSc Finance|"
                       "University of Oxford/BA, Economics and Management|The Wharton School|Harvard University/MBA"),
        ("finance", 1, "Lady Shri Ram College for Women/B.Com|New York University/BS, Accounting|Bocconi University/MSc Finance|MDI Gurgaon/PGDM|NM College, Mumbai/B.Com"),
        ("finance", 0, "ICAI/CA Inter|ICAI/CA Final, Group 1 cleared|ICAI/CA (pursuing)|Institute of Cost Accountants of India/CMA|Hindu College/BA, History|Hindu College, Moradabad/B.Com|Stanford University/BS, Biology|Millikin University/BS, Accounting|IIT Bombay/B.Tech"),
        ("software", 0, "ICAI/Chartered Accountant|SRCC/B.Com|NID Ahmedabad/B.Des"),
        ("law", 3, "NLSIU Bangalore|National Law School of India University|National Law University, Delhi|NLU Delhi|NALSAR, Hyderabad|Harvard Law School/JD|Yale University/J.D.|NYU School of Law/LLM|University of Cambridge/LL.M"),
        ("law", 1, "WBNUJS, The West Bengal National University of Juridical Sciences|Gujarat National Law University|Symbiosis Law School, Pune|Georgetown University/LLM|University of Chicago Law School"),
        ("law", 0, "National Law University, Odisha|National Law University, Jodhpur|Yale University/BA, History|Symbiosis Law School, Noida|University of Delhi/LLB"),
        ("media", 3, "Indian Institute of Mass Communication, New Delhi|Columbia Journalism School|Stanford University/MA, Journalism|University of Southern California/MA, Public Relations"),
        ("media", 1, "Symbiosis Institute of Media & Communication|Xavier Institute of Communications|Savitribai Phule Pune University/MA, Media Studies"),
        ("media", 0, "Savitribai Phule Pune University/B.E.|Symbiosis Institute of Business Management|Harvard University/BS, Physics"),
        ("medical", 3, "AIIMS, New Delhi|All India Institute of Medical Sciences|PGIMER, Chandigarh|Christian Medical College, Vellore|Johns Hopkins University|Harvard Medical School/MD"),
        ("medical", 1, "JIPMER, Puducherry|Armed Forces Medical College, Pune|UCLA/MD"),
        ("medical", 0, "AIIMS Patna|Christian Medical College, Ludhiana|Yale University/BA, Economics|Harvard University/BA, Government"),
        ("other", 0, "NID Ahmedabad|Harvard University/PhD")):
    for n, deg in ((x.split("/", 1) if "/" in x else (x, "")) for x in names.split("|")):
        got = E.find(kind, [dict(name=n, degree=deg, full_degree=True)], [])
        ok(got[0] == want, f"other fields: {n} {deg} for {kind}: {want}, got {got}")
ok(E.find("finance", [dict(name="ICAI", degree="Chartered Accountant", full_degree=False)], [])[0] == 0, "a CA still under way doesn't count")
ok(E.find("software", sc("Stanford University") + sc("IIT Bombay"), [job("", "", co="Google")])[0] == 5, "two listed colleges and an employer still stop at 5")
ok(E.find("software", sc("VIT Vellore") + sc("IIT Madras"), [])[0] == 3, "the better college counts, whichever is listed first")
ok(E.find("software", sc("VIT Vellore"), [job("", "", co="Swiggy")]) == (4, ["VIT", "Swiggy"]), "a second-tier college with a listed employer stays below a first-tier one")
ok(E.find("management", sc("ISB", False), [])[0] == 0, "a short course doesn't count")
ok([E.find("other", [], [job("", "", co=c)])[0] for c in ("Flipkart Internet Pvt Ltd", "Bain and Company", "Salesforce, Inc.", "Infosys", "Flipkart Reseller Services")] == [3, 3, 3, 0, 0], "employer plus goes by the whole name")
ok(E.find("software", sc("IIT Delhi"), [job("", "", co="Swiggy", full=False)]) == (3, ["IIT"]), "internships at a listed employer don't count")
ok(E.find("software", sc("IIT Delhi"), [job("", "", co="Swiggy")])[0] == 5, "both together: 5 at most")
ok([E.add(f, v, 5) for f, v in ((90, "strong"), (98, "strong"), (72, "possible"), (49, "no_match"), (60, "needs_info"))] == [95, 100, 74, 49, 60], "the plus never changes a verdict")

store.db()
ref = store.run("INSERT INTO users (email,pw_hash,name,created_at,company,title,gives_referrals,handle,email_verified,profile_done) VALUES ('r@example.test','','Robin',?,'Acme','Engineer',1,'robin',1,1)", (time.time(),))
store.save_roles(ref, [dict(id=i, title=t, team="T", location="Pune", url="https://x.example.test/" + i, description="d") for i, t in (("1", "Backend Engineer"), ("2", "People Operations Associate"), ("3", "Designer"))])
def ask(**k):
    k = {"current_title": "HR Generalist", "job_url": "", "role_id": "", **k}
    return store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,current_title,job_url,role_id,cover_letter) VALUES (?,0,?,'Sam','s@example.test',?,?,?,'hi')",
                     (ref, time.time(), k["current_title"], k["job_url"], k["role_id"]))
by = {r["id"]: r for r in store.roles(ref)}
fitcheck._claude_available = lambda: True
seen = []
def fit(answers):
    def f(referrer, req, role, others, resume, note, picked_for_them=False):
        seen.append((role["id"], [o["id"] for o in others], picked_for_them))
        alts = [dict(role_id=i, title="", scores=s, knockout="", reason="alt") for i, s in answers.items() if i != role["id"]]
        return fitcheck._from_claude(dict(summary="s", scores=answers[role["id"]], knockout="", strengths=["good"], gaps=[], flags=[], missing_info=[], reason="why", alternatives=alts), req, role, note, others)
    return f
fitcheck._claude_pick = lambda *a: (True, [by["2"], by["3"]]); fitcheck._claude_fit = fit({"2": scores()})
rid = ask(); r = fitcheck.run(rid)
ok(seen[-1] == ("2", ["3"], True), "scored against the closest role, the next ones as alternatives")
ok((r["verdict"], r["fit"], r["match"]) == ("strong", 100, "2") and r["role"] is None and r["strengths"] == ["good"], "strong person with no picked role is not a zero")
ok(r["alternatives"][0]["title"] == "People Operations Associate", "the list names the role it was checked against")
fitcheck._claude_fit = fit({"2": scores(0, 1, 0), "3": scores()}); r = fitcheck.run(ask())
ok((r["verdict"], r["fit"], r["match"]) == ("strong", 100, "3"), "first choice fails, the next one counts")
fitcheck._claude_pick = lambda *a: (True, []); r = fitcheck.run(ask(job_url="https://x.example.test/gone"))
ok(r["verdict"] == "no_match" and "No open role" in r["reason"], "clear about their work, nothing close: no match")
fitcheck._claude_pick = lambda *a: (False, [by["1"]]); r = fitcheck.run(ask())
ok(r["verdict"] == "needs_info" and any("Backend Engineer" in f for f in r["flags"]), "says too little: needs info, with a guess from the title")
def boom(*a): raise RuntimeError("down")
fitcheck._claude_pick = boom; r = fitcheck.run(ask())
ok(any("AI check failed" in f for f in r["flags"]), "Claude down: falls back to the basic match")

srv = ThreadingHTTPServer(("127.0.0.1", 8797), server.App); threading.Thread(target=srv.serve_forever, daemon=True).start()
tok = store.new_session(ref)
c = http.client.HTTPConnection("127.0.0.1", 8797); c.request("GET", f"/dashboard/r/{rid}", headers={"Cookie": f"sid={tok}"}); b = c.getresponse().read().decode()
ok("People Operations Associate</a>" in b and "closest open role, they didn’t pick one" in b and "Closest open roles" in b, "the referrer sees which role it was checked against")
