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

## Use it in other agents (standalone skill)

The skill also works outside Claude Code, in any agent that reads the Agent Skills format (a folder with a `SKILL.md`). Build the standalone package with:

```bash
python3 tools/build_skill.py
```

This writes `dist/referral-tracker/` and `dist/referral-tracker-skill.zip`: the same skill and scripts, renamed `referral-tracker`, with its own README and the license. Copy the folder into your agent's skills folder. It needs `python3` 3.8 or newer and an agent that can run shell commands; Gmail is optional.

## Referral platform

`platform/` is a small web app called **RefSort** that changes where requests come in. Instead of digging through messages, you share a page:

- **Everyone signs in and creates a profile first.** The profile has your name, a required LinkedIn profile link, your title, company, location and experience.
- **Referrers get a page, `/@yourname`.** Add your company to your profile and the page is made for you; its address comes from your LinkedIn link. A switch at the top of your profile and dashboard turns "Taking referral requests" on or off (on by default). Your page shows your profile, a link to your LinkedIn, who you can refer, and your company's open roles, loaded from its careers board.
- **Candidates ask from that page, like a job application.** Clicking a listed role fixes the role, so you don't paste a job link. For a role found elsewhere, use the main button and paste the link. The form fills itself from your profile; you add a resume (PDF), a cover letter, expected pay and notice period.
- **Every request gets an automatic fit check.** It covers the role they asked for, strengths, gaps and missing information, and suggests better-fitting open roles. If they pasted a job link, it checks whether that role is still open.
- **Asks from LinkedIn and Gmail join the same list.** Upload LinkedIn's data export zip (Messages and Invitations) or connect Gmail, read-only, and every conversation that mentions a referral becomes a request with the same fit check. Re-uploading or re-syncing adds only what's new.
- **Referrers work through requests on a dashboard.** Filter by status or verdict, download the resume, mark someone referred or declined, and keep private notes.
- **Candidates follow their requests under "My requests".** They see only the status (Sent, In review, Referred, Not referred), never the fit check or your notes. The app never messages anyone.

Run it locally (Python 3.10+; `pip install pypdf pillow` to read resumes and resize photos):

```bash
cd platform && python3 server.py
```

Then open http://127.0.0.1:8787, sign up, and create your profile with your company to get your page, then load your roles. Data is kept in `~/.referral-platform/`; set `REFERRAL_PLATFORM_HOME` to use a different folder.

**Demo data.** To see a sorted list without real asks, make a referral page, then run `python3 platform/demo.py <your account email>`. It loads six made-up roles at "Northwind Labs" and eight made-up asks into that one account and runs the fit checks.

**Fit checks.** Without Claude, the app uses a rough keyword match and says so on every result. For a real assessment that reads the resume, install the SDK and sign in, then restart the server:

```bash
pip install anthropic
ant auth login   # or set ANTHROPIC_API_KEY
```

**Gmail sync (optional).** In Google Cloud Console, create an OAuth client of type "Web application", add the redirect URI `http://127.0.0.1:8787/gmail/callback`, enable the Gmail API, and add yourself as a test user on the consent screen. Then start the server with the client's ID and secret:

```bash
GOOGLE_CLIENT_ID=... GOOGLE_CLIENT_SECRET=... python3 server.py
```

The app asks only for read-only Gmail access, searches the last 6 months for emails that mention a referral, and keeps the access token in its database, encrypted when `TOKEN_KEY` is set. "Disconnect" on the dashboard deletes it.

The app treats resumes, cover letters and imported messages as data and tells the model to ignore instructions inside them.

**Accounts.** New sign-ups confirm their email before they can send asks or have their page listed; "Forgot your password?" emails a one-hour reset link. Without `SMTP_HOST` set, those emails are printed to the server log instead of sent. Referrers can add a work email (personal providers such as Gmail, Outlook and Yahoo are refused) for a verified badge; it is optional and never holds a page back. If the company they name matches the email's domain, the badge says "Works at Company": a plain match (Acme Corp and acme.com) counts on its own, anything else can be approved or rejected in the "Companies to check" list on `/admin`. Companies already known for a domain are offered as choices during onboarding. Candidates can use any email. Sign in with Google confirms the email, and a company Google account confirms the work email too. `/privacy` and `/terms` are linked from every page. `/admin/insights` shows referrer and candidate funnels, screen-by-screen drop-off, response times, repeat use, one-tap ratings with comments, and where visits come from; each screen opens a click heatmap. RefSort counts page views and clicks itself (`assets/track.js`), with no cookies and an anonymous ID that changes daily, skips admins and bots, and keeps them 90 days. Referrers can block a candidate from an ask's page, and anyone can delete their account and every ask, resume and Gmail link tied to it from the bottom of their profile.

**Limits.** It runs as one process with one SQLite file, which is plenty for a beta; rate limits are kept in memory, so run a single instance.

## Deploying the website

The website is one Python process plus a SQLite file and a folder of resumes, so it needs **one small server with a disk that survives restarts**. Serverless hosts won't work.

