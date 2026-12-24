data "azurerm_subscription" "current" {}

locals {
  name = "ragplatform-${var.environment}"

  tags = {
    project     = "enterprise-rag-platform"
    environment = var.environment
    managed_by  = "terraform"
  }

  # A budget must start on the first day of a month.
  budget_start = "${formatdate("YYYY-MM", timestamp())}-01T00:00:00Z"

  budget_alerts = [
    { threshold = 50, type = "Actual" },
    { threshold = 80, type = "Actual" },
    { threshold = 100, type = "Actual" },
    { threshold = 100, type = "Forecasted" },
  ]
}

resource "azurerm_resource_group" "app" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = local.tags
}

resource "azurerm_consumption_budget_subscription" "monthly" {
  name            = "budget-${local.name}"
  subscription_id = data.azurerm_subscription.current.id
  amount          = var.budget_amount
  time_grain      = "Monthly"

  time_period {
    start_date = local.budget_start
  }

  dynamic "notification" {
    for_each = local.budget_alerts
    content {
      enabled        = true
      threshold      = notification.value.threshold
      threshold_type = notification.value.type
      operator       = "GreaterThanOrEqualTo"
      contact_emails = var.alert_emails
    }
  }

  lifecycle {
    # The start date is recomputed on every run; it only matters when the budget is created.
    ignore_changes = [time_period]
  }
}
