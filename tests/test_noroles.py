"""When a company has no roles RefSort can show: the referrer hears why and what to do, and job seekers can still ask."""
src = open('test_bcast.py').read().split("# 1. delete account")[0].replace("8803", "8848")
exec(src)
rid, rs, rc = user("ann@zed.example", 1, 1, "ann", "Zed")
cid, cs, cc = user("cam@x.com", 1, 0)
store.run("UPDATE users SET resume_file='r.pdf', resume_name='r.pdf' WHERE id=?", (cid,)); (store.data_dir() / "resumes").mkdir(exist_ok=True); (store.data_dir() / "resumes" / "r.pdf").write_bytes(PDF)
row = lambda: store.q("SELECT * FROM users WHERE id=?", (rid,), one=True)
BOARD = "https://zed.darwinbox.in/ms/candidatev2/main/careers/allJobs"
server.careers.board_in_page = lambda url: None
server.careers.read_page = lambda url: None
listed = []
server.fetch_jobs.FETCHERS["darwinbox"] = lambda token: list(listed)

# 1. their careers page can't be read: look for the board, and ask before using it
store.run("UPDATE users SET careers_url='https://zed.example/careers' WHERE id=?", (rid,))
server.careers.find = lambda company, email="": (BOARD, "darwinbox", 0, "empty")
b = txt(send("/profile/roles", dict(csrf=rc, back="requests"), rs))
ok("Is this Zed's job board?" in b and BOARD in b and "no open roles today" in b and row()["careers_url"].endswith("/careers"), "a board found by name is shown first, not used unasked")
b = txt(send("/profile/roles", dict(csrf=rc, back="requests", use="https://example.com/x"), rs))
ok(row()["careers_url"].endswith("/careers"), "only a job board can be taken that way")
b = txt(send("/profile/roles", dict(csrf=rc, back="requests", use=BOARD), rs))
ok(row()["careers_url"] == BOARD and "Zed&#x27;s job board has no open roles today. We&#x27;ll check it every day" in b, "yes: it is used, and an empty board is said plainly")

# 2. what each side sees
b = txt(send("/referrals", sid=rs)); ok("job board has no open roles today" in b and "Add a role" in b and "Loaded 0" not in b, "Requests: why there are none, and Add a role")
b = txt(send("/@ann", sid=rs)); ok("have to do anything" in b and "Add a role" in b and "· 0" not in b, "own page: the same, with no zero count")
b = txt(send("/@ann", sid=cs)); ok("No roles are listed here right now" in b and "Ask with a job link" in b and "loaded" not in b.split("<main>")[1], "job seeker: no blame, and a way to ask")
ok("open role" not in txt(send("/@ann")).split('id="join"')[0].split('hp-who')[1], "sign-up page: no '0 open roles'")

# 3. a role the referrer adds, with its job post
JD = "Own the payments ledger. " * 20
LI = "https://www.linkedin.com/jobs/view/123"
ok("whole job description" in txt(send("/broadcasts", dict(csrf=rc, title="PM", job_url=LI, description="short"), rs)), "a scrap of a job post is sent back")
ok(send("/broadcasts", dict(csrf=rc, title="Product Manager", job_url=LI, location="Mumbai", description=JD), rs)[0] == 303, "added from LinkedIn")
b = txt(send("/@ann", sid=cs)); ok("Product Manager" in b and "Open roles · 1" in b and "No roles are listed" not in b, "on the page, and counted")
ok("1 open role<" in txt(send("/@ann")), "counted on the sign-up page")
ok("You added 1 role" in txt(send("/referrals", sid=rs)), "Requests: step one done")
import urllib.parse
b = txt(send("/@ann/ask?job=" + urllib.parse.quote(LI, safe=""), sid=cs))
ok("Product Manager" in b and 'name="job_desc"' not in b and 'type="hidden" name="job_url"' in b, "asking: the role is picked, nothing to paste")
s = send("/@ann/ask", dict(csrf=cc, job_url=LI, job_title="Something else", consent="1"), cs, files={})
q = store.q("SELECT * FROM requests WHERE candidate_id=?", (cid,), one=True)
ok(s[0] == 303 and q["job_title"] == "Product Manager" and q["job_desc"].startswith("Own the payments ledger"), "the ask carries the referrer's title and job post")
store.run("UPDATE broadcasts SET description=''")
ok('name="job_desc"' in txt(send("/@ann/ask?job=" + urllib.parse.quote(LI, safe=""), sid=user("dee@x.com", 1, 0)[1])), "added without a job post: the job seeker pastes it")

# 4. the board is checked daily, so roles appear by themselves
old = time.time() - 3 * 86400
store.run("UPDATE users SET roles_fetched_at=?, roles_checked_at=0 WHERE id=?", (old, rid))
ok(server.daily_role_reload() == 0 and not store.roles(rid), "still empty: nothing changes")
listed.append(dict(id="db-1", title="Analyst", team="Data", location="Pune", url=BOARD, description="SQL"))
store.run("UPDATE users SET roles_checked_at=0 WHERE id=?", (rid,))
ok(server.daily_role_reload() == 1 and [r["title"] for r in store.roles(rid)] == ["Analyst"], "a new opening appears without the referrer doing anything")

