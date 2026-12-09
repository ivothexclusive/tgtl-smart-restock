# TGTL Smart Restock

**An AI-assisted inventory and reorder planner on Microsoft Azure, built for my own Amazon business, Too Good Too Leave LLC.**

Small sellers run out of best sellers at peak demand, or tie up cash in stock that barely moves, because reorders are made from gut feel and hand counts. I ship my own Amazon orders, so the stock sits on my shelf and this problem is mine.

TGTL Smart Restock tracks what is on the shelf and subtracts every Amazon sale. Every morning at 6:30 it emails me **what to reorder, how many, and by when**.

![Morning briefing email](docs/screenshots/morning-email-demo.png)

## Architecture

```mermaid
flowchart LR
    staff["You and staff<br/>browser, Entra ID sign-in"] --> app
    amazon["Amazon Seller Central<br/>order report upload<br/>(SP-API later)"] --> app
    subgraph Azure["Azure resource group: rg-tgtl-restock"]
        app["App Service<br/>Python Flask web app<br/>/api/run-forecast"]
        sql[("Azure SQL Database<br/>free offer, serverless")]
        aoai["Azure OpenAI<br/>small model, once a day"]
        la["Logic Apps<br/>daily 6:30 AM trigger"]
        kv["Key Vault"]
        ai["Application Insights<br/>+ Log Analytics"]
        app <--> sql
        app <--> aoai
        la -- "1. get key" --> kv
        la -- "2. POST" --> app
        app -.-> ai
    end
    la -- "3. email" --> inbox["Owner's inbox<br/>morning reorder briefing"]
```

| Service | Job |
| --- | --- |
| **Azure App Service** (Linux, Python 3.12) | Private web app: products, receiving, Amazon order import, sales history, reorder plan, inventory value |
| **Azure SQL Database** (free offer, serverless, auto-pause) | Single source of truth: products, suppliers, sales, receipts, recommendations |
| **Azure OpenAI** | Reviews 90 days of daily sales and adjusts the formula plan for trends and seasonal peaks |
| **Logic Apps** (Consumption) | Runs the plan every morning and emails the briefing |
| **Key Vault** | Holds the shared secret between the Logic App and the web app |
| **Application Insights / Log Analytics** | Request failures, run times, alerting |

## How the reorder plan works

1. **Formula baseline** (always runs, fully explainable):
   *reorder point = daily sales velocity x lead time + safety stock*. Quantities round up to the supplier's case pack.
2. **AI review**: Azure OpenAI sees the baseline plus 90 days of daily sales per SKU and may adjust quantity, date and urgency for trends, weekday patterns and peaks (Prime Day, Black Friday, holidays).
3. **Guardrails**: every AI field is validated in code. Negative or oversized quantities (over 3x the formula), past dates and unknown SKUs are rejected and that SKU keeps the formula answer. The AI also cannot order an item whose stock already covers lead time plus the review period. If the AI call fails, the whole run uses the formula. Each row records whether it came from `ai` or `formula`.

Details: [docs/ai-design.md](docs/ai-design.md).

## Security decisions

- **No passwords or keys in code or config.** The web app reaches Azure SQL and Azure OpenAI with its **system-assigned managed identity**. API keys are turned off on the OpenAI resource.
- **Least privilege:** the identity is `db_datareader` + `db_datawriter` only (no DDL), and gets **Cognitive Services OpenAI User** and **Key Vault Secrets User**, scoped to single resources.
- **Microsoft Entra-only authentication** on the SQL server.
- **App Service Authentication** (Entra ID) in front of the whole site; HTTPS only, TLS 1.2, FTPS off.
- The scheduler endpoint needs a secret header; the secret lives in **Key Vault** and the Logic App reads it with its own managed identity.
- CSRF tokens on every form; re-importing a report can never double-count sales (unique order + SKU key).

More: [docs/security.md](docs/security.md).

## Running on Azure

Live deployment in my own subscription (email address blurred).

| | |
|---|---|
| ![Resource group](docs/screenshots/azure-resource-group.png) | ![Resource visualizer](docs/screenshots/azure-resource-visualizer.png) |
| ![Logic App run history](docs/screenshots/azure-logic-app-runs.png) | ![Logic App successful run](docs/screenshots/azure-logic-app-run-detail.png) |

![Live reorder plan](docs/screenshots/azure-live-reorder-plan.png)

The live plan above shows the AI guardrail at work: items with 250+ days of stock get a "slow mover" note instead of an order.
The four runs in the history include three failed first attempts while I finished the setup; the errors I hit and their fixes are in [docs/deployment.md](docs/deployment.md).

## Screenshots (demo data)

| Dashboard | Reorder plan |
| --- | --- |
| ![Dashboard](docs/screenshots/dashboard-demo.png) | ![Reorder plan](docs/screenshots/reorder-plan-demo.png) |
| **Weekly sales** | **Inventory value** |
| ![Sales](docs/screenshots/sales-demo.png) | ![Inventory value](docs/screenshots/inventory-value-demo.png) |

All screenshots use made-up `SAMPLE-` products. Real store data stays in the private database.

## Run it on your PC in 2 minutes (no Azure needed)

```bash
cd app
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install Flask
flask --app app seed-demo      # 6 sample products + 90 days of sample Amazon orders
flask --app app run            # open http://127.0.0.1:5000
```

Demo mode uses SQLite and the formula only. Tests: `pip install pytest && pytest` from the repo root.

## Deploy to Azure

Full walkthrough with every command: **[docs/deployment.md](docs/deployment.md)**. In short:

1. `az group create` and a $15 budget alert.
2. `az deployment group create -f infra/main.bicep`: SQL, App Service, Azure OpenAI, Key Vault and monitoring, with role assignments.
3. Run `sql/01_schema.sql` and `sql/02_app_identity.sql`.
4. `az webapp up` from `app/`, then turn on App Service Authentication.
5. Build the Logic App from `logicapp/daily-briefing.workflow.json`.

## Cost

| Service | Tier | Expected monthly cost |
| --- | --- | --- |
| Azure SQL Database | Free offer (100,000 vCore-seconds + 32 GB a month), auto-pause when used up | $0 |
| App Service | F1 Free | $0 |
| Azure OpenAI | Small model, Global Standard, one short run a day | cents |
| Logic Apps | Consumption, about 5 actions a day | cents |
| Key Vault, App Insights | Standard, free data allowance | cents |

A $15 budget alert is set before anything is created.

## Repository layout

```text
app/                 Flask app (app.py), forecast engine, Amazon importer, Azure OpenAI client, prompt
app/templates/       Pages and the HTML email
sql/                 Azure SQL schema, managed-identity user, product template, useful queries
infra/main.bicep     Infrastructure as code for everything except the Logic App
logicapp/            Logic App workflow definition (code view)
docs/                Deployment, security, AI design, runbook, interview notes, screenshots
sample-data/         Made-up Amazon order report for testing
tests/               15 pytest tests: importer, forecast math, AI guardrails, pages, API auth
```

## What I'd do next

- Pull orders automatically with Amazon's **Selling Partner API** (private, self-authorized app), no daily upload.
- **Private endpoints** for SQL and OpenAI plus VNet integration for the web app.
- A **GitHub Actions** deploy job with OIDC federated credentials and a staging slot.
- A purchase-order page that drafts the supplier email from the day's plan.

---

Built by **Iverson Thomas**: Microsoft Certified Azure Administrator Associate (AZ-104), PMP.
Inspired by the "AI inventory tracker" idea in Cloudtechexec's *5 Azure Projects That Will Get You Hired*; design, code and business integration are my own.
