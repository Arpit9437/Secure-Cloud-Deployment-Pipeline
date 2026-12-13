variable "region" {
  description = "AWS region for the lab."
  type        = string
  default     = "ap-south-1"
}

variable "github_subject" {
  description = "Exact GitHub OIDC subject claim allowed to assume the deploy role."
  type        = string
}

variable "instance_type" {
  description = "EC2 instance type."
  type        = string
  default     = "t3.medium"
}
