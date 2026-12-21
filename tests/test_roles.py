import os, sys, threading, time, re, urllib.parse, urllib.request
os.environ.update(REFERRAL_PLATFORM_HOME=sys.argv[1])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import store, server, mailer
mails = []
mailer.send = lambda to, s, t: mails.append(t)
store.db()
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 8801), server.App)
threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:8801"
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
def req(path, data=None, sid=""):
    r = urllib.request.Request(B + path, urllib.parse.urlencode(data).encode() if data else None, headers={"Cookie": f"sid={sid}"})
    try:
        x = urllib.request.build_opener(NoRedir).open(r); return x.status, x.read().decode(), x.headers
    except urllib.error.HTTPError as ex: return ex.code, ex.read().decode(), ex.headers
def ok(c, m): print(("PASS " if c else "FAIL ") + m)
def signup(email, nxt):
    s, b, h = req("/signup", dict(email=email, password="password123", next=nxt))
    sid = re.search(r"sid=([^;]+)", h["Set-Cookie"]).group(1)
    link = re.search(r"/verify\?t=\S+", mails[-1]).group(0)
    s, b, h = req(link, sid=sid)
    ok(s == 303 and h["Location"].endswith("confirmed=1"), "confirming the email goes straight to the next step")
    cont = re.sub(r"[?&]confirmed=1$", "", h["Location"])
    return sid, cont
def csrf(sid): return store.session(sid)["csrf"]

# candidate from Get referred
ok('name="name"' not in req("/signup")[1], "sign-up doesn't ask for a name")
sid, cont = signup("cand@example.com", "/get-referred")
ok(any("Hi there," in m for m in mails), "confirm email greets without a name")
ok(all(req(p, sid=sid)[0] in (200, 303) for p in ("/", "/broadcasts", "/messages", "/emails", "/referrals", "/check-email", "/privacy")), "pages open before a name is set")
ok(req(cont, sid=sid)[0] == 303 and 'name="name"' in req(cont + "&all=1", sid=sid)[1], "profile asks for the name")
bad = req("/profile", dict(csrf=csrf(sid), linkedin_url="https://www.linkedin.com/in/cand-idate", seeking="x", **{"as": "candidate"}), sid)
ok(bad[0] == 400 and "name is required" in bad[1], "profile won't save without a name")
ok(cont == "/profile?next=/get-referred", f"verify link keeps where they came from ({cont})")
s, b, _ = req(cont + "&all=1", sid=sid)
ok("Create your profile" in b and "Who you can refer" not in b and "Work email" not in b, "candidate sees candidate form only")
(store.data_dir() / "resumes").mkdir(exist_ok=True); (store.data_dir() / "resumes" / "p-x.pdf").write_bytes(b"%PDF x")
store.run("UPDATE users SET resume_file = 'p-x.pdf' WHERE email = 'cand@example.com'")
s, b, h = req("/profile", dict(csrf=csrf(sid), name="Cand Idate", linkedin_url="https://www.linkedin.com/in/cand-idate",
              company="Acme", title="Engineer", seeking="Backend Engineer", next="/get-referred", **{"as": "candidate"}), sid)
u = store.q("SELECT * FROM users WHERE email='cand@example.com'", one=True)
ok(s == 303 and h["Location"] == "/get-referred" and u["gives_referrals"] == 0 and not u["handle"], "candidate with a company gets no page")
s, b, _ = req("/profile", sid=sid)
ok("Who you can refer" not in b and "Switch to Refer people" in b, "later visit: candidate form plus the switch to the other side")
s, b, _ = req("/profile?as=referrer", sid=sid)
ok("Who you can refer" in b, "can still become a referrer")
s, _, h = req("/dashboard", sid=sid)
ok(h["Location"] == "/referrals?tab=requests", "old dashboard address redirects to Referrals")

# candidate from a referrer's page
sid2, cont = signup("cand2@example.com", "/@someone")
ok(cont == "/profile?next=/%40someone" or cont == "/profile?next=/@someone", f"asking from a page kept ({cont})")
ok("Who you can refer" not in req(cont.replace("%40", "@"), sid=sid2)[1], "candidate form")

# referrer from Refer
sid3, cont = signup("ref@acme.example", "/dashboard")
s, b, h = req(cont, sid=sid3)
ok(s == 303 and h["Location"].startswith("/start?as=referrer") and "Let&#x27;s make your referral page" in req(h["Location"], sid=sid3)[1].replace("'", "&#x27;"), "referrer from Refer gets the page set-up")
s, b, h = req("/profile", dict(csrf=csrf(sid3), name="Ref Errer", linkedin_url="https://www.linkedin.com/in/ref-errer",
              company="Acme", next="/dashboard", **{"as": "referrer"}), sid3)
u = store.q("SELECT * FROM users WHERE email='ref@acme.example'", one=True)
ok(s == 303 and h["Location"] == "/referrals?new=1" and u["gives_referrals"] == 1 and u["handle"], "referrer gets a page")

# plain sign up: chooser
sid4, cont = signup("plain@example.com", "")
ok(cont == "/profile", "plain sign-up")
b = req(cont, sid=sid4)[1]
ok("What brings you to RefSort?" in b and "as=candidate" in b and "as=referrer" in b and "Who you can refer" not in b, "plain sign-up asks which side")
