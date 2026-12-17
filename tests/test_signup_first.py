"""Signed-out visitors see the homepage and sign-up, nothing else."""
exec(open("test_insights.py").read().split("ref, sref, cref = user(")[0].replace("8792","8798"))
h = req("/")[1]; nav = h.split("</header>")[0]
ok('class="side refer" href="/signup?next=/dashboard"' in h and 'class="side seek" href="/signup?next=/get-referred"' in h, "both homepage buttons open sign-up")
ok("/login" in nav and "/signup" in nav and not any(x in nav for x in ('"/refer"', '"/get-referred"', '"/broadcasts"')), "menu: log in and sign up only")
ref, sref, _ = user("ref@acme.com", profile_done=1, gives_referrals=1, company="Acme", handle="ref-acme", accepting=1, name="Ravi Kumar")
for p_, to in (("/refer", "/signup?next=/dashboard"), ("/get-referred", "/signup?next=/get-referred"), ("/broadcasts", "/signup?next=/broadcasts"),
               ("/refer?via=Post+1", "/signup?next=/dashboard&via=post-1"), ("/@ref-acme/ask?role=1", "/signup?next=/%40ref-acme/ask%3Frole%3D1")):
    s, _, hd = req(p_); ok(s == 303 and hd["Location"] == to, f"{p_} goes to sign-up ({hd['Location']})")
for p_ in ("/find", "/find?type=people", "/@ref-acme/thanks", "/admin", "/admin/insights", "/me/requests", "/profile/resume", "/profile/careers/suggest", "/gmail/connect", "/referrals", "/account", "/emails", "/profile", "/dashboard/reply-kit", "/messages/1", "/dashboard/r/1"):
    s, _, hd = req(p_); ok(s == 401 or s == 303 and not hd["Location"].startswith("/find"), f"{p_} needs an account ({s} {hd['Location']})")
ok(all(req(p_)[0] == 200 for p_ in ("/privacy", "/terms", "/login", "/signup", "/forgot")), "legal and account pages stay open")
ok("Sign up to refer people" in req("/signup?next=/dashboard")[1] and "Sign up to get referred" in req("/signup?next=/get-referred")[1], "sign-up says which side they picked")
ok("Sign up to ask Ravi for a referral" in req("/signup?next=/%40ref-acme/ask%3Frole%3D1")[1], "sign-up names who they're asking")
b = req("/signup", data=dict(email="bad", password="password123", next="/@ref-acme"))[1]; ok("valid email" in b and "Sign up to ask Ravi" in b, "still named after a mistake")
# each side lands on its own profile form, then where they were going
for nxt, word in (("/dashboard", "referrer"), ("/get-referred", "candidate")):
    em = word + "@x.com"; _, _, hd = req("/signup", data=dict(email=em, password="password123", next=nxt)); sid = hd["Set-Cookie"].split("sid=")[1].split(";")[0]
    store.run("UPDATE users SET email_verified=1 WHERE email=?", (em,))
    ok(f'name="as" value="{word}"' in req("/profile?next=" + nxt, sid=sid)[1], f"{word}: own profile form")
    h = req("/", sid=sid)[1]; ok("/profile?as=referrer" in h and "/signup" not in h, f"{word}: homepage buttons open the profile, not sign-up again")
