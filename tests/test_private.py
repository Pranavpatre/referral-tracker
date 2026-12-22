"""Who can ask: new pages get a link nobody can guess and search engines are asked to skip; it can be reset or opened up."""
exec(open("test_insights.py").read().split("ref, sref, cref = user(")[0].replace("8792", "8790"))
import re, urllib.request
u = lambda i: store.q("SELECT * FROM users WHERE id=?", (i,), one=True)
rid, rs, rc = user("nia@x.com")
f = dict(csrf=rc, name="Nia Example", linkedin_url="https://www.linkedin.com/in/nia", company="Initech", next="/dashboard"); f["as"] = "referrer"
req("/profile", sid=rs, data=f); h = u(rid)["handle"]
ok(u(rid)["who_asks"] == "known" and re.fullmatch(r"nia-[a-z2-9]{6}", h), "a new page starts on Only people I know, with a random ending: " + h)
ok(req("/@nia")[0] == 404 and req("/@" + h)[0] == 200, "the name alone doesn't find it, the link does")
b = req("/@" + h)[1]; ok('content="noindex"' in b and "og:title" in b, "search engines are asked to skip it, link previews still work")
store.run("UPDATE users SET work_email='n@initech.com', work_verified=1, company_ok=1 WHERE id=?", (rid,))
ok(h not in req("/sitemap.xml")[1], "not in the sitemap")
b = req("/account", sid=rs)[1]; ok("Who can ask me" in b and "Reset my link" in b, "the choice and the reset are in Account")
ok("Only people I know" in req("/referrals", sid=rs)[1], "Requests says which one is on")
ok(req("/profile/who-asks", sid=rs, data=dict(csrf="no", who="reset"))[0] == 403 and u(rid)["handle"] == h, "needs the form's token")
s, _, hd = req("/profile/who-asks", sid=rs, data=dict(csrf=rc, who="reset")); h2 = u(rid)["handle"]
ok(s == 303 and h2 != h and req("/@" + h)[0] == 404 and req("/@" + h2)[0] == 200, "reset: new link works, old one doesn't")
ok("new private link" in req("/account?link=new", sid=rs)[1], "and says so")
req("/profile", sid=rs, data=f); ok(u(rid)["handle"] == h2, "saving the profile again keeps the link")
req("/profile/who-asks", sid=rs, data=dict(csrf=rc, who="known")); ok(u(rid)["handle"] == h2, "choosing what's already on changes nothing")
store.run("UPDATE users SET work_email='n@initech.com', work_verified=1, company_ok=1 WHERE id=?", (rid,))  # saving above without one cleared it
req("/profile/who-asks", sid=rs, data=dict(csrf=rc, who="open"))
ok(u(rid)["handle"] == h2 and h2 in req("/sitemap.xml")[1] and "noindex" not in req("/@" + h2)[1], "open to anyone: same link, now listed")
req("/profile/who-asks", sid=rs, data=dict(csrf=rc, who="known")); ok(u(rid)["handle"] != h2 and req("/@" + h2)[0] == 404, "going private again replaces a link that was public")
old, _, _ = user("old@x.com", profile_done=1, gives_referrals=1, handle="old-page", company="Acme")
ok(u(old)["who_asks"] == "open" and req("/@old-page")[0] == 200, "pages made before this keep their link")
cid, cs, cc = user("c@x.com", profile_done=1); req("/profile/who-asks", sid=cs, data=dict(csrf=cc, who="reset")); ok(not u(cid)["handle"], "a job seeker has no link to reset")
# the home page video: Safari asks for it in pieces
def part(r):
    q = urllib.request.Request("http://127.0.0.1:8790/assets/hero.mp4", headers={"Range": r})
    try: x = urllib.request.urlopen(q)
    except urllib.error.HTTPError as ex: x = ex
    return x.status, x.headers.get("Content-Range"), len(x.read())
size = len(server.ASSETS["hero.mp4"][0])
ok(part("bytes=0-1") == (206, f"bytes 0-1/{size}", 2) and part("bytes=100-")[2] == size - 100 and part("bytes=-10")[2] == 10 and part(f"bytes={size}-")[0] == 416 and part("junk")[0] == 200, "video ranges")
ok(size < 350_000, f"video is under 350 KB ({size})")
