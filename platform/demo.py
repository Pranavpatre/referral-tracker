"""Fill a referrer's account with demo roles and demo asks, so the sorted list has something to sort.

    python3 platform/demo.py you@example.test

Everything here is made up (Northwind Labs, the people, the job links). It touches only that one account:
it replaces its roles, adds the demo asks (or refreshes them if they are already there) and re-runs every fit check.
"""
import sys
import time

import fitcheck
import store

ROLES = [
    {"id": "nw-123", "title": "Senior Backend Engineer, Payments", "team": "Payments", "location": "London",
     "url": "https://jobs.example.test/northwind/123",
     "description": "Build and run the payments ledger in Go and Postgres. Own settlement, reconciliation and idempotent "
                    "APIs for card and bank transfers. Kafka, distributed systems, on-call. 5+ years of backend experience."},
    {"id": "nw-124", "title": "Staff Data Engineer", "team": "Data", "location": "London",
     "url": "https://jobs.example.test/northwind/124",
     "description": "Design batch and streaming pipelines with Spark, Airflow, dbt and Kafka. Own the Snowflake warehouse, "
                    "data quality, lineage and modelling for finance analytics."},
    {"id": "nw-125", "title": "Product Designer, Checkout", "team": "Design", "location": "Remote, Europe",
     "url": "https://jobs.example.test/northwind/125",
     "description": "Design the checkout flow end to end: user research, prototypes in Figma, interaction design, "
                    "accessibility and the design system, working closely with payments engineers."},
    {"id": "nw-126", "title": "Frontend Engineer, Merchant Dashboard", "team": "Merchant", "location": "London",
     "url": "https://jobs.example.test/northwind/126",
     "description": "React and TypeScript. Build the dashboard merchants use for payouts and reports: charts, tables, "
                    "accessibility, performance and the design system."},
    {"id": "nw-127", "title": "Site Reliability Engineer", "team": "Platform", "location": "Berlin",
     "url": "https://jobs.example.test/northwind/127",
     "description": "Kubernetes, Terraform and AWS. Observability with Prometheus and Grafana, incident response, "
                    "on-call, capacity planning and reliability reviews."},
    {"id": "nw-128", "title": "Engineering Manager, Risk", "team": "Risk", "location": "London",
     "url": "https://jobs.example.test/northwind/128",
     "description": "Lead a team of six engineers building fraud detection and risk scoring. Hiring, coaching, delivery, "
                    "and partnership with machine learning."},
]

ASKS = [  # name, title, company, years, role id, note
    ("Priya Shah", "Senior Software Engineer", "Monzo", "7", "nw-123",
     "I'm a senior backend engineer on the payments ledger at Monzo: Go and Postgres, settlement and reconciliation, "
     "idempotent APIs for card and bank transfers, Kafka and distributed systems, and I share on-call. "
     "Seven years of backend experience, based in London."),
    ("Daniel Okafor", "Data Engineer", "Wise", "5", "nw-124",
     "Five years as a data engineer at Wise. I build pipelines in Spark and Airflow and model data in dbt "
     "for the finance team, with a strong interest in streaming. Looking for a staff-level step up in London."),
    ("Mei Tanaka", "Product Designer", "Klarna", "4", "nw-125",
     "Product designer at Klarna for four years, mostly onboarding and some checkout flow work: Figma prototypes, "
     "interaction design and user research with shoppers. I'd love to work on Northwind checkout."),
    ("Jonas Weber", "Frontend Developer", "N26", "3", "nw-126",
     "Frontend developer at N26 working in React on internal tools for the support team. I like clean interfaces "
     "and have shipped a few small dashboards, mostly forms and lists, in plain JavaScript."),
    ("Ifeoma Adeyemi", "DevOps Engineer", "Zalando", "4", "nw-127",
     "DevOps engineer, four years, mostly Jenkins pipelines and some AWS. Learning Kubernetes now."),
    ("Tomás Pereira", "Software Engineer", "Freelance", "2", "nw-128",
     "I'm a software engineer with two years of freelance work. I'd like to move into management. Could you refer me?"),
    ("Hana Novak", "Graduate", "", "0", "nw-123",
     "Hi! I just graduated and I'm applying everywhere. Please refer me."),
    ("Ravi Menon", "Backend Engineer", "Revolut", "4", "nw-123",
     "Backend engineer at Revolut, four years. Java and Postgres services for card transfers, some Kafka, "
     "reconciliation jobs and on-call. Happy to relocate to London."),
]


def main(email):
    u = store.q("SELECT * FROM users WHERE email = ?", (email.lower(),), one=True)
    if not u or not u["gives_referrals"]:
        sys.exit(f"No referrer account with the email {email}. Sign up and make a referral page first.")
    store.save_roles(u["id"], ROLES)
    added = 0
    for i, (name, title, company, years, role_id, note) in enumerate(ASKS):
        old = store.q("SELECT id FROM requests WHERE referrer_id = ? AND source = 'demo' AND external_id = ?",
                      (u["id"], f"demo-{i}"), one=True)
        if old:
            store.run("UPDATE requests SET current_title = ?, current_company = ?, years_exp = ?, role_id = ?, cover_letter = ? "
                      "WHERE id = ?", (title, company, years, role_id, note, old["id"]))
            continue
        store.run("INSERT INTO requests (referrer_id, candidate_id, created_at, name, email, current_title, current_company, years_exp, "
                  "role_id, cover_letter, source, external_id) VALUES (?, 0, ?, ?, ?, ?, ?, ?, ?, ?, 'demo', ?)",
                  (u["id"], time.time() - (i + 1) * 5400, name, name.split()[0].lower() + "@example.test", title, company, years, role_id, note, f"demo-{i}"))
        added += 1
    rows = store.q("SELECT id FROM requests WHERE referrer_id = ?", (u["id"],))
    for r in rows:
        fitcheck.run(r["id"])
    print(f"Loaded {len(ROLES)} demo roles, added {added} demo asks, checked {len(rows)} asks.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
