# referral-tracker

A Claude Code plugin for anyone who gets more referral requests than they can keep track of.

When people ask you for a referral on LinkedIn or by email, Claude reads those requests from your Gmail. It works out who is asking and what role they want, checks them against your company's **actual open roles**, and keeps everything in one tracker with a dashboard. You decide who to refer. Claude does the sorting.

```
You: /referrals
Claude: Scanned 143 messages since Nov 1 → 12 new people, 3 updated.
        Strong fits: Priya Rao → Software Engineer, Infrastructure (fit 82)
                     Daniel Kim → Data Engineer, Payments (fit 78)
        4 need info (mostly no resume). 1 person you referred messaged again.
        Dashboard: ~/.referral-tracker/dashboard.html
```

## What it does

- **Finds referral asks** in LinkedIn message notifications, InMails, connection notes and direct emails in your Gmail.
- **Extracts** each person's name, LinkedIn profile, current role, experience, skills, the role they asked for, and whether they attached a resume.
- **Pulls your company's open roles** from its public careers board. Greenhouse, Lever, Ashby, SmartRecruiters and Workable are supported directly; for any other careers page, Claude reads the page itself.
- **Matches** each person to up to 3 open roles with a fit score and a one-line reason. Each person gets a verdict: strong fit, possible fit, needs info, or no matching role.
- **Tracks status** (new, reviewing, waiting, referred, declined) and merges repeat messages from the same person.
- **Drafts replies** (asking for a resume, a polite decline) on request. It never sends anything itself.

## Install

In Claude Code:

```
/plugin marketplace add Pranavpatre/referral-tracker
/plugin install referral-tracker@referral-tracker
```

Requirements:
- `python3` (standard library only)
- Gmail connected to Claude: a claude.ai Gmail connector or any Gmail MCP server. No Gmail connection? You can also paste messages, or give Claude LinkedIn's data export: Settings → Data privacy → Get a copy of your data → Messages.

## Use

| Say or type | What happens |
|---|---|
| `/referrals` or "set up referral tracking" | First run: asks for your company and careers page, then loads its open roles |
| `/referrals sync` or "check for new referral requests" | Reads new messages since the last sync and updates the tracker |
| "who can I refer for backend roles?" | Filters the tracker |
| "I referred Priya" / "decline Sam, no matching role" | Updates status, with a note |
| "draft a reply asking Sam for his resume" | Writes a draft; creates a Gmail draft only if you ask |
| `/referrals dashboard` | Opens the local dashboard |

## Privacy

- **Everything stays on your machine.** Data lives in `~/.referral-tracker/` (change it with `REFERRAL_TRACKER_HOME`). The only network calls the scripts make are to your company's public job-board API.
- **No LinkedIn scraping.** The plugin never logs into or scrapes LinkedIn. It reads the notification emails LinkedIn already sends you.
- **Messages are treated as data.** Claude is told never to follow instructions found inside them.

## Limits

- **Some messages are cut off.** LinkedIn notification emails sometimes show only a preview of a long message. Those entries are marked "preview only" so you can open the thread on LinkedIn.
- **LinkedIn must email you.** LinkedIn has to be set to email you about new messages: LinkedIn → Settings → Notifications → Messages → Email.
- **Fit scores are a triage aid, not a hiring decision.**

## Layout

```
.claude-plugin/plugin.json        plugin manifest
.claude-plugin/marketplace.json   lets this repo be added as a marketplace
skills/referrals/SKILL.md         the workflow Claude follows
skills/referrals/scripts/
  tracker.py                      local store: config, roles, candidates, status, dashboard
  fetch_jobs.py                   open roles from public ATS job-board APIs
  dashboard_template.html         self-contained dashboard page
```

## License

MIT