### Settings

Set these as secrets on the host (`fly secrets set ...` or `/etc/refsort.env`), never in the repository. [deploy/refsort.env.example](deploy/refsort.env.example) lists them all.

| Setting | What it does |
|---|---|
| `PUBLIC_URL` | The site's address, e.g. `https://refsort.app`. Used for share links, email links and the Gmail redirect. With `https://`, cookies are HTTPS-only and HSTS is on. |
| `TRUST_PROXY=1` | Set when a proxy (Caddy, Fly) sits in front, so rate limits see the visitor's IP. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` | Email for confirmation and password reset, through any SMTP provider (Postmark, Resend, Amazon SES). |
| `ANTHROPIC_API_KEY` | Claude fit checks. Set a monthly spend limit in the Anthropic Console. |
| `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET` | Sign in with LinkedIn (OpenID Connect: name, email and photo). Add `PUBLIC_URL/auth/linkedin/callback` as the redirect URL. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Sign in with Google (name and email only). Add `PUBLIC_URL/auth/google/callback` as the redirect URI. The same keys run Gmail sync when `GMAIL_IMPORT=1`. |
| `GMAIL_IMPORT` | Set to `1` to offer Gmail sync. Add `PUBLIC_URL/gmail/callback` as a redirect URI too. Public use needs Google's app verification for the restricted Gmail scope; until then only test users you add can connect. Off by default. |
| `TOKEN_KEY` | Encrypts stored Gmail access (needs `pip install cryptography`, already in the image). Required for Gmail on a public site; without it Gmail stays off. Make one with `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Rotate with `TOKEN_KEY=new,old`, restart, then remove the old key. |
| `CONTACT_EMAIL` | Shown as "Contact" in the footer. |
| `ADMIN_EMAILS` | Comma-separated emails that can open `/admin` (platform stats). They also get an email for each new sign-up. Set it as a secret, not in a committed file. |
| `REFERRAL_PLATFORM_HOME` | Where the database and resumes live (`/data` in the container). |

### Option A: Fly.io

```bash
fly launch --no-deploy --copy-config     # edit app name, region and PUBLIC_URL in fly.toml first
fly volumes create refsort_data --size 1
fly secrets set SMTP_HOST=... SMTP_USER=... SMTP_PASSWORD=... MAIL_FROM="RefSort <hello@yourdomain>" ANTHROPIC_API_KEY=...
fly deploy
fly certs add yourdomain.com             # then point the domain at the app and update PUBLIC_URL
```

Keep one machine: the database is a file on its volume.

### Option B: a plain Linux server

On Ubuntu with Python 3.10+ and [Caddy](https://caddyserver.com) installed:

1. Copy the repository to `/opt/refsort` and create a `refsort` user and `/var/lib/refsort` owned by it.
2. Put your settings in `/etc/refsort.env` (`chmod 600`).
3. Install [deploy/refsort.service](deploy/refsort.service) and start it with `sudo systemctl enable --now refsort`.
4. Put your domain in [deploy/Caddyfile](deploy/Caddyfile), copy it to `/etc/caddy/Caddyfile` and reload Caddy. It gets the HTTPS certificate itself.
5. Run `pip install pypdf pillow anthropic cryptography` to read resumes, resize photos, run Claude fit checks and encrypt Gmail access.

Or run the same image as Fly does: `docker build -t refsort . && docker run -p 127.0.0.1:8787:8080 -v refsort-data:/data --env-file /etc/refsort.env refsort`.

### Backups

- **Database:** [Litestream](https://litestream.io) copies the SQLite file to S3, R2 or B2 continuously; see [deploy/litestream.yml](deploy/litestream.yml).
- **Resumes:** they're files in `resumes/` next to the database, so Litestream doesn't cover them. Copy that folder to the same bucket on a schedule, for example nightly with `rclone sync`.

Test a restore once before launch.

### Before you open sign-ups

- A privacy policy and terms: the site stores resumes and expected pay.
- Email sending works from the real domain (SPF and DKIM set up with your provider).
- `/healthz` is watched by an uptime monitor.

## Tests

```bash
pip install pillow pypdf cryptography
python tests/run.py
```

Every person in the tests is made up. GitHub runs them on each pull request, except the one that calls real job boards (`--offline`).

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
tools/build_skill.py              builds the standalone skill package into dist/
platform/                         referral platform prototype (web app)
  server.py                       pages, forms, accounts, dashboard
  fitcheck.py                     fit check: Claude, or a keyword fallback
  imports.py                      LinkedIn export and Gmail import
  demo.py                         demo roles and asks for one account
  store.py                        SQLite storage
  mailer.py                       confirmation and password-reset email (SMTP)
  secretbox.py                    encryption for stored Gmail access (TOKEN_KEY)
  style.css
tests/                            website tests: python tests/run.py
Dockerfile, fly.toml              container and Fly.io config for the website
deploy/                           Caddy, systemd, Litestream and settings examples
```

## License

MIT
