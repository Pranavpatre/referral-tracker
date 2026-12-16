import os, sys, threading, time, json, base64, io, re, urllib.parse, urllib.request, http.cookiejar
os.environ.update(REFERRAL_PLATFORM_HOME=sys.argv[1], ADMIN_EMAILS="boss@admin.test", GOOGLE_CLIENT_ID="cid.apps", GOOGLE_CLIENT_SECRET="sec")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import store, server, mailer
sent = []
mailer.send = lambda to, subj, text: sent.append((to, subj, text))
store.db()
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 8794), server.App)
threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:8794"
real_urlopen = urllib.request.urlopen

class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
def get(path, sid=None, extra_cookie=""):
    req = urllib.request.Request(B + path, headers={"Cookie": (f"sid={sid}; " if sid else "") + extra_cookie})
    try:
        r = urllib.request.build_opener(NoRedir).open(req); return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as ex: return ex.code, ex.read().decode(), ex.headers
def post(path, data, sid):
    req = urllib.request.Request(B + path, urllib.parse.urlencode(data).encode(), headers={"Cookie": f"sid={sid}"})
    try:
        r = urllib.request.build_opener(NoRedir).open(req); return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as ex: return ex.code, ex.read().decode(), ex.headers

def user(email, verified=1):
    store.run("INSERT INTO users (email, pw_hash, name, created_at, email_verified) VALUES (?,?,?,?,?)",
              (email, store.hash_pw("password123"), email.split("@")[0].title() + " Test", time.time(), verified))
    u = store.q("SELECT * FROM users WHERE email=?", (email,), one=True)
    sid = store.new_session(u["id"]); csrf = store.session(sid)["csrf"]
    return u["id"], sid, csrf
def profile(sid, csrf, company, work, n):
    return post("/profile", dict(csrf=csrf, name=f"Person {n}", linkedin_url=f"https://www.linkedin.com/in/person-{n}",
                company=company, work_email=work), sid)
def row(uid): return store.q("SELECT * FROM users WHERE id=?", (uid,), one=True)
def ok(c, m): print(("PASS " if c else "FAIL ") + m)

ok(get("/privacy")[0] == 200 and "Who sees it" in get("/privacy")[1], "privacy page")
ok(get("/terms")[0] == 200 and 'href="/terms"' in get("/")[1], "terms page + footer link")
s, body, _ = get("/signup"); ok("Continue with Google" in body and "agree to the" in body, "signup shows Google + terms line")

# A: signs up with acme.com, company Acme Corp -> auto match, live
a, sa, ca = user("ann@acme.com"); store.confirm_work_emails()
profile(sa, ca, "Acme Corp", "ann@acme.com", 1)
r = row(a); ok(r["work_verified"] == 1 and r["company_ok"] == 1, "A auto work + company match")
ok("Works at Acme Corp" in get("/@" + r["handle"])[1], "A page live with company badge")

# B: work email foo.io, company Globex -> pending, admin emailed, hidden
b, sb, cb = user("bob@gmail.com")
profile(sb, cb, "Globex", "bob@foo.io", 2)
r = row(b); ok(r["company_ok"] == 0, "B pending")
ok(any(t == "boss@admin.test" and "Globex" in s_ for t, s_, _ in sent), "admin emailed about Globex")
tok = [x for x in sent if x[0] == "bob@foo.io"]; ok(bool(tok), "B work confirm email sent")
link = re.search(r"/verify-work\?t=\S+", tok[-1][2]).group(0)
s_, body, _ = get(link, sb); ok("verified badge with this email" in body, "B verify-work: domain badge")
st, pb, _ = get("/@" + row(b)["handle"]); ok(st == 200 and "Verified work email · @foo.io" in pb and "Works at" not in pb, "B page live, domain badge only")
s_, body, _ = get("/profile", sb); ok("is hidden" not in body and "stays hidden" not in body, "B profile has no hidden note")
ok("Person 2" in get("/find?type=people", sb)[1], "B in referrer list")

