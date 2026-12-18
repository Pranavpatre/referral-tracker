"""LinkedIn and Gmail asks that name a kind of role ("a growth role"): one open role fits and it's taken; several fit and the referrer asks which."""
src = open('test_bcast.py').read().split("# 1. delete account")[0].replace("8803", "8814")
a, b = src.split("fitcheck.run = lambda rid: None", 1)
exec(a + "real_run = fitcheck.run\n" + b)
import json
fitcheck.run = real_run
fitcheck._claude_available = lambda: False
rid, rs, rc = user("r@acme.com", 1, 1, "ref-acme", "Acme")
R = lambda i, t, team="", loc="Pune": dict(id=i, title=t, team=team, location=loc, url=f"https://x.test/{i}", description="Owns things. " * 50)
store.save_roles(rid, [R("1", "Growth Marketing Manager", "Marketing"), R("2", "Growth Product Manager", "Product"),
                       R("3", "Senior Backend Engineer, Payments", "Engineering"), R("4", "Product Designer", "Design"),
                       R("5", "Data Analyst", "Analytics", "Remote")])
n = [0]
def imp(text, subject="", job_url="", source="linkedin"):
    n[0] += 1
    i = store.run("INSERT INTO requests (referrer_id, candidate_id, created_at, name, email, cover_letter, subject, job_url, source, external_id) "
                  "VALUES (?, 0, ?, ?, '', ?, ?, ?, ?, ?)", (rid, time.time(), "Sam Asker", text, subject, job_url, source, f"c{n[0]}"))
    fitcheck.run(i)
    return store.q("SELECT * FROM requests WHERE id = ?", (i,), one=True)

# what counts as naming a role
for t, want in (("Hi, is there a growth role in your company?", "growth"), ("Could you refer me for the Senior Backend Engineer position?", "backend engineer"),
                ("Looking for an opening as a product designer at Acme.", "product designer"), ("Applying for the PM role", "product manager"),
                ("any SDE-2 openings?", "software engineer"), ("Can you refer me to the job? Thanks", ""), ("Hope you're well, any openings?", "")):
    ok(fitcheck.role_mentions(t)[1] == want, f"reads “{t}” as “{want}” (got “{fitcheck.role_mentions(t)[1]}”)")

# one role fits: taken as theirs
q = imp("Hello! I'd love a referral for the data analyst role at Acme.")
fit = json.loads(q["fit_json"])
ok(q["role_id"] == "5" and fit["role"]["id"] == "5" and "only open role that fits" in fit["role_note"], "one fit: that's the role, and it says why")
b = txt(send(f"/dashboard/r/{q['id']}", sid=rs)); ok("Chosen from “data analyst” in their message" in b and "Which role?" not in b, "the page says it was chosen from their words")
b = txt(send(f"/dashboard/r/{q['id']}?change=1", sid=rs)); ok("Which role?" in b and b.count('name="role_id"') == 5, "and can be changed to any open role")

# several fit: the referrer asks which
q = imp("Hi Ravi, is there a growth role in your company? Would love a referral.")
fit = json.loads(q["fit_json"])
ok(q["role_id"] == "" and json.loads(q["role_options"]) == ["1", "2"] and "2 open roles fit “growth”" in fit["role_note"] and "a “growth” role" in fit["summary"], "two fit: no guess, both kept")
ok(any("which of the 2 “growth” roles" in m for m in fit["missing_info"]), "it says what's missing")
b = txt(send(f"/dashboard/r/{q['id']}", sid=rs))
ok("Which role?" in b and b.count('name="role_id"') == 2 and "Growth Marketing Manager" in b and "Growth Product Manager" in b, "the page lists the two")
ok("Which one should I refer you for?" in b and "There are a few growth roles open at Acme" in b and 'data-copy="which-' in b, "with a reply to copy")
s_ = send(f"/dashboard/r/{q['id']}/role", dict(csrf=rc, role_id="2"), rs)
for _ in range(50):
    x = store.q("SELECT * FROM requests WHERE id = ?", (q["id"],), one=True)
    if x["fit_state"] == "done":
        break
    time.sleep(0.1)
ok(s_[0] == 303 and x["role_id"] == "2" and json.loads(x["fit_json"])["role"]["id"] == "2", "picking one checks them for it")
b = txt(send(f"/dashboard/r/{q['id']}", sid=rs)); ok("you chose this role" in b and "Which role?" not in b, "then the card folds to one line")
send(f"/dashboard/r/{q['id']}/role", dict(csrf=rc, role_id="nope"), rs)
ok(store.q("SELECT role_id FROM requests WHERE id = ?", (q["id"],), one=True)[0] == "2", "only their own open roles can be picked")

# the subject line counts; a link or a RefSort ask is left alone
ok(imp("Hi there", subject="Referral for Product Designer role")["role_id"] == "4", "the subject line is read too")
ok(imp("Refer me for the data analyst role", job_url="https://x.test/3")["role_id"] == "", "a job link wins over the words")
ok(imp("Refer me for the data analyst role", source="gmail")["role_id"] == "5", "Gmail asks too")
q = imp("Any openings? I'd love a referral.")
ok(q["role_id"] == "" and q["role_options"] == "[]" and "Which role?" not in txt(send(f"/dashboard/r/{q['id']}", sid=rs)), "no role named: nothing guessed")
q = imp("Refer me for the chef role please")
ok(q["role_id"] == "" and q["role_said"] == "chef" and q["role_options"] == "[]", "a role that isn't open: nothing guessed")

# asks imported before this: guessed once on start
i = store.run("INSERT INTO requests (referrer_id, candidate_id, created_at, name, email, cover_letter, source, external_id) "
              "VALUES (?, 0, ?, 'Old Asker', '', 'Hi, any data analyst role open?', 'linkedin', 'old1')", (rid, time.time()))
fitcheck.refresh_all()
x = store.q("SELECT * FROM requests WHERE id = ?", (i,), one=True)
ok(x["role_id"] == "5" and x["fit_state"] == "done", "older imported asks are guessed on start")
