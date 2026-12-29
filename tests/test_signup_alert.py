"""The admins get an email as soon as an account is made, however the person signs up."""
exec(open("test_insights.py").read().split("ref, sref, cref = user(")[0].replace("8792", "8804"))
sent = []; mailer.send = lambda *a: sent.append(a)
mine = lambda: [m for m in sent if m[0] == "boss@admin.test"]
def signup(email, **k): server._hits.clear(); sent.clear(); return req("/signup", data=dict(email=email, password="password123", **k))
s, _, hd = signup("ana@x.com", next="/dashboard")
ok(s == 303 and len(mine()) == 1, "email sign-up: one alert, and they carry on")
_, sub, body = mine()[0]
ok("ana@x.com" in sub and "not confirmed yet" in body and "to refer people" in body and "Accounts so far: 1" in body and "/admin" in body, "it says who, how, why and how many")
ok([m[0] for m in sent].count("ana@x.com") == 1 and "sign-up" not in [m for m in sent if m[0] == "ana@x.com"][0][1], "they still get their own confirm email, not the alert")
signup("ana@x.com"); ok(not mine(), "an address that already has an account: no alert")
signup("bad"); ok(not mine(), "a refused sign-up: no alert")
sent.clear(); server._hits.clear(); req("/login", data=dict(email="ana@x.com", password="password123")); ok(not mine(), "logging in: no alert")
signup("cy@x.com", next="/@ref-acme/ask?role=1"); ok("to get referred" in mine()[0][2] and "ref-acme" not in mine()[0][2], "came to ask someone: says so without naming whose page")
signup("di@x.com", next="/get-referred"); ok("to get referred" in mine()[0][2], "job seeker")
signup("boss@admin.test"); ok(not any("New RefSort sign-up" in m[1] for m in sent), "no alert about your own account")
# Google and LinkedIn: straight to the shared sign-in step, with the web request faked
class Fake(server.App):
    def __init__(self): self.headers = {"User-Agent": UA}; self.path = "/"; self.command = "GET"
    client_ip = lambda self: "9.9.9.9"; base_url = lambda self: "https://example.test"
    send_response = send_header = lambda self, *a: None; end_headers = lambda self: None
for provider, word in (("google", "Google"), ("linkedin", "LinkedIn")):
    sent.clear(); server._hits.clear(); Fake().sign_in_with(provider, "s-" + provider, provider + "@x.com", "Eve\nBcc: Example", "/dashboard")
    ok(len(mine()) == 1 and f"Signed up with: {word}" in mine()[0][2] and "Name: Eve Bcc: Example\n" in mine()[0][2], f"{word}: one alert, name on one line")
    sent.clear(); Fake().sign_in_with(provider, "s-" + provider, provider + "@x.com", "Eve", ""); ok(not mine(), f"{word}: signing in again sends nothing")
def broken(to, *a):
    if to == "boss@admin.test": raise RuntimeError("mail down")
mailer.send = broken; server._hits.clear()
ok(req("/signup", data=dict(email="fi@x.com", password="password123"))[0] == 303, "a failing alert never blocks the sign-up")
server.ADMIN_EMAILS = set(); mailer.send = lambda *a: sent.append(a); signup("gi@x.com"); ok(len(sent) == 1, "no admins set: only their confirm email")
