"""The current job title is read from a resume, and the role list covers every field the site can match."""
import os, sys
os.environ["REFERRAL_PLATFORM_HOME"] = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "..", "platform"))
import functions, titles
def ok(c, m): print(("PASS " if c else "FAIL ") + m)
READS = [
    ("title then company", "Sam Lee\nPune | sam@x.test\nEXPERIENCE\nSenior Backend Engineer\nKestrel Pay, Pune\nJan 2021 - Present\n• Led a team\nBackend Engineer\nOther Co\n2018 - 2020", "Senior Backend Engineer"),
    ("company then title", "Sam Lee\nWork Experience\nKestrel Pay  Mar 2021 – Present\nProduct Manager, Payments\n- Built things\nOther Co  2018 – 2021\nAnalyst", "Product Manager"),
    ("all on one line", "SAM LEE\nProfessional Experience\nGrowth Manager | Kestrel | Bengaluru | 04/2022 - Current\nMarketing Associate | Foo | 2019 - 2022", "Growth Manager"),
    ("title at company", "Sam Lee\nExperience:\nData Analyst at Kestrel (2020 - Present)\nIntern at Foo (2019)", "Data Analyst"),
    ("oldest job first", "Sam Lee\nEMPLOYMENT HISTORY\nJunior Accountant\nFoo\n2012 - 2016\n• Books\n• Tax\nFinance Manager\nBar\n2016 - Present", "Finance Manager"),
    ("capitals", "SAM LEE\nWORK EXPERIENCE\nHEAD OF GROWTH AND MARKETING\nKESTREL 2020 - PRESENT", "Head of Growth and Marketing"),
    ("acronyms in capitals", "SAM LEE\nE X P E R I E N C E\nHR MANAGER\nKESTREL 2020 - PRESENT", "HR Manager"),
    ("no current job: the latest", "Sam Lee\nExperience\nStaff Nurse\nCity Hospital\nJun 2019 - Aug 2023\nTrainee Nurse\nOther\n2017 - 2019", "Staff Nurse"),
    ("line under the name", "Sam Lee\nSoftware Engineer II\nsam@x.test\nSkills\nPython, Go", "Software Engineer II"),
    ("headline does not beat the current job", "Sam Lee\nAspiring Product Manager\nExperience\nBusiness Analyst\nFoo\n2022 - Present", "Business Analyst"),
    ("skills before work", "Sam Lee\nSkills\nProject Manager tools, Excel\nWork history\nOperations Manager, Foo Ltd, 2020 to present", "Operations Manager"),
    ("vice president", "Sam Lee\nExperience\nVice President, Engineering\nFoo\n2020 - Present", "Vice President"),
    ("teacher", "Sam Lee\nExperience\nHigh School Teacher — Foo School — since 2018", "High School Teacher"),
    ("label", "Sam Lee\nExperience\nCompany: Foo\nDesignation: Chartered Accountant\nDuration: May 2020 - till date", "Chartered Accountant"),
    ("no heading, dated", "Sam Lee\nsam@x.test\n+91 00000\nPune\nIndia\nEnglish\nHindi\nMarathi\nCycling\nFoo\nUX Designer\nJan 2020 - Present", "UX Designer"),
]
for name, text, want in READS:
    got = titles.from_resume(text); ok(got == want, f"{name}: {got!r}")
for name, text in [("empty", ""), ("a student with no job", "Sam Lee\nEducation\nB.Tech, Foo College, 2021 - Present\nSkills\nPython"),
                   ("a sentence is not a title", "Sam Lee\nExperience\nI worked with the product manager\nLed the team as a senior engineer."),
                   ("only a company", "Sam Lee\nExperience\nKestrel Pay\n2020 - Present\n• Built the ledger"),
                   ("a bullet naming someone else", "Sam Lee\nExperience\nKestrel Pay 2020 - Present\n• Engineering Manager\n")]:
    got = titles.from_resume(text); ok(got == "", f"{name}: blank, not a guess ({got!r})")
ok(titles.from_resume("\x00<script>alert(1)</script>\nExperience\n<b>Engineer</b>") == "", "markup is not a title")

every = [r for _, rs in titles.ROLES for r in rs]
ok(len(every) == len({r.lower() for r in every}), f"no role is listed twice ({len(every)} roles)")
lost = [r for r in every if not functions.functions_of(r)]
ok(not lost, f"every role on the list can be matched to open roles {lost}")
ok(titles.known_role("  backend  engineer ") == "Backend Engineer" and titles.known_role("Astronaut") == "", "finds a role whatever its case")
for seek, role in [("Nurse", "Registered Nurse, ICU"), ("Chef", "Sous Chef"), ("Teacher", "Maths Teacher"), ("Customer Support Specialist", "Support Specialist, Nights"),
                   ("Procurement Manager", "Procurement Lead"), ("Content Writer", "Content Marketing Manager"), ("QA / Test Engineer", "QA Tester")]:
    ok(functions.functions_of(seek) & functions.functions_of(role), f"{seek} matches {role}")
