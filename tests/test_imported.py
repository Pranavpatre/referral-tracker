"""Asks imported from LinkedIn or Gmail never go to Claude; asks sent through a RefSort page do."""
import os, sys, time
os.environ["REFERRAL_PLATFORM_HOME"] = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import store, fitcheck
store.db()
def ok(c, m): print(("PASS " if c else "FAIL ") + m)
sent = []
fitcheck._claude_available = lambda: True
def fake(referrer, req, role, others, resume_bytes, note, picked_for_them=False):
    sent.append(req["id"]); return fitcheck._basic_fit(req, role, others, "", note)
fitcheck._claude_fit = fake
fitcheck._claude_match = lambda referrer, req, resume_bytes, note: fake(referrer, req, None, [], resume_bytes, note)
ref = store.run("INSERT INTO users (email,pw_hash,name,created_at,gives_referrals,company,handle) VALUES ('r@example.test','','Robin',?,1,'Acme','robin')", (time.time(),))
store.save_roles(ref, [dict(id="j1", title="Backend Engineer", team="", location="London", url="", description="Python and Postgres backend services.")])
ids = {}
for src in ("page", "linkedin", "gmail", "demo"):
    ids[src] = store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,role_id,cover_letter,source) VALUES (?,0,?,?,?,?,?,?)",
                         (ref, time.time(), "Sam " + src, src + "@example.test", "j1", "Backend engineer, Python and Postgres.", src))
    fitcheck.run(ids[src])
eng = lambda s: store.q("SELECT fit_engine FROM requests WHERE id=?", (ids[s],), one=True)["fit_engine"]
ok(ids["page"] in sent and eng("page") == "claude", "an ask sent through a RefSort page uses Claude")
ok(ids["linkedin"] not in sent and eng("linkedin") == "basic", "an ask imported from LinkedIn is never sent to Claude")
ok(ids["gmail"] not in sent and eng("gmail") == "basic", "an ask imported from Gmail is never sent to Claude")
sent.clear(); fitcheck.refresh(ref, first=True)
ok(ids["page"] in sent and ids["linkedin"] not in sent and ids["gmail"] not in sent, "re-running every check (first role load) still leaves imported asks out")
