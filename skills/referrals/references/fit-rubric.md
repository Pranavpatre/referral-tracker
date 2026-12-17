# Fit rubric

How to judge whether a person fits an open role. The referrer is putting their name on the
referral, so the rubric asks one question: **what in their own words shows they can do this
role, and what is missing or against them?**

Use it for every role in `matched_jobs`. You fill in scores and evidence; `tracker.py` adds up
the fit and sets the verdict, so the same evidence always gives the same number.

## 1. Read the role first

From the full description (`roles --id <id>`), write down:
- **Must-haves:** the 2 to 5 requirements the posting makes non-negotiable ("5+ years",
  "shipped ML systems in production", "fluent Japanese"). Not the wish list. Mark one as a
  `dealbreaker` only if the posting insists on it and a good hire couldn't pick it up in the first
  months: a licence, a certificate the law asks for, a language, a required degree. Tools and years
  are must-haves, not dealbreakers. If the posting asks for particular colleges, that's a must-have.
- **Level:** the seniority the title and description ask for.
- **Domain:** the industry or problem space, if the posting cares about it.
- **Location and work rules:** city, on-site, remote regions, visa or clearance.

## 2. Score five things, 0 to 3

| Dimension | Weight | What it asks |
|---|---|---|
| `function` | 35 | Do they do the kind of work this role does? (PM vs engineer vs sales, and the specialty within it) |
| `must_haves` | 30 | How well do they meet the must-haves from step 1? Score each, then average. |
| `level` | 20 | Is their seniority (title, years, scope) right for the role? |
| `domain` | 10 | Have they worked in this industry or on this problem? Score 3 if the role doesn't care. |
| `location` | 5 | Can they work where the role says? Score 3 if the role is open everywhere. |

Score levels, for each dimension and each must-have:
- **3** – did it: they say they did this, at the role's level or above.
- **2** – did part of it: smaller scope, one level below, or most of the must-have but not all.
- **1** – near it: a related function, worked alongside it, or a skill that transfers.
- **0** – the evidence says no: a different function, two or more levels off, a location the role
  doesn't allow.
- **`null`** – they didn't say. Don't guess. Add what you'd need to `missing_info`.

For `function`, judge what they do day to day, not the words they share with the posting:
- **3** same job. **2** same line of work, different specialty or setting. **1** works next to it
  (tests, supports, sells or coordinates what this role makes). **0** a different line of work.

Rules for evidence:
- **No evidence, no points.** Every score above 0 needs `evidence`: a short phrase from their
  message, headline or resume, in their words. A `null` counts as 0 in the fit, so a person
  can't score high without telling you enough.
- **Doing it is not being near it.** "Led the payments migration" is a 3; "was on the team
  during the migration" is a 1.
- **Jobs outweigh lists.** A skill that appears only in a summary or a skills list, with no job or
  project that used it, is a 1 at most.
- **Same tool, different scale.** Knowing the language isn't running it at the size or on the
  platform the posting describes. If the posting asks for both, score them as separate must-haves.
- Count full-time work towards years. Internships, courses and part-time study projects show
  skills, not years.
- A famous college or employer isn't evidence for any score. Score what they did there.
- A title alone shows function and level, not must-haves.
- Contradictions (dates that don't add up, a title that changes) are gaps to ask about, not a
  reason to score 0.

## 3. Knockouts

Set `knockout` to a short reason when one of these is true. It caps the fit at 40:
- the role they asked for is closed or doesn't exist (say so, and match other roles if any fit)
- the posting requires a location, visa, clearance or language they've said they don't have
- their level is two or more levels away from the role in either direction

Some limits are applied by `tracker.py`, so you don't need to lower other scores to match:
- `function` 0, or a dealbreaker scored 0: the fit is capped at 40.
- any must-have scored 0: capped at 74, or at 40 when `function` is 1 or lower.
- a dealbreaker they only partly meet, or didn't mention: capped at 74.

### Hard cases

| Role | Person | Scores that matter |
|---|---|---|
| Paediatric nurse, registration required | Nurse, 6 years on a children's ward, registered | function 3, registration 3: strong |
| Interior designer, 5+ years | Interior designer, 4 years, same kind of projects | function 3, years 2: good, a little short |
| Brand marketer, consumer goods | Brand marketer in banking, same size of campaigns | function 3, domain 1: good, new industry |
| Architect, licence required | Architectural drafter, 8 years, no licence | function 1, licence 0: no match |
| Video editor, Premiere Pro | Event planner who lists Premiere Pro under skills | function 0, Premiere Pro 1: no match |

## 4. Write what a referrer reads

For each matched role:
- `strengths`: 2 or 3 points, each tied to evidence ("Ran growth for a 2M-user app – matches
  'scaled a consumer product'").
- `gaps`: the must-haves or requirements they miss or haven't shown, most important first. A gap
  is about the role, so name the requirement ("Posting asks for 5+ yrs ML infra; they show 2").
- `flags`: anything else the referrer should know before vouching: a knockout, a role posted long
  ago, a visa need, a resume still to come. Leave it empty if nothing stands out.
- `reason`: one sentence that sums up the fit.

`missing_info` stays at the person level: what you'd need to judge them properly ("resume",
"years of experience", "which role").

## Verdicts (set by `tracker.py` from the best match)

- `strong`: fit 75 or more. Someone scored 2 or lower on `level` or `function` is capped at 74: a
  level short, or coming from a neighbouring job, is a stretch whatever else matches.
- `possible`: fit 50 to 74.
- `needs_info`: less than half the weight has evidence (for example, a message with no role, no
  headline and no resume), or there's no match because you couldn't tell what they do,
  or the right kind of work but not one must-have known.
- `no_match`: they're clear about what they do and no open role fits, or a knockout applies.

## Fairness

Score only skills and experience. Never guess or use age, gender, ethnicity, nationality,
religion, disability or family status, including from a name, a photo or a graduation year.
Don't score how polished the message or its English is, and don't mark someone down for being
a stranger to the referrer. A short message means `null`s and `missing_info`, not low scores.
