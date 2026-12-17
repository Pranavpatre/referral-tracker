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
    "Harvard Business School": r"harvard business school(?!.*online)",
    "Stanford": r"stanford (graduate school of business|gsb)\b",
    "Wharton": r"\bwharton\b",
    "Chicago Booth": r"\bbooth school|\bchicago booth\b",
    "Kellogg": r"\bkellogg (school|graduate)|northwestern.{0,14}\bkellogg\b",
    "MIT Sloan": r"\bsloan school|\bmit sloan\b",
    "Columbia": r"\bcolumbia business school",
    "INSEAD": r"\binsead\b",
    "London Business School": r"london business school|\blbs,? london",
}
# Bare "MIT" isn't enough: in India it's as often Manipal, Pune or Madras.
_MIT = r"massachusetts institute of technology|\bmit\b.{0,4}(cambridge|boston|usa?\b|u\.s|ma\b)"
_BERKELEY = r"(university of california|\buc\b|\bcal\b).{0,6}berkeley|^berkeley$|berkeley.{0,4}university of california"
_MICHIGAN = r"university of michigan(?!.*(dearborn|flint))|\bumich\b"
ENGINEERING = {
    "IIT": r"\biit\b|\biit[\s\-]?[bdkmgr]\b|indian institutes? of technology",
    # the six highest NITs in the 2025 NIRF engineering ranking
    "NIT (top six)": r"(\bnit\b|national institutes? of technology).{0,12}(trichy|tiruchirappalli|surathkal|karnataka|rourkela|warangal|calicut)"
                     r"|\bnitk\b|\bmnit\b|malaviya national institute",
    "BITS Pilani": r"\bbits\b.{0,6}(pilani|goa|hyderabad)|^bits$|birla institute of technology (and|&) science",
    "MIT": _MIT,
    "Stanford": r"\bstanford\b",
    "Carnegie Mellon": r"carnegie[\s\-–]*mellon",
    "Berkeley": _BERKELEY,
    "Caltech": r"\bcaltech\b|california institute of technology",
    "Oxford": r"university of oxford|oxford university|^oxford$",
    "Cambridge": r"(university of cambridge|cambridge university|^cambridge$)(?!.*(international|examination))",
    "Imperial": r"^imperial college$|imperial college( of science|,? london)",
    "ETH Zurich": r"\beth\b.{0,4}z(u|ü|ue)rich|\bethz\b|swiss federal institute of technology(?!.*lausanne)",
    "NUS": r"national university of singapore|\bnus\b",
}
SOFTWARE = {**ENGINEERING, "IIIT": r"\biiit\b|\biiit[\s\-]?[a-z]\b|(international|indian) institutes? of information technology"}
COLLEGES = {"management": MANAGEMENT, "software": SOFTWARE, "engineering": ENGINEERING}

