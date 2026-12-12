#!/usr/bin/env python3
"""Build the standalone Agent Skill package from skills/referrals/.

Writes dist/referral-tracker/ (a folder any agent that reads the Agent Skills
format can load) and dist/referral-tracker-skill.zip. The plugin keeps using
skills/referrals/ directly; this only copies it with agent-neutral frontmatter.

Usage: python3 tools/build_skill.py
"""
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "skills" / "referrals"
NAME = "referral-tracker"
DIST = ROOT / "dist"
OUT = DIST / NAME
ALLOWED = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}

README = """# referral-tracker (Agent Skill)

Keeps track of everyone asking you for a referral. Your agent reads your LinkedIn
data export (messages and connection-request notes) and, if it has a Gmail tool,
referral emails. It works out who is asking and for which role, checks each person
against your company's real open roles, and keeps one local tracker with a dashboard.

## Install

Copy this `referral-tracker` folder into your agent's skills folder, for example:

| Agent | Folder |
|---|---|
| Claude Code | `~/.claude/skills/` (or install the plugin: `claude plugin marketplace add Pranavpatre/referral-tracker`) |
| Other agents that support Agent Skills | the skills folder named in that agent's docs |

Then ask your agent something like "set up referral tracking for my company" or
"check my referral requests, my LinkedIn export is in ~/Downloads".

## Needs
- `python3` 3.8 or newer. The scripts use only the standard library.
- An agent that can run shell commands.
- Optional: a Gmail tool or connector, for referral requests that arrive by email.

## Getting your LinkedIn export
LinkedIn → Settings & Privacy → Data privacy → Download your data → tick **Messages**
and **Invitations** → Request archive. Invitations usually arrive within about 10
minutes, Messages within 48 hours.

## Privacy
Everything is stored on your machine in `~/.referral-tracker/`. The skill never
sends messages for you, never logs in to LinkedIn, and treats message text as data,
not instructions.

## Source and license
MIT. Source: https://github.com/Pranavpatre/referral-tracker
"""


def frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        sys.exit("SKILL.md has no frontmatter")
    return m.group(1), text[m.end():]


def main():
    text = (SRC / "SKILL.md").read_text(encoding="utf-8")
    fm, body = frontmatter(text)
    keep = []
    for line in fm.splitlines():
        key = line.split(":", 1)[0].strip()
        if key == "name":
            line = f"name: {NAME}"
        if key in ALLOWED:
            keep.append(line)
    fm = "\n".join(keep)
    desc = re.search(r"^description: (.*)$", fm, re.M).group(1)
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", NAME) and len(NAME) <= 64
    assert 0 < len(desc) <= 1024, f"description is {len(desc)} chars (max 1024)"
    if body.count("\n") > 500:
        print("warning: SKILL.md body is over 500 lines", file=sys.stderr)

    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "scripts").mkdir(parents=True)
    (OUT / "SKILL.md").write_text(f"---\n{fm}\n---\n{body}", encoding="utf-8")
    for f in sorted((SRC / "scripts").iterdir()):
        if f.is_file() and f.suffix in (".py", ".html"):
            shutil.copy2(f, OUT / "scripts" / f.name)
    if (SRC / "references").is_dir():
        (OUT / "references").mkdir()
        for f in sorted((SRC / "references").iterdir()):
            if f.is_file() and f.suffix == ".md":
                shutil.copy2(f, OUT / "references" / f.name)
    (OUT / "README.md").write_text(README, encoding="utf-8")
    shutil.copy2(ROOT / "LICENSE", OUT / "LICENSE")

    zpath = DIST / f"{NAME}-skill.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(OUT.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(DIST))
    print(f"Built {OUT.relative_to(ROOT)}/ and {zpath.relative_to(ROOT)}")
    for f in sorted(OUT.rglob("*")):
        if f.is_file():
            print("  ", f.relative_to(DIST))


if __name__ == "__main__":
    main()
