"""Resumes are read whatever made the PDF; a scan, a locked file or a broken one never breaks the check."""
import io, os, pathlib, sys, time
os.environ["REFERRAL_PLATFORM_HOME"] = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import fitcheck, store
from PIL import Image
from pypdf import PdfReader, PdfWriter
fitcheck._claude_available = lambda: False
def ok(c, m): print(("PASS " if c else "FAIL ") + m)
HERE = pathlib.Path("resumes")
for f in ("chrome", "standard-font", "embedded-font"):
    t = fitcheck.pdf_text((HERE / f"{f}.pdf").read_bytes())
    ok({"senior", "backend", "engineer", "payments", "postgres", "kafka", "settlement"} <= fitcheck._words(t), f"reads a {f} PDF")
def locked(user):
    w = PdfWriter(clone_from=PdfReader(HERE / "chrome.pdf")); w.encrypt(user, "owner", algorithm="AES-256")
    b = io.BytesIO(); w.write(b); return b.getvalue()
ok("Kestrel" in fitcheck.pdf_text(locked("")), "reads a PDF locked against editing")
ok(fitcheck.pdf_text(locked("secret")) == "", "needs a password: no text, no crash")
b = io.BytesIO(); Image.new("RGB", (600, 800), "white").save(b, "PDF"); scan = b.getvalue()
ok(fitcheck.pdf_text(scan).strip() == "", "a scan has no text")
ok(fitcheck.pdf_text(b"%PDF-1.4 rubbish") == "" and fitcheck.pdf_text(b"") == "", "a broken file: no text, no crash")
w = PdfWriter(clone_from=PdfReader(HERE / "chrome.pdf"))
for _ in range(200): w.add_page(w.pages[0])
b = io.BytesIO(); w.write(b); t0 = time.time(); n = len(fitcheck.pdf_text(b.getvalue()))
ok(0 < n <= 20000 and time.time() - t0 < 10, "a very long PDF is cut off")
real, fitcheck.READER = fitcheck.READER, pathlib.Path(sys.argv[1]) / "slow.py"
fitcheck.READER.write_text("import time; time.sleep(60)")
run = fitcheck.subprocess.run
fitcheck.subprocess.run = lambda *a, **k: run(*a, **{**k, "timeout": 1}); t0 = time.time()
ok(fitcheck.pdf_text(scan) == "" and time.time() - t0 < 5, "a file that hangs the reader is given up on")
fitcheck.subprocess.run, fitcheck.READER = run, real

store.db(); (store.data_dir() / "resumes").mkdir(exist_ok=True)
ref = store.run("INSERT INTO users (email,pw_hash,name,created_at,company,title) VALUES ('r@example.test','','Robin',?,'Acme','Engineer')", (time.time(),))
store.save_roles(ref, [dict(id="1", title="Senior Backend Engineer, Payments", team="Payments", location="", url="",
                            description="Run the payments ledger in Go and Postgres: settlement, reconciliation, Kafka, on-call. 5+ years.")])
def ask(data):
    (store.data_dir() / "resumes" / "a.pdf").write_bytes(data)
    rid = store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,current_title,years_exp,role_id,cover_letter,resume_file) "
                    "VALUES (?,0,?,'Sam','s@example.test','Senior Backend Engineer','7','1','Please refer me.','a.pdf')", (ref, time.time()))
    return fitcheck.run(rid)
r = ask((HERE / "chrome.pdf").read_bytes())
ok(r["verdict"] == "strong" and not any("resume" in m for m in r["missing_info"]), f"a fitting resume counts: {r['verdict']} {r['fit']}")
r = ask(scan)
ok(r["verdict"] != "strong" and any("no readable text" in m for m in r["missing_info"]), "an unreadable resume is pointed out to the referrer")
