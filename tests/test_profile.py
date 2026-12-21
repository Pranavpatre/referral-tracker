src = open("test_photo.py").read().split("# button on account")[0].replace("8799", "8794")
src = src.split('OK="https://media')[0] + 'OK="https://media.licdn.com/dms/a.jpg"; PICS[OK]=pic()\n'
exec(src)
import functions, titles, fitcheck, pathlib
from server import same_name
CV = (pathlib.Path("resumes") / "chrome.pdf").read_bytes(); TICK = "Name confirmed with LinkedIn\" title"
# --- sign-up as a job seeker: no title asked, read from the resume, role picked from the list
sid = signin("l1", "ana@gmail.com", OK); me = lambda: row("ana@gmail.com"); tok = store.session(sid)["csrf"]
b = get("/profile?as=candidate&all=1", f"sid={sid}")[1]
ok('name="title"' not in b and '<select name="seeking"' in b and "<optgroup" in b and 'value="other"' in b, "sign-up: no job title question, a list of roles")
ok('id="complete"' in b and f'{server.profile_parts(me(), "candidate")[0]}% complete' in b and "Next: add your resume" in b, "progress shows while signing up, resume next")
ok(b.index('id="photo"') < b.index('name="name"') and "Change photo" in b, "photo comes first")
F = dict(csrf=tok, name="Lin Kedin", linkedin_url="https://www.linkedin.com/in/ana", years_exp="7", **{"as": "candidate"})
s, b, _ = post("/profile", sid, {**F, "seeking": "other", "seeking_other": ""}, {"resume": ("a.pdf", CV)}); ok(s == 400 and "Type the role you want next" in b, "Other needs a role typed in")
ok("Pick the role you want next" in post("/profile", sid, {**F, "seeking": ""}, {"resume": ("a.pdf", CV)})[1], "a role is required")
s, _, h = post("/profile", sid, {**F, "seeking": "other", "seeking_other": "Glaciologist"}, {"resume": ("a.pdf", CV)})
ok(s == 303 and me()["seeking"] == "Glaciologist" and me()["title"] == "Senior Backend Engineer", f"typed role kept, title read from the resume ({me()['title']!r})")
b = get("/account", f"sid={sid}")[1]; ok('value="Glaciologist"' in b and 'value="other" selected' in b and 'name="title" value="Senior Backend Engineer"' in b, "both can be changed on the account page")
ok("Lin Kedin</h1>" in b and f'{server.profile_parts(me(), "candidate")[0]}% complete' in b and server.profile_parts(me(), "candidate")[0] > 50, "account: name at the top, further along")
post("/profile", sid, {**F, "title": "Senior Backend Engineer", "seeking": "other", "seeking_other": "backend engineer"}); ok(me()["seeking"] == "Backend Engineer", "a typed role that is on the list becomes that one")
ok("<option selected>Backend Engineer" in get("/account", f"sid={sid}")[1], "and is selected next time")
post("/profile", sid, {**F, "title": "Lead Engineer", "seeking": "Backend Engineer"}); post("/profile", sid, {**F, "title": "Lead Engineer", "seeking": "Backend Engineer"}, {"resume": ("b.pdf", CV)})
ok(me()["title"] == "Lead Engineer", "a corrected title survives a new resume")
real = fitcheck.pdf_text; fitcheck.pdf_text = lambda d: "" if d != CV else real(d)
post("/profile", sid, {**F, "title": "Lead Engineer", "seeking": "Backend Engineer"}, {"resume": ("c.pdf", b"%PDF-1.4 scan")}); ok(me()["title"] == "Lead Engineer", "an unreadable resume doesn't blank it")
fitcheck.pdf_text = real
full = {**F, "title": "Lead Engineer", "seeking": "Backend Engineer", "notice_period": "30 days", "brief": "I build ledgers."}
b = post("/profile", sid, full)[1]; ok("100% complete" in b and "data-party" in b, "the save that completes it celebrates")
ok("data-party" not in post("/profile", sid, full)[1] and "data-party" not in get("/account", f"sid={sid}")[1], "only once")
ok("% complete" not in get("/find", f"sid={sid}")[1], "Find stops asking once it's full")
b = post("/profile", sid, {**full, "name": '<b>"x', "brief": ""})[1]; ok('<b>"x' not in b and "write a short intro" in b, "names are escaped; the gap is named")
# --- the tick
post("/profile", sid, full); ok(TICK in get("/account", f"sid={sid}")[1], "LinkedIn sign-in puts a tick on the photo")
post("/profile", sid, {**full, "name": "Famous Person"}); ok(TICK not in get("/account", f"sid={sid}")[1], "another name loses it"); post("/profile", sid, full)
def person(em, name):
    uid = store.run("INSERT INTO users (email,pw_hash,name,created_at,email_verified) VALUES (?,?,?,?,1)", (em, store.hash_pw("password123"), name, time.time())); return store.new_session(uid)
