"""Who can ask: only people confirmed with LinkedIn, within their limits and the referrer's weekly limit, with the job post when RefSort lacks it."""
src = open('test_bcast.py').read().split("# 1. delete account")[0].replace("8803", "8813")
exec(src)
import fitcheck
fitcheck.run = lambda i: None  # the fit check itself is tested elsewhere
mails = []; server.mailer.send = lambda *a, **k: mails.append(a)
(store.data_dir() / "resumes").mkdir(exist_ok=True); (store.data_dir() / "resumes" / "cv.pdf").write_bytes(PDF)
def ref(email, handle, company):
    uid, sid, csrf = user(email, 1, 1, handle, company)
    store.run("UPDATE users SET accepting=1 WHERE id=?", (uid,)); return uid, sid, csrf
r1, r1s, r1c = ref("a@acme.com", "ann", "Acme")
r2, _, _ = ref("b@acme.com", "bob", "Acme")
r3, _, _ = ref("c@acme.com", "cy", "Acme Inc")
r4, _, _ = ref("d@zeta.com", "dee", "Zeta")
r5, _, _ = ref("e@yolo.com", "eve", "Yolo")
LONG = "Builds payment systems in Go, owns reliability and on-call, works with product on roadmaps. " * 6
store.save_roles(r1, [dict(id="gh-1", title="Backend Engineer", team="Eng", location="Pune", url="https://x.test/1", description=LONG),
                      dict(id="pg-2", title="Designer", team="", location="Pune", url="https://x.test/careers", description="")])
store.save_roles(r2, [dict(id="gh-1", title="Backend Engineer", team="Eng", location="Pune", url="https://x.test/1", description=LONG)])
cid, cs, cc = user("seek@x.com", 1, 0)
store.run("UPDATE users SET resume_file='cv.pdf', resume_name='cv.pdf' WHERE id=?", (cid,))
ask = lambda h, **f: send(f"/@{h}/ask", dict(dict(csrf=cc, consent="1"), **f), cs, files={})
last = lambda: store.q("SELECT * FROM requests ORDER BY id DESC LIMIT 1", one=True)
count = lambda: store.q("SELECT COUNT(*) n FROM requests", one=True)["n"]

# 1. only people confirmed with LinkedIn
store.run("UPDATE users SET li_name='' WHERE id=?", (cid,))
b = txt(send("/@ann/ask?role=gh-1", sid=cs)); ok(re.search(r"Confirm your LinkedIn to ask [^<]+</h1>", b) is not None and 'name="cover_letter"' not in b, "not confirmed: asked to confirm, no form")
ok("isn't working right now" in b, "LinkedIn sign-in not set up here: says so instead of a dead button")
ok(ask("ann", role_id="gh-1")[0] == 303 and count() == 0, "not confirmed: sending is refused too")
b = txt(send("/@ann", sid=cs)); ok("Confirm your LinkedIn</a> to message" in b and 'action="/@ann/message"' not in b, "not confirmed: no messages either")
store.run("UPDATE users SET li_name='Another Name' WHERE id=?", (cid,))
ok("Confirm your LinkedIn" in txt(send("/@ann/ask?role=gh-1", sid=cs)), "a LinkedIn name that isn't theirs doesn't count")
b = txt(send("/@ann/ask?li=other-name", sid=cs)); ok("doesn&#x27;t match" in b or "doesn't match" in b, "says why confirming failed")
store.run("UPDATE users SET li_name=name WHERE id=?", (cid,))
b = txt(send("/@ann/ask?role=gh-1&li=verified", sid=cs)); ok("Confirmed with LinkedIn. You can ask now." in b and 'name="cover_letter"' in b, "confirmed: the form, and a note")
# the LinkedIn step comes back to the form
server.linkedin_signin = lambda: True; os.environ.setdefault("LINKEDIN_CLIENT_ID", "x")
store.run("UPDATE users SET li_name='' WHERE id=?", (cid,))
b = txt(send("/@ann/ask", sid=cs)); ok('name="to" value="ann"' in b and "Confirm with LinkedIn" in b, "the button says which page to come back to")
s_ = send("/profile/photo/linkedin", dict(csrf=cc, verify="1", to="ann"), cs)
ok(s_[0] == 303 and "linkedin.com/oauth" in s_[2]["Location"] and ".verify-at-ann" in s_[2]["Set-Cookie"], "Confirm with LinkedIn remembers it")
s_ = send("/profile/photo/linkedin", dict(csrf=cc, verify="1", to="../evil"), cs)
ok(".verify-at-" not in (s_[2]["Set-Cookie"] or ""), "only a page name, nothing else")
s_ = send("/auth/linkedin/callback?state=abc", sid=cs + "; lsi=abc.verify-at-ann")
ok(s_[0] == 303 and s_[2]["Location"] == "/@ann/ask?li=cancelled", "cancelled on LinkedIn: back to the form, saying so")
store.run("UPDATE users SET li_name=name WHERE id=?", (cid,))

