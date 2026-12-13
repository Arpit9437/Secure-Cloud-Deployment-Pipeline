# Secure Cloud Delivery Pipeline

[![Secure cloud delivery](https://github.com/Arpit9437/secure-cloud-deployment/actions/workflows/pipeline.yml/badge.svg)](https://github.com/Arpit9437/secure-cloud-deployment/actions/workflows/pipeline.yml)

A small FastAPI service and DevSecOps lab demonstrating a security-gated container delivery workflow to a single-node Kubernetes cluster on AWS. The project emphasizes verifiable controls and evidence: a release is blocked when the image scan finds HIGH or CRITICAL vulnerabilities.

> **Current status:** The test and image-build stages have passed in CI, but Trivy has reported unresolved HIGH findings. The workflow correctly blocks image publication and deployment. The AWS lab infrastructure was tested and then destroyed; deployment is disabled. See [workflow runs](https://github.com/Arpit9437/secure-cloud-deployment/actions) for current results.

## Architecture

```mermaid
flowchart LR
    Dev[Push or pull request] --> Validate
    subgraph Validate[Validate and scan]
        Tests[Python tests] --> Build[Build Docker image]
        Build --> UID[Verify UID 10001]
        UID --> Trivy[Trivy HIGH/CRITICAL gate]
    end
    Trivy -->|main branch and gate passes| Publish[Publish same image to GHCR]
    Publish --> Digest[Image digest]
    Digest -->|deployment enabled| OIDC[GitHub OIDC to AWS role]
    OIDC --> SSM[SSM Run Command]
    SSM --> K3s[K3s on EC2]
    K3s --> Smoke[Rollout and HTTP smoke checks]
```

Pull requests run validation only. On `main`, the publish job consumes the image archive produced by validation, so the image that passed the gate is the one intended for GHCR. Deployment is conditional on the repository variable `DEPLOY_ENABLED` being `true`.

## What is included

- **FastAPI service** with `GET /`, `GET /health`, and `GET /version`.
- **Automated tests** for the three routes and common error cases.
- **Non-root Docker image** running as UID/GID `10001`.
- **GitHub Actions workflow** with separate validate, publish, and deploy jobs; third-party actions are pinned to commit SHAs.
- **Trivy image scanning** that fails the validation job on HIGH or CRITICAL findings, including unfixed findings.
- **Terraform infrastructure** for a VPC, subnet, routing, security group, EC2 instance, and narrowly scoped IAM roles. The GitHub OIDC provider is an account-level prerequisite and is read as a data source.
- **Kubernetes manifests** for a `secure-demo` namespace, two-replica Deployment, and internal ClusterIP Service. The pod configuration includes probes, resource limits, a read-only root filesystem, dropped capabilities, and restricted Pod Security.
- **SSM-based deployment and measurement scripts**; no SSH key or inbound management rule is required.

## Security and project limitations

- The EC2 security group has **no inbound rules**, but the node is in a public subnet with a public IP for outbound access to package registries, SSM, and bootstrap services. This is not a private or isolated network.
- The lab uses a **single K3s node**. Two replicas do not provide node-level high availability.
- The deploy role can run shell commands as root on the lab instance. Protect the `main` branch and do not reuse this lab role for production.
- The K3s installer is not version- or checksum-pinned. The project is a learning lab, not a production reference architecture.
- **The application has not been successfully published or deployed.** Current Trivy findings block those stages; the manifests and deployment workflow are implemented but not claimed as a successful release.
- The AWS resources used for the lab were destroyed after verification. Re-running the workflow requires provisioning infrastructure and setting repository variables again.

## Verified results

| Measurement | Result |
|---|---:|
| Custom API routes | 3 |
| Automated tests | 8/8 passed locally and in CI |
| Terraform-managed resources | 12 provisioned, then destroyed |
| K3s node | 1 node reached `Ready` |
| Container user | UID/GID `10001` |
| CI image size | 188,070,549 bytes (179.36 MiB) in a recorded scan run |
| Trivy findings, initial recorded run | 87 HIGH, 2 CRITICAL |
| Trivy findings, subsequent recorded run | 49 HIGH, 0 CRITICAL |
| Publish/deploy status | Blocked/skipped because the scan gate failed |

These are lab observations, not availability or production-readiness claims. Scan results can change as image contents and vulnerability databases change. See [Actions](https://github.com/Arpit9437/secure-cloud-deployment/actions) for run-specific evidence.

## Run locally

Requires Python 3.12.

```bash
git clone https://github.com/Arpit9437/secure-cloud-deployment.git
cd secure-cloud-deployment

python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Start the API:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another terminal:

```bash
curl -fsS http://127.0.0.1:8000/
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/version
```

## Build and run the container

```bash
docker build --pull --build-arg APP_VERSION=local-v1 -t secure-api:local .
test "$(docker run --rm secure-api:local id -u)" = "10001"
docker run --rm -d --name secure-api-local \
  -p 127.0.0.1:8000:8000 secure-api:local
curl -fsS http://127.0.0.1:8000/health
docker stop secure-api-local
```

## CI/CD and AWS setup

The workflow runs automatically for pushes to `main` and pull requests. GitHub repository variables used by the deploy job are:

| Variable | Purpose |
|---|---|
| `DEPLOY_ENABLED` | Must be `true` to allow the deploy job; keep `false` until infrastructure is ready |
| `AWS_REGION` | AWS region for SSM |
| `EC2_INSTANCE_ID` | Lab K3s EC2 instance |
| `AWS_DEPLOY_ROLE_ARN` | OIDC role assumed by GitHub Actions |

The AWS account must have the GitHub Actions OIDC identity provider configured. Terraform requires an exact `github_subject` matching the repository and `main` branch. Do not use long-lived AWS access keys in GitHub.

For prerequisites, OIDC setup, Terraform planning and apply, K3s verification, deployment enablement, measurements, and cleanup, follow the [implementation manual](./DevSecOps_Implementation_Manual.md). Review every Terraform plan before applying it: EC2, EBS, public IPv4, and network transfer can incur charges. Destroy the resources when the lab is not in use.

## Repository layout

```text
app/                    FastAPI application
tests/                  API tests
k8s/                    Namespace, Deployment, and Service manifests
infra/                  Terraform infrastructure
scripts/                SSM deployment and measurement scripts
.github/workflows/      GitHub Actions pipeline
requirements*.txt       Pinned dependency lock files
```