s, _, hd = req("/get-referred", sid=sref); ok(s == 303 and hd["Location"] == "/find", "signed in: the old address opens Find")
ok(req("/get-referred?q=Acme", sid=sref)[2]["Location"] == "/find?q=Acme", "an old search link still searches")
ok(req("/refer", sid=sref)[0] == 200 and req("/broadcasts", sid=sref)[0] == 200, "signed in: pages open as before")
# a job seeker's path: profile, then Find
(store.data_dir() / "resumes").mkdir(exist_ok=True); (store.data_dir() / "resumes" / "p.pdf").write_bytes(b"%PDF")
for em, nxt in (("candidate@x.com", "/get-referred"), ("plain@x.com", "")):
    if nxt == "": req("/signup", data=dict(email=em, password="password123")); store.run("UPDATE users SET email_verified=1 WHERE email=?", (em,))
    store.run("UPDATE users SET resume_file='p.pdf' WHERE email=?", (em,)); sid = store.new_session(store.q("SELECT id FROM users WHERE email=?", (em,), one=True)["id"])
    to = req("/profile", sid=sid, data={"csrf": store.session(sid)["csrf"], "name": "Cara Example", "linkedin_url": "https://www.linkedin.com/in/cara", "seeking": "Engineer", "next": nxt, "as": "candidate"})[2]["Location"]
    if to == "/get-referred": to = req(to, sid=sid)[2]["Location"]
    ok(to == "/find", f"after the profile they land on Find ({em}: {to})")
h = req("/find", sid=sid)[1]; ok("<h1>Find a referrer</h1>" in h and "Your requests" not in h and h.count('action="/find"') == 1 and "Make my referral page" in h, "new job seeker: one search, no empty list of requests")
h = req("/find", sid=sid)[1]; ok('class=active>All</a>' in h and "Ravi Kumar" in h, "Find opens on All, not People")
store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status) VALUES (?,?,?,'Cara','c@x.com','new')", (ref, store.session(sid)["id"], time.time()))
h = req("/find", sid=sid)[1]; ok("<h2>Your requests</h2>" in h and "See all 1" in h and "Ravi Kumar" in h, "once they've asked: where each ask stands")
b = req("/broadcasts", sid=sid)[1]; ok("post a role" not in (b + req("/broadcasts", sid=sref)[1]).lower(), "posting a role is on the refer side only")
# contact
import server; server.CONTACT = "hello@example.test"
sent = []; mailer.send_now = lambda *a, **k: sent.append((a, k)) or True
s, b, _ = req("/contact"); ok(s == 200 and "<textarea" in b and "mail.google.com" not in b and "mailto:" not in b and "hello@example.test" not in b, "contact is a form, signed out too")
M = dict(email="v@x.com", message="Hello there,\nit broke.")
s, b, _ = req("/contact", data=M); ok(s == 200 and "Message sent" in b and sent[0][0][0] == "hello@example.test" and "it broke." in sent[0][0][2] and sent[0][1]["reply_to"] == "v@x.com", "it sends from the site, with their address to reply to")
for bad in ({"email": "v@x.com\nBcc: a@b.c"}, {"email": "nope"}, {"message": ""}):
    s, b, _ = req("/contact", data={**M, **bad}); ok(s == 400 and len(sent) == 1, f"refused: {bad}")