def verify(sid_, sub, name, **kw):
    s, _, h = post("/profile/photo/linkedin", sid_, {"csrf": store.session(sid_)["csrf"], "verify": "1", **kw}); ck = h["Set-Cookie"].split(";")[0]
    st = urllib.parse.parse_qs(urllib.parse.urlparse(h["Location"]).query)["state"][0]; INFO.clear(); INFO.update(sub=sub, email="z@else.com", email_verified=True, name=name, picture=OK)
    return get(f"/auth/linkedin/callback?code=a&state={st}", ck + f"; sid={sid_}")[2]["Location"]
s2 = person("bo@x.com", "Bo Stone"); b = get("/profile?as=referrer&all=1", f"sid={s2}")[1]; ok("Verify with LinkedIn" in b and TICK not in b, "others are offered it")
ok(verify(s2, "l9", "Someone Else").endswith("photo=other-name") and not row("bo@x.com")["li_name"] and not row("bo@x.com")["photo_file"], "a different name is refused")
ok("isn&#x27;t the one on your profile" in get("/profile?as=referrer&all=1&photo=other-name", f"sid={s2}")[1], "and says why")
ok(verify(s2, "l1", "Bo Stone").endswith("photo=taken"), "one LinkedIn account can't verify two people")
ok(verify(s2, "l2", "Bo Q. Stone", **{"as": "candidate"}) == "/profile?as=candidate&photo=verified" and row("bo@x.com")["photo_file"], "the right one verifies and brings the photo")
post("/profile", s2, dict(csrf=store.session(s2)["csrf"], name="Bo Stone", linkedin_url="https://www.linkedin.com/in/bo", company="Acme", **{"as": "referrer"}))
b = get("/@bo", f"sid={sid}")[1]; ok(TICK in b, "tick on their page")
store.run("UPDATE users SET photo_file='' WHERE email='bo@x.com'"); ok(TICK in get("/@bo", f"sid={sid}")[1], "beside the name when there's no photo")
s3 = person("new@x.com", ""); verify(s3, "l3", "New Comer"); ok(row("new@x.com")["name"] == "New Comer" and row("new@x.com")["li_name"], "an empty profile starts from LinkedIn's name")
for a, b_, want in [("José Díaz", "jose diaz", 1), ("Shah Robin", "Robin Shah", 1), ("Robin", "Robin Shah", 0), ("Robin Shah", "Robin Shaw", 0), ("", "", 0), ("प्रिया शाह", "प्रिया शाह", 1), ("Cher", "Cher", 1)]:
    ok(same_name(a, b_) == bool(want), f"names {a!r} / {b_!r}")
