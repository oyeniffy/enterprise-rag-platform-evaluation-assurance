variable "location" {
  description = "Azure region."
  type        = string
  default     = "uksouth"
}

variable "environment" {
  description = "Environment name, used in resource names and tags."
  type        = string
  default     = "dev"
}

variable "budget_amount" {
  description = "Monthly budget in the subscription currency. Alerts fire at 50, 80 and 100 percent."
  type        = number
  default     = 100
}

variable "alert_emails" {
  description = "Who gets budget alerts. Set with TF_VAR_alert_emails, never in a committed file."
  type        = list(string)
  sensitive   = true

  validation {
    condition     = length(var.alert_emails) > 0
    error_message = "At least one alert email is required so a budget breach cannot go unnoticed."
  }

  validation {
    condition     = alltrue([for e in var.alert_emails : can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", e))])
    error_message = "Each alert email must look like name@example.com."
  }
}
