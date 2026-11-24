variable "app_name" {
  description = "Application name prefix for MasterChief resources"
  type        = string
  default     = "masterchief"
}

variable "environment" {
  description = "Deployment environment (dev, staging, prod)"
  type        = string
  default     = "prod"
}

variable "location" {
  description = "Target Azure region"
  type        = string
  default     = "westus2"
}

variable "sku_name" {
  description = "Pricing SKU for the Linux App Service Plan"
  type        = string
  default     = "B1"
}

variable "flask_secret_key" {
  description = "Flask session encryption key. Leave empty to auto-generate."
  type        = string
  default     = ""
  sensitive   = true
}
