// Nordlight in Azure (Part L). Deploy with infra/deploy.sh (what-if first), never from CI: CI only
// changes the api image (deploy.yml). Every resource and its monthly cost: README "Part L".

targetScope = 'resourceGroup'

// Set in main.bicepparam; deploy.sh checks it equals the resource group's region.
param location string
param prefix string = 'nordlight'
// The GitHub OIDC subject up to ':environment:…' (main.bicepparam explains the format).
param githubOidcSubjectPrefix string
param apiImage string
param embedImage string
param anthropicModel string = 'claude-haiku-5-5'

@secure()
param anthropicApiKey string
@secure()
param reviewPassword string
@secure()
param resendApiKey string
@secure()
param inboundHmacSecret string
// Alerts (Part O PR 3): the operator's address, for the api's alert emails (ALERT_TO) and the Azure budget.
// Personal data, so @secure() like the keys: prompted by deploy.sh, kept out of the deployment history.
@secure()
param alertEmail string
param budgetEur int = 4

// Generated here and never output: it exists only in the server and in Container Apps secrets.
// Upper + lower + digits (Azure's complexity rule) and URL-safe (DATABASE_URL isn't escaped).
// A new value on every infra deploy: the server, the api secret and the job secret are all written in
// this deployment, and rotationId makes api start a revision that reads the new one.
@secure()
param pgAdminPassword string = '${toUpper(uniqueString(newGuid()))}${uniqueString(newGuid())}7${uniqueString(newGuid())}'
// The api's own role (nordlight_app, DML only; service/app/db/roles.py), generated the same way and
// never output. The init container sets it on every deploy, so it rotates with the admin's.
@secure()
param pgAppPassword string = '${toUpper(uniqueString(newGuid()))}${uniqueString(newGuid())}7${uniqueString(newGuid())}'
param rotationId string = newGuid()

// Postgres availability zone ('' = Azure picks). deploy.sh's optional third argument.
@allowed(['', '1', '2', '3'])
param postgresZone string = ''

var adminLogin = 'nordlightadmin'
var appLogin = 'nordlight_app'  // service/app/db/roles.py APP_ROLE

module network 'modules/network.bicep' = {
  name: 'network'
  params: { location: location, name: 'vnet-${prefix}' }
}

module postgres 'modules/postgres.bicep' = {
  name: 'postgres'
  params: {
    location: location
    name: 'psql-${prefix}-${uniqueString(resourceGroup().id)}'
    adminLogin: adminLogin
    adminPassword: pgAdminPassword
    subnetId: network.outputs.postgresSubnetId
    availabilityZone: postgresZone
    // A module's outputs exist only once all of it is deployed, so the zone's VNet link is in place.
    dnsZoneId: network.outputs.dnsZoneId
  }
}

module apps 'modules/apps.bicep' = {
  name: 'apps'
  params: {
    location: location
    prefix: prefix
    appsSubnetId: network.outputs.appsSubnetId
    apiImage: apiImage
    embedImage: embedImage
    // verify-full: encrypted *and* the server's certificate and hostname checked, against Debian's CA
    // bundle in the image. Not sslrootcert=system: psycopg's wheel bundles its own OpenSSL, whose
    // default store (/usr/lib/psycopg-openssl) doesn't exist in the image, so it trusted nothing and
    // the first cloud start failed with "certificate verify failed". ci.yml checks this path holds
    // DigiCert Global Root G2 (Azure Postgres's root).
    // The api and load-kb connect as the app role; only the api's init container gets the admin.
    databaseUrl: 'postgresql://${appLogin}:${pgAppPassword}@${postgres.outputs.host}:5432/${postgres.outputs.databaseName}?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt'
    migrationDatabaseUrl: 'postgresql://${adminLogin}:${pgAdminPassword}@${postgres.outputs.host}:5432/${postgres.outputs.databaseName}?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt'
    appDbPassword: pgAppPassword
    anthropicApiKey: anthropicApiKey
    reviewPassword: reviewPassword
    resendApiKey: resendApiKey
    inboundHmacSecret: inboundHmacSecret
    alertTo: alertEmail
    anthropicModel: anthropicModel
    rotationId: rotationId
  }
}

module budget 'modules/budget.bicep' = {
  name: 'budget'
  params: { amount: budgetEur, startDate: '2026-12-01', contactEmail: alertEmail }
}

module identity 'modules/identity.bicep' = {
  name: 'identity'
  params: {
    location: location
    prefix: prefix
    githubOidcSubjectPrefix: githubOidcSubjectPrefix
    apiName: apps.outputs.apiName
    envName: apps.outputs.envName
  }
}

output apiUrl string = 'https://${apps.outputs.apiFqdn}'
output embedInternalFqdn string = apps.outputs.embedFqdn
output postgresHost string = postgres.outputs.host
output deployClientId string = identity.outputs.clientId
output deployRoleName string = identity.outputs.roleName
