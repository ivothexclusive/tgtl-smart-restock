#!/usr/bin/env bash
# Finishes the Azure setup after infra/main.bicep: Entra ID sign-in on the web app,
# a $15 monthly budget alert, and the daily-briefing Logic App.
# Run from the repo root in Azure Cloud Shell:  bash scripts/finish_setup.sh <briefing email>
set -euo pipefail
az config set extension.use_dynamic_install=yes_without_prompt -o none 2>/dev/null
EMAIL="${1:?usage: finish_setup.sh <briefing email>}"
RG="${RG:-rg-tgtl-restock}"
WEB=$(az webapp list -g "$RG" --query "[0].name" -o tsv)
KV=$(az keyvault list -g "$RG" --query "[0].name" -o tsv)
LOC=$(az webapp show -g "$RG" -n "$WEB" --query location -o tsv | tr -d ' ' | tr 'A-Z' 'a-z')
SUB=$(az account show --query id -o tsv)
TENANT=$(az account show --query tenantId -o tsv)
echo "web=$WEB kv=$KV loc=$LOC"

echo "== 1. Entra ID sign-in (App Service Authentication)"
APPID=$(az ad app list --display-name tgtl-restock-signin --query "[0].appId" -o tsv)
if [ -z "$APPID" ]; then
  APPID=$(az ad app create --display-name tgtl-restock-signin --sign-in-audience AzureADMyOrg \
    --web-redirect-uris "https://$WEB.azurewebsites.net/.auth/login/aad/callback" \
    --enable-id-token-issuance true --query appId -o tsv)
  az ad sp create --id "$APPID" -o none
fi
SECRET=$(az ad app credential reset --id "$APPID" --display-name easyauth --years 1 --query password -o tsv 2>/dev/null)
az webapp config appsettings set -g "$RG" -n "$WEB" -o none \
  --settings MICROSOFT_PROVIDER_AUTHENTICATION_SECRET="$SECRET"
unset SECRET
# New apps report the classic (v1) auth format; the v2 commands below need the upgrade first.
az webapp auth config-version upgrade -g "$RG" -n "$WEB" -o none 2>/dev/null || true
az webapp auth microsoft update -g "$RG" -n "$WEB" --client-id "$APPID" \
  --client-secret-setting-name MICROSOFT_PROVIDER_AUTHENTICATION_SECRET \
  --issuer "https://login.microsoftonline.com/$TENANT/v2.0" --yes -o none
az webapp auth update -g "$RG" -n "$WEB" --enabled true --unauthenticated-client-action RedirectToLoginPage \
  --redirect-provider azureactivedirectory -o none
# Excluded paths set through the REST API: the CLI flag stores the list text literally.
AUTH_URL="https://management.azure.com/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.Web/sites/$WEB/config/authsettingsV2?api-version=2022-03-01"
az rest --method get --url "$AUTH_URL" > /tmp/auth.json
python3 -c "
import json; a=json.load(open('/tmp/auth.json'))
a['properties']['globalValidation']['excludedPaths']=['/api/run-forecast','/healthz']
json.dump({'properties':a['properties']},open('/tmp/auth2.json','w'))"
az rest --method put --url "$AUTH_URL" --body @/tmp/auth2.json -o none
az webapp restart -g "$RG" -n "$WEB"
echo "sign-in on: $(curl -s -o /dev/null -w '%{http_code}' https://$WEB.azurewebsites.net/) (302 = redirect to sign-in)"

echo "== 2. \$15 monthly budget alert"
cat > /tmp/budget.json <<EOF
{"properties":{"category":"Cost","amount":15,"timeGrain":"Monthly",
 "timePeriod":{"startDate":"$(date -u +%Y-%m-01)T00:00:00Z","endDate":"$(date -u -d '+2 years' +%Y-%m-01)T00:00:00Z"},
 "notifications":{
  "at50":{"enabled":true,"operator":"GreaterThan","threshold":50,"contactEmails":["$EMAIL"]},
  "at80":{"enabled":true,"operator":"GreaterThan","threshold":80,"contactEmails":["$EMAIL"]},
  "at100":{"enabled":true,"operator":"GreaterThan","threshold":100,"contactEmails":["$EMAIL"]}}}}
EOF
az rest --method put -o none --body @/tmp/budget.json \
  --url "https://management.azure.com/subscriptions/$SUB/providers/Microsoft.Consumption/budgets/tgtl-monthly-15?api-version=2023-05-01" \
  && echo "budget created" || echo "BUDGET FAILED (see error above)"

echo "== 3. Outlook.com API connection (needs one interactive sign-in in the portal)"
az rest --method put -o none \
  --url "https://management.azure.com/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.Web/connections/outlook?api-version=2016-06-01" \
  --body "{\"location\":\"$LOC\",\"properties\":{\"displayName\":\"TGTL briefing mail\",\"api\":{\"id\":\"/subscriptions/$SUB/providers/Microsoft.Web/locations/$LOC/managedApis/outlook\"}}}"

echo "== 4. Logic App with managed identity"
az provider register -n Microsoft.Logic --wait -o none   # new subscriptions start unregistered
python3 - "$SUB" "$RG" "$LOC" "$WEB" "$KV" "$EMAIL" <<'PY'
import json, sys
sub, rg, loc, web, kv, email = sys.argv[1:]
wf = json.load(open("logicapp/daily-briefing.workflow.json"))
d = wf["definition"]
d["parameters"]["appUrl"]["defaultValue"] = f"https://{web}.azurewebsites.net"
d["parameters"]["keyVaultName"]["defaultValue"] = kv
d["parameters"]["briefingEmail"]["defaultValue"] = email
conn = {"outlook": {
    "connectionId": f"/subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.Web/connections/outlook",
    "connectionName": "outlook",
    "id": f"/subscriptions/{sub}/providers/Microsoft.Web/locations/{loc}/managedApis/outlook"}}
body = {"location": loc, "identity": {"type": "SystemAssigned"},
        "properties": {"state": "Enabled", "definition": d,
                       "parameters": {"$connections": {"value": conn}}}}
json.dump(body, open("/tmp/la.json", "w"))
PY
LA_PID=$(az rest --method put --body @/tmp/la.json --query identity.principalId -o tsv \
  --url "https://management.azure.com/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.Logic/workflows/la-tgtl-briefing?api-version=2019-05-01")
az role assignment create --assignee-object-id "$LA_PID" --assignee-principal-type ServicePrincipal \
  --role "Key Vault Secrets User" --scope "$(az keyvault show -n "$KV" --query id -o tsv)" -o none
echo "Logic App la-tgtl-briefing created; identity can read the forecast key."
echo "NEXT: authorize the 'outlook' API connection in the portal, then run the Logic App trigger once."
