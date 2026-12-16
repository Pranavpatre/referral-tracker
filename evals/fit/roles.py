"""Twelve made-up open roles at a made-up company, written like real postings."""
ABOUT = ("Northwind Labs builds software that helps shops take payments and run their business. We care about clear writing, "
         "ownership and kindness. We offer health cover, a learning budget and generous leave, and we welcome people from every background. ")


def role(id, title, team, location, text):
    return {"id": id, "title": title, "team": team, "location": location,
            "url": f"https://jobs.example.test/northwind/{id}", "description": ABOUT + text}


ROLES = [
    role("410001", "Senior Backend Engineer, Payments", "Payments", "Bengaluru",
         "You will design and run the ledger that moves money for merchants. You will own APIs end to end, join an on-call rota and mentor two engineers. "
         "Requirements: 5+ years building backend services in production; strong Go, Java or a similar language; deep knowledge of relational databases; "
         "experience with high-volume transactional systems. Nice to have: Kafka, Kubernetes, payments domain."),
    role("410002", "Frontend Engineer", "Merchant", "Bengaluru or Remote, India",
         "You will build the dashboard merchants use every day. Requirements: 3+ years of frontend development; strong TypeScript and React; "
         "an eye for accessibility and performance; experience working with designers. Nice to have: design systems, GraphQL."),
    role("410003", "Staff Data Engineer", "Data Platform", "London",
         "You will set the direction for our warehouse and pipelines and guide a group of eight engineers. Requirements: 8+ years in data engineering; "
         "expert SQL and Python; Spark or Flink at scale; has led technical strategy across teams. Nice to have: dbt, Snowflake."),
    role("410004", "Machine Learning Engineer, Risk", "Risk", "Bengaluru",
         "You will train and serve models that catch fraud in real time. Requirements: 3+ years shipping machine learning models to production; Python; "
         "feature pipelines and model monitoring; solid statistics. Nice to have: graph models, fraud domain."),
    role("410005", "Product Manager, Checkout", "Product", "Bengaluru",
         "You will own the checkout product from discovery to launch. Requirements: 4+ years in product management; has shipped consumer or payments products; "
         "comfortable with SQL and experiments; writes clearly. Nice to have: Indian payments such as UPI."),
    role("410006", "Growth Marketing Manager", "Marketing", "Mumbai",
         "You will run paid and lifecycle campaigns that bring in new merchants. Requirements: 4+ years in growth or performance marketing; has managed large budgets on "
         "Google and Meta; strong analytics and A/B testing. Nice to have: B2B or small-business audience."),
    role("410007", "Enterprise Account Executive", "Sales", "Mumbai",
         "You will sell to large retailers. Requirements: 5+ years closing enterprise software deals; consistent quota attainment; experience with procurement and "
         "long sales cycles. Nice to have: payments or retail background."),
    role("410008", "Product Designer", "Design", "Remote, India",
         "You will design flows for merchants on web and mobile. Requirements: 3+ years of product design; a portfolio of shipped work; Figma; user research; "
         "interaction design. Nice to have: design systems."),
    role("410009", "People Operations Associate", "People", "Bengaluru",
         "You will support onboarding, payroll and employee questions. Requirements: 1+ years in HR or people operations; careful with detail; comfortable with "
         "spreadsheets and HR systems; knowledge of Indian labour rules is a plus."),
    role("410010", "Engineering Manager, Platform", "Platform", "Bengaluru",
         "You will lead a team of seven platform engineers. Requirements: 2+ years managing engineers; 8+ years in software overall; hiring and coaching; "
         "background in infrastructure or developer tools. Nice to have: Kubernetes."),
    role("410011", "Software Engineering Intern", "Engineering", "Bengaluru",
         "A six-month internship working on internal tools with a mentor. Requirements: studying computer science or similar, or graduated this year; "
         "can code in any language; has built a project of their own."),
    role("410012", "Financial Analyst, Strategic Finance", "Finance", "Mumbai",
         "You will build models for planning and board reporting. Requirements: 3+ years in finance, banking or consulting; expert Excel modelling; "
         "clear communication with leaders. Nice to have: CFA, SQL."),
]
