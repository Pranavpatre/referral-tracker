import os, sys, threading, time, json, urllib.parse, urllib.request
os.environ.update(REFERRAL_PLATFORM_HOME=sys.argv[1], ADMIN_EMAILS="boss@admin.test")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import store, server, mailer
mailer.send = lambda *a: None
store.db()
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 8792), server.App)
threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:8792"
UA = "Mozilla/5.0 (Macintosh) Safari"
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
def req(path, sid=None, data=None, ua=UA, ref="", ip_hdr=None, raw=None):
    h = {"User-Agent": ua, "Cookie": f"sid={sid}" if sid else ""}
    if ref: h["Referer"] = ref
    body = raw if raw is not None else (urllib.parse.urlencode(data).encode() if data is not None else None)
    try:
        r = urllib.request.build_opener(NoRedir).open(urllib.request.Request(B + path, body, headers=h)); return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as ex: return ex.code, ex.read().decode(), ex.headers
def user(email, **cols):
    store.run("INSERT INTO users (email, pw_hash, name, created_at, email_verified) VALUES (?,?,?,?,1)", (email, store.hash_pw("password123"), email[:3].title(), time.time()))
    u = store.q("SELECT * FROM users WHERE email=?", (email,), one=True)
    for k, v in cols.items(): store.run(f"UPDATE users SET {k}=? WHERE id=?", (v, u["id"]))
    sid = store.new_session(u["id"]); return u["id"], sid, store.session(sid)["csrf"]
def ok(c, m): print(("PASS " if c else "FAIL ") + m)
def n(sql, a=()): return store.q(sql, a, one=True)[0]

ref, sref, cref = user("ref@acme.com", gives_referrals=1, profile_done=1, handle="ref-acme", company="Acme", work_email="ref@acme.com", work_verified=1, company_ok=1)
cand, scand, ccand = user("cand@gmail.com", profile_done=1)
adm, sadm, cadm = user("boss@admin.test", profile_done=1)