req("/contact", data={**M, "website": "spam"}); ok(len(sent) == 1, "a filled hidden box sends nothing")
ok(req("/contact", sid=sid, data=M)[0] == 403 and len(sent) == 1, "signed in: needs the form's token")
mailer.send_now = lambda *a, **k: False; s, b, _ = req("/contact", data={**M, "message": "Keep <this>"}); ok(s == 400 and "didn&#x27;t send" in b and "Keep &lt;this&gt;" in b, "a failure says so and keeps the text")
server._hits.clear(); mailer.send_now = lambda *a, **k: True; ok([req("/contact", data=M)[0] for _ in range(6)] == [200] * 5 + [400], "five an hour")
ok("<footer>" in req("/")[1] and not any("<footer>" in req(p_, sid=x)[1] for p_, x in (("/login", None), ("/signup", None), ("/privacy", None), ("/contact", None), ("/@ref-acme", None), ("/find", sid), ("/account", sid), ("/referrals", sref))), "the footer is on the homepage only")
server.CONTACT = ""; ok(req("/contact")[0] == 404, "no address set, no contact page")
# first-time screens: no menu before the profile is done, plain next steps after it
req("/signup", data=dict(email="new@x.com", password="password123", next="/dashboard")); store.run("UPDATE users SET email_verified=1 WHERE email='new@x.com'")
ns = store.new_session(store.q("SELECT id FROM users WHERE email='new@x.com'", one=True)["id"]); nav = lambda p_, sid: req(p_, sid=sid)[1].split("</header>")[0]
n = nav("/profile?next=/dashboard", ns); ok("Log out" in n and "/broadcasts" not in n and "/account" not in n, "still setting up: only Log out in the menu")
f = dict(csrf=store.session(ns)["csrf"], name="Nia Example", linkedin_url="https://www.linkedin.com/in/nia", company="Initech", next="/dashboard"); f["as"] = "referrer"
ok(req("/profile", sid=ns, data=f)[2]["Location"] == "/referrals?new=1", "new referrer lands on Requests")
b = req("/referrals", sid=ns)[1]; ok(all(x in b for x in ("Three steps to your first request", "Initech's open roles", "Share your page link", "already asked you", 'name="export"')), "new referrer: three steps in order")
ok(b.count('id="page-link"') == 1 and "Finish setting up" not in b, "the steps once, not twice")
ok(">Requests</span>" in nav("/referrals", ns) and ">Broadcast role</span>" in nav("/referrals", ns), "menu in plain words")
nid = store.session(ns)["id"]; store.run("UPDATE users SET careers_url='https://example.test/jobs' WHERE id=?", (nid,))
b = req("/profile/roles", sid=ns, data=dict(csrf=store.session(ns)["csrf"], back="requests"))[1]; ok("read roles from that careers page" in b and "Three steps" in b and "Change my careers page link" in b, "careers page we can't read: says so on Requests, not the account form")
ok("Ask Nia for a referral<" not in req("/@nia", sid=ns)[1] and "open roles aren't here yet" in req("/@nia", sid=ns)[1], "own page: no Ask yourself button, says what to load")
# finding someone by a role at their company, and Find suggesting them
store.save_roles(ref, [dict(id="1", title="Backend Engineer", team="Eng", location="Pune", url="https://x.test/1", description=""), dict(id="2", title="Accountant", team="Finance", location="Pune", url="https://x.test/2", description="")])
b = req("/find?q=backend", sid=sid)[1]; ok("Ravi Kumar" in b and "1 matching role<" in b and "Roles you can ask about" not in b, "searching a role finds people at companies hiring for it")
b = req("/find?q=zzz", sid=sid)[1]; ok("No one for “zzz” yet" in b and "No one at" not in b, "nothing found: says so once")
store.run("DELETE FROM requests"); b = req("/find", sid=sid)[1].split("People who can refer you")[0]; ok("Hiring in your field" in b and "Ravi Kumar" in b and "1 open role<" in b and "Nia" not in b, "Find suggests people at companies hiring for their kind of job")
# a job seeker who starts referring moves to that side
req("/find", sid=sid); cid = store.session(sid)["id"]
to = req("/profile", sid=sid, data={"csrf": store.session(sid)["csrf"], "name": "Cara Example", "linkedin_url": "https://www.linkedin.com/in/cara", "company": "Hooli", "as": "referrer"})[2]["Location"]; ok(to == "/referrals?new=1" and req("/", sid=sid)[2]["Location"].startswith("/referrals"), "a new referral page opens on Requests")
# one request, from the referrer's side
store.run("INSERT INTO requests (id,referrer_id,candidate_id,created_at,name,email,status,note,fit_state,verdict,fit_score,fit_json) VALUES (99,?,?,?,'Cara','c@x.com','new','my note','done','possible',55,'{\"strengths\":[\"Go\"],\"scores\":{}}')", (ref, store.session(sid)["id"], time.time()))
b = req("/dashboard/r/99", sid=sref)[1]; ok("README" not in b and "What fits" in b and "What doesn't" not in b and "Not a fit" in b, "request: plain words, only columns with something in them, quick answers")
req("/dashboard/r/99/status", sid=sref, data=dict(csrf=store.session(sref)["csrf"], status="declined", note="my note")); x = store.q("SELECT status, note FROM requests WHERE id=99", one=True); ok(x["status"] == "declined" and x["note"] == "my note", "quick answer keeps the private note")