# 2. the job post when RefSort only has the title
b = txt(send("/@ann/ask?role=pg-2", sid=cs)); ok('name="job_desc"' in b and "Copy the whole job post" in b, "role without a description: asks for the job post")
b = txt(send("/@ann/ask?role=gh-1", sid=cs)); ok('name="job_desc"' not in b, "role with its description: doesn't ask")
b = txt(send("/@ann/ask", sid=cs)); ok('name="job_desc"' in b and 'name="job_title"' in b and 'name="job_url"' in b, "role not listed: link, title and job post")
ok(ask("ann", role_id="pg-2", job_desc="too short")[0] == 400 and count() == 0, "a few words aren't a job description")
ok(ask("ann", job_url="https://jobs.x.test/9", job_desc=LONG)[0] == 400 and count() == 0, "role not listed: needs its title")
ok(ask("ann", role_id="pg-2", job_desc=LONG)[0] == 303 and last()["job_desc"].startswith("Builds payment") and last()["role_id"] == "pg-2", "sent with the pasted job post")
q = last(); role, note = fitcheck.with_pasted(q, store.q("SELECT * FROM roles WHERE referrer_id=? AND id='pg-2'", (r1,), one=True), "")
ok(role["description"].startswith("Builds payment") and role["title"] == "Designer", "the fit check reads the pasted job post")
role, note = fitcheck.with_pasted(dict(job_desc=LONG, job_title="Data Lead", job_url="https://j.test/1"), None, "not listed")
ok(role["title"] == "Data Lead" and role["description"] == LONG.strip() and "pasted" in note, "and for a role that isn't listed")
role, _ = fitcheck.with_pasted(dict(job_desc="", job_title="", job_url=""), None, "n"); ok(role is None, "nothing pasted: as before")

# 3. one ask per role, two people per company, three open asks
ok(ask("ann", role_id="pg-2", job_desc=LONG)[0] == 200 and count() == 1, "the same role twice: refused")
b = txt(send("/@bob/ask?role=gh-1", sid=cs)); ok('name="cover_letter"' in b, "a second person at the company: fine")
ask("ann", role_id="gh-1"); ok(count() == 2, "another role with the same person: fine")
b = txt(send("/@bob/ask?role=gh-1", sid=cs)); ok("already asked for this role" in b, "the same role through someone else at the company: refused")
ask("bob", job_url="https://jobs.x.test/7", job_title="Ops Lead", found_on="company", job_desc=LONG); ok(count() == 3, "second person at Acme")
store.run("UPDATE requests SET status='referred' WHERE role_id='pg-2'")
b = txt(send("/@cy/ask", sid=cs)); ok("open requests with 2 people at Acme" in b, "a third person at the same company (Acme Inc): refused")
store.run("UPDATE requests SET status='new' WHERE role_id='pg-2'")
b = txt(send("/@dee/ask", sid=cs)); ok("You have 3 open requests" in b, "a fourth open request anywhere: refused")
ok(ask("dee", job_url="https://jobs.z.test/1", job_title="X", found_on="other", job_desc=LONG)[0] == 200 and count() == 3, "sending it is refused too")
store.run("UPDATE requests SET status='referred' WHERE referrer_id=? AND role_id='gh-1'", (r1,))
ok('name="cover_letter"' in txt(send("/@dee/ask", sid=cs)), "an answered request frees a place")
store.run("UPDATE requests SET status='new' WHERE referrer_id=? AND role_id='gh-1'", (r1,))
store.run("UPDATE requests SET created_at=? WHERE referrer_id=? AND role_id='gh-1'", (time.time() - 15 * 86400, r1))
ok('name="cover_letter"' in txt(send("/@dee/ask", sid=cs)), "so does one left unanswered for 14 days")
for i, h in enumerate(("dee", "eve")):
    store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status) VALUES (?,?,?,?,?,'declined')", ([r4, r5][i], cid, time.time(), "S", "s@x.com"))
store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status) VALUES (?,?,?,?,?,'declined')", (r4, cid, time.time(), "S", "s@x.com"))
b = txt(send("/@eve/ask", sid=cs)); ok("You have 2 open requests" in b and "after several were declined" in b, "3 declined in a month: one open request at a time")

# 4. the referrer's weekly limit
store.run("DELETE FROM requests")
store.run("UPDATE users SET ask_limit=2 WHERE id=?", (r5,))
for i in range(2):
    store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status) VALUES (?,?,?,?,?,'new')", (r5, r1, time.time(), "O", "o@x.com"))
store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status,source) VALUES (?,?,?,?,?,'new','linkedin')", (r4, r1, time.time(), "I", "i@x.com"))
b = txt(send("/@eve", sid=cs)); ok("takes 2 new requests a week, and this week is full" in b and "/@eve/ask" not in b, "full week: the page says so, no Ask buttons")
ok("this week is full" in txt(send("/@eve/ask", sid=cs)), "and the form says so")
store.run("UPDATE requests SET created_at=? WHERE referrer_id=?", (time.time() - 8 * 86400, r5))
ok("/@eve/ask" in txt(send("/@eve", sid=cs)), "a week later: open again")
store.run("UPDATE users SET ask_limit=1 WHERE id=?", (r4,)); ok("/@dee/ask" in txt(send("/@dee", sid=cs)), "imported requests don't fill the week")
b = txt(send("/account", sid=r1s)); ok('name="ask_limit"' in b and '<option value="10" selected>' in b, "referrers set it in Account, 10 by default")
send("/profile/ask-limit", dict(csrf=r1c, ask_limit="0"), r1s); ok(store.q("SELECT ask_limit FROM users WHERE id=?", (r1,), one=True)[0] == 0, "no limit")
send("/profile/ask-limit", dict(csrf=r1c, ask_limit="9999"), r1s); ok(store.q("SELECT ask_limit FROM users WHERE id=?", (r1,), one=True)[0] == 10, "odd values: back to 10")
ok('name="ask_limit"' not in txt(send("/account", sid=cs)), "job seekers don't see it")

# 5. nothing to browse
ok(send("/find", sid=cs)[0] == 303 and send("/broadcasts", sid=cs)[0] == 303, "no Find, no list of roles")
ok('href="/find"' not in txt(send("/referrals?tab=sent", sid=cs)), "and no link to them")
