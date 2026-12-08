// Private networking (Part L): Postgres has no public endpoint; only the Container Apps environment's
// subnet reaches it. VNet and subnets are free; the private DNS zone is the one paid item (~€0.46/month).

param location string
param name string

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: name
  location: location
  properties: {
    addressSpace: { addressPrefixes: ['10.20.0.0/16'] }
    subnets: [
      {
        // A workload-profiles environment needs at least a /27, delegated to Container Apps.
        name: 'apps'
        properties: {
          addressPrefix: '10.20.0.0/27'
          delegations: [{ name: 'apps', properties: { serviceName: 'Microsoft.App/environments' } }]
        }
      }
      {
        name: 'postgres'
        properties: {
          addressPrefix: '10.20.1.0/28'
          delegations: [{ name: 'postgres', properties: { serviceName: 'Microsoft.DBforPostgreSQL/flexibleServers' } }]
          // Azure adds this when the server is created (backups go to Storage). Declared so a redeploy
          // matches reality instead of trying to remove it; Azure fills the locations (the region
          // and its pair).
          serviceEndpoints: [{ service: 'Microsoft.Storage' }]
        }
      }
    ]
  }
}

// Must end in .postgres.database.azure.com for a VNet-integrated Flexible Server.
resource dns 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: 'nordlight.private.postgres.database.azure.com'
  location: 'global'
}

resource link 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: dns
  name: name
  location: 'global'
  properties: {
    virtualNetwork: { id: vnet.id }
    registrationEnabled: false
  }
}

output appsSubnetId string = vnet.properties.subnets[0].id
output postgresSubnetId string = vnet.properties.subnets[1].id
output dnsZoneId string = dns.id
