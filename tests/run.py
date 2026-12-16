"""Run every website test, each against its own empty data folder.

    pip install pillow pypdf cryptography
    python tests/run.py                 # all
    python tests/run.py chat door       # some
    python tests/run.py --offline       # skip the ones that call real job boards

Each test file starts the server on a local port and prints PASS or FAIL lines. The people in them are made up.
"""
import pathlib, re, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
NETWORK = {"careers"}  # looks up real companies on public job boards

names = [a for a in sys.argv[1:] if not a.startswith("-")] or sorted(p.stem[5:] for p in HERE.glob("test_*.py"))
if "--offline" in sys.argv:
    names = [n for n in names if n not in NETWORK]
bad = 0
for n in names:
    with tempfile.TemporaryDirectory() as data:
        p = subprocess.run([sys.executable, f"test_{n}.py", data], cwd=HERE, capture_output=True, text=True, timeout=300)
    out = p.stdout + p.stderr
    passed = len(re.findall(r"^PASS", out, re.M))
    failed = re.findall(r"^FAIL.*", out, re.M)
    broken = p.returncode != 0 or "Traceback" in out or not passed
    print(f"{n:10} {passed} passed, {len(failed)} failed{'  (stopped early)' if broken else ''}", flush=True)
    if failed or broken:
        bad += 1
        print("\n".join(failed) + (out[-2500:] if broken else ""))
print("ALL PASSED" if not bad else f"{bad} test file(s) failed")
sys.exit(1 if bad else 0)
