import os, sys, re, threading, urllib.request, urllib.parse, time, json
os.environ["REFERRAL_PLATFORM_HOME"] = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import store, server, mailer, careers
mailer.send = lambda *a, **k: None
store.db()
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 8826), server.App); threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:8826"
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
def req(p, ck, data=None):
    r = urllib.request.Request(B + p, urllib.parse.urlencode(data).encode() if data else None, headers={"Cookie": ck})
    try:
        x = urllib.request.build_opener(NoRedir).open(r); return x.status, x.read().decode()
    except urllib.error.HTTPError as ex: return ex.code, ex.read().decode()
def ok(c, m): print(("PASS " if c else "FAIL ") + m)
def mk(email, company, done=1):
    uid = store.run("INSERT INTO users (email, pw_hash, name, created_at, email_verified, profile_done, gives_referrals, company, handle, work_email, work_verified, linkedin_url) "
                    "VALUES (?,'','T',?,1,?,1,?,?,?,1,'https://www.linkedin.com/in/t')", (email, time.time(), done, company, "h" + str(time.time_ns())[-8:], email))
    return uid, f"sid={store.new_session(uid)}"
sugg = lambda ck, q: json.loads(req("/profile/careers/suggest?" + urllib.parse.urlencode(q), ck)[1])
uid, ck = mk("a@scale.com", "Scale")
ok(req("/profile/careers/suggest?company=x", "")[0] == 401, "suggest needs sign-in")
d = sugg(ck, {"company": "Scale"})
ok(d["url"] == "https://job-boards.greenhouse.io/scaleai" and "Check it" in d["note"], "suggests Scale AI's board, asks to check")
ok(not store.q("SELECT careers_url FROM users WHERE id=?", (uid,), one=True)[0], "suggesting saves nothing")
ok("find a careers page for Zzqx" in sugg(ck, {"company": "Zzqx Widgets", "email": "z@gmail.com"})["note"], "not found note")
# Firecrawl path, with search stood in
calls = []
careers._search = lambda q: calls.append(q) or ["https://www.example-unrelated.com/x", "https://jobs.ashbyhq.com/notion/abc"]
d = sugg(ck, {"company": "Qqzz Notion Labs"})
ok(calls and "Notion Labs" in calls[0] and d["url"] == "https://jobs.ashbyhq.com/notion", "Firecrawl result with a board link wins")
careers._search = lambda q: ["https://www.qqzxwidgetco.test/company/careers/"]
d = sugg(ck, {"company": "Qqzx Widgetco", "email": "p@gmail.com"})
ok(d["url"] == "https://www.qqzxwidgetco.test/company/careers/" and "will read the roles on it" in d["note"], "careers page offered when no board")
calls.clear(); careers._search = lambda q: calls.append(q) or []
d = sugg(ck, {"company": "Stripe", "email": "s@stripe.com"})
ok(d["url"] == "https://job-boards.greenhouse.io/stripe" and not calls, "free checks find Stripe without calling Firecrawl")
sugg(ck, {"company": "Zzqx Other", "email": "z@gmail.com"})
ok(len(calls) == 1, "Firecrawl called only when free checks miss")
# page wiring
s, acct = req("/account", ck)
ok('id="careers_url"' in acct and "/assets/careers.js" in acct, "account form wired to careers.js")
s, inbox = req("/referrals?tab=inbox", ck)
ok('href="/account#careers_url"' in inbox, "Inbox banner links to the box")
ok(req("/assets/careers.js", "")[0] == 200, "script served")
# saving a link loads roles
csrf = re.search(r'name="csrf" value="([^"]+)"', acct).group(1)
s, body = req("/profile", ck, {"csrf": csrf, "as": "referrer", "name": "T", "linkedin_url": "https://www.linkedin.com/in/t", "company": "Scale",
                               "work_email": "a@scale.com", "careers_url": "https://job-boards.greenhouse.io/scaleai"})
ok(len(store.roles(uid)) > 20 and "Saved. Loaded" in body, f"saving the link loads roles ({len(store.roles(uid))})")
srv.shutdown()
