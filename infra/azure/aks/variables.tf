variable "location" {
  description = "Region for the cluster. The model can stay in another region."
  type        = string
  default     = "swedencentral"
}

variable "node_size" {
  description = "Size of the single node. A free trial offers few sizes and 4 cores."
  type        = string
  default     = "Standard_B2as_v2"
}
