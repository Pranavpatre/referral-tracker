exec(open("test_insights.py").read().split("ref, sref, cref = user(")[0].replace("8792","8797"))
adm, sadm, cadm = user("boss@admin.test", profile_done=1)
def signup(email, ua): return req("/signup", data=dict(email=email, password="password123"), ua=ua)
row = lambda em: store.q("SELECT * FROM users WHERE email=?", (em,), one=True)
b = req("/")[1]; ok("hero.mp4" in b and "Example with made-up people" in b and "Strong fit" in b, "example on homepage, labelled as an example")
def land(path, **k):
    """Open a page the way a browser does: a signed-out visitor is sent on to sign-up."""
    s, b, h = req(path, **k); return req(h["Location"], **k) if s == 303 else (s, b, h)
ok("Get paid for it" not in b and "paid by your employer" in b, "bonus wording")
A="Mozilla/5.0 AAA"; C="Mozilla/5.0 CCC"; D="Mozilla/5.0 DDD"
land("/refer?via=LinkedIn%20Post%201", ua=A, ref="https://www.linkedin.com/"); req("/?via=later", ua=A); req("/signup", ua=A); signup("a@x.com", A)
ok((row("a@x.com")["signup_link"], row("a@x.com")["signup_source"]) == ("linkedin-post-1", "linkedin.com"), "first link wins, tidied, with site")
land("/get-referred?utm_campaign=reddit", ua=C); signup("c@x.com", C); ok(row("c@x.com")["signup_link"] == "reddit", "utm_campaign works")
signup("d@x.com", D); ok(row("d@x.com")["signup_link"] == "" , "no link, none recorded")
req("/?via=%3Cscript%3Ealert(1)%3C/script%3E", ua="Mozilla/5.0 EEE")
for ua in (A, "Mozilla/5.0 EEE"): req("/t", ua=ua, raw=json.dumps({"s": "/", "here": 1}).encode())  # they moved the mouse: people, not bots
s, b, _ = req("/admin/insights?days=30&to=/refer&tag=Blind+DM", sid=sadm)
ok(s == 200 and "/refer?via=blind-dm" in b, "link maker"); ok("<td>linkedin-post-1</td><td>1</td><td>1</td>" in b, "report row")
ok("<script>alert" not in b and "script-alert-1-script" in b, "tag is safe"); ok("/?via=x" in req("/admin/insights?to=/&tag=x", sid=sadm)[1], "homepage link")
ok("/evil" not in req("/admin/insights?to=/evil&tag=x", sid=sadm)[1], "only known pages")
ok(req("/admin/insights")[0] in (303, 404), "insights private")
_, sid, _ = user("z@x.com", profile_done=1); r_=req("/admin/insights", sid=sid); ok(r_[0] == 404, "not for other people")
u = row("d@x.com"); r_=req("/admin/insights", sid=store.new_session(u["id"])); ok(r_[0] in (303,404), f"nor unconfirmed ones ({r_[0]})")
ok("link that brought" in req("/privacy")[1], "privacy says so")
