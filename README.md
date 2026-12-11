# referral-tracker

A Claude Code plugin for anyone who gets more referral requests than they can keep track of.

People ask you for referrals on LinkedIn and by email. Claude reads those messages from your LinkedIn data export and your Gmail, then:
- works out who is asking and what role they want
- checks each person against your company's **actual open roles**
- keeps everything in one tracker with a dashboard

You decide who to refer. Claude does the sorting.

```
You: /referrals  (and give it your LinkedIn export)
Claude: Reviewed 86 conversations from the last 6 months → 12 referral asks.
        Strong fits: Priya Rao → Software Engineer, Infrastructure (fit 82)
                     Daniel Kim → Data Engineer, Payments (fit 78)
        4 need info (mostly no resume). 5 people messaged since your export.
        Dashboard: ~/.referral-tracker/dashboard.html
```

## What it does

- **Finds referral asks** in your LinkedIn messages, in the notes on connection requests, and in direct emails in Gmail.
- **Extracts** each person's name, LinkedIn profile, current role, experience, skills, the role they asked for, and whether they attached a resume.
- **Pulls your company's open roles** from its public careers board.
  - Greenhouse, Lever, Ashby, SmartRecruiters and Workable are supported directly.
  - For any other careers page, Claude reads the page itself.
- **Matches** each person to up to 3 open roles, each with a fit score and a one-line reason. Each person gets a verdict: strong fit, possible fit, needs info, or no matching role.
- **Tracks status** (new, reviewing, waiting, referred, declined) and merges repeat messages from the same person.
- **Drafts replies** (asking for a resume, a polite decline) on request. It never sends anything itself.

## Install

In Claude Code:

```
/plugin marketplace add Pranavpatre/referral-tracker
/plugin install referral-tracker@referral-tracker
```

If you use the Claude desktop app, run the same thing from your Mac's Terminal app instead:
`claude plugin marketplace add Pranavpatre/referral-tracker && claude plugin install referral-tracker@referral-tracker`

You'll need:
- `python3`. It uses only Python's standard library, so there's nothing else to install.
- **Your LinkedIn data export.** In LinkedIn: Settings & Privacy → Data privacy → Download your data → tick **Messages** and **Invitations** → Request archive.
  - **Messages** covers your DMs and InMails. LinkedIn says it takes up to 48 hours.
  - **Invitations** covers the notes people add to connection requests, a common place to ask for a referral. It usually arrives within 10 minutes.
  - LinkedIn emails a download link, which works for 72 hours. Give Claude the `.zip` file(s).
- *(Optional)* **Gmail connected to Claude**, through a claude.ai Gmail connector or any Gmail MCP server. It catches referral requests sent by email and tells you who messaged you on LinkedIn since your last export.

### Why the export and not LinkedIn's emails?
LinkedIn's "Kartik just messaged you" emails contain only the sender's name and headline, never the message itself. You can't tell from them whether someone asked for a referral. The export has the full text of every conversation.

## Use

| Say or type | What happens |
|---|---|
| `/referrals` or "set up referral tracking" | First run: asks for your company and careers page, then loads its open roles |
| "check my referral requests, export is in ~/Downloads" | Reads the LinkedIn export and Gmail, then updates the tracker |
| "who can I refer for backend roles?" | Filters the tracker |
| "I referred Priya" / "decline Sam, no matching role" | Updates status, with a note |
| "draft a reply asking Sam for his resume" | Writes a draft; creates a Gmail draft only if you ask |
| `/referrals dashboard` | Opens the local dashboard |

Each time you download a new export, it shows only conversations you haven't reviewed yet, plus older ones where the person has written again.

## Privacy

- **Everything stays on your machine.** Data lives in `~/.referral-tracker/` (change it with `REFERRAL_TRACKER_HOME`). The only network calls the scripts make are to your company's public job-board API.
- **No LinkedIn scraping.** The plugin never logs in to LinkedIn or scrapes it. It reads the export LinkedIn gives you.
- **Messages are treated as data.** Claude is told never to follow instructions found inside them.

## Limits

- **The export is a snapshot.** Messages that arrive after you download it show up only as "who messaged since your export" (if Gmail is connected) until you download a fresh export.
- **Fit scores are a triage aid, not a hiring decision.**

## Layout

```
.claude-plugin/plugin.json        plugin manifest
.claude-plugin/marketplace.json   lets this repo be added as a marketplace
skills/referrals/SKILL.md         the workflow Claude follows
skills/referrals/scripts/
  import_linkedin.py              reads LinkedIn's export (messages + connection-request notes), lists what's not yet reviewed
  tracker.py                      local store: config, roles, candidates, status, dashboard
  fetch_jobs.py                   open roles from public ATS job-board APIs
  dashboard_template.html         self-contained dashboard page
```

## License

MIT