s, body, _ = req("/", ref="https://www.linkedin.com/feed/")
ok('data-screen="/"' in body and "track.js" in body, "page tagged + tracker loaded")
ok(n("SELECT COUNT(*) FROM events WHERE kind='view' AND screen='/' AND source='linkedin.com'") == 1, "view counted with source linkedin.com")
req("/", ua="Googlebot/2.1"); ok(n("SELECT COUNT(*) FROM events WHERE screen='/'") == 1, "bot not counted")
# a bot posing as a browser: opens a page, does nothing a person does
FAKE = "Mozilla/5.0 (Windows NT 10.0) Chrome"
req("/", ua=FAKE, ref="https://spam.test/")
req("/", sid=sadm); ok(n("SELECT COUNT(*) FROM events WHERE screen='/'") == 2, "admin not counted")
req("/@ref-acme"); ok(n("SELECT COUNT(*) FROM events WHERE screen='/@:handle' AND obj='ref-acme'") == 1, "referrer page counted as /@:handle")
req("/assets/kit.js"); req("/nope"); ok(n("SELECT COUNT(*) FROM events") == 3, "assets and 404s not counted")
# visitor path: refer -> signup -> check-email -> profile -> dashboard (same visitor)
for p_ in ["/refer", "/signup"]: req(p_)
# clicks
s, _, _ = req("/t", raw=json.dumps({"s": "/", "x": -120, "y": 640, "m": 0, "l": "Start referring →"}).encode()); ok(s == 204, "click beacon 204")
req("/t", raw=json.dumps({"s": "/", "x": 300, "y": 200, "m": 1, "l": "input:email"}).encode())
req("/t", raw=json.dumps({"s": "/evil", "x": 1, "y": 1}).encode()); req("/t", raw=b"not json"); req("/t", raw=json.dumps({"s": "/", "x": 99999, "y": 1}).encode())
ok(n("SELECT COUNT(*) FROM events WHERE kind='click'") == 2, "two valid clicks stored, junk refused")
# visitor ID changes per day, stable within day
v1 = store.visitor_id("1.2.3.4", UA); ok(v1 == store.visitor_id("1.2.3.4", UA) and v1 != store.visitor_id("1.2.3.5", UA), "visitor id stable per ip+ua")
# asks: candidate asks, referrer opens, refers
rid = store.run("INSERT INTO requests (referrer_id, candidate_id, created_at, name, email, source) VALUES (?,?,?,?,?, 'page')", (ref, cand, time.time() - 7200, "Cand", "cand@gmail.com"))
req(f"/dashboard/r/{rid}", sid=sref); r = store.q("SELECT * FROM requests WHERE id=?", (rid,), one=True)
ok(r["opened_at"] is not None, "opening an ask sets opened_at")
req(f"/dashboard/r/{rid}/status", sid=sref, data={"csrf": cref, "status": "referred"})
s, body, _ = req(f"/dashboard/r/{rid}", sid=sref); ok("How easy was it to decide and refer" in body, "referrer feedback after referring")
s, body, _ = req("/referrals?tab=sent", sid=scand); ok("You were referred. How did RefSort help?" in body, "candidate feedback after referred")
s, body, _ = req("/@ref-acme/thanks", sid=scand); ok("How easy was it to ask" in body, "feedback on thanks page")
s, _, h = req("/feedback", sid=scand, data={"csrf": ccand, "moment": "ask_sent", "score": "4", "comment": "Smooth <b>x</b>", "back": "/@ref-acme/thanks"})
ok(s == 303 and n("SELECT COUNT(*) FROM feedback WHERE score=4") == 1, "feedback saved")
req("/feedback", sid=scand, data={"csrf": ccand, "moment": "ask_sent", "score": "1", "back": "/"}); ok(n("SELECT COUNT(*) FROM feedback") == 1, "only once per moment")
req("/feedback", sid=scand, data={"csrf": ccand, "moment": "hack", "score": "9", "back": "/"}); ok(n("SELECT COUNT(*) FROM feedback") == 1, "bad feedback refused")
s, body, _ = req("/@ref-acme/thanks?thanks_feedback=1", sid=scand); ok("Thanks for telling us" in body and "How easy was it to ask" not in body, "thank-you replaces question")
req("/feedback", sid=scand, data={"csrf": "bad", "moment": "referred", "score": "5", "back": "/"}); ok(n("SELECT COUNT(*) FROM feedback") == 1, "csrf enforced")
# insights + heatmap
s, body, _ = req("/admin/insights", sid=sadm)
ok(s == 200 and "Referrer journey" in body and "Candidate journey" in body and "Are referrers answering" in body and "How people feel" in body, "insights page renders")
ok("Visits on phones" in body and "Visits on desktop" in body and "On phones" in body, "phone/desktop counts shown")
ok("spam.test" not in body and "<b>1</b><span>Set aside as likely bots" in body, "silent visitor set aside as a likely bot")
ok("earlier counts run low" in body, "says older counts run low until the signal has started")
for _ in range(2): req("/t", ua=FAKE, raw=json.dumps({"s": "/", "here": 1}).encode())
req("/t", ua="Googlebot/2.1", raw=json.dumps({"s": "/", "here": 1}).encode()); req("/t", sid=sadm, ua="Boss", raw=json.dumps({"s": "/", "here": 1}).encode())
ok(n("SELECT COUNT(*) FROM events WHERE kind='here'") == 1, "one 'here' per visitor a day; none from bots or admins")
b2 = req("/admin/insights", sid=sadm)[1]
ok("spam.test" in b2 and "<b>0</b><span>Set aside as likely bots" in b2 and "earlier counts run low" not in b2, "counted once they act like a person")
ok("linkedin.com" in body and "Smooth &lt;b&gt;x&lt;/b&gt;" in body and "4.0 / 5" in body, "sources, escaped comment, average shown")
ok(req("/admin/insights", sid=sref)[0] == 404 and req("/admin/heatmap", sid=sref)[0] == 404, "non-admin 404")
s, body, _ = req("/admin/heatmap?screen=/&device=desktop", sid=sadm)
ok(s == 200 and 'id="heat-frame"' in body and "[-120, 640]" in body and "Start referring" in body, "heatmap renders with point + label")
s, body, h = req("/?heatmap_frame=1", sid=sadm); ok(h["X-Frame-Options"] == "SAMEORIGIN" and "frame-ancestors 'self'" in h["Content-Security-Policy"] and "data-screen" not in body, "admin frame allowed, untracked")
s, body, h = req("/?heatmap_frame=1"); ok(h["X-Frame-Options"] == "DENY", "anonymous can't get framable page")
s, body, _ = req("/admin/heatmap?screen=/dashboard/r/:id", sid=sadm); ok("no page to draw on" in body, "per-person screen falls back to table")
for d in ("7", "90", "x"): ok(req(f"/admin/insights?days={d}", sid=sadm)[0] == 200, f"insights days={d}")
ok("Usage counts" in req("/privacy")[1], "privacy explains usage counts")
store.delete_user(cand); ok(n("SELECT COUNT(*) FROM feedback WHERE user_id=?", (cand,)) == 0, "deleting account removes feedback")
srv.shutdown()
