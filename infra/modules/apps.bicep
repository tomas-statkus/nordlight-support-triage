// Container Apps (Part L): one Consumption environment, two apps that scale to zero, one manual job.
// Cost: the monthly free grant (180,000 vCPU-s, 360,000 GiB-s, 2M requests per subscription); at zero
// replicas nothing is billed. Logs: Log Analytics capped at 0.1 GB/day, inside the free 5 GB/month.

param location string
param prefix string
param appsSubnetId string
param apiImage string
param embedImage string
// One value for the app and the job, written in the same deployment as the server's password, so a
// rotation can never leave them out of step (built in main.bicep; a @secure() param, not a var).
@secure()
param databaseUrl string  // the app role (nordlight_app): the api's container and load-kb
// The admin, for migrations: only the api's init container references it.
@secure()
param migrationDatabaseUrl string
@secure()
param appDbPassword string
@secure()
param anthropicApiKey string
@secure()
param reviewPassword string
// The email channel (Part N): only the api's container references them.
@secure()
param resendApiKey string
@secure()
param inboundHmacSecret string
// Alerts (Part O PR 3): where app/alerts.py emails. A secret only to keep the address out of the template.
@secure()
param alertTo string
param anthropicModel string
param rotationId string

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${prefix}'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    // When the cap is hit, ingestion stops until the next day: the trade-off for a hard cost ceiling.
    workspaceCapping: { dailyQuotaGb: json('0.1') }
  }
}

resource env 'Microsoft.App/managedEnvironments@2025-01-01' = {
  name: 'cae-${prefix}'
  location: location
  properties: {
    vnetConfiguration: { infrastructureSubnetId: appsSubnetId, internal: false }
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

// Ollama with only bge-m3 baked in (embed/Dockerfile). Internal ingress: reachable only inside the
// environment. 1 vCPU / 2 GiB is the Consumption pair for 2 GiB; embed-check.yml measures it fits.
resource embed 'Microsoft.App/containerApps@2025-01-01' = {
  name: 'embed'
  location: location
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, targetPort: 11434, transport: 'http', allowInsecure: false }
    }
    template: {
      containers: [
        {
          name: 'ollama'
          image: embedImage
          resources: { cpu: json('1.0'), memory: '2Gi' }
          probes: [
            { type: 'Readiness', httpGet: { path: '/', port: 11434 }, periodSeconds: 5, failureThreshold: 3 }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
        cooldownPeriod: 120
        rules: [{ name: 'http', http: { metadata: { concurrentRequests: '10' } } }]
      }
    }
  }
}

var embedUrl = 'https://${embed.properties.configuration.ingress.fqdn}'

var secrets = [
  { name: 'anthropic-api-key', value: anthropicApiKey }
  { name: 'database-url', value: databaseUrl }
  { name: 'migration-database-url', value: migrationDatabaseUrl }
  { name: 'app-db-password', value: appDbPassword }
  { name: 'review-password', value: reviewPassword }
  { name: 'resend-api-key', value: resendApiKey }
  { name: 'inbound-hmac-secret', value: inboundHmacSecret }
  { name: 'alert-to', value: alertTo }
]

resource api 'Microsoft.App/containerApps@2025-01-01' = {
  name: 'api'
  location: location
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: true, targetPort: 8000, transport: 'auto', allowInsecure: false }
      secrets: secrets
    }
    template: {
      // Runs before every replica of every revision: migrations as the admin, then the app role
      // (service/app/db/roles.py). The admin URL is in this container's environment only. Same image
      // as the api (deploy.yml changes both), so migrations always match the code. A failure here stops
      // the revision; the previous one keeps serving, and deploy.yml fails (Failed/Degraded).
      initContainers: [
        {
          name: 'migrate'
          image: apiImage
          command: ['python', '-m', 'app.db.migrate', '--app-role']
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: [
            { name: 'DATABASE_URL', secretRef: 'migration-database-url' }
            { name: 'APP_DB_PASSWORD', secretRef: 'app-db-password' }
          ]
        }
      ]
      containers: [
        {
          name: 'api'
          image: apiImage
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: [
            { name: 'MODEL_BACKEND', value: 'anthropic' }
            { name: 'ANTHROPIC_MODEL', value: anthropicModel }
            { name: 'ANTHROPIC_API_KEY', secretRef: 'anthropic-api-key' }
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'REVIEW_PASSWORD', secretRef: 'review-password' }
            { name: 'RESEND_API_KEY', secretRef: 'resend-api-key' }
            { name: 'INBOUND_HMAC_SECRET', secretRef: 'inbound-hmac-secret' }
            { name: 'ALERT_TO', secretRef: 'alert-to' }
            { name: 'OLLAMA_URL', value: embedUrl }
            { name: 'OLLAMA_EMBED_MODEL', value: 'bge-m3' }
            { name: 'EXPOSE_DOCS', value: 'false' }
            // A secret change alone doesn't restart running replicas; a changed env value makes a new
            // revision, which reads the rotated database password.
            { name: 'DEPLOY_ROTATION_ID', value: rotationId }
          ]
          probes: [
            { type: 'Readiness', httpGet: { path: '/health', port: 8000 }, periodSeconds: 10, failureThreshold: 3 }
          ]
        }
      ]
      scale: {
        // max 1: a bot keeping it awake costs at most one 0.25 vCPU replica; cooldown 120 s, not 300.
        minReplicas: 0
        maxReplicas: 1
        cooldownPeriod: 120
        rules: [{ name: 'http', http: { metadata: { concurrentRequests: '20' } } }]
      }
    }
  }
}

// load_kb, run by hand (`az containerapp job start`): Postgres is private, so it can't run from a
// laptop. Same image as api; it bills only while running.
resource loadKb 'Microsoft.App/jobs@2025-01-01' = {
  name: 'load-kb'
  location: location
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 1800
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      secrets: [{ name: 'database-url', value: databaseUrl }]
    }
    template: {
      containers: [
        {
          name: 'load-kb'
          image: apiImage
          command: ['python', '-m', 'scripts.load_kb']
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: [
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'OLLAMA_URL', value: embedUrl }
            { name: 'OLLAMA_EMBED_MODEL', value: 'bge-m3' }
          ]
        }
      ]
    }
  }
}

output envName string = env.name
output apiName string = api.name
output apiFqdn string = api.properties.configuration.ingress.fqdn
output embedFqdn string = embed.properties.configuration.ingress.fqdn
