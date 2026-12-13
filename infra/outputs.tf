output "instance_id" {
  description = "Lab EC2 instance ID."
  value       = aws_instance.lab.id
}

output "deploy_role_arn" {
  description = "GitHub Actions OIDC deploy role ARN."
  value       = aws_iam_role.github_deploy.arn
}

output "region" {
  description = "Configured AWS region."
  value       = var.region
}
