"""A small plus for colleges and employers that select hard. Edit the lists here.

It only orders people who already fit: it never changes a verdict, never lifts someone past a missing
requirement, and nobody loses points for a college or employer that isn't listed.
"""
import re

POINTS = 3      # for a college in the first lists, and the same for an employer
TIER_2 = 1      # for a college in the second lists, so it never draws level with the first
MOST = 5        # a college and an employer together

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

_NIT = r"(\bnit\b|national institutes? of technology)"
MANAGEMENT_2 = {
    "MDI Gurgaon": r"\bmdi\b(?!.*murshidabad)|management development institute(?!.*murshidabad)",
    "IIFT Delhi": r"(\biift\b|indian institute of foreign trade)(?!.*(kolkata|calcutta|kakinada))",
    "IIM Mumbai": r"\bnitie\b|national institute of industrial engineering|(\biim\b|indian institutes? of management).{0,6}mumbai",
}
# An IIT counts for a management role only through its management school, not through any degree there.
IIT_MBA = {
    "IIT Bombay (SJMSOM)": r"\bsjmsom\b|(shailesh|s\.?) ?j\.? mehta school|(\biit\b|indian institute of technology).{0,6}(bombay|mumbai)|\biit[\s\-]?b\b",
    "IIT Delhi (DMS)": r"(\biit\b|indian institute of technology).{0,6}delhi|\biit[\s\-]?d\b",
}
_MBA = r"\bm\.?b\.?a\b|\bpgdm\b|\bpgp\b|master.{0,6}(business|management)|\bsjmsom\b|school of management|management studies"
ENGINEERING_2 = {
    # the seventh to twelfth NITs in the same ranking
    "NIT (next six)": _NIT + r".{0,12}(nagpur|durgapur|silchar|patna|jalandhar|allahabad|prayagraj)|\bvnit\b|\bmnnit\b|visvesvaraya national institute"
                      r"|motilal nehru national institute|ambedkar national institute of technology",
    "DTU": r"\bdtu\b(?!.*(denmark|lyngby|copenhagen))|delhi technological university|delhi college of engineering",
    "VIT": r"\bvit\b(?!.*(pune|wadala|mumbai))|vellore institute of technology",
    "ICT Mumbai": r"^ict\b.{0,3}(mumbai|matunga|$)|institute of chemical technology",
    "Thapar": r"\bthapar\b",
    "VJTI": r"\bvjti\b|veermata jijabai",
    "COEP": r"\bcoep\b|college of engineering,? pune",
    "Manipal": r"\bmanipal (institute of technology|university|academy of higher education)\b|\bmit,? manipal\b|\bmahe\b",
    "SRM": r"\bsrm\b|\bsrmist\b",
}
COLLEGES_2 = {"management": MANAGEMENT_2, "software": ENGINEERING_2, "engineering": ENGINEERING_2}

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


def _college(role_type, schools):
    """(points, name) for their best listed college."""
    full = [((s.get("name") or "").strip().lower(), (s.get("degree") or "").lower()) for s in schools or [] if s.get("full_degree")]
    mbas = [(n, d) for n, d in full if role_type == "management" and re.search(_MBA, f"{n} {d}")]
    for points, kinds, degrees in ((POINTS, COLLEGES, full), (TIER_2, COLLEGES_2, full), (TIER_2, {"management": IIT_MBA}, mbas)):
        for label, pat in (kinds.get(role_type) or {}).items():
            if any(re.search(pat, n) for n, _ in degrees):
                return points, label
    return 0, ""


def find(role_type, schools, jobs):
    """(points, names) for someone's degrees and full-time jobs."""
    points, college = _college(role_type, schools)
    employer = next((_KNOWN[_name(j.get("company"))] for j in jobs or []
                     if j.get("full_time") and _name(j.get("company")) in _KNOWN), "")
    names = [x for x in (college, employer) if x]
    return min(MOST, points + (POINTS if employer else 0)), names


def add(fit, verdict, points):
    """The fit with the plus added, kept inside the same verdict."""
    top = {"strong": 100, "possible": 74}.get(verdict)
    return min(fit + points, max(fit, top)) if top else fit
