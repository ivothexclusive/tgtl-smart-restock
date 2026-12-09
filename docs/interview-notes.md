# Interview notes: how I explain this project

## 30 seconds
"I run an Amazon business selling household products, and reorders were guesswork, so I'd either run out of best sellers or overbuy. I built an inventory planner on Azure: a Python web app on App Service, Azure SQL for products and sales, and Azure OpenAI reviewing 90 days of sales every morning. A Logic App emails me what to reorder, how many, and by when. It's secured with managed identities, Key Vault and Entra ID sign-in, and it runs on free tiers for a few dollars a month."

## Two minutes (STAR)
- **Situation:** I sell household cleaning and personal-care products on Amazon and fulfill orders myself. Stock was tracked by hand.
- **Task:** A daily, data-based reorder decision without paying for inventory software.
- **Action:** I planned it in phases like a PMP project. I designed the SQL schema and built a Flask app with an Amazon order-report importer that can't double-count. The forecast engine is a reorder-point formula reviewed by Azure OpenAI, with guardrails in code. I wrote the infrastructure in Bicep and secured it with managed identities, Entra-only SQL, Key Vault and App Service Authentication. A Logic App runs it daily and emails the plan. 15 automated tests run in GitHub Actions.
- **Result:** *(fill in after a month of real use: stockouts avoided, hours saved, cash freed from slow movers)*

## Questions to expect

| Question | Answer |
| --- | --- |
| Why AI if there's a formula? | The formula is the safety net. The model adds trend and seasonality, and code rejects anything over 3x the formula, negative, or dated in the past. |
| How do you keep the AI from making numbers up? | It only gets my numbers, must return JSON, and every field is validated. A failure falls back to the formula. Each row records `ai` or `formula`. |
| How does the app log in to SQL? | System-assigned managed identity, a contained database user `FROM EXTERNAL PROVIDER`, reader and writer roles only. Entra-only auth, so no SQL passwords exist. |
| Who can open the site? | Only accounts in my tenant, through App Service Authentication with Entra ID. |
| How is the scheduler endpoint protected? | A secret header. The secret is stored in Key Vault; the Logic App reads it with its own managed identity, and run history hides it with secure inputs and outputs. |
| What happens when the daily run fails? | Logic App retries twice, an alert rule emails me, and Application Insights has the exception. |
| How would you harden it for production? | Private endpoints and VNet integration, Entra auth on the API instead of a shared secret, B1+ with Always On, CI/CD with OIDC and a staging slot. |
| Why Logic Apps instead of an Azure Function? | It's a scheduled workflow with an email step: the built-in connectors mean less code to maintain. A timer Function would also work. |
| What did it cost? | SQL free offer, App Service F1, the AI and Logic App cost cents. Budget alert at $15. |
| What was hardest? | Making re-imports safe and keeping the AI honest: the unique (order, SKU) key and the guardrail tests. |

## Terms to say confidently
**Sales velocity**, **lead time**, **safety stock**, **reorder point**, **case pack**, **managed identity**, **least privilege**, **infrastructure as code**, **idempotent import** (running it twice gives the same result).
