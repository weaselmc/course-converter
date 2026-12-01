// course-converter — Azure deployment
//
//   az deployment sub create \
//     --location australiaeast \
//     --template-file infra/main.bicep \
//     --parameters environment=dev \
//                   openaiResourceGroup=<RG of your AOAI> \
//                   openaiResourceName=<your-AOAI> \
//                   openaiEndpoint=<from: az cognitiveservices account show --query properties.endpoint> \
//                   diResourceGroup=<RG of your DI> \
//                   diResourceName=<your-DI> \
//                   diEndpoint=<from: az cognitiveservices account show --query properties.endpoint>
//
// Design:
// - Zero static secrets by default: the App Service uses its system-assigned
//   Managed Identity for both Azure OpenAI and Document Intelligence
//   (role assignments below). API-key secrets in Key Vault are optional
//   and only needed if you can't grant the roles.
// - Key Vault: tenant-only, soft delete + purge protection.
// - App Service (Linux, Python 3.11) over HTTPS only, FTP state disabled.

@description('Deployment environment name (used in all resource names)')
param environment string

@description('Azure location')
param location string = resourceGroup().location

@description('App Service plan SKU')
@allowed(['B1', 'B2', 'EP1', 'EP2'])
param planSku string = 'EP1'

@description('Existing Azure OpenAI resource (Cognitive Services + OpenAI)')
param openaiResourceGroup string

@description('Existing Azure OpenAI resource')
param openaiResourceName string

@description('Existing Document Intelligence resource')
param diResourceGroup string

@description('Existing Document Intelligence resource')
param diResourceName string

@description('OpenAI deployment name on the AOAI resource')
param openaiDeployment string = 'gpt-4o'

@description('Azure OpenAI endpoint — the dedicated OpenAI kind gets a hashed suffix (e.g. https://myacct-1060f.openai.azure.com); get it via: az cognitiveservices account show -n <acct> -g <rg> --query properties.endpoint')
param openaiEndpoint string = 'https://aoi-cc-dev-1060f.openai.azure.com'

@description('Document Intelligence endpoint — regional shared endpoint (e.g. https://australiaeast.api.cognitive.microsoft.com); get it via: az cognitiveservices account show -n <acct> -g <rg> --query properties.endpoint')
param diEndpoint string = 'https://australiaeast.api.cognitive.microsoft.com'

@description('Create optional artifact Storage account for job logs/packages')
param enableStorage bool = true

var appName = 'course-converter-${environment}'
var kvName = 'cv-${environment}-kv'
var kvId = '/subscriptions/${subscription().id}/resourceGroups/${resourceGroup().name}/providers/Microsoft.KeyVault/vaults/${kvName}'

resource appPlan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: 'plan-${environment}'
  location: location
  kind: 'linux'
  properties: { reserved: true }
  sku: {
    name: planSku
    tier: (planSku == 'B1' || planSku == 'B2') ? 'Basic' : 'ElasticPremium'
  }
}

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: kvName
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    accessPolicies: []
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    enablePurgeProtection: true
  }
}

resource app 'Microsoft.Web/sites@2023-12-01' = {
  name: appName
  location: location
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: appPlan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.11'
      alwaysOn: false
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      appSettings: [
        { name: 'PYTHON_VERSION', value: '3.11' }
        { name: 'PYTHON_ENABLE_SITE_PACKAGES', value: '1' }
        { name: 'AZURE_OPENAI_ENDPOINT', value: openaiEndpoint }
        { name: 'AZURE_OPENAI_DEPLOYMENT', value: openaiDeployment }
        { name: 'AZURE_OPENAI_API_VERSION', value: '2024-06-01' }
        { name: 'AZURE_DI_ENDPOINT', value: diEndpoint }
        // Optional keys — set in Key Vault only if you use key auth:
        // (value must be the vault URI — that's what App Service key-vault
        //  references accept; the __SECRET_NAME sibling selects the secret)
        { name: 'AZURE_OPENAI_API_KEY', value: 'https://${kvName}.vault.azure.net/' }
        { name: 'AZURE_OPENAI_API_KEY__SECRET_NAME', value: 'AOAI-API-KEY' }
        { name: 'AZURE_DI_API_KEY', value: 'https://${kvName}.vault.azure.net/' }
        { name: 'AZURE_DI_API_KEY__SECRET_NAME', value: 'DI-API-KEY' }
        // App wiring
        { name: 'CANVAS_IMPORT_SCRIPT', value: '/home/site/wwwroot/vendor/canvas_import.py' }
        { name: 'PROMPT_DIR', value: '/home/site/wwwroot/prompts' }
        { name: 'MAX_UPLOAD_MB', value: '200' }
        { name: 'WEBSITE_NODE_DEFAULT_VERSION', value: '' }
      ]
    }
  }
}

// NOTE: the Cognitive Services role assignments (OpenAI User / Cognitive
// Services User on the AOAI + DI accounts) are created out-of-band with
// `az role assignment create` (see deploy docs) because Bicep BCP139
// blocks role assignments scoped to existing resources outside the
// template's scope.

resource storage 'Microsoft.Storage/storageAccounts@2023-01-01' = if (enableStorage) {
  name: 'cvc${environment}${uniqueString(subscription().id)}'
  location: location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    supportsHttpsTrafficOnly: true
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
  }
}

resource storageRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (enableStorage) {
  name: guid('${kvId}blob-reader')
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'ba92f5b4-2d11-453d-a403-e96b0029c9fe') // Storage Blob Data Contributor
    principalId: app.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

output appUrl string = 'https://${appName}.azurewebsites.net'
output appIdentityPrincipalId string = app.identity.principalId
output keyVaultUri string = kv.properties.vaultUri
output storageAccount string = enableStorage ? storage.name : ''

// (AI service endpoints are NOT derivable from the resource name: dedicated
//  OpenAI accounts get a hashed suffix (https://<name>-xxxx.openai.azure.com)
//  and Document Intelligence uses a regional shared endpoint
//  (https://<region>.api.cognitive.microsoft.com). Pass them in via the
//  openaiEndpoint / diEndpoint params — see
//  az cognitiveservices account show -n <acct> -g <rg> --query properties.endpoint)

// App identity needs to read the KV secrets behind the key-vault references.
resource kvSecretRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid('${kvId}secrets-user')
  scope: kv
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6') // Key Vault Secrets User
    principalId: app.identity.principalId
    principalType: 'ServicePrincipal'
  }
}
