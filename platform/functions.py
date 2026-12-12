"""Work out a job function from a title (and team), for people and for roles.

Used to show a signed-in person the roles that match their own function on a
referrer's page. Keyword rules on purpose: fast, predictable, no API key.
A title can belong to more than one function ("Growth Program Manager" is both
growth and operations); a person sees a role when any function overlaps.
"""
import re

# (key, label, patterns). Patterns are matched case-insensitively against the title.
FUNCTIONS = [
    ("growth", "growth & marketing", [
        r"\bgrowth\b", r"\bmarketing\b", r"\bmarketer\b", r"\bbrand\b", r"\bdemand gen", r"\blifecycle\b",
        r"\buser acquisition\b", r"\bseo\b", r"\bcontent\b", r"\bcommunity\b", r"\bcommunications?\b",
        r"\bpublic relations\b", r"\bsocial media\b", r"\bgo[- ]to[- ]market\b", r"\bgtm\b", r"\bevents?\b"]),
    ("product", "product", [
        r"\bproduct manag", r"\bproduct (lead|owner|director|head)\b", r"\b(head|vp|director),? (of )?product\b",
        r"\bpm\b", r"\bapm\b", r"\bproduct operations\b", r"\bproduct management\b"]),
    ("design", "design", [r"\bdesign(er|ers)?\b", r"\bux\b", r"\bui\b"]),
    ("engineering", "engineering", [
        r"\bengineer(s|ing)?\b", r"\bdeveloper\b", r"\bswe\b", r"\bsde\b", r"\bdevops\b", r"\bsre\b",
        r"\bsite reliability\b", r"\barchitect(ure)?\b", r"\bprogrammer\b", r"\bcto\b", r"\btech lead\b",
        r"\bfull[- ]stack\b", r"\bbackend\b", r"\bfrontend\b"]),
    ("data", "data & analytics", [
        r"\bdata scien", r"\banalyst\b", r"\banalytics\b", r"\bdata engineer", r"\bbusiness intelligence\b"]),
    ("research", "research", [r"\bresearch", r"\bscientist\b"]),
    ("sales", "sales & partnerships", [
        r"\bsales\b", r"\baccount (executive|manager)\b", r"\bbusiness development\b", r"\bbd\b",
        r"\bpartnerships?\b", r"\bengagement manager\b", r"\bsolutions (architect|engineer)",
        r"\bcustomer success\b", r"\brevenue\b", r"\bgtm\b", r"\bgo[- ]to[- ]market\b"]),
    ("operations", "strategy & operations", [
        r"\boperations\b", r"\bops\b", r"\bstrateg(y|ic|ist)\b", r"\bprogram (manager|lead)\b",
        r"\bchief of staff\b", r"\bconsult(ant|ing)\b", r"\bprojects? lead\b", r"\bbizops\b"]),
    ("finance", "finance", [
        r"\bfinance\b", r"\bfinancial\b", r"\baccounting\b", r"\baccountant\b", r"\bpayroll\b",
        r"\bcontroller\b", r"\bfp&a\b", r"\btax\b", r"\btreasury\b", r"\bcfo\b"]),
    ("legal", "legal & policy", [
        r"\blegal\b", r"\bcounsel\b", r"\bpolicy\b", r"\bcompliance\b", r"\bagc\b", r"\battorney\b",
        r"\blawyer\b", r"\bcontracts\b", r"\bsubcontracts\b"]),
    ("people", "people & recruiting", [
        r"\bhr\b", r"\bpeople\b", r"\brecruit(er|ing|ment)?\b", r"\btalent\b", r"\bworkplace\b"]),
]
# Words that describe a setting more than a job ("Web Designer, Brand", "Solutions Architecture, GTM").
# They count only when nothing else in the title decides the function.
WEAK = {r"\bbrand\b", r"\bgtm\b", r"\bgo[- ]to[- ]market\b", r"\bevents?\b", r"\bcontent\b", r"\bcommunity\b",
        r"\bpolicy\b", r"\brevenue\b"}
LABELS = {k: label for k, label, _ in FUNCTIONS}
_COMPILED = [(k, [re.compile(p, re.I) for p in pats if p not in WEAK],
              [re.compile(p, re.I) for p in pats if p in WEAK]) for k, _, pats in FUNCTIONS]


def functions_of(*texts):
    """Set of function keys that the given texts (title first, then team) point to."""
    found = set()
    for text in texts:
        if not text:
            continue
        for key, strong, _ in _COMPILED:
            if any(p.search(text) for p in strong):
                found.add(key)
        if not found:
            for key, _, weak in _COMPILED:
                if any(p.search(text) for p in weak):
                    found.add(key)
        if found:  # the title decides; the team is only a fallback
            break
    return found


def label(keys):
    names = [LABELS[k] for k, _, _ in FUNCTIONS if k in keys]
    return " and ".join(names) if len(names) <= 2 else ", ".join(names[:-1]) + " and " + names[-1]


def matching_roles(roles, person_title, person_team=""):
    """(function keys, roles whose function overlaps the person's). Keys empty: can't tell."""
    mine = functions_of(person_title, person_team)
    if not mine:
        return set(), roles
    return mine, [r for r in roles if functions_of(r["title"], r["team"]) & mine]
