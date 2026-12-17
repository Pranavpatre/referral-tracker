"""Job titles: the list of roles a person can pick, and the current title read from a resume.

Reading is plain rules on the resume's text. When nothing looks like a title it returns "", and the person
can type one: a blank is better than a wrong title going out with their requests.
"""
import re

ROLES = [
    ("Software & IT", ["Software Engineer", "Backend Engineer", "Frontend Engineer", "Full Stack Engineer", "Mobile Engineer (iOS)",
                       "Mobile Engineer (Android)", "Embedded / Firmware Engineer", "DevOps Engineer", "Site Reliability Engineer", "Cloud / Platform Engineer",
                       "QA / Test Engineer", "Security Engineer", "Cybersecurity Analyst", "Solutions Architect", "Software Architect",
                       "Engineering Manager", "Director / VP of Engineering", "Game Developer", "Blockchain Developer", "ERP / SAP Developer",
                       "Salesforce Developer", "Database Administrator", "System / Network Administrator", "IT Support Engineer", "IT Manager"]),
    ("Data & AI", ["Data Analyst", "Data Scientist", "Data Engineer", "Analytics Engineer", "Machine Learning Engineer", "AI Engineer",
                   "Research Scientist", "Business Intelligence Analyst", "Business Analyst", "Analytics Manager"]),
    ("Product & program", ["Product Manager", "Senior / Group Product Manager", "Product Owner", "Product Analyst", "Technical Program Manager",
                           "Program Manager", "Project Manager", "Scrum Master / Agile Coach"]),
    ("Design", ["Product Designer", "UX Designer", "UI Designer", "UX Researcher", "UX Writer", "Graphic Designer", "Brand Designer",
                "Motion Designer", "Interior Designer", "Fashion Designer", "Industrial Designer", "Design Manager"]),
    ("Marketing & growth", ["Marketing Manager", "Growth Manager", "Performance Marketing Manager", "Digital Marketing Specialist",
                            "Product Marketing Manager", "Content Marketing Manager", "SEO Specialist", "Social Media Manager", "Brand Manager",
                            "Community Manager", "PR / Communications Manager", "Events Manager", "Market Research Analyst"]),
    ("Sales & partnerships", ["Sales Development Representative", "Account Executive", "Account Manager", "Key Account Manager", "Sales Manager",
                              "Inside Sales Executive", "Sales Engineer", "Business Development Manager", "Partnerships Manager",
                              "Revenue Operations Manager", "Sales Director"]),
    ("Customer support & success", ["Customer Success Manager", "Customer Support Specialist", "Technical Support Engineer",
                                    "Customer Experience Manager", "Call Centre Agent", "Support Team Manager"]),
    ("Strategy & operations", ["Management Consultant", "Strategy Manager", "Operations Manager", "Operations Analyst", "Business Operations Manager",
                               "Chief of Staff", "General Manager", "Founder's Office", "COO / CEO"]),
    ("Finance & accounting", ["Accountant", "Chartered Accountant", "Financial Analyst", "FP&A Manager", "Finance Manager", "Auditor", "Tax Consultant",
                              "Investment Banking Analyst", "Equity Research Analyst", "Venture Capital / Private Equity Associate",
                              "Risk Analyst", "Credit Analyst", "Actuary", "Insurance Underwriter", "Relationship Manager (Banking)",
                              "Payroll Specialist", "CFO / Finance Director"]),
    ("People & recruiting", ["Recruiter", "Technical Recruiter", "Talent Acquisition Manager", "HR Generalist", "HR Business Partner", "HR Manager",
                             "Compensation & Benefits Specialist", "Learning & Development Manager"]),
    ("Legal, risk & policy", ["Legal Counsel", "Lawyer", "Paralegal", "Company Secretary", "Compliance Officer", "Contracts Manager",
                              "Data Privacy Officer", "Policy Analyst"]),
    ("Admin & office", ["Executive Assistant", "Administrative Assistant", "Office Manager", "Receptionist", "Data Entry Operator", "Virtual Assistant"]),
    ("Engineering (not software)", ["Mechanical Engineer", "Electrical Engineer", "Electronics Engineer", "Hardware Engineer", "Chip Design / VLSI Engineer", "Civil Engineer",
                                    "Structural Engineer", "Chemical Engineer", "Process Engineer", "Automotive Engineer", "Aerospace Engineer", "Robotics Engineer",
                                    "Biomedical Engineer", "Environmental Engineer", "Energy / Solar Engineer", "Petroleum Engineer"]),
    ("Supply chain & manufacturing", ["Supply Chain Manager", "Procurement Manager", "Logistics Manager", "Warehouse Manager", "Inventory Planner",
                                      "Production Manager", "Manufacturing Engineer", "Quality Control Inspector", "Plant Manager",
                                      "Machine Operator", "Delivery / Truck Driver"]),
    ("Construction, property & trades", ["Architect (Buildings)", "Site Engineer", "Construction Manager", "Quantity Surveyor", "Facilities Manager",
                                         "Real Estate Agent", "Property Manager", "Electrician", "Plumber", "Carpenter", "Welder", "Mechanic",
                                         "HVAC Technician", "Maintenance Technician"]),
    ("Healthcare & life sciences", ["Doctor", "Dentist", "Nurse", "Pharmacist", "Physiotherapist", "Psychologist / Counsellor", "Dietitian",
                                    "Medical Lab Technician", "Radiographer", "Healthcare Administrator", "Medical Writer", "Clinical Research Associate",
                                    "Regulatory Affairs Specialist", "Biotech / Lab Scientist", "Veterinarian", "Caregiver"]),
    ("Education & research", ["Teacher", "Professor / Lecturer", "Tutor", "Academic Researcher", "Instructional Designer", "Corporate Trainer",
                              "Academic Counsellor", "School Administrator"]),
    ("Media, writing & arts", ["Content Writer", "Copywriter", "Technical Writer", "Editor", "Journalist", "Video Editor", "Photographer / Videographer",
                               "Animator", "Illustrator", "Producer", "Translator / Interpreter", "Musician / Performer"]),
    ("Retail, travel & hospitality", ["Store Manager", "Retail Sales Associate", "Merchandiser", "Category Manager", "Chef", "Restaurant Manager",
                                      "Hotel Manager", "Server / Barista", "Cabin Crew", "Pilot", "Travel Consultant", "Beauty / Wellness Therapist",
                                      "Fitness Trainer"]),
    ("Public & social sector", ["Social Worker", "Nonprofit Program Manager", "Fundraising Manager", "Government / Public Administration Officer",
                                "Sustainability Manager", "Urban Planner", "Agriculture / Farm Manager", "Security Guard / Officer",
                                "Police / Defence / Emergency Services"]),
]
_KNOWN = {r.lower(): r for _, rs in ROLES for r in rs}