# C: acme.com claiming Google -> pending with choice Acme Corp
c, sc, cc = user("cat@acme.com"); store.confirm_work_emails()
profile(sc, cc, "Google", "cat@acme.com", 3)
s_, body, _ = get("/profile", sc); ok("Yes, Acme Corp" in body and "Which company" in body, "C asked which company")
ok(get("/@" + row(c)["handle"])[0] == 200, "C live while unmatched")
post("/profile/company", dict(csrf=cc, company="Acme Corp"), sc)
r = row(c); ok(r["company"] == "Acme Corp" and r["company_ok"] == 1, "C picked Acme Corp, live")
s_, _, _ = post("/profile/company", dict(csrf=cc, company="Evil Inc"), sc); ok(row(c)["company"] == "Acme Corp", "C can't pick an unlisted company")

# admin queue + approve + reject
adm, sadm, cadm = user("boss@admin.test")
s_, body, _ = get("/admin", sadm); ok("Companies to check (2)" in body and "Globex" in body and "Google" in body, "admin queue lists 2")
ok(get("/admin", sb)[0] == 404, "non-admin admin 404")
post("/admin/company", dict(csrf=cb, domain="foo.io", key="globex", do="approve"), sb)
ok(row(b)["company_ok"] == 0, "non-admin can't approve")
sent.clear()
post("/admin/company", dict(csrf=cadm, domain="foo.io", key="globex", do="approve"), sadm)
ok(row(b)["company_ok"] == 1 and "Works at Globex" in get("/@" + row(b)["handle"])[1], "approve -> B company badge")
ok(any(t == "bob@gmail.com" and "Globex" in s_ for t, s_, _ in sent), "B emailed company badge")
d, sd, cd = user("dan@bar.com"); store.confirm_work_emails(); profile(sd, cd, "Initech", "dan@bar.com", 4)
sent.clear(); post("/admin/company", dict(csrf=cadm, domain="bar.com", key="initech", do="reject"), sadm)
ok(any(t == "dan@bar.com" and "Check the company" in s_ for t, s_, _ in sent), "reject -> D emailed")
s_, body, _ = get("/profile", sd); ok("doesn't seem to use" in body and get("/@" + row(d)["handle"])[0] == 200, "D sees note, page still live")
# new Globex referrer at foo.io is approved straight away
g, sg, cg = user("gus@foo.io"); store.confirm_work_emails(); profile(sg, cg, "globex", "gus@foo.io", 5)
ok(row(g)["company_ok"] == 1, "second Globex person auto-approved after admin approval")

# no work email at all: page live, tip shown, no badge
e_, se, ce = user("eve@gmail.com"); st, body, _ = profile(se, ce, "Hooli", "", 6)
r_ = row(e_); ok(r_["profile_done"] == 1 and get("/@" + r_["handle"])[0] == 200 and "✓" not in get("/@" + r_["handle"])[1], "no work email: live, no badge")
ok("Add your work email for a verified badge" in get("/referrals?tab=inbox", se)[1], "no work email: tip on dashboard")
st, body, _ = profile(se, ce, "Hooli", "eve@yahoo.com", 6); ok("personal address" in body, "personal work email refused")
# multiple companies known for a domain: asked during onboarding
store.run("INSERT INTO domains VALUES ('foo.io','foo labs','Foo Labs','approved',?,?)", (time.time(), time.time()))
f_, sf, cf = user("fay@foo.io"); store.confirm_work_emails()
s_, body, _ = get("/profile?as=referrer", sf); ok('list="known-companies"' in body and "Globex" in body and "Foo Labs" in body, "onboarding offers both companies")
# Gmail row hidden
s_, body, _ = get("/dashboard", sa); ok("Connect Gmail" not in body and "not set up on this server" not in body, "Gmail import hidden")

