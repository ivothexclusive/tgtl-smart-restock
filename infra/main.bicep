// TGTL Smart Restock: core infrastructure (infrastructure as code)
// Deploys: Azure SQL (free offer, Entra-only auth), App Service (Linux, Python),
// Azure OpenAI with a model deployment, Key Vault, Log Analytics + Application Insights,
// and the role assignments that let the web app use them without passwords.
// The Logic App is created in the portal (its email connector needs an interactive sign-in);
// see logicapp/daily-briefing.workflow.json and docs/deployment.md.
//
// Deploy:
//   az deployment group create -g rg-tgtl-restock -f infra/main.bicep -p infra/main.parameters.json \
//     -p sqlAdminLogin=<your Entra UPN> sqlAdminObjectId=<your Entra object ID> forecastApiKey=<random string>

@description('Region for everything except Azure OpenAI.')
param location string = resourceGroup().location

@description('Region for Azure SQL. Some subscriptions cannot create SQL servers in every region.')
param sqlLocation string = location

@description('Region for Azure OpenAI (model availability differs by region).')
param openAiLocation string = 'eastus2'

@description('Short name used to build resource names.')
param prefix string = 'tgtl-restock'

@description('Your Microsoft Entra sign-in (UPN), made admin of the SQL server.')
param sqlAdminLogin string

@description('Object ID of that Entra user (az ad signed-in-user show --query id -o tsv).')
param sqlAdminObjectId string

@description('App Service plan SKU. F1 is free; B1 if the morning run times out.')
@allowed(['F1', 'B1'])
param appServiceSku string = 'F1'

// Models are retired on a schedule, so there is no default here on purpose.
// In the Foundry portal > Models, pick a current small "mini" chat model available as
// Global Standard in openAiLocation, and copy its exact name and version.
@description('Model name, for example a current gpt-*-mini model.')
param openAiModelName string

@description('Model version string exactly as shown in the Foundry model catalog.')
param openAiModelVersion string

@description('Thousands of tokens per minute for the deployment. 10 is plenty for one daily run.')
param openAiCapacity int = 10

@secure()
@description('Shared secret the Logic App sends in the X-Forecast-Key header.')
param forecastApiKey string

var suffix = uniqueString(resourceGroup().id)
var sqlServerName = 'sql-${prefix}-${uniqueString(resourceGroup().id, sqlLocation)}'
var sqlDbName = 'tgtlrestock'
var webAppName = '${prefix}-app-${suffix}'
var planName = 'plan-${prefix}'
var kvName = take('kv-${replace(prefix, '-', '')}${suffix}', 24)
var openAiName = 'oai-${prefix}-${suffix}'
var openAiDeploymentName = 'restock-mini'

// Built-in role definition IDs
var roleKeyVaultSecretsUser = '4633458b-17de-408a-b874-0445c86b69e6'
var roleCognitiveServicesOpenAIUser = '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'

// ---------- Monitoring ----------
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${prefix}'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${prefix}'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
  }
}

// ---------- Azure SQL (free offer, Entra-only) ----------
resource sqlServer 'Microsoft.Sql/servers@2023-08-01-preview' = {
  name: sqlServerName
  location: sqlLocation
  properties: {
    minimalTlsVersion: '1.2'
    publicNetworkAccess: 'Enabled'
    administrators: {
      administratorType: 'ActiveDirectory'
      azureADOnlyAuthentication: true
      login: sqlAdminLogin
      sid: sqlAdminObjectId
      tenantId: subscription().tenantId
      principalType: 'User'
    }
  }
}

resource sqlDb 'Microsoft.Sql/servers/databases@2023-08-01-preview' = {
  parent: sqlServer
  name: sqlDbName
  location: sqlLocation
  sku: {
    name: 'GP_S_Gen5'
    tier: 'GeneralPurpose'
    family: 'Gen5'
    capacity: 2
  }
  properties: {
    useFreeLimit: true
    freeLimitExhaustionBehavior: 'AutoPause'   // never bill: pause until next month
    autoPauseDelay: 60
    minCapacity: json('0.5')
    maxSizeBytes: 34359738368                   // 32 GB
  }
}

// Lets Azure services (the web app) reach the server. Tighten with a private endpoint in production.
resource sqlAllowAzure 'Microsoft.Sql/servers/firewallRules@2023-08-01-preview' = {
  parent: sqlServer
  name: 'AllowAzureServices'
  properties: {
    startIpAddress: '0.0.0.0'
    endIpAddress: '0.0.0.0'
  }
}

// ---------- Key Vault ----------
resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: kvName
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 7
  }
}

resource kvForecastKey 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'forecast-api-key'
  properties: { value: forecastApiKey }
}

// ---------- Azure OpenAI ----------
resource openAi 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: openAiName
  location: openAiLocation
  kind: 'OpenAI'
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: openAiName
    disableLocalAuth: true          // keys off: Entra ID (managed identity) only
    publicNetworkAccess: 'Enabled'
  }
}

resource openAiDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: openAi
  name: openAiDeploymentName
  sku: {
    name: 'GlobalStandard'
    capacity: openAiCapacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: openAiModelName
      version: openAiModelVersion
    }
  }
}

// ---------- App Service ----------
resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: planName
  location: location
  kind: 'linux'
  sku: {
    name: appServiceSku
  }
  properties: {
    reserved: true   // Linux
  }
}

resource web 'Microsoft.Web/sites@2023-12-01' = {
  name: webAppName
  location: location
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.12'
      appCommandLine: 'gunicorn --bind=0.0.0.0 --timeout 600 app:app'
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      alwaysOn: appServiceSku != 'F1'
      appSettings: [
        { name: 'SCM_DO_BUILD_DURING_DEPLOYMENT', value: 'true' }
        { name: 'DB_BACKEND', value: 'azuresql' }
        { name: 'AZURE_SQL_SERVER', value: sqlServer.properties.fullyQualifiedDomainName }
        { name: 'AZURE_SQL_DATABASE', value: sqlDbName }
        { name: 'AI_MODE', value: 'azure' }
        { name: 'AZURE_OPENAI_ENDPOINT', value: openAi.properties.endpoint }
        { name: 'AZURE_OPENAI_DEPLOYMENT', value: openAiDeploymentName }
        { name: 'FORECAST_API_KEY', value: '@Microsoft.KeyVault(SecretUri=${kvForecastKey.properties.secretUri})' }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsights.properties.ConnectionString }
      ]
    }
  }
}

// ---------- Least-privilege role assignments for the web app's identity ----------
resource webCanReadSecrets 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(kv.id, web.id, roleKeyVaultSecretsUser)
  scope: kv
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleKeyVaultSecretsUser)
    principalId: web.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

resource webCanUseOpenAi 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(openAi.id, web.id, roleCognitiveServicesOpenAIUser)
  scope: openAi
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleCognitiveServicesOpenAIUser)
    principalId: web.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

output webAppName string = web.name
output webAppUrl string = 'https://${web.properties.defaultHostName}'
output sqlServerFqdn string = sqlServer.properties.fullyQualifiedDomainName
output keyVaultName string = kv.name
output keyVaultUri string = kv.properties.vaultUri
output openAiEndpoint string = openAi.properties.endpoint
