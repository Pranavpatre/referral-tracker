import os, sys, threading, time, json, io, urllib.parse, urllib.request
os.environ.update(REFERRAL_PLATFORM_HOME=sys.argv[1], LINKEDIN_CLIENT_ID="lid", LINKEDIN_CLIENT_SECRET="lsec",
                  GOOGLE_CLIENT_ID="gid", GOOGLE_CLIENT_SECRET="gsec")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import store, server, mailer
mailer.send = lambda *a: None
store.db()
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 8797), server.App)
threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:8797"
real = urllib.request.urlopen
INFO = {}
calls = []
class R(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass
def fake(req, *a, **k):
    url = req.full_url if hasattr(req, "full_url") else req
    if "linkedin.com/oauth/v2/accessToken" in url:
        calls.append(urllib.parse.parse_qs(req.data.decode())); return R(json.dumps({"access_token": "AT"}).encode())
    if "api.linkedin.com/v2/userinfo" in url:
        calls.append(req.headers); return R(json.dumps(INFO).encode())
    return real(req, *a, **k)
urllib.request.urlopen = fake
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
def get(path, cookie=""):
    req = urllib.request.Request(B + path, headers={"Cookie": cookie})
    try:
        r = urllib.request.build_opener(NoRedir).open(req); return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as ex: return ex.code, ex.read().decode(), ex.headers
def ok(c, m): print(("PASS " if c else "FAIL ") + m)

s, body, h = get("/login")
ok("Continue with LinkedIn" in body and "Continue with Google" in body and body.count('class="or"') == 1, "both buttons, one divider")
s, _, h = get("/auth/linkedin?next=/@someone")
loc = h["Location"]; q = urllib.parse.parse_qs(urllib.parse.urlparse(loc).query)
ok(s == 303 and loc.startswith("https://www.linkedin.com/oauth/v2/authorization") and q["scope"] == ["openid profile email"]
   and q["redirect_uri"][0].endswith("/auth/linkedin/callback"), "start redirects to LinkedIn with openid profile email")
cookie = h["Set-Cookie"].split(";")[0]; state = q["state"][0]
ok("Path=/auth/linkedin" in h["Set-Cookie"] and "HttpOnly" in h["Set-Cookie"], "state cookie scoped and HttpOnly")
ok("expired" in get(f"/auth/linkedin/callback?code=x&state=wrong", cookie)[1], "wrong state refused")
ok("cancelled" in get(f"/auth/linkedin/callback?state={state}&error=user_cancelled", cookie)[1], "cancel handled")
store.log_event(store.visitor_id("127.0.0.1", "Python-urllib/%d.%d" % sys.version_info[:2]), None, "view", "/refer", link="li-post")  # via=li-post
INFO.update(sub="li-1", email="New.Person@Example.com", email_verified=True, name="New Person")
s, _, h = get(f"/auth/linkedin/callback?code=abc&state={state}", cookie)
u = store.q("SELECT * FROM users WHERE email='new.person@example.com'", one=True)
ok(s == 303 and u and u["linkedin_sub"] == "li-1" and u["has_password"] == 0 and u["email_verified"] == 1 and u["name"] == "New Person",
   "new account made from LinkedIn")
ok(u["signup_link"] == "li-post", "LinkedIn sign-up keeps the link")
ok(h["Location"].startswith("/profile?next=") and "sid=" in h.get_all("Set-Cookie")[0] and "lsi=;" in h.get_all("Set-Cookie")[1],
   "signed in, sent to profile with next, state cookie cleared")
ok(calls[0]["client_secret"] == ["lsec"] and calls[0]["code"] == ["abc"] and calls[1]["Authorization"] == "Bearer AT", "token + userinfo calls")
# repeat sign-in finds by sub, even if email changed
INFO.update(email="other@example.com")
s, _, h = get(f"/auth/linkedin/callback?code=abc&state={state}", cookie)
ok(s == 303 and store.q("SELECT COUNT(*) n FROM users", one=True)["n"] == 1, "returning user matched by LinkedIn ID")
# unverified email refused
INFO.update(sub="li-2", email="x@example.com", email_verified=False)
ok("no confirmed email" in get(f"/auth/linkedin/callback?code=abc&state={state}", cookie)[1], "unconfirmed email refused")
# links to existing unverified password account and wipes password
store.run("INSERT INTO users (email, pw_hash, name, created_at, email_verified) VALUES ('squat@example.com', ?, 'Sq', ?, 0)",
          (store.hash_pw("password123"), time.time()))
INFO.update(sub="li-3", email="squat@example.com", email_verified=True)
get(f"/auth/linkedin/callback?code=abc&state={state}", cookie)
u = store.q("SELECT * FROM users WHERE email='squat@example.com'", one=True)
ok(u["linkedin_sub"] == "li-3" and u["has_password"] == 0 and u["email_verified"] == 1 and not store.check_pw("password123", u["pw_hash"]),
   "unconfirmed squatter account taken over by real owner, password wiped")
ok("LinkedIn account ID" in get("/privacy")[1], "privacy mentions LinkedIn")
os.environ.pop("LINKEDIN_CLIENT_ID")
ok("Continue with LinkedIn" not in get("/login")[1] and get("/auth/linkedin")[0] == 303, "hidden without keys")
