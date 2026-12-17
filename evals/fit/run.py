"""Measure the website's fit check against made-up asks with known answers.

    python evals/fit/run.py                    # the basic keyword match (free)
    python evals/fit/run.py --engine claude    # the AI check: needs a Claude sign-in or key, and costs money
    python evals/fit/run.py --half train       # only the half it's fine to tune on
    python evals/fit/run.py --show             # list the wrong answers (train half only)

It runs the real fitcheck.run() on a temporary database. Results go to evals/fit/out/ (not kept in git).
"""
import argparse, collections, json, math, os, pathlib, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent
os.environ["REFERRAL_PLATFORM_HOME"] = tempfile.mkdtemp()
sys.path[:0] = [str(HERE), str(HERE.parent.parent / "platform")]
import fitcheck, store  # noqa: E402
from cases import CASES  # noqa: E402
from roles import ROLES  # noqa: E402

ORDER = {"no_match": 0, "needs_info": 1, "possible": 2, "strong": 3}


def pdf(text):
    """A one-page PDF that the site's reader can read, so this measures the judging and not the PDF reading."""
    esc = text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)").encode("latin-1", "replace")
    stream = b"BT /F1 10 Tf 40 780 Td (" + esc + b") Tj ET"
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate([b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                           b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 9000 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
                           b"<</Length %d>>\nstream\n" % len(stream) + stream + b"\nendstream",
                           b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"], 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    return (out + b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offs)
            + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % x)


def interval(k, n):
    """95% Wilson interval, as whole percentages."""
    if not n:
        return 0, 0
    z, p = 1.96, k / n
    m, h = (p + z * z / (2 * n)) / (1 + z * z / n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(100 * (m - h)), round(100 * (m + h))


used = threading.local()


def count_tokens():
    """Keep each call's token use and the model that answered, so the cost is measured and not guessed."""
    from anthropic.resources.messages import Messages
    real = Messages.parse

    def parse(self, **kw):
        r = real(self, **kw)
        u = r.usage
        used.calls = getattr(used, "calls", []) + [dict(
            model=r.model, stop=r.stop_reason, input=u.input_tokens, output=u.output_tokens,
            cache_read=u.cache_read_input_tokens or 0, cache_write=u.cache_creation_input_tokens or 0)]
        return r
    Messages.parse = parse


def costly_mistakes(pairs):
    """The errors that matter most to a referrer, from (right, given) verdicts. Asks with too little information are left out."""
    xs = [(x, y) for x, y in pairs if x != "needs_info"]
    poor, best = [y for x, y in xs if x == "no_match"], [y for x, y in xs if x == "strong"]
    print(f"  poor fits shown as strong (the worst mistake)  {poor.count('strong')} of {len(poor)}")
    print(f"  strong people not shown as a fit               {sum(y in ('no_match', 'needs_info') for y in best)} of {len(best)}")
    rank = {"no_match": 0, "possible": 1, "strong": 2}
    ks = [(rank[x], rank[y]) for x, y in xs if y in rank]
    a, b = collections.Counter(x for x, _ in ks), collections.Counter(y for _, y in ks)
    chance = sum(a[i] * b[j] * (i - j) ** 2 for i in a for j in b) / max(1, len(ks))
    if chance:  # quadratic weighted kappa: a miss by two steps counts four times a miss by one
        print(f"  agreement on the order (1 is perfect, 0 chance) {1 - sum((x - y) ** 2 for x, y in ks) / chance:.2f}")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--engine", choices=["basic", "claude"], default="basic")
    a.add_argument("--half", choices=["train", "test"])
    a.add_argument("--show", action="store_true")
    a.add_argument("--only", help="a few ids, separated by commas")
    a.add_argument("--keep", action="store_true", help="keep the answers already in the results file and only ask for the missing ones")
    a.add_argument("--name", help="name of the results file (default: the engine)")
    a = a.parse_args()
    if a.engine == "basic":
        fitcheck._claude_available = lambda: False
    elif not fitcheck._claude_available():
        sys.exit("No Claude sign-in or key found. Run `ant auth login`, or set ANTHROPIC_API_KEY.")
    else:
        count_tokens()
    store.db()
    ref = store.run("INSERT INTO users (email, pw_hash, name, created_at, company, title, gives_referrals) "
                    "VALUES ('r@example.test','','Robin Example',?,'Northwind Labs','Engineer',1)", (time.time(),))
    store.save_roles(ref, ROLES)
    (store.data_dir() / "resumes").mkdir(exist_ok=True)
    todo = [k for k in CASES if (not a.half or k["half"] == a.half) and (not a.only or k["id"] in a.only.split(","))]

    def one(k):
        f = ""
        if k["resume"]:
            f = k["id"] + ".pdf"
            (store.data_dir() / "resumes" / f).write_bytes(pdf(k["resume"]))
        rid = store.run("INSERT INTO requests (referrer_id, candidate_id, created_at, name, email, current_title, current_company, years_exp, location, "
                        "role_id, job_url, cover_letter, resume_file, source) VALUES (?,0,?,'Sam Example','s@example.test',?,?,?,?,?,?,?,?,?)",
                        (ref, time.time(), k["title"], k["company"], k["years"], k["city"], k["role"], k["url"], k["note"], f,
                         "linkedin" if k["way"] == "dm" else "page"))
        t, used.calls = time.time(), []
        r = fitcheck.run(rid)
        engine = store.q("SELECT fit_engine FROM requests WHERE id=?", (rid,), one=True)["fit_engine"]
        top = r["role"]["id"] if r.get("role") else (r["alternatives"][0]["role_id"] if r["alternatives"] else "")
        return dict(id=k["id"], half=k["half"], way=k["way"], kind=k["kind"], expect=k["expect"], got=r["verdict"], fit=r["fit"],
                    best=k["best"], top=top, seconds=round(time.time() - t, 1), why=k["why"], engine=engine, calls=used.calls, result=r)

    saved = HERE / "out" / f"{a.name or a.engine}.json"
    kept = {r["id"]: r for r in json.loads(saved.read_text())} if a.keep and saved.exists() else {}
    order = [k["id"] for k in todo]
    todo = [k for k in todo if k["id"] not in kept]
    with ThreadPoolExecutor(1 if a.engine == "basic" else 5) as ex:
        rows = [kept[i] for i in order if i in kept] + list(ex.map(one, todo))
    failed = [r for r in rows if r["engine"] != a.engine]  # the check itself broke: not a wrong answer, so not scored
    rows = [r for r in rows if r["engine"] == a.engine]
    for r in failed:
        print(f"NOT SCORED {r['id']}: the {a.engine} check failed: {r['result']['flags'][-1]}")
    if not rows:
        sys.exit(1)
    out = HERE / "out"
    out.mkdir(exist_ok=True)
    (out / f"{a.name or a.engine}.json").write_text(json.dumps(rows, indent=1))

    def share(name, xs, good):
        n, g = len(xs), sum(map(good, xs))
        lo, hi = interval(g, n)
        print(f"  {name:46} {g:>2}/{n:<3} {100 * g / n if n else 0:3.0f}%   (likely {lo}-{hi}%)")

    worth = lambda v: v in ("strong", "possible")
    print(f"\n{a.engine}: {len(rows)} asks")
    share("exactly the right verdict", rows, lambda r: r["got"] == r["expect"])
    share("good candidates shown as a fit", [r for r in rows if worth(r["expect"])], lambda r: worth(r["got"]))
    share("poor fits kept out", [r for r in rows if r["expect"] == "no_match"], lambda r: not worth(r["got"]))
    share("too-little-information asks spotted", [r for r in rows if r["expect"] == "needs_info"], lambda r: r["got"] == "needs_info")
    share("right open role suggested when none was picked", [r for r in rows if r["best"]], lambda r: r["top"] == r["best"])
    pairs = [(x, y) for x in rows for y in rows if x["expect"] == "strong" and y["expect"] in ("no_match", "needs_info")]
    print(f"  strong candidate ranked above a poor one       {100 * sum((x['fit'] > y['fit']) + .5 * (x['fit'] == y['fit']) for x, y in pairs) / max(1, len(pairs)):.0f}% of pairs")
    costly_mistakes([(r["expect"], r["got"]) for r in rows])
    for w in ("page", "dm"):
        share({"page": "right verdict: asked on the page", "dm": "right verdict: LinkedIn messages"}[w], [r for r in rows if r["way"] == w], lambda r: r["got"] == r["expect"])
    calls = [c for r in rows + failed for c in r["calls"]]
    if calls:
        t = {k: sum(c[k] for c in calls) for k in ("input", "output", "cache_read", "cache_write")}
        # Claude Sonnet 5.5, dollars per million tokens
        cost = (t["input"] * 2 + t["output"] * 10 + t["cache_read"] * .1 + t["cache_write"] * 2.5) / 1e6
        secs = sorted(r["seconds"] for r in rows)
        print(f"  {len(calls)} calls to {sorted({c['model'] for c in calls})}, {t}, about ${cost:.2f}; typical wait {secs[len(secs) // 2]}s, longest {secs[-1]}s")
    print("\n  expected -> given:", dict(sorted(collections.Counter(f"{r['expect']} -> {r['got']}" for r in rows).items())))
    if a.show:
        for r in rows:
            if r["half"] == "train" and r["got"] != r["expect"]:
                s = r["result"]
                print(f"\n{r['id']} [{r['kind']}] should be {r['expect']}, got {r['got']} ({r['fit']}). {r['why']}\n   {s['reason'] or s['alternatives'][:1]} {s['flags']}")


if __name__ == "__main__":
    main()