_NIT = r"(\bnit\b|national institutes? of technology)"
MANAGEMENT_2 = {
    "MDI Gurgaon": r"\bmdi\b(?!.*murshidabad)|management development institute(?!.*murshidabad)",
    "IIFT Delhi": r"(\biift\b|indian institute of foreign trade)(?!.*(kolkata|calcutta|kakinada))",
    "IIM Mumbai": r"\bnitie\b|national institute of industrial engineering|(\biim\b|indian institutes? of management).{0,6}mumbai",
    "Michigan Ross": r"\bross school|\bmichigan ross\b",
    "Duke Fuqua": r"\bfuqua\b",
    "Virginia Darden": r"\bdarden\b",
    "Berkeley Haas": r"\bhaas\b",
    "NYU Stern": r"\bstern school|\bnyu stern\b",
    "Yale": r"\byale (school of management|som)\b",
    "Dartmouth Tuck": r"\btuck school|dartmouth.{0,4}\btuck\b",
    "HEC Paris": r"\bhec\b.{0,4}paris",
}
# For a management role these universities count only with an MBA or similar, not through any degree there.
MBA_ONLY = {
    "Harvard Business School": r"\bharvard\b(?!.*(extension|online))",
    "Stanford": r"\bstanford\b",
    "Wharton": r"(^|\bthe |[,(\-–] ?)university of pennsylvania|\bupenn\b",
    "Chicago Booth": r"university of chicago",
    "Kellogg": r"northwestern university",
    "MIT Sloan": _MIT,
    "Columbia": r"\bcolumbia university",
}
MBA_ONLY_2 = {
    "IIT Bombay (SJMSOM)": r"\bsjmsom\b|(shailesh|s\.?) ?j\.? mehta school|(\biit\b|indian institute of technology).{0,6}(bombay|mumbai)|\biit[\s\-]?b\b",
    "IIT Delhi (DMS)": r"(\biit\b|indian institute of technology).{0,6}delhi|\biit[\s\-]?d\b",
    "Michigan Ross": _MICHIGAN,
    "Duke Fuqua": r"\bduke university",
    "Virginia Darden": r"university of virginia(?!.*wise)",
    "Berkeley Haas": _BERKELEY,
    "NYU Stern": r"new york university|\bnyu\b",
    "Yale": r"\byale\b",
    "Dartmouth Tuck": r"^dartmouth\b|dartmouth college",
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
    "COEP": r"\bcoep\b|(^|\bthe |\bgovernment |\bgovt\.? )college of engineering,? pune",
    "Manipal": r"\bmanipal (institute of technology|university|academy of higher education)\b|\bmit,? manipal\b|\bmahe\b",
    "SRM": r"\bsrm\b|\bsrmist\b",
    "Purdue": r"\bpurdue\b(?!.*(fort wayne|northwest|calumet|global))",
    "Georgia Tech": r"\bgeorgia tech\b|georgia institute of technology|\bgatech\b",
    "Illinois (Urbana-Champaign)": r"university of illinois.{0,12}(urbana|champaign)|\buiuc\b",
    "Michigan": _MICHIGAN,
    "UT Austin": r"university of texas.{0,6}austin|\but[\s\-]*austin\b",
    "Waterloo": r"university of waterloo|waterloo university",
    "Toronto": r"university of toronto|\buoft\b",
    "NTU Singapore": r"nanyang technological|\bntu\b.{0,4}singapore",
}
COLLEGES_2 = {"management": MANAGEMENT_2, "software": ENGINEERING_2, "engineering": ENGINEERING_2}

# Design, finance, law, media and medical. Colleges abroad are the first ten or so in the QS 2026 subject rankings, then a few of the
# next. Indian ones are from India Today 2026 (commerce, media), NIRF 2025 (law, medical) and IIRF 2026 (design).
_HARVARD = r"\bharvard\b(?!.*(extension|online))"
_YALE = r"\byale\b"
_COLUMBIA = r"\bcolumbia (university|law school|journalism school)"
_NYU = r"new york university|\bnyu\b"
_PENN = MBA_ONLY["Wharton"]
_CHICAGO = r"university of chicago"
_LSE = r"london school of economics|\blse\b"
_UCLA = r"\bucla\b|(university of california|\buc\b).{0,4}los angeles"
_KCL = r"king'?s college,? london|\bkcl\b"
_STANFORD, _OXFORD, _CAMBRIDGE, _NUS = (ENGINEERING[x] for x in ("Stanford", "Oxford", "Cambridge", "NUS"))
_TORONTO, _NTU, _AUSTIN = (ENGINEERING_2[x] for x in ("Toronto", "NTU Singapore", "UT Austin"))
_NID = r"\bnational institute of design\b|\bnid\b"
_AIIMS = r"(\baiims\b|all india institutes? of medical sciences?)"

