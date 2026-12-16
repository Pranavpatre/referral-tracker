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