ok("name confirmed with LinkedIn" in get("/privacy")[1] and "read your current job title" in get("/privacy")[1], "privacy says so")
# --- deleting the account: possible before sign-up is finished, and with a forgotten password
def gone(em): return row(em) is None
s4 = person("half@x.com", "Half Way"); b = get("/profile?as=candidate&all=1", f"sid={s4}")[1]; ok("Delete my account" in b and 'href="/forgot"' in b, "an unfinished profile can be deleted; forgotten password has a way out")
ok('value="half@x.com"' in get("/forgot", f"sid={s4}")[1] and "half@x.com" not in get("/forgot")[1], "the reset form knows who is signed in")
dele = lambda sid_, **kw: post("/account/delete", sid_, {"csrf": store.session(sid_)["csrf"], **kw})
s, b, _ = dele(s4, password="nope"); ok(s == 400 and "nothing was deleted" in b and "<details open" in b and not gone("half@x.com"), "a wrong password deletes nothing and says so")
dele(s4, password="password123"); ok(gone("half@x.com"), "the right one deletes it")
s5 = person("unconf@x.com", ""); store.run("UPDATE users SET email_verified=0 WHERE email='unconf@x.com'")
ok("Delete my account" in get("/check-email", f"sid={s5}")[1], "offered before the email is confirmed"); s, b, _ = dele(s5, password="nope"); ok(s == 400 and "nothing was deleted" in b and "Check your email" in b, "a wrong password there says so too")
dele(s5, password="password123"); ok(gone("unconf@x.com"), "and it deletes")
s6 = signin("g9", "lionly@x.com", ""); b = get("/profile?as=candidate&all=1", f"sid={s6}")[1]; ok("Type your email to confirm" in b and "Type your password" not in b, "LinkedIn sign-ups type their email, even half way")
dele(s6, confirm_email="lionly@x.com"); ok(gone("lionly@x.com"), "and that deletes it")
# --- roles from the resume, and more than one way of working
s7 = person("cv@x.com", "Cv Person"); t7 = store.session(s7)["csrf"]; b = get("/profile?as=candidate&all=1", f"sid={s7}")[1]
ok(b.index('name="resume"') < b.index('name="seeking"') and "Add your resume above" in b and b.count("<optgroup") > 10, "resume is asked first; every role until then")
import json as _j
s, b, _ = post("/profile/resume/roles", s7, {"csrf": t7}, {"resume": ("a.pdf", CV)}); d = _j.loads(b)
ok(d["title"] == "Senior Backend Engineer" and "Staff Backend Engineer" in d["groups"][0][1] and not any("Nurse" in r or "Sales" in r for g in d["groups"] for r in g[1]), "picking a resume gives roles in that field, with levels")
ok(not row("cv@x.com")["resume_file"] and not row("cv@x.com")["title"], "and keeps nothing")
ok(_j.loads(post("/profile/resume/roles", s7, {"csrf": t7}, {"resume": ("a.pdf", b"MZ")})[1])["groups"] == [] and post("/profile/resume/roles", s7, {"csrf": "no"}, {"resume": ("a.pdf", CV)})[0] == 403, "not a PDF, or no token: nothing")
rq = urllib.request.Request(B + "/profile", urllib.parse.urlencode([("csrf", t7), ("name", "Cv"), ("linkedin_url", "https://www.linkedin.com/in/cv"), ("as", "candidate"), ("work_mode", "remote"), ("work_mode", "hybrid"), ("seek_location", "Pune"), ("seeking", "Staff Backend Engineer")]).encode(), {"Cookie": f"sid={s7}"})
store.run("UPDATE users SET resume_file=(SELECT resume_file FROM users WHERE email='ana@gmail.com'), title='Senior Backend Engineer' WHERE email='cv@x.com'")
try: urllib.request.build_opener(NoRedir).open(rq)
except urllib.error.HTTPError: pass
r7 = row("cv@x.com"); ok(r7["work_mode"] == "remote,hybrid" and r7["seek_location"] == "Pune" and server.seek_where(r7) == "Remote or Hybrid · Pune", "remote and hybrid together")
b = get("/account", f"sid={s7}")[1]; ok(b.count('name="work_mode" value="remote" checked') == 1 and 'value="hybrid" checked' in b and 'value="onsite" checked' not in b and "<option selected>Staff Backend Engineer" in b and "Based on Senior Backend Engineer" in b, "both stay ticked, the role stays picked")
for t_, has, no in (("Growth Marketer", "Senior Growth Manager", "Backend Engineer"), ("Principal Product Manager", "Head of Product", "Associate Product Manager"), ("Staff Nurse", "Senior Nurse", "Sales Manager"), ("Head of Growth", "VP of Growth", "Growth Manager")):
    g = titles.suggest(t_); ok(has in g[0][1] and not any(no in x[1] for x in g), f"roles for {t_}")
ok(titles.suggest("Zookeeper") == [] and titles.suggest("") == [], "no field in the title: no guess")
ok(all(functions.functions_of(n) for r in titles._KNOWN.values() for ns in titles._ladder(r).values() for n in ns), "every suggested role can be matched to open roles")
