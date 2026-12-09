# Security design

| Risk | Control | Where |
| --- | --- | --- |
| Leaked database password | No SQL passwords exist. SQL server is **Microsoft Entra-only**; the app signs in with its managed identity | `infra/main.bicep` (`azureADOnlyAuthentication`), `app/db.py` |
| Leaked AI key | OpenAI **local (key) auth disabled**; app gets a token for its managed identity | `disableLocalAuth: true`, `app/ai_client.py` |
| Over-privileged app | Identity gets `db_datareader` + `db_datawriter` only, **Cognitive Services OpenAI User** on one account, **Key Vault Secrets User** on one vault | `sql/02_app_identity.sql`, role assignments in Bicep |
| Anyone on the internet opening the app | **App Service Authentication** with Entra ID, single tenant, sign-in required | deployment.md, Phase 4 |
| Someone calling the scheduler endpoint | `/api/run-forecast` requires `X-Forecast-Key`, compared in constant time; the secret is in **Key Vault**, referenced by App Service and read by the Logic App's managed identity | `app/app.py`, `logicapp/` |
| Secret visible in Logic App run history | `secureData` on the Key Vault and HTTP actions hides inputs and outputs | `logicapp/daily-briefing.workflow.json` |
| Cross-site request forgery on forms | Per-session CSRF token on every POST form | `app/app.py` (`check_csrf`) |
| Data in transit | HTTPS only, minimum TLS 1.2 on App Service and SQL, FTPS disabled | Bicep |
| Double-counted sales | Unique key on (order ID, SKU) and an existence check inside one transaction | `sql/01_schema.sql`, `app/importer.py` |
| Bad AI output changing orders | Validation, ceilings and per-SKU fallback to the formula | `app/forecast.py` (`apply_ai`) |
| Real business data in a public repo | Sample data only (`SAMPLE-` SKUs, made-up supplier); `.gitignore` blocks `*.db`, `.env`, `private/` | `.gitignore` |
| Surprise bills | $15 budget alert before deployment; free SQL offer set to **auto-pause** when the monthly allowance is used | deployment.md, Bicep |

## Known trade-offs (and the production fix)

- **Public endpoints with the "Allow Azure services" firewall rule on SQL.** That rule admits any Azure-hosted client, though they still need valid Entra credentials. Production fix: private endpoints for SQL, Key Vault and OpenAI, plus App Service VNet integration. That needs a Basic plan or higher, and private endpoints cost about $7 a month each.
- **A shared secret for the scheduler.** Production fix: put the endpoint behind Entra auth and have the Logic App call it with its managed identity (Easy Auth allowed client applications).
- **F1 plan** has no SLA and sleeps when idle. Production fix: B1 or higher with Always On.