def known_role(text):
    """The role on the list this text names, or ""."""
    return _KNOWN.get(re.sub(r"\s+", " ", text or "").strip().lower(), "")


# ---------- the current title, from a resume's text ----------
_NOUN = (r"engineers?|developer|programmer|manager|designer|analyst|scientist|architect|consultant|director|officer|lead|leader|head|specialist|associate|"
         r"executive|coordinator|administrator|assistant|accountant|auditor|representative|technician|supervisor|strategist|planner|"
         r"recruiter|researcher|writer|copywriter|editor|journalist|producer|photographer|videographer|animator|illustrator|translator|"
         r"interpreter|teacher|tutor|lecturer|professor|trainer|instructor|counsell?or|counsel|lawyer|attorney|advocate|paralegal|nurse|"
         r"doctor|physician|surgeon|dentist|pharmacist|physiotherapist|therapist|psychologist|dietitian|radiographer|veterinarian|chef|cook|"
         r"barista|waiter|waitress|cashier|driver|pilot|electrician|plumber|carpenter|welder|mechanic|operator|inspector|surveyor|buyer|"
         r"merchandiser|receptionist|secretary|clerk|agent|advisor|adviser|banker|broker|trader|underwriter|actuary|owner|founder|"
         r"co-?founder|president|partner|principal|fellow|intern|trainee|apprentice|marketer|evangelist|tester|modell?er|statistician|"
         r"economist|chemist|biologist|worker|caregiver|master|ceo|cto|cfo|coo|cmo|cpo|sdet|sde|swe|sre|staff")
_LEVEL = r"(?:[ -](?:i{1,3}|iv|v|[1-6]|l[1-9]))?"
_ENDS = re.compile(rf"(?:^|[ /-])(?:{_NOUN}){_LEVEL}$", re.I)
_OF = re.compile(r"^(?:(?:senior|associate|assistant|global|regional|group|interim|co-)\s*)*(?:head|director|vp|svp|avp|vice president|chief|manager|professor)(?: of|,) [\w&/ -]+$", re.I)
_CHIEF = re.compile(r"^chief [\w& ]+ officer$|^chief of staff$", re.I)
# Words that belong to sentences, bullets and headings, not to titles.
_NOT = re.compile(r"\b(i|my|me|we|our|the|a|an|with|was|were|is|are|as|for|from|by|to|who|that|led|managed|worked|working|reporting|reported|"
                  r"built|helped|promoted|years?|yrs|seeking|looking|experienced|responsible|skills?|university|college|school of|"
                  r"pvt|ltd|limited|inc|llc|llp|gmbh|bachelor|master'?s|masters|b\.?tech|mba|certified|certification|references?)\b", re.I)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_WHEN = rf"(?:(?:{_MONTH}|\d{{1,2}}\s*[/.-])\s*,?\s*)?'?(?:19|20)?\d{{2}}"