# 5. nothing found anywhere
store.run("UPDATE users SET careers_url='https://zed.example/careers', roles_fetched_at=NULL WHERE id=?", (rid,)); store.run("DELETE FROM roles"); store.run("DELETE FROM broadcasts")
server.careers.find = lambda company, email="": None
b = txt(send("/profile/roles", dict(csrf=rc, back="requests"), rs)); ok("couldn&#x27;t find Zed&#x27;s job board elsewhere. You don&#x27;t have to do anything" in b and "dd a role yourself<" in b, "nothing found anywhere: says so, and what to do next")
b = txt(send("/referrals", sid=rs)); ok("have to do anything" in b, "and that doing nothing is fine")

# 6. asking for a job that isn't on the page: a link, where it was found, and a job ID or the job post
eid, es, ec = user("eve@x.com", 1, 0); mails = []; server.mailer.send = lambda to, subj, text, *a, **k: mails.append(text)
b = txt(send("/@ann/ask", sid=es)); ok('name="found_on"' in b and 'name="job_id"' in b and "Company careers page" in b and "LinkedIn" in b and "Job board" in b, "the form asks where they found it, and the job ID")
post = {"text": ""}; server.careers.read_post = lambda url: post["text"]
def ask(url, **kw): return send("/@ann/ask", {"csrf": ec, "job_url": url, "job_title": "Growth Lead", "found_on": "linkedin", "consent": "1", **kw}, es, files={"resume": ("r.pdf", PDF)})
last = lambda: store.q("SELECT * FROM requests WHERE candidate_id=? ORDER BY id DESC", (eid,), one=True)
ok("Pick where you found" in txt(ask("https://zed.example/j/a", found_on="nope")) and last() is None, "where they found it is needed")
b = txt(ask("https://zed.example/j/growth", found_on="company")); ok("read that job post. Add its job ID or paste" in b and last() is None and '<option value="company" selected>' in b, "unreadable, with no ID and no post: asks for one, and keeps their answers")
s = ask("https://zed.example/j/growth", found_on="company", job_id="REQ-77"); q = last()
ok(s[0] == 303 and (q["job_id"], q["found_on"], q["job_desc"]) == ("REQ-77", "company", ""), "a job ID is enough")
ok("Growth Lead (job ID REQ-77)" in mails[-1] and "read that job post" in mails[-1], "the referrer's email names the job")
import importlib; server.fitcheck = importlib.reload(server.fitcheck); server.fitcheck.run(q["id"]); q = last()
ok(q["verdict"] == "needs_info", "unread job post: needs info, not a poor fit")
b = txt(send(f"/dashboard/r/{q['id']}", sid=rs)); ok("REQ-77" in b and "Company careers page" in b and "Growth Lead" in b and "read the job post they asked about" in b and "asking about Growth Lead" in b and "<b>–</b>" in b and "unidentified" not in b, "the referrer sees the job, its ID, where it was found, and that it wasn't read")
ok("Growth Lead" in txt(send("/referrals?tab=sent", sid=es)), "the job seeker's list names it too")
store.run("DELETE FROM requests WHERE candidate_id=?", (eid,))
ok(ask("https://www.linkedin.com/jobs/view/4012345678/")[0] == 303 and last()["job_id"] == "4012345678", "LinkedIn: the ID comes from the link")
store.run("DELETE FROM requests WHERE candidate_id=?", (eid,)); post["text"] = "Own growth from idea to launch. " * 12
ok(ask("https://zed.example/j/growth", found_on="company")[0] == 303 and last()["job_desc"].startswith("Own growth"), "a readable link: nothing to paste, and the resume is checked against it")
store.run("DELETE FROM requests WHERE candidate_id=?", (eid,)); store.save_roles(rid, [dict(id="or-26012200", title="Risk Manager", team="", location="", url="https://zed.example/job/26012200", description="Risk. " * 100)])
ok(ask("https://www.linkedin.com/jobs/view/4012345678/", job_id="26012200")[0] == 303 and last()["role_id"] == "or-26012200", "the company's job ID on a LinkedIn post finds the role on the page")

# 7. a job board that won't answer: plain words, never the raw error
import urllib.error
def failing(ex):
    def fetch(token): raise ex
    server.fetch_jobs.FETCHERS["darwinbox"] = fetch
    b = txt(send("/profile/roles", dict(csrf=rc, back="requests"), rs)).split('class="flash error">')[1].split("</p>")[0]
    return b if "have to do anything" in b and "HTTP" not in b and "darwinbox" not in b.lower() and "timed" not in b else "RAW: " + b
store.run("UPDATE users SET careers_url=? WHERE id=?", (BOARD, rid)); before = len(store.roles(rid))
http = lambda c: urllib.error.HTTPError(BOARD, c, "Forbidden", {}, None)
ok("Zed&#x27;s job board doesn&#x27;t let RefSort read its roles" in failing(http(403)), "a board that blocks us: says so, and that nothing is needed")
ok("find a job board at that link" in failing(http(404)), "no board at the link: says to check it")
ok("answer. Try again" in failing(TimeoutError("timed out")) and len(store.roles(rid)) == before, "no answer: try again, and roles already loaded stay")
