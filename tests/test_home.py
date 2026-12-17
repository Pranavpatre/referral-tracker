exec(open("test_insights.py").read().split("adm, sadm, cadm = user(")[0].replace("8792","8798"))
b=req("/",sid=sref)[1]; ok("Taking referral requests <b>On</b>" in b, "switch on Home for referrers, on")
ok("toggle-form\"" not in req("/",sid=scand)[1], "not for people who only ask")
s,_,h=req("/profile/accepting",sid=sref,data={"csrf":cref,"back":"/"}); ok(s==303 and h["Location"].split("?")[0]=="/", "returns to Home: "+str(h["Location"]))
ok("Taking referral requests <b>Off</b>" in req("/",sid=sref)[1], "Home shows Off")
ok("Not taking new referral requests" in req("/@ref-acme")[1], "public page closed")
for nm, cols in (("none", {}), ("pending", dict(work_email="p@acme.com")), ("ok", dict(work_email="q@acme.com", work_verified=1))):
    i, sid, _ = user(nm+"@gmail.com", gives_referrals=1, profile_done=1, handle="own-"+nm, company="Acme", **cols)
    for path in ("/@own-"+nm, "/@own-"+nm+"/ask", "/", "/account", "/referrals?tab=requests", "/referrals?tab=posts"):
        try: s = req(path, sid=sid)[0]
        except Exception as ex: s = type(ex).__name__
        ok(s == 200, f"owner, work email {nm}: {path} -> {s}")
    ok(req("/@own-"+nm)[0] == 200 and req("/@own-"+nm, sid=scand)[0] == 200, "visitors see it too")

# Home and Requests say the same thing about the same people, whatever was decided about them
i, sid, _ = user("count@acme.com", gives_referrals=1, profile_done=1, handle="count", company="Acme")
for k, (status, state, verdict) in enumerate((("new", "done", "strong"), ("waiting", "done", "possible"), ("referred", "done", "strong"),
                                              ("declined", "done", "possible"), ("new", "done", "no_match"), ("new", "pending", "strong"))):
    store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status,fit_state,verdict,fit_score) VALUES (?,0,?,?,'x@example.test',?,?,?,50)",
              (i, time.time(), f"P{k}", status, state, verdict))
ok("<b>4</b>fit a role" in req("/", sid=sid)[1], "Home counts everyone who fits, decided or not")
ok("6 people asked you. 4 fit a role." in req("/referrals?tab=requests", sid=sid)[1], "Requests shows the same number")
