"""Asks from a referrer's page close when their role leaves the careers page, or after a month with no answer."""
src = open('test_bcast.py').read().split("# 1. delete account")[0].replace("8803", "8817")
exec(src)
mails = []
server.mailer.send = lambda to, subj, text, *a, **k: mails.append((to, subj, text))
rid, rs, rc = user("ann@acme.com", 1, 1, "ann", "Acme")
store.run("UPDATE users SET name='Ann Rao' WHERE id=?", (rid,))
cid, cs, cc = user("cam@x.com", 1, 0)
store.run("UPDATE users SET name='Cam Lee' WHERE id=?", (cid,))
R1 = dict(id="1", title="Backend Engineer", team="Eng", location="Pune", url="https://x.test/1", description="Go")
R2 = dict(id="2", title="Data Analyst", team="Data", location="Pune", url="https://x.test/2", description="SQL")
store.save_roles(rid, [R1, R2])
DAY = 86400
def ask(days_ago=1, **kw):
    cols = dict(referrer_id=rid, candidate_id=cid, created_at=time.time() - days_ago * DAY, name="Cam Lee", email="cam@x.com",
                role_id="1", status="new", fit_state="done")
    cols.update(kw)
    return store.run(f"INSERT INTO requests ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", list(cols.values()))
row = lambda i: store.q("SELECT * FROM requests WHERE id = ?", (i,), one=True)
def reload(jobs):  # what the careers-page reload does
    before = {r["id"]: r["title"] for r in store.roles(rid)}
    store.save_roles(rid, jobs)
    return server.expire_requests(rid, titles=before) if jobs else 0

# 1. role gone from the careers page
a = ask(role_id="1"); b = ask(role_id="2"); c = ask(role_id="1", status="referred"); d = ask(role_id="", job_url="https://x.test/9")
imp = ask(role_id="1", source="linkedin", candidate_id=0)
ok(reload([R2]) == 1, "one ask closes when its role is gone")
ok(row(a)["status"] == "expired" and row(a)["expired_why"] == "role" and row(a)["role_title"] == "Backend Engineer", "closed, with why and the role's title")
ok(row(b)["status"] == "new" and row(c)["status"] == "referred" and row(d)["status"] == "new", "other roles, answered asks and job-link asks stay")
ok(row(imp)["status"] == "new", "imported asks are left alone")
ok(reload([]) == 0 and row(b)["status"] == "new", "an empty load closes nothing")
store.save_roles(rid, [R2])
server.send_status_emails(now=time.time() + 700)
m = [x for x in mails if "has closed" in x[1]]
ok(len(m) == 1 and m[0][0] == "cam@x.com" and "Backend Engineer at Acme is no longer on their careers page" in m[0][2] and "/@ann" in m[0][2],
   "the job seeker gets an email naming the role and a link to the page")
t = txt(send("/referrals?tab=sent", sid=cs))
ok("Expired" in t and "no longer on their careers page" in t and "Backend Engineer" in t, "their list shows it expired, and why")
ok("no longer has that role open" in t, "their bell says so")
t = txt(send("/referrals?stage=expired", sid=rs))
ok("Cam Lee" in t, "the referrer finds it under Expired")
ok("its role is no longer on your careers page" in txt(send(f"/dashboard/r/{a}", sid=rs)), "their request page says why it closed")

# 2. a month with no answer
mails.clear()
old = ask(31, role_id="2"); waiting = ask(40, role_id="2", status="waiting"); fresh = ask(29, role_id="2"); done = ask(45, role_id="2", status="declined")
oldimp = ask(90, role_id="2", source="linkedin", candidate_id=0)
n = server.expire_requests()
ok(row(old)["status"] == "expired" and row(old)["expired_why"] == "age" and row(waiting)["status"] == "expired", "open asks over 30 days close")
ok(row(fresh)["status"] == "new" and row(done)["status"] == "declined" and row(oldimp)["status"] == "new", "newer, answered and imported asks stay")
ok(row(old)["role_title"] == "Data Analyst", "the role's title is kept")
server.send_status_emails(now=time.time() + 700)
ok(any("didn't answer your request for Data Analyst at Acme within a month" in x[2] for x in mails), "the job seeker hears why")
ok(server.expire_requests() == 0, "each closes once")
ok("No answer within a month" in txt(send("/referrals?tab=sent", sid=cs)), "their list says why")

# 3. daily reload from the job board
store.run("UPDATE requests SET status = 'new', expired_why = '' WHERE id = ?", (b,))
store.run("UPDATE users SET careers_url = 'https://boards.greenhouse.io/acme', roles_fetched_at = ?, roles_checked_at = 0 WHERE id = ?",
          (time.time() - 2 * DAY, rid))
calls = []
board = {"jobs": [R1]}  # Data Analyst (role 2) has closed on the board
def fake(token):
    calls.append(token)
    if board.get("boom"):
        raise RuntimeError("board down")
    return board["jobs"]
server.fetch_jobs.FETCHERS["greenhouse"] = fake
ok(server.daily_role_reload() == 1 and calls == ["acme"], "a referrer not reloaded for a day is re-read from their board")
ok(row(b)["status"] == "expired" and row(b)["expired_why"] == "role" and row(b)["role_title"] == "Data Analyst", "and asks for a closed role close")
ok({r["id"] for r in store.roles(rid)} == {"1"}, "their roles are the board's now")
ok(server.daily_role_reload() == 0 and len(calls) == 1, "not again the same day")
e2 = ask(role_id="1")
store.run("UPDATE users SET roles_fetched_at = ?, roles_checked_at = ? WHERE id = ?", (time.time() - 2 * DAY, time.time() - 2 * DAY, rid))
board["jobs"] = []
ok(server.daily_role_reload() == 0 and len(calls) == 2 and row(e2)["status"] == "new" and store.roles(rid), "an empty read changes nothing")
store.run("UPDATE users SET roles_checked_at = ? WHERE id = ?", (time.time() - 2 * DAY, rid))
board["boom"] = True
ok(server.daily_role_reload() == 0 and row(e2)["status"] == "new" and store.roles(rid), "a failed read changes nothing")
ok(server.daily_role_reload() == 0 and len(calls) == 3, "and isn't retried every minute")
store.run("UPDATE users SET careers_url = 'https://acme.example/careers', roles_checked_at = 0 WHERE id = ?", (rid,))
server.careers.board_in_page = lambda url: None
ok(server.daily_role_reload() == 0 and len(calls) == 3, "a careers page with no board isn't read (that costs credits)")
