"""Seeing value before committing: samples, reasons, previews, next steps, completeness that rewards trust."""
exec(open('test_bcast.py').read().split("# 1. delete account")[0].replace("8803", "8841"))
import json as _j
rid, rs, rc = user("ref@acme.example", 1, 1, "ref-person", "Acme")
store.run("UPDATE users SET gives_referrals=1, profile_done=1, title='Engineer', careers_url='https://acme.example/jobs' WHERE id=?", (rid,))
b = txt(send("/referrals?tab=requests", sid=rs))
ok("Sample requests" in b and "Nothing here is a real person" in b and b.count('class="card sample"') == 3 and "disabled" in b, "new referrer: three sample requests, buttons off and explained")
ok("not name, photo or LinkedIn" in b and "You make the final call" in b, "how fit works, above the list")
u = store.q("SELECT * FROM users WHERE id=?", (rid,), one=True)
pct = server.profile_parts(u, "referrer")[0]
ok(pct < 70, f"unverified page with no roles can't read near-complete ({pct}%)")
ok("Signed in as <b>ref@acme.example</b>" in txt(send("/account", sid=rs)), "account shows the signed-in email")
ok(send("/go?link=https://refsort.com/@ref-person")[2]["Location"].endswith("/@ref-person"), "pasted link opens the page")
ok(send("/go?link=nonsense")[2]["Location"].endswith("/referrals?tab=sent"), "a bad link goes back")
# check-email moves on by itself
store.run("INSERT INTO users (email,pw_hash,name,created_at,email_verified,signup_next) VALUES ('new@x.example','', '', ?, 0, '/@ref-person')", (time.time(),))
nid = store.q("SELECT id FROM users WHERE email='new@x.example'", one=True)["id"]; ns = store.new_session(nid)
ok("wait.js" in txt(send("/check-email", sid=ns)) and _j.loads(send("/check-email/status", sid=ns)[1])["next"] == "", "check-email waits")
store.run("UPDATE users SET email_verified=1 WHERE id=?", (nid,))
ok("/profile?next=/%40ref-person" in _j.loads(send("/check-email/status", sid=ns)[1])["next"].replace("%2F", "/"), "and moves on once confirmed, intent kept")
b = txt(send("/profile", sid=ns))
ok("What brings you to RefSort?" not in b and "Create your profile" in b and "Last step" not in b, "intent kept on a later visit: no second choice, no false step count")
ok(b.index('name="resume"') < b.index('name="linkedin_url"') and "Upload your resume first" in b, "resume first, with why")
# ask form preview and the thanks page
cid, cs, cc = user("cand@example.com", 1, 0)
store.run("UPDATE users SET resume_file='c.pdf', resume_name='c.pdf' WHERE id=?", (cid,))
b = txt(send("/@ref-person/ask", sid=cs))
ok("will see</summary>" in b and "You don&#x27;t see the score" in b.replace("'", "&#x27;"), "ask form: what the referrer will see")
ok("send Ref a reminder" in txt(send("/@ref-person/thanks", sid=cs)), "after asking: what happens if there's no answer")
