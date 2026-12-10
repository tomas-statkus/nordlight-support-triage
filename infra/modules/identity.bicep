// The deploy identity for GitHub Actions (Part L): OIDC, no stored password. GitHub's token for the
// `production` environment of this repo is exchanged for this managed identity's token.
//
// Least privilege *for deploying*: a custom role that can read the api app, change it
// (containerApps/write) and read its revisions, plus join the environment (that check runs on the
// environment, so the role is assigned there too; container apps aren't children of it, so write
// there reaches no app). It has no delete, no access to embed, the job, the database or any other
// resource, and no listSecrets, so it can't read the secrets' plaintext through the API.
//
// It is NOT a secret boundary: whoever can set the api's image can deploy code that reads the
// secretRef'd values (Anthropic key, database URL, review password) from its environment at run
// time. The real boundary is who can push to main and the `production` environment's rule that only
// main deploys (README "Part L").

param location string
param prefix string
param githubOidcSubjectPrefix string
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
    // One exact subject: this repo (pinned by its IDs) and its `production` environment. Never a wildcard.
    subject: '${githubOidcSubjectPrefix}:environment:production'
    audiences: ['api://AzureADTokenExchange']
  }
}

resource role 'Microsoft.Authorization/roleDefinitions@2022-04-01' = {
  name: guid(resourceGroup().id, 'nordlight-api-deployer')
  properties: {
    roleName: 'Nordlight api deployer'
    description: 'Deploy the api container app: read, update and read revisions; join its environment. No delete, no listSecrets. Updating the image still grants run-time access to its secrets.'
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
