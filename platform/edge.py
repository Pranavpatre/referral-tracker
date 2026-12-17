"""A small plus for colleges and employers that select hard. Edit the lists here.

It only orders people who already fit: it never changes a verdict, never lifts someone past a missing
requirement, and nobody loses points for a college or employer that isn't listed.
"""
import re

POINTS = 3      # for a college, and the same for an employer
MOST = 5        # the two together

# Colleges count only for the kind of role they're named for.
MANAGEMENT = {
    "IIM Ahmedabad": r"\biim[\s,\-–(]*a\b|(\biim\b|indian institutes? of management).{0,6}ahmedabad",
    "IIM Bangalore": r"\biim[\s,\-–(]*b\b|(\biim\b|indian institutes? of management).{0,6}(bangalore|bengaluru)",
    "IIM Calcutta": r"\biim[\s,\-–(]*c\b|(\biim\b|indian institutes? of management).{0,6}(calcutta|kolkata)",
    "IIM Lucknow": r"\biim[\s,\-–(]*l\b|(\biim\b|indian institutes? of management).{0,6}lucknow",
    "IIM Kozhikode": r"\biim[\s,\-–(]*k\b|(\biim\b|indian institutes? of management).{0,6}(kozhikode|calicut)",
    "IIM Indore": r"\biim[\s,\-–(]*i\b|(\biim\b|indian institutes? of management).{0,6}indore",
    "ISB": r"\bisb\b|indian school of business",
    "SP Jain": r"\bspjimr\b|\bs\.?\s?p\.?\s*jain\b(?!.*global)",
    "FMS Delhi": r"\bfms\b.{0,6}delhi|^fms$|faculty of management studies.{0,25}delhi",
    "XLRI": r"\bxlri\b|xavier school of management",
}
ENGINEERING = {
    "IIT": r"\biit\b|\biit[\s\-]?[bdkmgr]\b|indian institutes? of technology",
    # the six highest NITs in the 2025 NIRF engineering ranking
    "NIT (top six)": r"(\bnit\b|national institutes? of technology).{0,12}(trichy|tiruchirappalli|surathkal|karnataka|rourkela|warangal|calicut)"
                     r"|\bnitk\b|\bmnit\b|malaviya national institute",
    "BITS Pilani": r"\bbits\b.{0,6}(pilani|goa|hyderabad)|^bits$|birla institute of technology (and|&) science",
}
SOFTWARE = {**ENGINEERING, "IIIT": r"\biiit\b|\biiit[\s\-]?[a-z]\b|(international|indian) institutes? of information technology"}
COLLEGES = {"management": MANAGEMENT, "software": SOFTWARE, "engineering": ENGINEERING}

# Matched on the whole employer name, so "Flipkart Reseller Services" or a client of Bain's doesn't count.
EMPLOYERS = {
    "Swiggy", "Zomato", "Eternal", "Blinkit", "Zepto", "Urban Company", "UrbanClap", "Myntra", "Flipkart", "Meesho", "PhonePe", "Razorpay", "CRED",
    "Salesforce", "Atlassian", "Freshworks", "Postman", "BrowserStack",
    "McKinsey", "McKinsey & Company", "Bain", "Bain & Company", "BCG", "Boston Consulting Group",
}
_TAIL = r"[\s,.]*\b(pvt|private|ltd|limited|inc|llp|llc|india|technologies|internet|the)\b\.?"


def _name(s):
    s = re.sub(r"\(.*?\)", " ", (s or "").lower()).replace(" and ", " & ")
    return " ".join(re.sub(_TAIL, " ", s).strip(" .,").split())


_KNOWN = {_name(x): x for x in EMPLOYERS}


def find(role_type, schools, jobs):
    """(points, names) for someone's degrees and full-time jobs."""
    kinds = COLLEGES.get(role_type) or {}
    college = next((label for s in schools or [] if s.get("full_degree") for label, pat in kinds.items()
                    if re.search(pat, (s.get("name") or "").strip().lower())), "")
    employer = next((_KNOWN[_name(j.get("company"))] for j in jobs or []
                     if j.get("full_time") and _name(j.get("company")) in _KNOWN), "")
    names = [x for x in (college, employer) if x]
    return min(MOST, POINTS * len(names)), names


def add(fit, verdict, points):
    """The fit with the plus added, kept inside the same verdict."""
    top = {"strong": 100, "possible": 74}.get(verdict)
    return min(fit + points, max(fit, top)) if top else fit
