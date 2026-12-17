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
                           ("engineering", "Thapar Institute of Engineering and Technology", "", 1), ("engineering", "Veermata Jijabai Technological Institute", "", 1), ("engineering", "College of Engineering, Pune", "", 1),
                           ("engineering", "Manipal Institute of Technology", "", 1), ("engineering", "MIT, Cambridge", "", 0), ("software", "SRM Institute of Science and Technology", "", 1), ("management", "SRM University", "MBA", 0)):
    ok(E.find(kind, [dict(name=n, degree=deg, full_degree=True)], [])[0] == want, f"college tiers: {n} {deg} for {kind}: {want}")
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
