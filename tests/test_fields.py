import os, sys, re, threading, urllib.request, urllib.parse, time, uuid
os.environ["REFERRAL_PLATFORM_HOME"] = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import store, server, mailer, careers
mailer.send = lambda *a, **k: None
careers.find = lambda *a, **k: None
store.db()
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 8829), server.App); threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:8829"
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
def req(p, ck, data=None, files=None):
    headers = {"Cookie": ck}; body = None
    if data is not None:
        bnd = uuid.uuid4().hex; parts = []
        for k, v in data.items(): parts.append(f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        for k, (fn, b) in (files or {}).items(): parts.append(f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: application/pdf\r\n\r\n'.encode() + b + b"\r\n")
        body = b"".join(parts) + f"--{bnd}--\r\n".encode(); headers["Content-Type"] = f"multipart/form-data; boundary={bnd}"
    try:
        x = urllib.request.build_opener(NoRedir).open(urllib.request.Request(B + p, body, headers=headers)); return x.status, x.read().decode()
    except urllib.error.HTTPError as ex: return ex.code, ex.read().decode()
def ok(c, m): print(("PASS " if c else "FAIL ") + m)
labels = lambda html: [x.strip() for x in re.findall(r"<label>([^<*]+)", html)]
def mk(email, done=0, gives=0, company="", handle=None):
    uid = store.run("INSERT INTO users (email, pw_hash, name, created_at, email_verified, profile_done, gives_referrals, company, handle, linkedin_url, careers_url, bio) "
                    "VALUES (?,'','T U',?,1,?,?,?,?,'https://www.linkedin.com/in/t',?,?)", (email, time.time(), done, gives, company, handle,
                    "https://job-boards.greenhouse.io/x" if gives else "", "My page text" if gives else ""))
    return uid, f"sid={store.new_session(uid)}"
pdf = b"%PDF-1.4 test"
# candidate
uid, ck = mk("c@x.com")
s, html = req("/profile?as=candidate&all=1", ck); L = labels(html)
ok("Team" not in L and "Company" not in L and "Location" not in L, f"candidate form: no Team/Company/Location in About you")
ok("How you want to work" in html and html.count('type="checkbox" name="work_mode"') == 3 and "City" in L and "Notice period" in L and 'list="india-cities"' in html and "Pune" in html
   and "/assets/profile.js" in html, "candidate form: work mode, city list, notice period")
csrf = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
s, body = req("/profile", ck, {"csrf": csrf, "as": "candidate", "name": "Cee Dee", "linkedin_url": "https://www.linkedin.com/in/cd",
          "seeking": "Backend Engineer", "work_mode": "onsite", "seek_location": "Bangalore", "notice_period": "30 days"}, {"resume": ("r.pdf", pdf)})
u = store.q("SELECT * FROM users WHERE id=?", (uid,), one=True)
ok(u["profile_done"] == 1 and u["seek_location"] == "Bangalore" and u["work_mode"] == "onsite" and u["notice_period"] == "30 days" and not u["gives_referrals"], "candidate saved with location and notice")
# referrer
rid, rck = mk("r@acme.com")
s, html = req("/profile?as=referrer&all=1", rck); L = labels(html)
ok("Team" not in L and "Company" in L and "Location" in L and "Notice period" not in L, "referrer form: Company and Location, no Team")
csrf = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
s, body = req("/profile", rck, {"csrf": csrf, "as": "referrer", "name": "Ref Er", "linkedin_url": "https://www.linkedin.com/in/re",
          "company": "Acme", "location": "Pune", "careers_url": "", "bio": "b", "refer_for": "eng"})
r = store.q("SELECT * FROM users WHERE id=?", (rid,), one=True)
ok(r["gives_referrals"] == 1 and r["company"] == "Acme" and r["handle"], "referrer saved")
store.run("UPDATE users SET li_name = name WHERE gives_referrals = 0")  # confirmed with LinkedIn: only they can ask or message
# ask form prefill
s, html = req(f"/@{r['handle']}/ask", ck)
ok("Current company" not in html and 'name="location" value="Onsite · Bangalore"' in html and 'name="notice_period" value="30 days"' in html, "ask form prefilled, no company")
ok('value="Onsite · Bangalore"' in html, "ask form shows Onsite · city")
# both: saving candidate form keeps referrer page
bid, bck = mk("b@acme.com", done=1, gives=1, company="Acme", handle="bothy")
s, html = req("/profile?as=candidate", bck)
csrf = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
req("/profile", bck, {"csrf": csrf, "as": "candidate", "name": "Bo Th", "linkedin_url": "https://www.linkedin.com/in/bt",
          "seeking": "PM", "work_mode": "remote", "seek_location": "Pune", "notice_period": "Immediately"}, {"resume": ("r.pdf", pdf)})
b = store.q("SELECT * FROM users WHERE id=?", (bid,), one=True)
ok(b["company"] == "Acme" and b["careers_url"] and b["bio"] == "My page text" and b["gives_referrals"] == 1 and b["work_mode"] == "remote" and b["seek_location"] == "",
   "both: keeps referrer page; remote drops the city")
hid, hck = mk("h@x.com")
csrf = re.search(r'name="csrf" value="([^"]+)"', req("/profile?as=candidate&all=1", hck)[1]).group(1)
req("/profile", hck, {"csrf": csrf, "as": "candidate", "name": "Hy Brid", "linkedin_url": "https://www.linkedin.com/in/hb",
          "seeking": "QA", "work_mode": "hybrid", "seek_location": "Pune"}, {"resume": ("r.pdf", pdf)})
h = store.q("SELECT work_mode, seek_location FROM users WHERE id=?", (hid,), one=True)
ok(h["work_mode"] == "hybrid" and h["seek_location"] == "Pune", "hybrid keeps the city")
store.run("UPDATE users SET li_name = name WHERE id = ?", (hid,))
ok('value="Hybrid · Pune"' in req(f"/@{r['handle']}/ask", hck)[1], "ask form shows Hybrid · city")
srv.shutdown()
