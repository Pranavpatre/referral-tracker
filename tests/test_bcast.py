import os, sys, threading, time, re, urllib.parse, urllib.request, uuid
os.environ.update(REFERRAL_PLATFORM_HOME=sys.argv[1])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import store, server, mailer, fitcheck
mailer.send = lambda *a: None
fitcheck.run = lambda rid: None
store.db()
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 8803), server.App)
threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:8803"
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
def send(path, data=None, sid="", files=None):
    headers = {"Cookie": f"sid={sid}"}
    body = None
    if files is not None:
        bd = uuid.uuid4().hex; parts = []
        for k, v in (data or {}).items():
            parts.append(f'--{bd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        for k, (fn, b) in files.items():
            parts.append(f'--{bd}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: application/pdf\r\n\r\n'.encode() + b + b"\r\n")
        body = b"".join(parts) + f"--{bd}--\r\n".encode(); headers["Content-Type"] = f"multipart/form-data; boundary={bd}"
    elif data is not None:
        body = urllib.parse.urlencode(data).encode()
    r = urllib.request.Request(B + path, body, headers=headers)
    try:
        x = urllib.request.build_opener(NoRedir).open(r); return x.status, x.read(), x.headers
    except urllib.error.HTTPError as ex: return ex.code, ex.read(), ex.headers
def txt(x): return x[1].decode("utf-8", "replace")
def ok(c, m): print(("PASS " if c else "FAIL ") + m)
def user(email, done=0, gives=0, handle=None, company=""):
    store.run("INSERT INTO users (email,pw_hash,name,created_at,email_verified,profile_done,gives_referrals,handle,company,linkedin_url,title) "
              "VALUES (?,?,?,?,1,?,?,?,?,?,?)", (email, store.hash_pw("password123"), email.split("@")[0].title() + " Person", time.time(),
              done, gives, handle, company, "https://www.linkedin.com/in/" + email.split("@")[0], "Engineer"))
    uid = store.q("SELECT id FROM users WHERE email=?", (email,), one=True)["id"]; sid = store.new_session(uid)
    store.run("UPDATE users SET li_name = name WHERE id = ?", (uid,))  # confirmed with LinkedIn: only they can ask
    return uid, sid, store.session(sid)["csrf"]
PDF = b"%PDF-1.4 fake resume"

# 1. delete account not on first profile
cid, cs, cc = user("cand@example.com")
b = txt(send("/profile?as=candidate&all=1", sid=cs))
ok('danger-zone" id="delete"' not in b and 'quiet-delete" id="delete"' in b and "<details open" not in b, "delete stays small and closed during profile creation")
ok("Role you want next" in b and 'name="resume"' in b and "GitHub or portfolio" in b and "A short intro" in b and 'enctype="multipart/form-data"' in b,
   "candidate form asks role, resume, portfolio, brief")
base = dict(csrf=cc, name="Cand Person", linkedin_url="https://www.linkedin.com/in/cand", **{"as": "candidate"})
ok("Add your resume" in txt(send("/profile", dict(base, seeking="Backend Engineer"), cs, files={})), "resume required at creation")
ok("must be a PDF" in txt(send("/profile", dict(base, seeking="Backend Engineer"), cs, files={"resume": ("cv.doc", b"PK nope")})), "non-PDF refused")
ok("Pick the role" in txt(send("/profile", dict(base), cs, files={"resume": ("cv.pdf", PDF)})), "role required")
ok("must start with https" in txt(send("/profile", dict(base, seeking="BE", portfolio_url="javascript:alert(1)"), cs, files={"resume": ("cv.pdf", PDF)})), "bad portfolio link refused")
s = send("/profile", dict(base, seeking="Backend Engineer", years_exp="5", portfolio_url="https://github.com/cand", brief="I build payment systems."),
         cs, files={"resume": ("My CV.pdf", PDF)})
u = store.q("SELECT * FROM users WHERE id=?", (cid,), one=True)
ok(s[0] in (200, 303) and u["profile_done"] and u["resume_name"] == "My CV.pdf" and u["seeking"] == "Backend Engineer"
   and u["portfolio_url"] == "https://github.com/cand" and u["brief"] and u["gives_referrals"] == 0, "candidate profile saved")
b = txt(send("/profile", sid=cs))
ok("Delete my account" in b and "Yours now: My CV.pdf" in b, "after creation: delete shown, resume kept")
ok(send("/profile/resume", sid=cs)[1] == PDF, "can download own resume")
# edit without new resume keeps it
send("/profile", dict(base, seeking="Staff Engineer", portfolio_url="https://github.com/cand", brief="I build payment systems."), cs, files={})
u = store.q("SELECT * FROM users WHERE id=?", (cid,), one=True)
ok(u["seeking"] == "Staff Engineer" and u["resume_name"] == "My CV.pdf", "editing keeps resume")
old = u["resume_file"]
send("/profile", dict(base, seeking="Staff Engineer", portfolio_url="https://github.com/cand", brief="I build payment systems."), cs, files={"resume": ("new.pdf", PDF + b"2")})
u = store.q("SELECT * FROM users WHERE id=?", (cid,), one=True)
ok(u["resume_name"] == "new.pdf" and not (store.data_dir() / "resumes" / old).exists(), "replacing removes old file")

# 2. referrer + broadcast
rid_, rs, rc = user("ref@acme.example", 1, 1, "ref-person", "Acme")
store.run("UPDATE users SET work_email = email, work_verified = 1 WHERE id = ?", (rid_,))
ok("look like a job post from Acme" in txt(send("/broadcasts", dict(csrf=rc, title="BE", job_url="https://example.com/jobs/1"), rs)), "a link off the company's site and job boards is refused")
b = txt(send("/referrals?tab=posts", sid=rs))
ok("What can you refer for?" in b, "dashboard has broadcast form")
ok("job post link" in txt(send("/broadcasts", dict(csrf=rc, title="BE", job_url="ftp://x"), rs)).lower(), "bad job link refused")
s = send("/broadcasts", dict(csrf=rc, title="Senior Backend Engineer", job_url="https://jobs.acme.example/123", location="Bangalore", note="<b>Payments</b> folks"), rs)
ok(s[0] == 303, "broadcast posted")
ok(send("/broadcasts", dict(csrf=cc, title="X", job_url="https://a.b"), cs)[0] == 303 and store.q("SELECT COUNT(*) FROM broadcasts", one=True)[0] == 1,
   "candidate can't broadcast (sent to make a page)")
b = txt(send("/@ref-person", sid=cs))
ok("Senior Backend Engineer" in b and "is looking for" in b and "&lt;b&gt;Payments" in b, "the referrer's page shows it first, escaped")
ok("/@ref-person/ask?job=https%3A%2F%2Fjobs.acme.example%2F123" in b, "ask link carries the job")
ok(send("/broadcasts", sid=cs)[0] == 303 and send("/find", sid=cs)[0] == 303 and send("/broadcasts")[0] == 303, "no list of roles or people to browse")
ok('href="/find"' not in b and 'href="/broadcasts"' not in b, "no links to them either")
# ask from broadcast: job prefilled, profile resume used, portfolio + brief prefilled
b = txt(send("/@ref-person/ask?job=https%3A%2F%2Fjobs.acme.example%2F123", sid=cs))
print([x in b for x in ('value="https://jobs.acme.example/123"', "Your profile resume (new.pdf) goes with this", "https://github.com/cand", "I build payment systems.")])
ok('value="https://jobs.acme.example/123"' in b and "Your profile resume (new.pdf) goes with this" in b and "https://github.com/cand" in b
   and "I build payment systems." in b, "ask form prefilled from broadcast and profile")
s = send("/@ref-person/ask", dict(csrf=cc, job_url="https://jobs.acme.example/123", job_title="Senior Backend Engineer", job_desc="Build payment systems. " * 12, portfolio_url="https://github.com/cand", consent="1"), cs, files={})
req = store.q("SELECT * FROM requests ORDER BY id DESC LIMIT 1", one=True)
ok(s[0] == 303 and req and req["resume_name"] == "new.pdf" and (store.data_dir() / "resumes" / req["resume_file"]).read_bytes() == PDF + b"2"
   and req["portfolio_url"] == "https://github.com/cand", "ask sent with profile resume and portfolio")
ok(req["resume_file"] != store.q("SELECT resume_file FROM users WHERE id=?", (cid,), one=True)[0], "ask keeps its own copy")
ok("GitHub / portfolio" in txt(send(f"/dashboard/r/{req['id']}", sid=rs)), "referrer sees portfolio")
# close
bid = store.q("SELECT id FROM broadcasts", one=True)[0]
send(f"/broadcasts/{bid}/close", dict(csrf=rc), rs)
ok("Senior Backend Engineer" not in txt(send("/broadcasts", sid=cs)), "closed broadcast hidden")
# delete account removes broadcasts + profile resume
pf = store.data_dir() / "resumes" / store.q("SELECT resume_file FROM users WHERE id=?", (cid,), one=True)[0]
send("/account/delete", dict(csrf=cc, password="password123"), cs)
ok(not pf.exists(), "deleting account removes profile resume")
send("/account/delete", dict(csrf=rc, password="password123"), rs)
ok(store.q("SELECT COUNT(*) FROM broadcasts", one=True)[0] == 0, "deleting account removes broadcasts")
ok("Posted roles:" in txt(send("/privacy")), "privacy mentions broadcasts")
