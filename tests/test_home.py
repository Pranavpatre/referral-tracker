exec(open("test_insights.py").read().split("adm, sadm, cadm = user(")[0].replace("8792","8798"))
"""There is no signed-in Home: each side opens on its own page, and Account switches between the two."""
for sid_, to in ((sref, "/referrals?tab=requests"), (scand, "/referrals?tab=sent")):
    s,_,h=req("/",sid=sid_); ok(s==303 and h["Location"]==to, "opens on "+to)
b=req("/referrals",sid=sref)[1]; ok("Taking referral requests <b>On</b>" in b, "switch on Requests for referrers, on")
ok("toggle-form\"" not in req("/referrals?tab=sent",sid=scand)[1], "not for people who only ask")
top=lambda p,s: req(p,sid=s)[1].split("<main>")[0].split("</style>")[1]
import re
t=top("/referrals",sref); ok("<span>Requests" in t and "Broadcast role" in t and "<span>Roles" not in t and "Get referred" not in t, "referrer side: its own menu, no switch on the page")
t=top("/referrals?tab=sent",scand); ok("<span>My requests" in t and "Find" not in t and "Refer people" not in t, "job seeker side: its own menu, no switch on the page")
b=req("/account",sid=sref)[1]; ok("<h2>Refer people</h2>" in b and 'href="/profile?as=candidate">Switch to Get referred' in b, "the switch is in Account")
b=req("/profile?as=candidate",sid=sref)[1]; ok("<h1" in b and 'href="/profile?as=referrer">Switch to Refer people' in b and "<span>My requests" in b and "Broadcast role" not in b.split("<main>")[0] and "Taking referral requests" not in b, "switching stays on Account and changes the menu")
ok("<span>My requests" in top("/account",sref) and req("/",sid=sref)[2]["Location"]=="/referrals?tab=sent" and "<h2>Get referred</h2>" in req("/account",sid=sref)[1], "and it sticks")
req("/profile?as=referrer",sid=sref); ok(req("/",sid=sref)[2]["Location"].startswith("/referrals"), "and back")
b=req("/profile?as=referrer",sid=scand)[1]; ok("Set up my page" in b and "Back to Get referred" in b and 'name="company"' in b, "no page yet: the switch opens the form that makes one")
ok("<span>My requests" in top("/account",scand) and req("/",sid=scand)[2]["Location"]=="/referrals?tab=sent", "and leaving it half way changes nothing")
html=lambda s: re.search("<html[^>]*>",req("/account",sid=s)[1]).group(0)
for t_, want in (("dark",'data-theme="dark"'),("auto",'data-theme="auto"'),('x" onload="',""),("light","")):
    req("/profile/theme",sid=sref,data={"csrf":cref,"theme":t_}); ok((want in html(sref)) if want else "data-theme" not in html(sref), "look: "+t_)
ok(req("/profile/theme",sid=sref,data={"csrf":"no","theme":"dark"})[0]==403, "look needs the token")
s,_,h=req("/profile/accepting",sid=sref,data={"csrf":cref,"back":"/referrals"}); ok(s==303 and h["Location"]=="/referrals?taking=off", "returns to Requests, saying it paused: "+str(h["Location"]))
ok("Taking referral requests <b>Off</b>" in req("/referrals",sid=sref)[1], "shows Off")
ok("Not taking new referral requests" in req("/@ref-acme")[1], "public page closed")
for nm, cols in (("none", {}), ("pending", dict(work_email="p@acme.com")), ("ok", dict(work_email="q@acme.com", work_verified=1))):
    i, sid, _ = user(nm+"@gmail.com", gives_referrals=1, profile_done=1, handle="own-"+nm, company="Acme", **cols)
    for path in ("/@own-"+nm, "/@own-"+nm+"/ask", "/referrals?tab=sent", "/account", "/referrals?tab=requests", "/referrals?tab=posts"):
        try: s = req(path, sid=sid)[0]
        except Exception as ex: s = type(ex).__name__
        ok(s == 200, f"owner, work email {nm}: {path} -> {s}")
    ok(req("/@own-"+nm)[0] == 200 and req("/@own-"+nm, sid=scand)[0] == 200, "visitors see it too")

# the count covers everyone, whatever was decided about them
i, sid, _ = user("count@acme.com", gives_referrals=1, profile_done=1, handle="count", company="Acme")
for k, (status, state, verdict) in enumerate((("new", "done", "strong"), ("waiting", "done", "possible"), ("referred", "done", "strong"),
                                              ("declined", "done", "possible"), ("new", "done", "no_match"), ("new", "pending", "strong"))):
    store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status,fit_state,verdict,fit_score) VALUES (?,0,?,?,?,?,?,?,50)",
              (i, time.time(), f"P{k}", f"p{k}@example.test", status, state, verdict))
ok("6 people asked you. 4 fit a role." in req("/referrals?tab=requests", sid=sid)[1], "counts everyone who fits, decided or not")
