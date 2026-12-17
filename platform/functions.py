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
        r"\bpublic relations\b", r"\bpr\b", r"\b(content|copy) ?writer\b", r"\bsocial media\b", r"\bgo[- ]to[- ]market\b", r"\bgtm\b", r"\bevents?\b"]),
    ("product", "product", [
        r"\bproduct manag", r"\bproduct (lead|owner|director|head)\b", r"\b(head|vp|director),? (of )?product\b",
        r"\bpm\b", r"\bapm\b", r"\bproduct operations\b", r"\bproduct management\b"]),
    ("design", "design", [r"\bdesign(er|ers)?\b", r"\bux\b", r"\bui\b"]),
    ("engineering", "engineering", [
        r"\bengineer(s|ing)?\b", r"\bdeveloper\b", r"\bswe\b", r"\bsde\b", r"\bdevops\b", r"\bsre\b",
        r"\bsite reliability\b", r"\barchitect(ure)?\b", r"\bprogrammer\b", r"\bcto\b", r"\btech lead\b",
        r"\bfull[- ]stack\b", r"\bbackend\b", r"\bfrontend\b", r"\bqa\b", r"\btester\b", r"\bsdet\b", r"\bit (manager|support|admin)",
        r"\b(system|systems|network|database)( / \w+)? administrator\b"]),
    ("security", "security", [r"\b(cyber|information|application|cloud|network|product) ?security\b", r"\bsecurity (engineer|analyst|architect|guard|officer)",
                              r"\bpenetration test", r"\bciso\b"]),
    ("data", "data & analytics", [
        r"\bdata scien", r"\banalyst\b", r"\banalytics\b", r"\bdata engineer", r"\bbusiness intelligence\b"]),
    ("research", "research", [r"\bresearch", r"\bscientist\b"]),
    ("sales", "sales & partnerships", [
        r"\bsales\b", r"\baccount (executive|manager|management|lead)\b", r"\bbusiness development\b", r"\bbd\b",
        r"\bpartnerships?\b", r"\bengagement manager\b", r"\bsolutions (architect|engineer)",
        r"\bcustomer success\b", r"\brevenue\b", r"\breal estate agent\b", r"\brelationship manager\b", r"\bgtm\b", r"\bgo[- ]to[- ]market\b"]),
    ("support", "customer support", [
        r"\bcustomer (support|service|success|experience|care)\b", r"\b(technical|it|product) support\b", r"\bhelp ?desk\b", r"\bcall cent(er|re)\b",
        r"\bsupport (specialist|engineer|agent|associate|team|manager|lead)\b"]),
    ("operations", "strategy & operations", [
        r"\boperations\b", r"\bops\b", r"\bstrateg(y|ic|ist)\b", r"\bprogram (manager|management|lead)\b",
        r"\bchief of staff\b", r"\bconsult(ant|ing)\b", r"\bprojects? (lead|manager|management)\b", r"\bbizops\b", r"\bgeneral manager\b", r"\bfounder", r"\bc[eo]o\b",
        r"\bscrum master\b", r"\bagile coach\b", r"\bsustainability\b"]),
    ("finance", "finance", [
        r"\bfinance\b", r"\bfinancial\b", r"\baccounting\b", r"\baccountant\b", r"\bpayroll\b",
        r"\bcontroller\b", r"\bfp&a\b", r"\btax\b", r"\btreasury\b", r"\bcfo\b", r"\baudit(or)?\b", r"\binvestment\b", r"\bequity (research|associate)", r"\bventure capital\b",
        r"\bprivate equity\b", r"\b(risk|credit) (analyst|manager|officer)\b", r"\bactuar", r"\bunderwrit", r"\bbanking\b"]),
    ("legal", "legal & policy", [
        r"\blegal\b", r"\bcounsel\b", r"\bpolicy\b", r"\bcompliance\b", r"\bagc\b", r"\battorney\b",
        r"\blawyer\b", r"\bcontracts\b", r"\bsubcontracts\b", r"\bparalegal\b", r"\bcompany secretary\b", r"\bprivacy\b", r"\bregulatory\b"]),
    ("people", "people & recruiting", [
        r"\bhr\b", r"\bpeople\b", r"\brecruit(er|ing|ment)?\b", r"\btalent\b", r"\bworkplace\b", r"\bcompensation\b", r"\blearning (&|and) development\b"]),
    ("admin", "admin & office", [
        r"\b(executive|administrative|virtual|office|personal) assistant\b", r"\boffice (manager|administrator)\b", r"\breceptionist\b", r"\bdata entry\b"]),
    ("supply", "supply chain & manufacturing", [
        r"\bsupply chain\b", r"\bprocurement\b", r"\bpurchasing\b", r"\blogistics\b", r"\bwarehouse\b", r"\binventory\b", r"\bmanufacturing\b",
        r"\bproduction (manager|supervisor|planner|engineer)\b", r"\bplant manager\b", r"\bquality control\b", r"\bmachine operator\b",
        r"\b(truck|delivery|van|bus) driver\b", r"^driver\b"]),
    ("building", "construction, property & trades", [
        r"\bconstruction\b", r"\barchitect \(buildings\)", r"\b(civil|structural|site) (engineer|supervisor|manager)\b", r"\bsurveyor\b", r"\bfacilit(y|ies)\b",
        r"\breal estate\b", r"\bproperty manage", r"\belectrician\b", r"\bplumber\b", r"\bcarpenter\b", r"\bwelder\b", r"\bmechanic\b", r"\bhvac\b", r"\bmaintenance\b"]),
    ("health", "healthcare & life sciences", [
        r"\bnurs(e|ing)\b", r"\bdoctor\b", r"\bphysician\b", r"\bsurgeon\b", r"\bdentist\b", r"\bpharmac", r"\btherapist\b", r"\bphysiotherap", r"\bpsycholog",
        r"\bdietitian\b", r"\bclinical\b", r"\bmedical\b", r"\bhealthcare administrator\b", r"\bradiograph", r"\bregulatory affairs\b", r"\bbiotech\b", r"\blab (scientist|technician)\b",
        r"\bveterinar", r"\bcaregiver\b"]),
    ("education", "education & training", [
        r"\bteacher\b", r"\bprofessor\b", r"\blecturer\b", r"\btutor\b", r"\bacademic\b", r"\binstructional design", r"\btrainer\b", r"\bschool\b",
        r"\blearning (&|and) development\b", r"\bcurriculum\b"]),
    ("media", "media, writing & arts", [
        r"\b(copy)?writer\b", r"\beditor\b", r"\bjournalist\b", r"\bphotograph", r"\bvideograph", r"\banimator\b", r"\billustrator\b", r"\bproducer\b",
        r"\btranslator\b", r"\binterpreter\b", r"\bmusician\b"]),
    ("retail", "retail, travel & hospitality", [
        r"\bstore manager\b", r"\bretail\b", r"\bmerchandis", r"\bcategory manager\b", r"\bchef\b", r"\brestaurant\b", r"\bhotel\b", r"\bbarista\b", r"\bcabin crew\b",
        r"\bflight attendant\b", r"\bpilot\b", r"\btravel (consultant|agent)\b", r"\bwellness\b", r"\bfitness\b"]),
    ("public", "public & social sector", [
        r"\bsocial worker\b", r"\bnon-?profit\b", r"\bfundrais", r"\bgovernment\b", r"\bpublic administration\b", r"\bsustainability\b", r"\burban planner\b", r"\bagricultur",
        r"\bpolice\b", r"\bdefence\b", r"\bsecurity guard\b"]),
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


def title_words(text):
    return {w for w in re.findall(r"[a-z]{3,}", (text or "").lower()) if w not in _PLAIN}


def fitting_roles(roles, person_title, person_team="", where=""):
    """(function keys, roles that fit best first, the other roles). Roles that fit are in the person's function;
    those in their location come first, then the closest titles. Keys empty: can't tell."""
    mine = functions_of(person_title, person_team)
    if not mine:
        return set(), [], list(roles)
    fit, other, words = [], [], title_words(person_title)
    for r in roles:
        theirs = functions_of(r["title"], r["team"])
        if theirs & mine:
            fit.append((not near(where, r["location"]), len(theirs - mine) - sum(0.5 if w == "manager" else 2 for w in words & title_words(r["title"])), r["title"].strip(), r))
        else:
            other.append(r)
    fit.sort(key=lambda x: x[:3])
    return mine, [x[3] for x in fit], other
