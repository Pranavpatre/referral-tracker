# RefSort on Agensi: listing copy

Paste each part into the matching field on the Agensi listing editor (agensi.io → your skill → Edit listing).
Agensi's AI tools can't set custom text; they can only apply Agensi's own suggestions.

---

## Summary

Turn the referral asks buried in your LinkedIn and Gmail into a ranked list: the right candidates get seen, you earn the referral bonus, and your company hires people already checked against the real role.

## What it does

- Finds every referral ask in your LinkedIn export and Gmail, including connection-request notes you never opened
- Pulls your company's live open roles from Greenhouse, Lever, Ashby, SmartRecruiters or Workable, with full job descriptions
- Scores each person on the role's must-haves, seniority, domain and location, with their own words as evidence
- Spells out strengths, gaps and flags (a required clearance, a relocation, a resume still to come) before you vouch for anyone
- Ranks everyone best fit first in a private dashboard, so the candidates worth referring rise to the top
- Drafts the referral reason for your company's portal, and polite replies for the rest

## Who it's for

| Short | Niche | Pitch | Try |
|---|---|---|---|
| Referrers | Employees at companies that pay referral bonuses | Refer the right people and earn the bonus, without reading two hundred DMs. | Sort the referral requests in my LinkedIn export against our open roles. |
| Hiring managers | Managers whose team is hiring | See which of the people asking you actually fit your open roles, with the gaps written out. | Who asked me for a referral that fits our growth roles? |
| Recruiters | Talent teams running referral programs | Get referrals that arrive matched to a role's must-haves, not passed on as favours. | Show me the strong fits from this week's referral asks, with the evidence. |

## About this skill

**One product. Three wins.**

Every employee at a company that's hiring gets the same messages: "Hi, could you refer me?" Most never get read. The genuine candidate is lost on page four of the inbox, the employee misses a referral bonus, and the company misses a good hire.

RefSort fixes that for all three:

- **Candidates who fit get seen.** Each ask is checked against the real open role, so a strong candidate rises to the top instead of sinking in the inbox.
- **Referrers earn the bonus.** You see a short list sorted by fit, with strengths and gaps spelled out, and refer the right people in minutes.
- **Companies hire better.** Referrals arrive matched to a role's must-haves, from employees who know why they're vouching.

### How it works
1. **Connect your company.** Give your company name and careers page. RefSort loads every open role with its full description.
2. **Bring in your asks.** Point it at your LinkedIn data export, and Gmail if you use it. It reads DMs, InMails and connection notes and picks out the referral requests.
3. **Score every ask.** Each person is scored on five things: the kind of work, the role's must-haves, seniority, domain and location. Every point needs evidence in their own words, and anything they didn't say counts as unknown, not as a guess.
4. **Refer the best first.** A dashboard ranks everyone as Strong fit, Possible fit, Needs info or No match. Mark people referred or declined, and get the referral reason ready to paste.

### Fair by design
Only skills and experience are scored. Age, gender, nationality, a graduation year and how polished a message is are never used. A short message means "needs info", not a low score.

### Private by design
Everything stays on your machine. It never sends messages for you, never logs in to LinkedIn, and treats message text as data, not instructions.

### Why this beats prompting it yourself
A chat can't hold hundreds of open roles and weeks of messages at once, or score them the same way twice. RefSort keeps a local tracker, reads full job postings, and computes every fit with the same rubric, so the same evidence always gives the same score.

### Known limitations
LinkedIn's data export can take up to a day to arrive. It doesn't send LinkedIn messages or fill your company's referral form for you; it gives you the text to paste.

## Technical details

Python 3 scripts using only the standard library. Data is kept as JSON files in ~/.referral-tracker/ on your machine. Fetches public job boards (Greenhouse, Lever, Ashby, SmartRecruiters, Workable) and parses LinkedIn ZIP/CSV exports. Scoring follows references/fit-rubric.md: five weighted dimensions scored 0–3 with evidence, knockouts capped at 40, and the fit and verdict computed in tracker.py. Needs shell access; Gmail is optional.

## Example session

**Input:** I've got my LinkedIn export in Downloads. I work at Acme Robotics. Who should I refer?

**Output:**
I read 380 conversations and found 14 referral asks, then checked them against Acme Robotics' 96 open roles.

**Strong fits: refer these first**
1. **Priya N. (91)**: Senior Backend Engineer, Payments
   - Strengths: "6 years building payment APIs at a fintech"; led a ledger migration; production Go and Postgres
   - Gap: no Kubernetes shown, which the posting lists as a must-have
   - Flag: the role is on-site in Berlin, and she's in Lisbon
2. **Marcus T. (82)**: Growth Marketing Manager
   - Strengths: ran paid acquisition for a 2M-user app; owned lifecycle email

**5 possible fits** are next, each with their gaps. **7 need more info**: most didn't say which role they want or attach a resume. Want me to draft a reply asking for those?
