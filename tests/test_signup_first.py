"""Signed-out visitors see the homepage and sign-up, nothing else."""
exec(open("test_insights.py").read().split("ref, sref, cref = user(")[0].replace("8792","8798"))
h = req("/")[1]; nav = h.split("</header>")[0]
ok('href="/signup?next=/dashboard">Make my free referral page' in h and 'href="/signup?next=/get-referred">Get referred' in h, "both homepage buttons open sign-up")
ok("/login" in nav and "/signup" in nav and not any(x in nav for x in ('"/refer"', '"/get-referred"', '"/broadcasts"')), "menu: log in and make a page; no other pages to open")
ref, sref, _ = user("ref@acme.com", profile_done=1, gives_referrals=1, company="Acme", handle="ref-acme", accepting=1, name="Ravi Kumar")
for p_, to in (("/refer", "/signup?next=/dashboard"), ("/get-referred", "/signup?next=/get-referred"), ("/broadcasts", "/"), ("/find", "/"),
               ("/refer?via=Post+1", "/signup?next=/dashboard&via=post-1"), ("/@ref-acme/ask?role=1", "/signup?next=/%40ref-acme/ask%3Frole%3D1")):
    s, _, hd = req(p_); ok(s == 303 and hd["Location"] == to, f"{p_} goes to sign-up ({hd['Location']})")
for p_ in ("/@ref-acme/thanks", "/admin", "/admin/insights", "/me/requests", "/profile/resume", "/profile/careers/suggest", "/gmail/connect", "/referrals", "/account", "/emails", "/profile", "/dashboard/reply-kit", "/messages/1", "/dashboard/r/1"):
    s, _, hd = req(p_); ok(s == 401 or s == 303 and not hd["Location"].startswith("/find"), f"{p_} needs an account ({s} {hd['Location']})")
ok(all(req(p_)[0] == 200 for p_ in ("/privacy", "/terms", "/login", "/signup", "/forgot")), "legal and account pages stay open")
ok("Sign up to refer people" in req("/signup?next=/dashboard")[1] and "Sign up to get referred" in req("/signup?next=/get-referred")[1], "sign-up says which side they picked")
ok("Sign up to ask Ravi for a referral" in req("/signup?next=/%40ref-acme/ask%3Frole%3D1")[1], "sign-up names who they're asking")
b = req("/signup", data=dict(email="bad", password="password123", next="/@ref-acme"))[1]; ok("valid email" in b and "Sign up to ask Ravi" in b, "still named after a mistake")
# each side lands on its own profile form, then where they were going
for nxt, word in (("/dashboard", "referrer"), ("/get-referred", "candidate")):
    em = word + "@x.com"; _, _, hd = req("/signup", data=dict(email=em, password="password123", next=nxt)); sid = hd["Set-Cookie"].split("sid=")[1].split(";")[0]
    store.run("UPDATE users SET email_verified=1 WHERE email=?", (em,))
    loc = req("/profile?next=" + nxt, sid=sid)[2]["Location"]
    ok(loc.startswith(f"/start?as={word}") and f'name="as" value="{word}"' in req(loc, sid=sid)[1], f"{word}: own set-up")
    h = req("/", sid=sid)[1]; ok("/profile?as=referrer" in h and "/signup" not in h, f"{word}: homepage buttons open the profile, not sign-up again")
s, _, hd = req("/get-referred", sid=sref); ok(s == 303 and hd["Location"] == "/referrals?tab=sent", "signed in: the old address opens My requests")
ok(req("/find?q=Acme", sid=sref)[2]["Location"] == "/referrals?tab=sent", "an old search link opens My requests: there's no search")
ok(req("/refer", sid=sref)[0] == 200, "signed in: pages open as before")
# a job seeker's path: profile, then My requests
(store.data_dir() / "resumes").mkdir(exist_ok=True); (store.data_dir() / "resumes" / "p.pdf").write_bytes(b"%PDF")
for em, nxt in (("candidate@x.com", "/get-referred"), ("plain@x.com", "")):
    if nxt == "": req("/signup", data=dict(email=em, password="password123")); store.run("UPDATE users SET email_verified=1 WHERE email=?", (em,))
    store.run("UPDATE users SET resume_file='p.pdf' WHERE email=?", (em,)); sid = store.new_session(store.q("SELECT id FROM users WHERE email=?", (em,), one=True)["id"])
    to = req("/profile", sid=sid, data={"csrf": store.session(sid)["csrf"], "name": "Cara Example", "linkedin_url": "https://www.linkedin.com/in/cara", "seeking": "Engineer", "next": nxt, "as": "candidate"})[2]["Location"]
    if to == "/get-referred": to = req(to, sid=sid)[2]["Location"]
    ok(to == "/referrals?tab=sent", f"after the profile they land on My requests ({em}: {to})")
