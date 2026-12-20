// The Azure budget (Part O PR 3). An email from Azure at 80% and 100% of actual cost in the month; Azure
// never stops anything at a budget. Resource-group scope: every Nordlight resource is in rg-nordlight-prod.
// €4 = December 2026's forecast (€2.75, measured 19 Dec) + ~30%. While the subscription is a Free Trial,
// Postgres B1ms is free (12-month services); README "Alerts" says what changes after the trial.

param amount int
param startDate string
@secure()
param contactEmail string

var notification = {
  enabled: true
  operator: 'GreaterThanOrEqualTo'
  thresholdType: 'Actual'
  contactEmails: [contactEmail]
}

resource budget 'Microsoft.Consumption/budgets@2023-11-01' = {
  name: 'budget-monthly'
  properties: {
    category: 'Cost'
    amount: amount
    timeGrain: 'Monthly'
    // The first of a month; Azure refuses changing it later, so it stays fixed.
    timePeriod: { startDate: startDate }
    notifications: {
      actual80: union(notification, { threshold: 80 })
      actual100: union(notification, { threshold: 100 })
    }
  }
}
