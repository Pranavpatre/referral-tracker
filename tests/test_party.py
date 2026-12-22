exec(open("test_insights.py").read().split("adm, sadm, cadm = user(")[0].replace("8792","8799"))
"""Making a referral page opens the share pop-up once, with the page link in the text."""
me = {"name": "Nia", "linkedin_url": "https://www.linkedin.com/in/nia-test", "as": "referrer"}
i, sid, c = user("nia@acme.com")
s, b, _ = req("/profile", sid=sid, data=dict(me, csrf=c)); ok(s == 400 and 'id="party"' not in b, "no company yet: no pop-up")
s, _, h = req("/profile", sid=sid, data=dict(me, csrf=c, company="Acme")); ok(s == 303 and h["Location"] == "/referrals?new=1", "page made: on to Requests with the pop-up")
b = req("/referrals?new=1", sid=sid)[1]
slug = store.q("SELECT handle FROM users WHERE id=?", (i,), one=True)[0]
ok('id="party"' in b and "/assets/party.js" in b and "Your link is private" in b and f"the role you want: {B}/@{slug}</textarea>" in b and "Connections only" in b and "Add it to your bio" not in b, "private link: a reply to paste, not a public bio line")
ok("happy to refer people at Acme." in b and f"{B}/@{slug}\n" in b and "linkedin.com/feed/?shareActive=true&amp;text=I%27m%20happy%20to%20refer" in b, "the post is in their voice, with the link, and opens LinkedIn")
ok("happy to refer people at Acme." in req("/dashboard/reply-kit", sid=sid)[1], "the post is also on Ready-made replies")
ok('id="party"' not in req("/referrals", sid=sid)[1], "not on later visits")
store.run("UPDATE users SET who_asks='open' WHERE id=?", (i,)); b = req("/referrals?new=1", sid=sid)[1]
ok('id="party"' in b and "/assets/party.js" in b and f"Share referral requests here - {B[7:]}/@{slug}</textarea>" in b, "the bio line carries their link")
ok('data-share="share-bio" autofocus href="https://www.linkedin.com/in/nia-test"' in b, "and opens their own profile")
s, b, _ = req("/profile", sid=sid, data=dict(me, csrf=c, company="Acme", title="Engineer")); ok(s == 200 and 'id="party"' not in b, "saving again: no pop-up")
ok(req("/assets/party.js")[0] == 200, "script is served")
i, sid, c = user("ola@acme.com")
s, _, h = req("/profile", sid=sid, data=dict(me, csrf=c, company="Acme", next="/broadcasts")); ok(h["Location"] == "/referrals?new=1", "came from another page: still sees it")
# with a careers page, roles load first and Requests is the answer to the same form
import fetch_jobs
fetch_jobs.FETCHERS["greenhouse"] = lambda token: []
i, sid, c = user("pia@acme.com")
s, b, _ = req("/profile", sid=sid, data=dict(me, csrf=c, company="Acme", careers_url="https://boards.greenhouse.io/acme")); ok(s == 200 and 'id="party"' in b, "with a careers page too")
i, sid, c = user("sam@acme.com", gives_referrals=0, profile_done=1)
s, _, h = req("/profile", sid=sid, data=dict(me, csrf=c, company="Acme")); ok(h["Location"] == "/referrals?new=1", "job seeker who adds a page gets it too")
i, sid, c = user("tia@acme.com", gives_referrals=0, profile_done=1)
s, b, _ = req("/profile", sid=sid, data=dict(me, csrf=c, company="Acme", careers_url="https://boards.greenhouse.io/acme")); ok(s == 200 and 'id="party"' in b and "<h1>Requests" in b, "and with a careers page")
s, b, _ = req("/profile", sid=sid, data=dict(me, csrf=c, company="Acme", careers_url="https://boards.greenhouse.io/acme2")); ok(s == 200 and 'id="party"' not in b and "Saved. " in b, "changing the careers page later: no pop-up")
