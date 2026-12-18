"""Job seekers remind a referrer (twice at most); referrers get at most two emails about each strong fit left waiting."""
src = open('test_bcast.py').read().split("# 1. delete account")[0].replace("8803", "8816")
exec(src)
import json
mails = []
server.mailer.send = lambda to, subj, text, *a, **k: mails.append((to, subj, text))
rid, rs, rc = user("ann@acme.com", 1, 1, "ann", "Acme")
store.run("UPDATE users SET name='Ann Rao' WHERE id=?", (rid,))
cid, cs, cc = user("cam@x.com", 1, 0)
store.run("UPDATE users SET name='Cam Lee' WHERE id=?", (cid,))
store.save_roles(rid, [dict(id="1", title="Backend Engineer", team="Eng", location="Pune", url="https://x.test/1", description="Go. " * 200)])
DAY = 86400
def ask(days_ago, **kw):
    cols = dict(referrer_id=rid, candidate_id=cid, created_at=time.time() - days_ago * DAY, name="Cam Lee", email="cam@x.com",
                role_id="1", status="new", fit_state="done", verdict="strong", fit_score=88,
                fit_json=json.dumps({"role": {"title": "Backend Engineer"}}))
    cols.update(kw)
    return store.run(f"INSERT INTO requests ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", list(cols.values()))
row = lambda i: store.q("SELECT * FROM requests WHERE id = ?", (i,), one=True)
remind = lambda i: send(f"/me/requests/{i}/remind", dict(csrf=cc), cs)
bells = lambda: store.q("SELECT COUNT(*) n FROM notices WHERE user_id = ? AND kind = 'reminded'", (rid,), one=True)["n"]

# 1. reminders
q = ask(1)
b = txt(send("/referrals?tab=sent", sid=cs)); ok("You can remind Ann in 2 days" in b and f"/me/requests/{q}/remind" not in b, "too soon: says when")
ok(remind(q)[2]["Location"].endswith("reminded=early") and row(q)["reminders"] == 0 and not mails, "and sending early does nothing")
store.run("UPDATE requests SET created_at = ? WHERE id = ?", (time.time() - 4 * DAY, q))
b = txt(send("/referrals?tab=sent", sid=cs)); ok("Remind Ann</button>" in b and "2 reminders left" in b, "after 3 days: a Remind button")
s_ = remind(q)
ok(s_[2]["Location"].endswith("reminded=sent") and row(q)["reminders"] == 1 and bells() == 1, "a reminder: counted, and the referrer's bell rings")
ok(len(mails) == 1 and mails[0][0] == "ann@acme.com" and "Cam Lee is waiting" in mails[0][1] and f"/dashboard/r/{q}" in mails[0][2]
   and "Backend Engineer" in mails[0][2], "and they get an email with a link")
ok("Reminder sent." in txt(send("/referrals?tab=sent&reminded=sent", sid=cs)), "the job seeker sees it went")
ok(remind(q)[2]["Location"].endswith("reminded=early") and row(q)["reminders"] == 1, "the next one waits 3 days")
store.run("UPDATE requests SET reminded_at = ? WHERE id = ?", (time.time() - 4 * DAY, q))
remind(q); ok(row(q)["reminders"] == 2 and bells() == 2 and len(mails) == 2, "a second reminder")
store.run("UPDATE requests SET reminded_at = ? WHERE id = ?", (time.time() - 9 * DAY, q))
ok(remind(q)[2]["Location"].endswith("reminded=max") and row(q)["reminders"] == 2 and len(mails) == 2, "no third")
ok("Reminded twice" in txt(send("/referrals?tab=sent", sid=cs)), "and the page says so")
b = txt(send("/referrals", sid=rs)); ok("Cam Lee</b> sent a reminder about their request" in b, "the referrer's bell says who reminded them")
q2 = ask(5, status="declined"); ok(remind(q2)[2]["Location"] == "/referrals?tab=sent" and row(q2)["reminders"] == 0, "nothing to remind once answered")
_, ds, dc = user("dan@x.com", 1, 0)
ok(send(f"/me/requests/{q}/remind", dict(csrf=dc), ds)[0] == 303 and row(q)["reminders"] == 2, "only the asker can remind")
store.run("UPDATE users SET notify_asks = 0 WHERE id = ?", (rid,))
q3 = ask(4); mails.clear(); remind(q3); ok(row(q3)["reminders"] == 1 and bells() == 3 and not mails, "emails off: the bell only")
store.run("UPDATE users SET notify_asks = 1 WHERE id = ?", (rid,))
store.run("DELETE FROM requests")

# 2. strong-fit emails to the referrer
mails.clear()
a = ask(4); b_ = ask(5, name="Bo Kim", fit_score=91); ask(1, name="Too New"); ask(6, name="Only Fair", verdict="possible")
ask(6, name="Decided", status="referred")
ok(server.strong_fit_drip() == 1 and len(mails) == 1, "one email for the referrer")
to, subj, text = mails[0]
ok(to == "ann@acme.com" and subj == "2 strong fits are waiting for your answer" and text.index("Bo Kim") < text.index("Cam Lee"), "strong fits only, best first")
ok(not any(x in text for x in ("Too New", "Only Fair", "Decided")) and f"/dashboard/r/{a}" in text, "not new ones, weaker ones or answered ones")
ok(server.strong_fit_drip() == 0 and len(mails) == 1, "not again within 4 days")
store.run("UPDATE users SET drip_at = ? WHERE id = ?", (time.time() - 5 * DAY, rid))
server.strong_fit_drip(); ok(len(mails) == 2 and "2 strong fits" in mails[1][1], "a second one 4 days later")
store.run("UPDATE users SET drip_at = ? WHERE id = ?", (time.time() - 5 * DAY, rid))
ok(server.strong_fit_drip() == 0 and len(mails) == 2 and row(a)["drips"] == 2, "never a third about the same people")
c = ask(4, name="Cy New")
store.run("UPDATE users SET drip_at = ? WHERE id = ?", (time.time() - 5 * DAY, rid))
server.strong_fit_drip(); ok(len(mails) == 3 and "1 strong fit is waiting" in mails[2][1] and "Cy New" in mails[2][2] and "Cam Lee" not in mails[2][2],
                            "a new strong fit gets its own two")
store.run("UPDATE users SET drip_at = 0, notify_asks = 0 WHERE id = ?", (rid,)); ask(4, name="Di Off")
ok(server.strong_fit_drip() == 0 and len(mails) == 3, "emails off: none")
