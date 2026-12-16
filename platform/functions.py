"""Work out a job function from a title (and team), for people and for roles.

Used to show a signed-in person the roles that fit them first (their function,
then their location) on a referrer's page. Keyword rules on purpose: fast, predictable, no API key.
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


INDIA_CITIES = ("Bengaluru", "Mumbai", "Delhi", "Gurugram", "Noida", "Hyderabad", "Pune", "Chennai", "Kolkata", "Ahmedabad",
                "Jaipur", "Chandigarh", "Kochi", "Thiruvananthapuram", "Coimbatore", "Indore", "Bhubaneswar", "Lucknow",
                "Nagpur", "Vadodara", "Surat", "Visakhapatnam", "Mysuru", "Mangaluru", "Goa", "Bhopal", "Dehradun",
                "Vijayawada", "Madurai", "Ranchi", "Patna", "Guwahati", "Nashik", "Rajkot", "Kanpur")
_INDIA = {c.lower() for c in INDIA_CITIES}
_SAME = {"bangalore": "bengaluru", "bombay": "mumbai", "gurgaon": "gurugram", "new delhi": "delhi", "madras": "chennai",
         "calcutta": "kolkata", "trivandrum": "thiruvananthapuram", "cochin": "kochi", "mysore": "mysuru",
         "nyc": "new york", "new york city": "new york", "sf": "san francisco", "usa": "united states", "us": "united states",
         "u.s.": "united states", "uk": "united kingdom", "uae": "united arab emirates"}
_COUNTRY_OF = {"london": "united kingdom", "dubai": "united arab emirates", "new york": "united states", "san francisco": "united states"}
_STATE = re.compile(r"(a[klrz]|c[aot]|d[ce]|fl|ga|hi|i[adln]|k[sy]|la|m[adeinost]|n[cdehjmvy]|o[hkr]|pa|ri|s[cd]|t[nx]|ut|v[at]|w[aivy])")


def _place(text):
    """(city, country) from "Bengaluru", "Bengaluru, India" or "San Francisco, CA". Either can be empty."""
    parts = [_SAME.get(p, p) for p in (re.sub(r"\s+", " ", x).strip().lower() for x in (text or "").split(",")) if p]
    if not parts:
        return "", ""
    city, last = parts[0], parts[-1]
    if city in _INDIA:
        return city, "india"
    if city in _COUNTRY_OF:
        return city, _COUNTRY_OF[city]
    if len(parts) == 1:  # one unknown word: a country as often as a city, so compare it as both
        return city, city
    return city, "united states" if _STATE.fullmatch(last) else last


def near(where, role_location):
    """Is the role in the person's city, open to their whole country, or remote for them?"""
    city, country = _place(where)
    if not city:
        return False
    for spot in re.split(r"[;/|]", role_location or ""):
        remote = bool(re.search(r"\b(remote|anywhere|worldwide)\b", spot, re.I))
        spot = re.sub(r"\b(remote|anywhere|worldwide)\b|[()]", " ", spot, flags=re.I).strip(" ,-\u2013")
        if not spot:
            if remote:
                return True
            continue
        r_city, r_country = _place(spot)
        if r_city == city or r_city == country or (city == country and r_country == country) or (remote and r_country == country):
            return True
    return False


_PLAIN = {"and", "the", "for", "of", "in", "at", "to", "with", "or", "a", "senior", "staff", "lead", "head", "role", "roles"}


def _title_words(text):
    return {w for w in re.findall(r"[a-z]{3,}", (text or "").lower()) if w not in _PLAIN}


def fitting_roles(roles, person_title, person_team="", where=""):
    """(function keys, roles that fit best first, the other roles). Roles that fit are in the person's function;
    those in their location come first, then the closest titles. Keys empty: can't tell."""
    mine = functions_of(person_title, person_team)
    if not mine:
        return set(), [], list(roles)
    fit, other, words = [], [], _title_words(person_title)
    for r in roles:
        theirs = functions_of(r["title"], r["team"])
        if theirs & mine:
            fit.append((not near(where, r["location"]), len(theirs - mine) - sum(0.5 if w == "manager" else 2 for w in words & _title_words(r["title"])), r["title"].strip(), r))
        else:
            other.append(r)
    fit.sort(key=lambda x: x[:3])
    return mine, [x[3] for x in fit], other
