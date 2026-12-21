import os, sys, re, threading, urllib.request, urllib.parse, time, uuid
os.environ["REFERRAL_PLATFORM_HOME"] = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import store, server, mailer, careers
mailer.send = lambda *a, **k: None
careers.find = lambda *a, **k: None
store.db()
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 8828), server.App); threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:8828"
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
sent = []
server.mailer.send = lambda to, subj, text: sent.append((to, subj))
# referrer with a page
rid, rck = mk("r@acme.com", done=1, gives=1, company="Acme", handle="ravi")
store.run("UPDATE users SET name='Ravi Kumar', title='Engineer', work_note='Fast-paced, kind people.' WHERE id=?", (rid,))
# candidate with a finished profile and resume
cid, cck = mk("c@x.com", done=1)
(store.data_dir() / "resumes").mkdir(exist_ok=True); (store.data_dir() / "resumes" / "c.pdf").write_bytes(pdf)
store.run("UPDATE users SET name='Cam Lee', resume_file='c.pdf', seeking='Backend Engineer', work_mode='hybrid', seek_location='Pune' WHERE id=?", (cid,))
# candidate without resume
nid, nck = mk("n@x.com", done=1)
csrf = lambda ck: re.search(r'name="csrf" value="([^"]+)"', req("/account", ck)[1]).group(1)

s, html = req("/@ravi", "")
ok("Sign up to ask Ravi" in html, "logged out: page asks to sign up first")
s, html = req("/@ravi", nck)
ok("What it&#x27;s like at Acme" in html or "What it's like at Acme" in html, "company box shows")
ok("Fast-paced, kind people." in html and "glassdoor" not in html and "Not yet verified" in html, "unconfirmed referrer: their note, a 'Not yet verified' label, no review links")
store.run("UPDATE users SET work_email='r@acme.com', work_verified=1, company_ok=1 WHERE id=?", (rid,)); s, html = req("/@ravi", nck)
ok("Fast-paced, kind people." in html and "glassdoor.co.in/Search/results.htm?keyword=Acme" in html and "ambitionbox.com" in html and "Not yet verified" not in html, "confirmed: note + review links, no label")
s, html = req("/@ravi", nck)
ok("Finish your profile" in html and 'action="/@ravi/message"' not in html, "no resume: told to finish profile, no form")
store.run("UPDATE users SET li_name = name WHERE gives_referrals = 0")  # confirmed with LinkedIn: only they can ask or message
s, html = req("/@ravi", cck)
ok('action="/@ravi/message"' in html, "candidate sees message form")
s, _ = req("/@ravi/message", cck, {"csrf": csrf(cck), "body": "Hi Ravi, what is the team like?"})
conv = store.q("SELECT * FROM conversations WHERE referrer_id=? AND candidate_id=?", (rid, cid), one=True)
ok(s == 303 and conv and conv["referrer_unread"] == 1 and conv["last_from"] == "c", "first message starts a conversation")
s, _ = req(f"/messages/{conv['id']}", cck, {"csrf": csrf(cck), "body": "Also, second message"})
n = store.q("SELECT COUNT(*) n FROM messages WHERE conversation_id=?", (conv["id"],), one=True)["n"]
ok(n == 1, "candidate can't send a second message before a reply")
s, html = req(f"/messages/{conv['id']}", cck)
ok("Wait for Ravi to reply" in html and 'name="body"' not in html, "thread tells candidate to wait")
# outsiders can't read
s, html = req(f"/messages/{conv['id']}", nck)
ok(s == 404, "someone else gets 404 on the thread")
# referrer sees it
s, html = req("/referrals", rck)
ok("Messages <i>1</i>" in html, "menu shows unread count")
s, html = req("/referrals?tab=messages", rck)
ok("Cam Lee" in html and "what is the team like" in html and "Messages <i>1</i>" in html, "Messages tab lists the conversation with count")
s, html = req(f"/messages/{conv['id']}", rck)
ok("Hi Ravi, what is the team like?" in html and "Hybrid · Pune" in html and "Block Cam" in html, "referrer sees message, candidate context, block")
ok(store.q("SELECT referrer_unread FROM conversations WHERE id=?", (conv["id"],), one=True)[0] == 0, "opening marks read")
s, _ = req(f"/messages/{conv['id']}", rck, {"csrf": csrf(rck), "body": "Happy to help. <script>x</script>"})
s, html = req(f"/messages/{conv['id']}", cck)
ok("&lt;script&gt;" in html and "<script>x" not in html, "messages are escaped")
s, _ = req(f"/messages/{conv['id']}", cck, {"csrf": csrf(cck), "body": "Thanks!"})
n = store.q("SELECT COUNT(*) n FROM messages WHERE conversation_id=?", (conv["id"],), one=True)["n"]
ok(n == 3, "candidate can reply after the referrer replies")
# bad csrf
s, _ = req(f"/messages/{conv['id']}", rck, {"csrf": "nope", "body": "x"})
ok(store.q("SELECT COUNT(*) n FROM messages WHERE conversation_id=?", (conv["id"],), one=True)["n"] == 3, "bad csrf is refused")
# digest
store.run("UPDATE conversations SET updated_at = ? WHERE id=?", (time.time() - 3600, conv["id"]))
sent.clear(); k = server.message_digest()
ok(k == 1 and sent and sent[0][0] == "r@acme.com" and "1 unread message" in sent[0][1], "digest emails the referrer with unread")
sent.clear(); ok(server.message_digest() == 0, "no second digest within a day")
# block
req(f"/messages/{conv['id']}/block", rck, {"csrf": csrf(rck)})
s, _ = req(f"/messages/{conv['id']}", rck, {"csrf": csrf(rck), "body": "hi"})
s, _ = req(f"/messages/{conv['id']}", cck, {"csrf": csrf(cck), "body": "hello?"})
s, html = req(f"/messages/{conv['id']}", cck)
ok("can&#x27;t send messages here" in html or "can't send messages here" in html, "blocked candidate can't send")
# questions off
oid, ock = mk("o@acme.com", done=1, gives=1, company="Globex", handle="olga")
store.run("UPDATE users SET questions_on=0 WHERE id=?", (oid,))
s, html = req("/@olga", cck)
ok('action="/@olga/message"' not in html, "questions off: no form")
s, _ = req("/@olga/message", cck, {"csrf": csrf(cck), "body": "hi"})
ok(not store.q("SELECT 1 FROM conversations WHERE referrer_id=?", (oid,), one=True), "questions off: post refused")
# referrer starts from an ask
qid = store.run("INSERT INTO requests (referrer_id, candidate_id, name, email, created_at, status) VALUES (?,?,?,?,?, 'new')", (oid, nid, "N N", "n@x.com", time.time()))
s, html = req(f"/dashboard/r/{qid}", ock)
ok(f'action="/dashboard/r/{qid}/message"' in html, "ask page has Message button")
s, _ = req(f"/dashboard/r/{qid}/message", ock, {"csrf": csrf(ock)})
ok(s == 303 and store.q("SELECT 1 FROM conversations WHERE referrer_id=? AND candidate_id=?", (oid, nid), one=True), "referrer can open a conversation from an ask")
# account delete removes conversations
store.delete_user(cid)
ok(not store.q("SELECT 1 FROM messages WHERE conversation_id=?", (conv["id"],), one=True) and not store.q("SELECT 1 FROM conversations WHERE id=?", (conv["id"],), one=True), "deleting an account removes its messages")
srv.shutdown()
