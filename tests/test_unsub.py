"""Unsubscribe from an email: a signed link that works without signing in, a button to confirm, and the mail itself."""
src = open('test_bcast.py').read().split("# 1. delete account")[0].replace("8803", "8818")
exec(src)
import email, mailer as M
rid, rs, rc = user("ann@acme.com", 1, 1, "ann", "Acme")
cid, cs, cc = user("cam@x.com", 1, 0)
col = lambda c, i: store.q(f"SELECT {c} FROM users WHERE id = ?", (i,), one=True)[0]
url = server.unsub_url(rid, "asks", "http://x").replace("http://x", "")
b = txt(send(url)); ok(send(url)[0] == 200 and "Stop emails to an•••@acme.com about new referral requests" in b and '<button class="btn">Unsubscribe</button>' in b,
                       "the link opens a page with a button, no sign-in needed")
ok(col("notify_asks", rid) == 1, "opening the link alone changes nothing (mail scanners open links)")
s_ = send(url, {})
ok(s_[0] == 200 and "You're unsubscribed" in txt(s_) and col("notify_asks", rid) == 0 and col("notify_updates", rid) == 1, "the button turns off those emails only")
u2 = server.unsub_url(cid, "updates", "http://x").replace("http://x", "")
send(u2, {}); ok(col("notify_updates", cid) == 0, "a job seeker's updates too")
bad = url.replace("w=asks", "w=updates")
ok(send(bad)[0] == 400 and send(bad, {})[0] == 400 and col("notify_updates", rid) == 1, "a changed link doesn't work")
ok(send(f"/unsubscribe?u={cid}&w=asks&t={server.store.sign('unsub', rid, 'asks')}", {})[0] == 400, "nor one for someone else")
ok(send("/unsubscribe")[0] == 400, "nor no link")
ok("Disallow: /unsubscribe" in txt(send("/robots.txt")), "kept out of search")

# the email: a plain part, an HTML part with "Unsubscribe" as the link, and the header mail apps use
got = {}
class S:
    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def starttls(self, **k): pass
    def login(self, *a): pass
    def send_message(self, m): got["m"] = m
M.smtplib.SMTP = S
os.environ["SMTP_HOST"] = "smtp.test"
link = server.unsub_url(rid, "asks", "https://refsort.com")
M.send_now("ann@acme.com", "New referral request", f"Hi Ann,\n\nSee it: https://refsort.com/dashboard/r/1\n\nUnsubscribe: {link}\n")
m = got["m"]
plain = m.get_body(("plain",)).get_content(); htm = m.get_body(("html",)).get_content()
ok(m["List-Unsubscribe"] == f"<{link}>" and m["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click", "the header for the mail app's own button")
ok(f'>Unsubscribe</a>' in htm and link.replace("&", "&amp;") in htm and "Stop these emails" not in htm, "HTML: the word Unsubscribe is the link")
ok('<a href="https://refsort.com/dashboard/r/1">' in htm, "other links stay clickable")
ok(plain.strip().endswith(f"Unsubscribe: {link}"), "plain text keeps the address")
M.send_now("x@y.z", "Reset your password", "Hi,\n\nReset: https://refsort.com/reset?t=1\n")
ok(got["m"]["List-Unsubscribe"] is None and got["m"].get_body(("html",)) is None, "account emails have no unsubscribe")
del os.environ["SMTP_HOST"]
