// The deploy identity for GitHub Actions (Part L): OIDC, no stored password. GitHub's token for the
// `production` environment of this repo is exchanged for this managed identity's token.
//
// Least privilege: a custom role that can read the api app, change its image (containerApps/write) and
// read its revisions, plus join the environment (that check runs on the environment, so the role is
// assigned there too; container apps aren't children of it, so write there reaches no app). No
// listSecrets: the identity can't read the Anthropic key, the database URL or the review password.
// It can't touch embed, the job or the database.

param location string
param prefix string
param githubRepo string
param apiName string
param envName string

resource deployer 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-${prefix}-deploy'
  location: location
}

resource github 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = {
  parent: deployer
  name: 'github-production'
  properties: {
    issuer: 'https://token.actions.githubusercontent.com'
    subject: 'repo:${githubRepo}:environment:production'
    audiences: ['api://AzureADTokenExchange']
  }
}

resource role 'Microsoft.Authorization/roleDefinitions@2022-04-01' = {
  name: guid(resourceGroup().id, 'nordlight-api-deployer')
  properties: {
    roleName: 'Nordlight api deployer'
    description: 'Update the api container app image; no secret access.'
    type: 'CustomRole'
    permissions: [
      {
        actions: [
          'Microsoft.App/containerApps/read'
          'Microsoft.App/containerApps/write'
          'Microsoft.App/containerApps/revisions/read'
          'Microsoft.App/containerApps/revisions/replicas/read'
          'Microsoft.App/managedEnvironments/read'
          'Microsoft.App/managedEnvironments/join/action'
        ]
        notActions: []
      }
    ]
    assignableScopes: [resourceGroup().id]
  }
}

resource api 'Microsoft.App/containerApps@2025-01-01' existing = {
  name: apiName
}

resource env 'Microsoft.App/managedEnvironments@2025-01-01' existing = {
  name: envName
}

resource onApi 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: api
  name: guid(api.id, deployer.id, role.id)
  properties: {
    roleDefinitionId: role.id
    principalId: deployer.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource onEnv 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: env
  name: guid(env.id, deployer.id, role.id)
  properties: {
    roleDefinitionId: role.id
    principalId: deployer.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

output clientId string = deployer.properties.clientId
output roleName string = role.properties.roleName