# These count by name.
COLLEGES.update({
    "design": {
        "NID": rf"({_NID})(?!.*(bhopal|madhya|andhra|vijayawada|guntur|amaravati|haryana|kurukshetra|assam|jorhat))",
        "IDC, IIT Bombay": r"\bidc school of design|industrial design centre",
        "Royal College of Art": r"royal college of art\b",
        "University of the Arts London": r"university of the arts,? london|central saint martins|london college of (fashion|communication)",
        "Parsons": r"\bparsons\b",
        "RISD": r"rhode island school of design|\brisd\b",
        "Pratt": r"\bpratt institute",
        "Glasgow School of Art": r"glasgow school of art",
        "Design Academy Eindhoven": r"design academy eindhoven",
    },
    "finance": {"SRCC": r"\bsrcc\b|shri ram college of commerce"},
    "law": {
        "NLSIU Bengaluru": r"\bnlsiu\b|national law school of india",
        "NLU Delhi": r"national law university,? ?\(?(new )?delhi|\bnlu[\s,\-]*(d|(new )?delhi)\b",
        "NALSAR": r"\bnalsar\b",
    },
    "media": {"IIMC": r"\biimc\b|indian institute of mass communication"},
    "medical": {
        "AIIMS Delhi": rf"{_AIIMS}.{{0,10}}delhi|^{_AIIMS}$",
        "PGIMER": r"\bpgimer\b|post ?graduate institute of medical education (and|&) research.{0,4}chandigarh",
        "CMC Vellore": r"(\bcmc\b|christian medical college).{0,14}vellore",
        "UCSF": r"\bucsf\b|(university of california|\buc\b).{0,4}san francisco",
        "Johns Hopkins": r"johns? hopkins",
        "Karolinska": r"karolinska",
    },
})
COLLEGES_2.update({
    "design": {
        "NID (newer campuses)": _NID,
        "NIFT (top five)": r"(\bnift\b|national institute of fashion technology).{0,8}(delhi|mumbai|bengaluru|bangalore|hyderabad|chennai)",
        "School of the Art Institute of Chicago": r"school of the art institute of chicago|\bsaic\b",
        "ArtCenter": r"art ?center college of design",
        "SCAD": r"savannah college of art|\bscad\b",
        "School of Visual Arts": r"school of visual arts",
    },
    "finance": {
        "Shaheed Sukhdev College": r"shaheed sukhdev college of business|\bsscbs\b",
        "NM College": r"narsee monjee college|\bn\.?m\.? college",
    },
    "law": {
        "NUJS": r"\bnujs\b|national university of juridical sciences",
        "GNLU": r"\bgnlu\b|gujarat national law university",
        "NLIU Bhopal": r"\bnliu\b|national law institute university",
        "HNLU": r"\bhnlu\b|hidayatullah national law university",
        "Symbiosis Law School, Pune": r"symbiosis law school(?!.*(noida|hyderabad|nagpur))",
    },
    "media": {
        "Manipal Institute of Communication": r"manipal (institute|school) of communication",
        "Sarojini Naidu School": r"sarojini naidu school",
        "SIMC": r"symbiosis institute of media",
        "XIC": r"xavier institute of communications?",
    },
    "medical": {
        "JIPMER": r"\bjipmer\b|jawaharlal institute of post ?graduate medical",
        "SGPGI": r"\bsgpgi(ms)?\b|sanjay gandhi post ?graduate institute",
        "AFMC": r"\bafmc\b|armed forces medical college",
        "Maulana Azad Medical College": r"maulana azad medical college",
    },
})

# These are whole universities, or colleges that teach everything, so they count only with a degree in the field.
NEEDS = {
    "management": _MBA,
    "design": r"(?<!vlsi )(?<!machine )(?<!engineering )(?<!circuit )design|\b[bm]\.? ?des\b|\barts?\b|architect",
    "finance": _MBA + r"|financ|account|commerce|\b[bm]\.? ?com\b|\bb\.?b\.?a\b|econom|actuar",
    "law": r"\blaws?\b|\bl\.?l\.?[bmd]\b|\bj\.?d\b|\bb\.?c\.?l\b|juris|legal",
    "media": r"journalis|\bmedia\b|communication|public relations|advertis|\bfilm",
    "medical": r"\bm\.?b\.?b\.?s\b|\bm\.?d\b|medic(?!al (device|elec))|surg|nurs|pharm|dent(al|istry)|public health",
}
DEGREE_ONLY = {
    "management": MBA_ONLY,
    "design": {"IIT": ENGINEERING["IIT"], "MIT": _MIT, "Politecnico di Milano": r"politecnico di milano|\bpolimi\b", "Aalto": r"\baalto\b"},
    "finance": {
        "Hindu College": r"^hindu college$|hindu college.{0,4}((university of |new )?delhi|\bdu\b)", "Hansraj": r"\bhans ?raj college",
        "Harvard": _HARVARD, "Stanford": _STANFORD, "MIT": _MIT, "Oxford": _OXFORD, "Chicago": _CHICAGO, "Pennsylvania": _PENN, "Cambridge": _CAMBRIDGE,
        "LSE": _LSE, "Berkeley": _BERKELEY, "NUS": _NUS,
    },
    "law": {"Harvard": _HARVARD, "Oxford": _OXFORD, "Cambridge": _CAMBRIDGE, "Yale": _YALE, "Stanford": _STANFORD, "NUS": _NUS, "NYU": _NYU,
            "Columbia": _COLUMBIA, "LSE": _LSE, "Berkeley": _BERKELEY},
    "media": {"Amsterdam": r"university of amsterdam", "NTU Singapore": _NTU, "Harvard": _HARVARD, "UT Austin": _AUSTIN, "Stanford": _STANFORD, "LSE": _LSE,
              "Pennsylvania": _PENN, "USC": r"university of southern california|\busc annenberg", "Columbia": _COLUMBIA, "NUS": _NUS, "NYU": _NYU},
    "medical": {"Harvard": _HARVARD, "Oxford": _OXFORD, "Stanford": _STANFORD, "Cambridge": _CAMBRIDGE, "UCL": r"university college,? london|\bucl\b",
                "Imperial": ENGINEERING["Imperial"], "Yale": _YALE},
}
DEGREE_ONLY_2 = {
    "management": MBA_ONLY_2,
    "design": {"Delft": r"\bdelft\b"},
    "finance": {"Lady Shri Ram College": r"lady shri ?ram college|\blsr\b", "Kirori Mal": r"kirori ?mal", "NYU": _NYU, "Columbia": _COLUMBIA, "Yale": _YALE,
                "NTU Singapore": _NTU, "Imperial": ENGINEERING["Imperial"], "UCLA": _UCLA, "Toronto": _TORONTO, "Bocconi": r"\bbocconi\b"},
    "law": {"Melbourne": r"university of melbourne|melbourne law school", "Chicago": _CHICAGO, "UCL": r"university college,? london|\bucl\b", "Edinburgh": r"university of edinburgh", "King's College London": _KCL,
            "Toronto": _TORONTO, "Georgetown": r"\bgeorgetown (university|law)", "Pennsylvania": _PENN},
    "media": {"Pune University": r"savitribai phule pune university|^(university of pune|pune university)$", "Cambridge": _CAMBRIDGE, "Berkeley": _BERKELEY,
              "Wisconsin-Madison": r"university of wisconsin.{0,4}madison", "Cornell": r"\bcornell university", "Goldsmiths": r"\bgoldsmiths\b"},
    "medical": {"King's College London": _KCL, "Toronto": _TORONTO, "UCLA": _UCLA, "Pennsylvania": _PENN, "Columbia": _COLUMBIA},
}
# For a finance role a fully qualified CA counts like a first-list college. Part-qualified doesn't.
_CA = r"chartered accountan|\bicai\b|^\W*c\.?a\.?\W*$"
_CA_PART = r"\binter(mediate)?\b|foundation|\bi?pcc\b|\bcpt\b|articl|pursuing|appear|group|partly|part.qualified|student|expected|cost accountan"

