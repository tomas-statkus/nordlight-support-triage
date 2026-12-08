// PostgreSQL Flexible Server (Part L), sized for the free tier: 12 months of 750 h Burstable B1MS,
// 32 GB storage and 32 GB backup. The free tier counts *provisioned* storage, so it is exactly 32 GB
// with auto-grow off; HA and geo-redundant backup are off (neither is free).

param location string
param name string
param adminLogin string
@secure()
param adminPassword string
param subnetId string
param dnsZoneId string
param databaseName string = 'nordlight'
// '' lets Azure pick. A zone is fixed at creation; set one when the region has no B1MS capacity
// left in the zone Azure picks (RegionalAllocationFailed, Part L).
param availabilityZone string = ''

resource server 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: name
  location: location
  sku: { name: 'Standard_B1ms', tier: 'Burstable' }
  properties: {
    version: '16'
    administratorLogin: adminLogin
    administratorLoginPassword: adminPassword
    authConfig: { passwordAuth: 'Enabled', activeDirectoryAuth: 'Disabled' }
    storage: { storageSizeGB: 32, autoGrow: 'Disabled' }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
    availabilityZone: empty(availabilityZone) ? null : availabilityZone
    network: {
      // Private access: chosen at creation and can't be changed later.
      delegatedSubnetResourceId: subnetId
      privateDnsZoneArmResourceId: dnsZoneId
      publicNetworkAccess: 'Disabled'
    }
  }
}

// Server parameters are applied one at a time (parallel updates conflict), hence the dependsOn chain.
// VECTOR must be allow-listed before migration 001 runs CREATE EXTENSION vector, or it is refused.
resource extensions 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: server
  name: 'azure.extensions'
  properties: { value: 'VECTOR', source: 'user-override' }
}

resource secureTransport 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: server
  name: 'require_secure_transport'
  properties: { value: 'ON', source: 'user-override' }
  dependsOn: [extensions]
}

resource tlsVersion 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: server
  name: 'ssl_min_protocol_version'
  properties: { value: 'TLSv1.2', source: 'user-override' }
  dependsOn: [secureTransport]
}

resource database 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: server
  name: databaseName
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
  dependsOn: [tlsVersion]
}

output host string = server.properties.fullyQualifiedDomainName
output databaseName string = database.name
