// course-converter — Azure deployment
//
//   az deployment sub create \
//     --location eastus2 \
//     --template-file infra/main.bicep \
//     --parameters environment=prod \
//                   openaiResourceGroup=<RG of your AOAI> \
//                   openaiResourceName=<your-AOAI> \
                   diResourceGroup=<RG of your DI> \
                   diResourceName=<your-DI>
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
@allowed([
  'eastus2'
  'australiase'
  'australiaeast'
])
param location string = resourceGroup().location

@description('App Service plan SKU')
@allowed([
  'B1'
  'B2'
  'EP1'
  'EP2'
])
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

@description('Create optional artifact Storage account for job logs/packages')
param enableStorage bool = true

var appName = 'course-converter-${environment}'
var kvName = 'cv-${environment}-kv'
var kvId = '${subscription().resourceId}keyvault/vaults/${kvName}'

resource appPlan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: 'plan-${environment}'
  location: location
  kind: 'linux'
  properties: { reserved: true }
  sku: {
    name: planSku
    tier: planSku[0] == 'B' ? 'Basic' : 'ElasticPremium'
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
      ftpState: 'Disabled'
      minTlsVersion: '1.2'
      appSettings: [
        { name: 'PYTHON_VERSION', value: '3.11' }
        { name: 'PYTHON_ENABLE_SITE_PACKAGES', value: '1' }
        { name: 'AZURE_OPENAI_ENDPOINT', value: reference(openaiId, '2023-05-01-preview').properties.endpoint }
        { name: 'AZURE_OPENAI_DEPLOYMENT', value: openaiDeployment }
        { name: 'AZURE_OPENAI_API_VERSION', value: '2024-06-01' }
        { name: 'AZURE_DI_ENDPOINT', value: reference(diId, '2023-07-01-preview').properties.endpoint }
        // Optional keys — set in Key Vault only if you use key auth:
        { name: 'AZURE_OPENAI_API_KEY', value: kvId }
        { name: 'AZURE_OPENAI_API_KEY__SECRET_NAME', value: 'AOAI-API-KEY' }
        { name: 'AZURE_DI_API_KEY', value: kvId }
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

resource openaiRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid('${kvId}openai-user')
  scope: openaiId
  properties: {
    roleDefinitionId: subscription().resourceId('Microsoft.Authorization/roleDefinitions/5e5c6e2c-d79b-4b84-bc6e-6d45d1100e05') // Cognitive Services OpenAI User
    principalId: app.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

resource diRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid('${kvId}di-user')
  scope: diId
  properties: {
    roleDefinitionId: subscription().resourceId('Microsoft.Authorization/roleDefinitions/4633458b-17de-408a-874b-40485cba3eac') // Cognitive Services User
    principalId: app.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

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
  scope: storage.id
  properties: {
    roleDefinitionId: subscription().resourceId('Microsoft.Authorization/roleDefinitions/ba92f5b4-2d11-453d-a403-e96b0029c9fe') // Storage Blob Data Contributor
    principalId: app.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

output appUrl string = 'https://${appName}.azurewebsites.net'
output appIdentityPrincipalId string = app.identity.principalId
output keyVaultUri string = kv.properties.vaultUri
output storageAccount string = enableStorage ? storage.name : ''

// resource IDs for the existing AI services (used by the role assignments)
resource openaiId 'Microsoft.CognitiveServices/accounts@2023-05-01-preview' existing = {
  name: openaiResourceName
  scope: resourceGroup(openaiResourceGroup)
}

resource diId 'Microsoft.DocumentIntelligence/accounts@2023-07-01-preview' existing = {
  name: diResourceName
  scope: resourceGroup(diResourceGroup)
}