_NOW = r"(?:present|current|now|today|till date|to date|till now|ongoing)"
_DATES = re.compile(rf"\(?\b{_WHEN}\s*(?:-|–|—|to|until)\s*(?:{_WHEN}|{_NOW})\)?|\(?\b(?:since\s+)?(?:{_MONTH}\s*,?\s*'?(?:19|20)?\d{{2}}|(?:19|20)\d{{2}})\b\)?", re.I)
_PRESENT = re.compile(rf"(?:-|–|—|\bto\b|\buntil\b)\s*{_NOW}\b|\bsince\s+(?:{_MONTH}\s*)?\d{{4}}|\btill (?:date|now)\b", re.I)
_WORK = re.compile(r"^(?:(?:work|professional|relevant|industry|career|employment|job)\s*(?:&|and)?\s*)*(?:experiences?|history|employment|internships?)"
                   r"(?: (?:history|summary|details))?$", re.I)
_OTHER = re.compile(r"^(?:education\b.*|academic\b.*|(?:(?:technical|key|core|soft) )?skills\b.*|(?:personal |key |academic )?projects?|certifications?\b.*|awards?\b.*|achievements?|"
                    r"publications?|languages?|interests?|hobbies.*|volunteer\w*.*|references?|summary|profile|objective|about(?: me)?|contact)$", re.I)


def _tidy(line):
    line = re.sub(r"[​﻿\xad]", "", line).replace("\xa0", " ")
    if re.fullmatch(r"\s*(?:\S ){4,}\S\s*", line):  # a letter-spaced heading: E X P E R I E N C E
        line = line.replace(" ", "")
    return line.strip()


def _title_in(line):
    """The job title in one line of a resume, or ""."""
    if re.match(r"^[•●▪◦‣*➢✓-]\s", line) or len(line) > 160:
        return ""
    line = _DATES.sub(" | ", line)
    line = re.sub(r"\([^)]*\)", "", line)
    line = re.sub(r"^(?:(?:job )?title|position|role|designation)\s*[:–-]\s*", "", line, flags=re.I)
    for part in re.split(r"\s*[|•·●⋅–—;\t]\s*|\s+-\s+|\s{3,}|,\s|\s+(?:at|@)\s+|:\s", line):
        part = part.strip(" ,.-–—|/")
        words = part.split()
        if not 1 <= len(words) <= 7 or len(part) > 70 or not part[0].isalpha() or not part[0].isupper() or _NOT.search(part):
            continue
        if re.search(r"[@.!?]|https?|\d{3}", part):
            continue
        if _ENDS.search(part) or _OF.match(part) or _CHIEF.match(part):
            if len(words) == 1 and re.fullmatch(r"(?i)staff|master|lead|leader|head|principal|executive|associate|partner|fellow|agent|owner|officer|worker", part):
                continue  # too vague alone, or part of something else
            return _case(part)
    return ""


_SMALL = {"of", "and", "in"}


def _case(title):
    title = re.sub(r"\s+", " ", title)
    if title != title.upper() or len(title) <= 4:
        return title
    out = []
    for w in title.split():
        out.append(w if len(w) <= 3 and w.lower() not in _SMALL | {"vp"} else w.lower() if w.lower() in _SMALL else w if w == "VP" else w.capitalize())
    return " ".join(out)


def from_resume(text):
    """The person's current (or latest) job title, or "" when the resume doesn't show one clearly."""
    lines = [x for x in (_tidy(x) for x in (text or "").splitlines()) if x]
    start = next((i for i, x in enumerate(lines) if _WORK.match(x.rstrip(": "))), None)
    if start is not None:
        end = next((i for i in range(start + 1, len(lines)) if _OTHER.match(lines[i].rstrip(": "))), len(lines))
        job = _latest(lines[start + 1:end])
        if job:
            return job
    for line in lines[:8]:  # the line under the name
        if _OTHER.match(line.rstrip(": ")):
            break
        job = _title_in(line)
        if job:
            return job
    return _latest(lines, dated=True)


def _latest(lines, dated=False):
    """The title beside the job that runs to the present, else the first one. dated: only with a "to present" date beside it."""
    found = [(i, t) for i, t in ((i, _title_in(x)) for i, x in enumerate(lines)) if t]
    for p in (i for i, x in enumerate(lines) if _PRESENT.search(x)):
        close = [(abs(i - p), i > p, t) for i, t in found if abs(i - p) <= 2]
        if close:
            return min(close)[2]
    return found[0][1] if found and not dated else ""
