"""Compare the fit check with a public set of resume and job pairs labelled No Fit, Potential Fit or Good Fit.

    python evals/fit/public.py test.csv --engine claude --each 10

test.csv comes from huggingface.co/datasets/cnamuangtoun/resume-job-description-fit. It states no licence and doesn't say
how the labels were made, so it stays out of this repository and is a second opinion, not the truth.
Needs: pip install reportlab. Resumes that contain an email address or phone number are skipped.
"""
import argparse, collections, csv, io, json, os, pathlib, random, re, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from xml.sax.saxutils import escape

HERE = pathlib.Path(__file__).resolve().parent
os.environ["REFERRAL_PLATFORM_HOME"] = tempfile.mkdtemp()
sys.path[:0] = [str(HERE), str(HERE.parent.parent / "platform")]
import fitcheck, store  # noqa: E402
import run as base  # noqa: E402
from reportlab.lib.styles import getSampleStyleSheet  # noqa: E402
from reportlab.platypus import Paragraph, SimpleDocTemplate  # noqa: E402

WANT = {"No Fit": "no_match", "Potential Fit": "possible", "Good Fit": "strong"}


def pdf(text):
    b = io.BytesIO()
    parts = [p for p in re.split(r"\n+|(?<=\.)\s{2,}", text) if p.strip()]
    SimpleDocTemplate(b).build([Paragraph(escape(p), getSampleStyleSheet()["BodyText"]) for p in parts])
    return b.getvalue()


def main():
    a = argparse.ArgumentParser()
    a.add_argument("csv")
    a.add_argument("--engine", choices=["basic", "claude"], default="basic")
    a.add_argument("--each", type=int, default=10)
    a = a.parse_args()
    if a.engine == "basic":
        fitcheck._claude_available = lambda: False
    else:
        base.count_tokens()
    csv.field_size_limit(10 ** 9)
    contact = re.compile(r"[\w.]+@[\w.]+\.\w+|\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}")
    pairs = [r for r in csv.DictReader(open(a.csv, encoding="utf-8")) if not contact.search(r["resume_text"])]
    random.Random(7).shuffle(pairs)
    todo, seen = [], set()
    for label in WANT:
        n = 0
        for r in pairs:
            if n < a.each and r["label"] == label and r["resume_text"] not in seen:
                seen.add(r["resume_text"])
                todo.append(r)
                n += 1
    store.db()
    ref = store.run("INSERT INTO users (email, pw_hash, name, created_at, company, title, gives_referrals) "
                    "VALUES ('r@example.test','','Robin Example',?,'the company','Employee',1)", (time.time(),))
    (store.data_dir() / "resumes").mkdir(exist_ok=True)
    store.save_roles(ref, [dict(id=f"j{i}", title="Role as described below", team="", location="", url="",
                                description=r["job_description_text"]) for i, r in enumerate(todo)])
    fitcheck.shortlist = lambda *x, **k: []  # one job per person here, so no other roles to compare

    def one(i):
        (store.data_dir() / "resumes" / f"{i}.pdf").write_bytes(pdf(todo[i]["resume_text"]))
        rid = store.run("INSERT INTO requests (referrer_id, candidate_id, created_at, name, email, role_id, cover_letter, resume_file) "
                        "VALUES (?,0,?,'Sam Example','s@example.test',?,'Please refer me for this role.',?)", (ref, time.time(), f"j{i}", f"{i}.pdf"))
        base.used.calls = []
        r = fitcheck.run(rid)
        engine = store.q("SELECT fit_engine FROM requests WHERE id=?", (rid,), one=True)["fit_engine"]
        return dict(i=i, label=todo[i]["label"], got=r["verdict"], fit=r["fit"], engine=engine, calls=base.used.calls, result=r,
                    resume=todo[i]["resume_text"], job=todo[i]["job_description_text"])

    with ThreadPoolExecutor(1 if a.engine == "basic" else 5) as ex:
        rows = list(ex.map(one, range(len(todo))))
    (HERE / "out").mkdir(exist_ok=True)
    (HERE / "out" / f"public-{a.engine}.json").write_text(json.dumps(rows, indent=1))
    ok = [r for r in rows if r["engine"] == a.engine]
    print(f"{a.engine}: {len(ok)} of {len(rows)} scored; same answer as the label: {sum(WANT[r['label']] == r['got'] for r in ok)}")
    for label in WANT:
        xs = [r for r in ok if r["label"] == label]
        print(f"  {label:14} average {sum(r['fit'] for r in xs) / max(1, len(xs)):3.0f}  {dict(collections.Counter(r['got'] for r in xs))}")
    cost = sum((c["input"] * 2 + c["output"] * 10) / 1e6 for r in rows for c in r["calls"])
    print(f"  about ${cost:.2f}")


if __name__ == "__main__":
    main()