# Google sign-in: start
s_, body, h = get("/auth/google?next=/get-referred")
loc = h["Location"]; ck = h["Set-Cookie"]
qs = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(loc).query))
ok(loc.startswith("https://accounts.google.com/") and qs["scope"] == "openid email profile" and qs["code_challenge_method"] == "S256", "google start redirect")
gsi = ck.split(";")[0]
def fake_google(email, sub, nonce, verified=True, aud="cid.apps"):
    claims = dict(iss="https://accounts.google.com", aud=aud, exp=time.time() + 300, nonce=nonce, email=email, sub=sub,
                  email_verified=verified, name="Gina Google")
    idt = "x." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".sig"
    class R(io.BytesIO):
        def __enter__(s): return s
        def __exit__(s, *a): pass
    def fake(req, timeout=None):
        if isinstance(req, urllib.request.Request) and "oauth2.googleapis.com" in req.full_url:
            body = dict(urllib.parse.parse_qsl(req.data.decode()))
            assert body.get("code_verifier"), "no PKCE verifier"
            return R(json.dumps({"id_token": idt}).encode())
        return real_urlopen(req, timeout=timeout) if timeout else real_urlopen(req)
    server.urllib.request.urlopen = fake
fake_google("gina@initrode.com", "sub-1", qs["nonce"])
s_, body, h = get(f"/auth/google/callback?state={qs['state']}&code=abc", extra_cookie=gsi)
ok(s_ == 303 and "sid=" in h.get_all("Set-Cookie")[0] and h["Location"].startswith("/profile"), "google new account -> profile")
r = store.q("SELECT * FROM users WHERE email='gina@initrode.com'", one=True)
ok(r and r["email_verified"] == 1 and r["has_password"] == 0 and r["work_verified"] == 1 and r["google_sub"] == "sub-1", "google account verified, work email auto")
# bad state
s_, body, _ = get(f"/auth/google/callback?state=wrong&code=abc", extra_cookie=gsi); ok("expired" in body, "bad state refused")
# wrong nonce
fake_google("gina@initrode.com", "sub-1", "othernonce")
s_, body, h = get(f"/auth/google/callback?state={qs['state']}&code=abc", extra_cookie=gsi); ok(s_ == 400, "wrong nonce refused")
# wrong audience
fake_google("gina@initrode.com", "sub-1", qs["nonce"], aud="other")
s_, body, h = get(f"/auth/google/callback?state={qs['state']}&code=abc", extra_cookie=gsi); ok(s_ == 400, "wrong audience refused")
# unverified Google email
fake_google("x@y.com", "sub-9", qs["nonce"], verified=False)
s_, body, h = get(f"/auth/google/callback?state={qs['state']}&code=abc", extra_cookie=gsi); ok(s_ == 400 and "no confirmed email" in body, "unverified google email refused")
# link to an unverified password account: password wiped, sessions ended
h_id, h_sid, _ = user("hal@hooli.com", verified=0)
fake_google("hal@hooli.com", "sub-2", qs["nonce"])
s_, body, h = get(f"/auth/google/callback?state={qs['state']}&code=abc", extra_cookie=gsi)
r = row(h_id); ok(r["google_sub"] == "sub-2" and r["has_password"] == 0 and not store.check_pw("password123", r["pw_hash"]) and store.session(h_sid) is None,
   "linking unverified account wipes squatter password + sessions")
# link to a verified account keeps password
fake_google("ann@acme.com", "sub-3", qs["nonce"])
get(f"/auth/google/callback?state={qs['state']}&code=abc", extra_cookie=gsi)
r = row(a); ok(r["google_sub"] == "sub-3" and store.check_pw("password123", r["pw_hash"]), "linking verified account keeps password")
# delete Google-only account with email confirmation
gid = store.q("SELECT id FROM users WHERE email='gina@initrode.com'", one=True)["id"]
gsid = store.new_session(gid); gcsrf = store.session(gsid)["csrf"]
store.run("UPDATE users SET profile_done = 1 WHERE id = ?", (gid,))
s_, body, _ = get("/profile?as=candidate", gsid); ok("Type your email to confirm" in body, "google-only delete asks for email")
post("/account/delete", dict(csrf=gcsrf, confirm_email="wrong@x.com"), gsid); ok(row(gid) is not None, "wrong email doesn't delete")
post("/account/delete", dict(csrf=gcsrf, confirm_email="GINA@initrode.com"), gsid); ok(row(gid) is None, "right email deletes")
srv.shutdown()
