# Deploying TGTL Smart Restock to Azure

Every step, in order. Commands use Azure CLI in PowerShell or Bash. Take the screenshot listed at the end of each phase for the portfolio (see [screenshots/README.md](screenshots/README.md)).

**Before you start:** an Azure subscription, [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), Python 3.12, Git, and the [ODBC Driver 18 for SQL Server](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server) if you want to run against Azure SQL from your PC.

---

## Phase 0: Resource group and budget

```bash
az login
az group create --name rg-tgtl-restock --location southcentralus
```

Portal > **Cost Management > Budgets** > Add: scope `rg-tgtl-restock`, $15 a month, email alerts at 50%, 80% and 100%.

Screenshot: the budget.

## Phase 1: Deploy the infrastructure (Bicep)

1. Get your own Entra sign-in name and object ID (you become the SQL admin):

   ```bash
   az ad signed-in-user show --query "{upn:userPrincipalName, id:id}" -o table
   ```

2. Check the AI model. `main.parameters.json` uses `gpt-4.1-mini` version `2025-04-14`. Models retire on a schedule: list what your region offers with `az cognitiveservices model list -l eastus2 -o table` and change the two values if needed.

3. Make a random shared secret for the scheduler:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

4. Deploy:

   ```bash
   az deployment group create -g rg-tgtl-restock \
     -f infra/main.bicep -p infra/main.parameters.json \
     -p sqlAdminLogin=<your UPN> sqlAdminObjectId=<your object id> \
        forecastApiKey=<the secret>
   # main.parameters.json sets the regions (app: westus2, SQL: southcentralus, AI: eastus2)
   # and the model (gpt-4.1-mini 2025-04-14). Override with -p if yours differ.
   ```

   Outputs show the web app name and URL, SQL server, Key Vault and OpenAI endpoint. Save them in your notes.

   If the deployment says the free SQL offer is already used in this subscription, remove `useFreeLimit` and `freeLimitExhaustionBehavior` from `main.bicep` or delete the other free database.

   **Quota and region problems I actually hit (new subscription, Dec 2026):**

   | Error | Cause | Fix |
   | --- | --- | --- |
   | `SubscriptionIsOverQuotaForSku` (App Service F1) | New subscriptions have 0 App Service quota in some regions | Validate first and pick a region that passes: `az deployment group validate ... -p location=<region>`. West US 2 worked |
   | `RegionDoesNotAllowProvisioning` (SQL) | That region was not accepting new SQL servers for this subscription | Set `sqlLocation` to another region (South Central US worked). The server name includes the region, so a retry gets a fresh name |
   | `InsufficientQuota` (Azure OpenAI) | 0 tokens-per-minute quota for the newest mini model | `az cognitiveservices usage list -l eastus2` shows where you have quota. `gpt-4.1-mini` had 200K TPM |

Screenshot: the resource group's resource list.

## Phase 2: Database tables and app access

1. Portal > SQL database `tgtlrestock` > **Networking**: add your current client IP.
2. **Query editor** > sign in with Microsoft Entra.
3. Run `sql/01_schema.sql`.
4. Open `sql/02_app_identity.sql`, replace `tgtl-restock-app` with the **web app name** from the outputs, and run it.

Screenshot: the tables in Query editor, and the `CREATE USER ... FROM EXTERNAL PROVIDER` result.

## Phase 3: Deploy the code

From the `app/` folder:

```bash
az webapp up --name <web app name> --resource-group rg-tgtl-restock --runtime "PYTHON:3.12"
```

`az webapp up` zips the folder; App Service installs `requirements.txt` and starts gunicorn (the start command is set in Bicep). Then:

```bash
curl https://<web app name>.azurewebsites.net/healthz       # {"status":"ok"}
```

The first request after idle can take a minute on F1, and the database may be resuming from auto-pause.

## Phase 4: Make the site private (Entra ID sign-in)

Portal > web app > **Authentication** > **Add identity provider** > **Microsoft**:

- App registration: create new; supported account types: **current tenant - single tenant**.
- Restrict access: **Require authentication**; unauthenticated requests: **HTTP 302 redirect**.

Then exclude the two machine endpoints so the Logic App and health checks still work. `/api/run-forecast` stays protected by the secret header.

```bash
az webapp auth update -g rg-tgtl-restock -n <web app name> \
  --excluded-paths "[/api/run-forecast,/healthz]"
```

Open the site: you get a Microsoft sign-in, then the dashboard with your name top right.

Screenshot: the Authentication blade and the signed-in dashboard.

## Phase 5: Load your real products and sales

1. **Suppliers** page: add your supplier(s) with real lead times.
2. **Products**: add each SKU exactly as it appears in Seller Central, with case pack, unit cost and minimum. For many SKUs, fill in `sql/03_load_my_products_template.sql` instead (keep that copy off GitHub).
3. **Import orders**: Seller Central > Reports > Fulfillment > **All Orders**, last 90 days, upload.
4. **Receive stock**: do a shelf count and enter corrections, so on-hand numbers match the shelf.
5. **Reorder plan** > **Run plan now**. The Source column should say `ai` for most rows.

If Source is `formula` everywhere, check Application Insights > Failures. Common causes: role assignment still propagating (wait 10 minutes), wrong deployment name, or an API version the model doesn't support (set `AZURE_OPENAI_API_VERSION`).

## Phase 6: Logic App (daily email)

1. Portal > **Logic App** > Create > **Consumption**, name `la-tgtl-briefing`, same resource group and region.
2. Logic App > **Identity** > System assigned: **On**. Then give it read access to the secret:

   ```bash
   LA_ID=$(az logic workflow show -g rg-tgtl-restock -n la-tgtl-briefing --query identity.principalId -o tsv)
   KV_ID=$(az keyvault show -n <key vault name> --query id -o tsv)
   az role assignment create --assignee-object-id $LA_ID --assignee-principal-type ServicePrincipal \
     --role "Key Vault Secrets User" --scope $KV_ID
   ```

3. Designer: add any email action first (**Outlook.com**, **Office 365 Outlook** or **Gmail** > Send an email) and sign in. This creates the connection.
4. **Code view**: paste `logicapp/daily-briefing.workflow.json`. Set the parameters `appUrl`, `keyVaultName`, `briefingEmail`, and copy the connection IDs from the connection you just made. For Gmail, swap the two email actions back in the designer (Gmail fields are named differently).
5. Save, then **Run trigger**. Check run history: every step green, and the email arrives.

Screenshot: the designer, a green run, and the email.

## Phase 7: Monitoring and alerts

1. Web app > **Application Insights**: confirm requests show up.
2. **Alert rule** on the Logic App: signal **Runs Failed** > 0 over 1 day, action group emails you.
3. **Alert rule** on the web app: **Http 5xx** > 5 in 15 minutes.
4. SQL database > Overview > **Free amount remaining**: check weekly at first.

Screenshot: the alert rules list.

## Clean up

Everything is in one resource group:

```bash
az group delete --name rg-tgtl-restock
```

Key Vault is soft-deleted for 7 days; purge it if you redeploy with the same name.