h = req("/referrals?tab=sent", sid=sid)[1]; ok("Paste a referrer" in h and "no list of referrers to browse" in h and "Ravi Kumar" not in h and "/find" not in h, "new job seeker: told how asking works, nobody listed")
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
n = nav("/start?as=referrer", ns); ok("Log out" in n and "/broadcasts" not in n and "/account" not in n, "still setting up: only Log out in the menu")
f = dict(csrf=store.session(ns)["csrf"], name="Nia Example", linkedin_url="https://www.linkedin.com/in/nia", company="Initech", next="/dashboard"); f["as"] = "referrer"
ok(req("/profile", sid=ns, data=f)[2]["Location"] == "/referrals?new=1", "new referrer lands on Requests")
b = req("/referrals", sid=ns)[1]; ok(all(x in b for x in ("Three steps to your first request", "Initech's open roles", "Share your page link", "already asked you", 'name="export"')), "new referrer: three steps in order")
ok(b.count('id="page-link"') == 1 and "Finish setting up" not in b, "the steps once, not twice")
ok(">Requests</span>" in nav("/referrals", ns) and ">Broadcast role</span>" in nav("/referrals", ns), "menu in plain words")
nid = store.session(ns)["id"]; store.run("UPDATE users SET careers_url='https://example.test/jobs' WHERE id=?", (nid,))
server.careers.find = lambda company, email="": None  # no network
b = req("/profile/roles", sid=ns, data=dict(csrf=store.session(ns)["csrf"], back="requests"))[1]; ok("read roles from that page" in b and "Three steps" in b and "Change my careers page link" in b, "careers page we can't read: says so on Requests, not the account form")
nia = "/@" + store.q("SELECT handle FROM users WHERE id=?", (nid,), one=True)[0]
ok("Ask Nia for a referral<" not in req(nia, sid=ns)[1] and "open roles aren't loaded" in req(nia, sid=ns)[1], "own page: no Ask yourself button, says what to load")
# a job seeker who starts referring moves to that side
req("/referrals?tab=sent", sid=sid); cid = store.session(sid)["id"]
to = req("/profile", sid=sid, data={"csrf": store.session(sid)["csrf"], "name": "Cara Example", "linkedin_url": "https://www.linkedin.com/in/cara", "company": "Hooli", "as": "referrer"})[2]["Location"]; ok(to == "/referrals?new=1" and req("/", sid=sid)[2]["Location"].startswith("/referrals"), "a new referral page opens on Requests")
# one request, from the referrer's side
store.run("INSERT INTO requests (id,referrer_id,candidate_id,created_at,name,email,status,note,fit_state,verdict,fit_score,fit_json) VALUES (99,?,?,?,'Cara','c@x.com','new','my note','done','possible',55,'{\"strengths\":[\"Go\"],\"scores\":{}}')", (ref, store.session(sid)["id"], time.time()))
b = req("/dashboard/r/99", sid=sref)[1]; ok("README" not in b and "What fits" in b and "What doesn't" not in b and "Not a fit" in b, "request: plain words, only columns with something in them, quick answers")
req("/dashboard/r/99/status", sid=sref, data=dict(csrf=store.session(sref)["csrf"], status="declined", note="my note")); x = store.q("SELECT status, note FROM requests WHERE id=99", one=True); ok(x["status"] == "declined" and x["note"] == "my note", "quick answer keeps the private note")
