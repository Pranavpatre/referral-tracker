import os, sys, time, urllib.request
os.environ["REFERRAL_PLATFORM_HOME"] = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import store, server
store.db()
from http.server import ThreadingHTTPServer
import threading
srv = ThreadingHTTPServer(("127.0.0.1", 8827), server.App); threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:8827"
def get(p, ck=""):
    try:
        x = urllib.request.urlopen(urllib.request.Request(B + p, headers={"Cookie": ck})); return x.status, x.headers.get("Content-Type"), x.read().decode()
    except urllib.error.HTTPError as ex: return ex.code, "", ex.read().decode()
def ok(c, m): print(("PASS " if c else "FAIL ") + m)
T = time.time()
r = store.run("INSERT INTO users (email,pw_hash,name,created_at,email_verified,profile_done,gives_referrals,company,handle,title,linkedin_url,accepting) VALUES ('r@a.com','','Ravi Kumar',?,1,1,1,'Acme','ravi','Engineer','https://www.linkedin.com/in/r',1)", (T,))
store.run("INSERT INTO users (email,pw_hash,name,created_at,email_verified,profile_done,gives_referrals,company,handle,linkedin_url,accepting) VALUES ('h@a.com','','Hid Den',?,0,1,1,'Acme','hidden','https://www.linkedin.com/in/h',1)", (T,))
s, ct, body = get("/robots.txt")
ok(s == 200 and ct.startswith("text/plain") and "Disallow: /account" in body and "Disallow: /messages" in body and "Sitemap: " in body
   and "Disallow: /t\n" not in body, "robots.txt blocks private pages, names the sitemap")
s, ct, body = get("/sitemap.xml")
ok(s == 200 and "xml" in ct and "/get-referred" not in body and "/broadcasts" not in body and "/@ravi</loc>" not in body and "/@hidden" not in body, "sitemap: no page whose owner hasn't confirmed a work email")
store.run("UPDATE users SET work_email='r@acme.com', work_verified=1 WHERE id=?", (r,)); s, ct, body = get("/sitemap.xml")
ok("/@ravi</loc>" in body and "/@hidden" not in body, "sitemap: homepage, legal and confirmed, open referrer pages only")
s, _, body = get("/")
ok('name="description"' in body and 'rel="canonical"' in body and 'noindex' not in body, "home: description + canonical, indexable")
s, _, body = get("/@ravi")
ok("Ask Ravi Kumar, Engineer at Acme, for a referral" in body and 'og:title' in body and "noindex" not in body, "referrer page: own description")
s, _, body = get("/login")
ok('content="noindex"' in body, "login is noindex")
ck = f"sid={store.new_session(r)}"
s, _, body = get("/referrals", ck)
ok('content="noindex"' in body and 'rel="canonical"' not in body, "signed in: noindex")
s, _, body = get("/terms")
ok('rel="canonical"' in body and "noindex" not in body, "terms indexable")
srv.shutdown()