# Matched on the whole employer name, so "Flipkart Reseller Services" or a client of Bain's doesn't count.
EMPLOYERS = {
    "Swiggy", "Zomato", "Eternal", "Blinkit", "Zepto", "Urban Company", "UrbanClap", "Myntra", "Flipkart", "Meesho", "PhonePe", "Razorpay", "CRED",
    "Salesforce", "Atlassian", "Freshworks", "Postman", "BrowserStack",
    "McKinsey", "McKinsey & Company", "Bain", "Bain & Company", "BCG", "Boston Consulting Group",
    "Google", "Alphabet", "Microsoft", "Amazon", "Amazon.com", "Amazon Web Services", "AWS", "Apple", "Meta", "Meta Platforms", "Facebook", "Netflix",
    "Nvidia", "Uber", "Stripe", "Airbnb", "LinkedIn", "Adobe", "Adobe Systems",
    "Goldman Sachs", "Goldman Sachs Group", "JPMorgan", "JP Morgan", "J.P. Morgan", "JPMorgan Chase", "JPMorgan Chase & Co", "J.P. Morgan Chase", "Morgan Stanley",
}
_TAIL = r"[\s,.]*\b(pvt|private|ltd|limited|inc|corp|corporation|llp|llc|india|technologies|internet|the)\b\.?"


def _name(s):
    s = re.sub(r"\(.*?\)", " ", (s or "").lower()).replace(" and ", " & ")
    return " ".join(re.sub(_TAIL, " ", s).strip(" .,").split())


_KNOWN = {_name(x): x for x in EMPLOYERS}


def _college(role_type, schools):
    """(points, name) for their best listed college."""
    full = [((s.get("name") or "").strip().lower(), (s.get("degree") or "").strip().lower()) for s in schools or [] if s.get("full_degree")]
    if role_type == "finance" and any(re.search(_CA, f"{n} {d}") and not re.search(_CA_PART, f"{n} {d}") for n, d in full):
        return POINTS, "CA"
    fields = ("finance", "management") if role_type == "finance" else (role_type,)
    for points, named, with_degree in ((POINTS, COLLEGES, DEGREE_ONLY), (TIER_2, COLLEGES_2, DEGREE_ONLY_2)):
        for field in fields:
            right = [(n, d) for n, d in full if field in NEEDS and re.search(NEEDS[field], f"{n} {d}")]
            for lists, degrees in ((named, full), (with_degree, right)):
                for label, pat in lists.get(field, {}).items():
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
