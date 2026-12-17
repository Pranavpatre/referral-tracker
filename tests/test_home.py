exec(open("test_insights.py").read().split("adm, sadm, cadm = user(")[0].replace("8792","8798"))
"""There is no signed-in Home: each side opens on its own page, with a switch between the two."""
for sid_, to in ((sref, "/referrals?tab=requests"), (scand, "/find")):
    s,_,h=req("/",sid=sid_); ok(s==303 and h["Location"]==to, "opens on "+to)
b=req("/referrals",sid=sref)[1]; ok("Taking referral requests <b>On</b>" in b, "switch on Requests for referrers, on")
ok("toggle-form\"" not in req("/find",sid=scand)[1], "not for people who only ask")
top=lambda p,s: req(p,sid=s)[1].split("<main>")[0].split("</style>")[1]
on=lambda t: re.search(r'class=active[^>]*>([^<]+)<',t).group(1)
import re
t=top("/referrals",sref); ok(on(t)=="Refer people" and "<span>Requests" in t and "My page" in t and "<span>Roles" not in t, "referrer side: its own menu")
t=top("/find",sref); ok(on(t)=="Get referred" and "<span>Roles" in t and "My requests" in t and "My page" not in t, "a referrer can switch to the job seeker side")
ok(on(top("/account",sref))=="Get referred" and req("/",sid=sref)[2]["Location"]=="/find", "shared pages and the logo keep the side they switched to")
top("/referrals",sref); ok(req("/",sid=sref)[2]["Location"].startswith("/referrals"), "and back")
t=top("/find",scand); ok(on(t)=="Get referred" and 'href="/profile?as=referrer">Refer people' in t, "job seeker: the other side offers a referral page")
ok(on(top("/profile?as=referrer",scand))=="Refer people", "and shows as picked while they make it")
s,_,h=req("/profile/accepting",sid=sref,data={"csrf":cref,"back":"/referrals"}); ok(s==303 and h["Location"]=="/referrals", "returns to Requests: "+str(h["Location"]))
ok("Taking referral requests <b>Off</b>" in req("/referrals",sid=sref)[1], "shows Off")
ok("Not taking new referral requests" in req("/@ref-acme")[1], "public page closed")
for nm, cols in (("none", {}), ("pending", dict(work_email="p@acme.com")), ("ok", dict(work_email="q@acme.com", work_verified=1))):
    i, sid, _ = user(nm+"@gmail.com", gives_referrals=1, profile_done=1, handle="own-"+nm, company="Acme", **cols)
    for path in ("/@own-"+nm, "/@own-"+nm+"/ask", "/find", "/account", "/referrals?tab=requests", "/referrals?tab=posts"):
        try: s = req(path, sid=sid)[0]
        except Exception as ex: s = type(ex).__name__
        ok(s == 200, f"owner, work email {nm}: {path} -> {s}")
    ok(req("/@own-"+nm)[0] == 200 and req("/@own-"+nm, sid=scand)[0] == 200, "visitors see it too")

# the count covers everyone, whatever was decided about them
i, sid, _ = user("count@acme.com", gives_referrals=1, profile_done=1, handle="count", company="Acme")
for k, (status, state, verdict) in enumerate((("new", "done", "strong"), ("waiting", "done", "possible"), ("referred", "done", "strong"),
                                              ("declined", "done", "possible"), ("new", "done", "no_match"), ("new", "pending", "strong"))):
    store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status,fit_state,verdict,fit_score) VALUES (?,0,?,?,'x@example.test',?,?,?,50)",
              (i, time.time(), f"P{k}", status, state, verdict))
ok("6 people asked you. 4 fit a role." in req("/referrals?tab=requests", sid=sid)[1], "counts everyone who fits, decided or not")
