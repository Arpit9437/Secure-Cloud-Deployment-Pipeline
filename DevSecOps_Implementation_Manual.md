# Automated Secure Cloud Deployment Pipeline — implementation manual

## 0. Scope and architecture

GitHub push/PR -> tests -> Docker build -> UID check -> Trivy HIGH/CRITICAL gate -> saved image artifact -> GHCR publication on main -> AWS OIDC -> SSM Run Command -> K3s Deployment and ClusterIP Service -> smoke tests. Terraform creates 12 managed resources: VPC, subnet, internet gateway, route table, association, security group, EC2 IAM role, managed-policy attachment, instance profile, EC2 instance, GitHub IAM role and inline deploy policy. The shared GitHub OIDC provider is configured separately once and read as a data source; AMI, identity and partition are also data sources. One t3.medium x86_64 node (2 vCPU, 4 GiB) with a 20 GiB encrypted gp3 volume, 2 pods, no inbound security-group rules. The node uses outbound internet for registry, SSM and bootstrap; this is not an isolated private network. The SSM deployment role can run shell commands as root on this specific lab instance; protect main and do not reuse the role for production. Two replicas do not provide node-level high availability. No public endpoint, database, frontend, EKS, Jenkins, Helm or monitoring stack. The API has three custom routes (FastAPI also exposes framework docs). The goal is real measured evidence, not fabricated results.

## 1. Prerequisites (macOS terminal)

Install Homebrew if not already installed using https://brew.sh (inspect the official instructions), then:

```bash
brew install git gh awscli jq python@3.12
brew tap hashicorp/tap
brew install hashicorp/tap/terraform
# If Docker Desktop is not already installed:
brew install --cask docker
open -a Docker
```

Wait for Docker Desktop to start; check:

```bash
git --version
gh --version
aws --version
terraform version
python3.12 --version
docker version
jq --version
```

Use a personal sandbox AWS account with billing access and an authorized IAM identity capable of provisioning EC2, VPC, IAM roles, instance profiles, iam:PassRole, OIDC provider, SSM and reading public AMI parameters. Never use AWS root keys. Prefer IAM Identity Center (`aws configure sso`, `aws sso login --profile YOUR_PROFILE`, `export AWS_PROFILE=YOUR_PROFILE`); if you already have authorized local credentials, use those. Keep credentials out of the repository and terminal screenshots. AWS IAM/SSM API access is not automatically included with AWS certification. Set an AWS Budget in Billing > Budgets (e.g. a small amount you can afford) and remember budget alerts are not spending caps. Check regional EC2, EBS, public IPv4 and transfer prices; t3.medium is not assumed free-tier eligible. Stop/delete resources when done; stopping alone can leave EBS charges.

```bash
export AWS_REGION=ap-south-1
export AWS_DEFAULT_REGION="$AWS_REGION"
aws sts get-caller-identity
aws ec2 describe-availability-zones --region "$AWS_REGION" --query 'AvailabilityZones[].ZoneName'
gh auth login
# Choose GitHub.com, HTTPS, authenticate in browser, then:
gh auth status
gh auth setup-git
```

Use your own public repository with no confidential material; GHCR will be public for anonymous Kubernetes pulls. If you cannot use public packages, private registry authentication is an extra task not covered in this lab.

## 2. Set up the repository and Python dependencies

Unzip the supplied project and cd into its root (where Dockerfile is). Use Bash for the following commands (`bash` from macOS terminal), then run `set -o pipefail` so errors are not hidden by tee. Read all files before running. `requirements.in` and `requirements-dev.in` intentionally permit currently patched releases; generate pinned versions in a clean Python 3.12 environment before the first push. Do not use a global pip freeze.

```bash
cd secure-cloud-deployment
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.in
python -m pip freeze > requirements.txt
python -m pip install -r requirements-dev.in
python -m pip freeze > requirements-dev.txt
python -m pip check
python -m pytest -q --junitxml=evidence/local-tests.xml
```

Expected: 8 passing tests. Freeze outputs may include platform-specific dependencies; this small stack is intended for Python 3.12 on macOS and Linux. If CI dependency installation fails, resolve the lock files on a Linux Python 3.12 Docker container and commit them instead. For example:

```bash
docker run --rm -v "$PWD:/work" -w /work python:3.12-slim-bookworm sh -c 'pip install -r requirements.in && pip freeze > requirements.txt && pip install -r requirements-dev.in && pip freeze > requirements-dev.txt'
```

Run locally in one terminal:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another:

```bash
curl -fsS http://127.0.0.1:8000/
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/version
```

Stop the server with Ctrl-C. The root returns service and pod identity; `/health` reports process health; `/version` reports the build version and pod hostname. This is a deliberately small app, not a full service health model. The test file includes 8 cases covering root status/identity, health, version defaults and overrides, hostname, unknown path and unsupported HTTP method.

## 3. Build and inspect Docker image

Dockerfile: Debian Bookworm slim Python 3.12, pinned application dependencies, `APP_VERSION` build argument, UID/GID 10001, no root process, only source + dependency lock copied. `.dockerignore` allowlists files. A moving base tag is pulled for patches; optionally pin a tested base digest and update it deliberately. The deployed application image itself is digest-pinned.

```bash
docker build --pull --build-arg APP_VERSION=local-v1 -t secure-api:local .
docker run --rm secure-api:local id -u
# Expected: 10001
docker image inspect secure-api:local --format '{{.Size}}' | tee evidence/local-image-size-bytes.txt
docker run --rm -d --name secure-api-local -p 127.0.0.1:8000:8000 secure-api:local
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/version
docker logs secure-api-local
docker stop secure-api-local
```

Mac ARM image size differs from CI Linux AMD64; use CI's `image-size-bytes.txt` for resume metrics. Divide bytes by 1,048,576 for MiB. No size reduction claim without a baseline built under the same architecture and measurement method.

## 4. Create GitHub repository and first workflow

```bash
export OWNER=$(gh api user --jq .login)
export REPO=secure-cloud-deployment
git init -b main
git add .
git status --short
# Check no credentials, .venv, tfstate or tfvars are staged. If needed set Git identity:
# git config user.name 'Your Name'
# git config user.email 'YOUR_GITHUB_NOREPLY_EMAIL'
git commit -m 'Build secure container delivery lab'
gh repo create "$OWNER/$REPO" --public --source=. --remote=origin --push
```

If the name exists, use a new repo name consistently. Check repository Actions settings allow GitHub Actions and the verified pinned third-party actions. Do not grant broad default write access. Workflow jobs: validate (contents read), publish (packages write only), deploy (contents read and OIDC token write). Third-party action references are pinned to specific release commit SHAs. Validate checks tests and image UID, scans HIGH/CRITICAL with `ignore-unfixed: false`, and saves evidence on success or failure; image archive is uploaded only on successful main builds. Publish loads the very same scanned archive, tags by Git commit, pushes to GHCR using `GITHUB_TOKEN`, parses the registry digest and passes it to deployment. PRs never publish or deploy. Deployment is initially skipped because DEPLOY_ENABLED is unset.

```bash
gh run list --limit 5
gh run watch
# Or GitHub repo > Actions > Secure cloud delivery > select run.
```

If successful, open your GitHub profile > Packages > secure-cloud-deployment > Package settings > Danger zone > Change visibility > Public. GitHub defaults packages to private in many cases; Kubernetes cannot pull a private image without registry auth. Public package must contain only the toy application. If the package is already public, no change. Check with an unauthenticated pull (Docker logout first only if it is safe to remove your local registry login):

```bash
SHA=$(git rev-parse HEAD)
IMAGE="ghcr.io/$(printf '%s/%s' "$OWNER" "$REPO" | tr '[:upper:]' '[:lower:]'):$SHA"
docker pull --platform linux/amd64 "$IMAGE"
```

Use CI job logs and download evidence artifacts (`gh run download RUN_ID -n evidence -D evidence/run-1`). If the scan fails, inspect report before proceeding:

```bash
jq '[.Results[]? | .Vulnerabilities[]?] | group_by(.Severity) | map({severity: .[0].Severity, count: length})' evidence/run-1/trivy-report.json
jq -r '.Results[]? | .Vulnerabilities[]? | [.VulnerabilityID,.PkgName,.InstalledVersion,.FixedVersion,.Severity] | @tsv' evidence/run-1/trivy-report.json
```

Fix vulnerable packages or update base image/lock file; repeat scan. Do not disable the gate or quietly exclude unfixed findings. Vulnerability DB results change, so a green first run is not guaranteed. If there are unfixed HIGH/CRITICAL findings, try a maintained alternative base (e.g. another current Python slim distro) and document it; if unable to resolve, leave release blocked and disclose. If scan crashes or times out, inspect logs, distinguish tool error from vulnerability finding, and retry only if appropriate. A passing scan is not proof of vulnerability-free software.

## 5. Configure GitHub OIDC in AWS

AWS IAM provider is account-global. First check whether it exists:

```bash
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
OIDC_ARN="arn:aws:iam::$ACCOUNT:oidc-provider/token.actions.githubusercontent.com"
aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$OIDC_ARN"
```

If you get NoSuchEntity only (not AccessDenied), create it:

```bash
aws iam create-open-id-connect-provider \
  --url https://token.actions.githubusercontent.com \
  --client-id-list sts.amazonaws.com
```

Alternatively AWS Console > IAM > Identity providers > Add provider > OpenID Connect > provider URL `https://token.actions.githubusercontent.com` > audience `sts.amazonaws.com` > Add provider. If existing, verify its client ID list includes `sts.amazonaws.com`; do not alter shared providers without authorization. The Terraform code reads it rather than owns it so `destroy` won't delete an account-wide identity provider.

New GitHub repositories created after July 15, 2026 have immutable default OIDC subject claims containing numeric owner and repo IDs. Obtain both from GitHub; use the exact owner and repo names returned by the API:

```bash
META=$(gh api "repos/$OWNER/$REPO")
OWNER=$(printf '%s' "$META" | jq -r .owner.login)
OWNER_ID=$(printf '%s' "$META" | jq -r .owner.id)
REPO=$(printf '%s' "$META" | jq -r .name)
REPO_ID=$(printf '%s' "$META" | jq -r .id)
SUBJECT="repo:$OWNER@$OWNER_ID/$REPO@$REPO_ID:ref:refs/heads/main"
printf '%s\n' "$SUBJECT"
```

If reusing an older repository that has not opted into immutable claims, the old format is `repo:OWNER/REPO:ref:refs/heads/main`. A customized subject or deployment environment changes claims; this workflow uses no GitHub environment. Use the exact claim, never `repo:*`. See GitHub OIDC documentation at the end. The trust policy also requires the STS audience. No AWS access key is stored in GitHub.

## 6. Provision infrastructure with Terraform

From repository root (same terminal, variables above set):

```bash
cat > infra/terraform.tfvars <<VARS
region = "$AWS_REGION"
github_subject = "$SUBJECT"
instance_type = "t3.medium"
VARS
terraform -chdir=infra fmt
terraform -chdir=infra init
terraform -chdir=infra validate
terraform -chdir=infra plan -out=lab.tfplan
```

Inspect output; initial expected `Plan: 12 to add, 0 to change, 0 to destroy` if starting from empty state. Read it before approving costs:

```bash
terraform -chdir=infra apply lab.tfplan
terraform -chdir=infra output
terraform -chdir=infra state list | tee evidence/terraform-state-list.txt
grep -v '^data\.' evidence/terraform-state-list.txt | wc -l
```

`terraform.tfvars`, plan, state and .terraform are intentionally gitignored. Commit the provider lock file `.terraform.lock.hcl` (not state) after init. Protect state; it contains infrastructure metadata. Do not lose it before destroying. Data source for Amazon Linux 2023 resolves latest x86_64 AMI; Terraform refresh could plan instance replacement when AMI changes, so always inspect plans.

What Terraform does: creates VPC 10.40.0.0/16, subnet 10.40.1.0/24, route to internet gateway, security group with zero inbound rules and allowed outbound, EC2 public IP for outbound traffic, 20 GiB encrypted EBS and IMDSv2 required. IAM EC2 profile permits SSM; GitHub role is scoped to the main branch and a single instance/RunShellScript document (GetCommandInvocation requires broader read scope). Cloud-init starts SSM agent, downloads official K3s installer and starts single-node server with secrets encryption, no Traefik or ServiceLB. Bootstrap installer is not version/checksum pinned; production would pin and verify it. Check cloud-init and K3s status before deployment. Standard T3 credit mode avoids surprise surplus CPU credits but can throttle sustained load.

```bash
export INSTANCE_ID=$(terraform -chdir=infra output -raw instance_id)
export DEPLOY_ROLE=$(terraform -chdir=infra output -raw deploy_role_arn)
aws ec2 wait instance-status-ok --instance-ids "$INSTANCE_ID"
aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$INSTANCE_ID" --query 'InstanceInformationList[].{ID:InstanceId,Ping:PingStatus}'
```

If no SSM result yet, retry after bootstrap. AWS Console > EC2 > Instances > choose lab > Connect > Session Manager > Connect. If needed use Systems Manager > Fleet Manager to inspect node. No SSH key or inbound rule is required. In that browser session (not your Mac):

```bash
sudo cloud-init status --wait
sudo systemctl status amazon-ssm-agent --no-pager
sudo systemctl status k3s --no-pager
sudo /usr/local/bin/k3s kubectl get nodes -o wide
sudo /usr/local/bin/k3s kubectl get pods -A
```

Expected one Ready node. If K3s installation fails: `sudo tail -100 /var/log/cloud-init-output.log`; `sudo journalctl -u k3s -n 100 --no-pager`; check available disk/memory `df -h; free -m` and network/DNS. Do not open SSH/6443 publicly. In case of SSM access denied, check caller permissions and node role attachment; confirm agent is online. SSM browser session requires your personal identity to have session permissions.

## 7. Enable deployment

Back on your Mac. These values are repository variables, not long-lived secrets:

```bash
gh variable set AWS_REGION --body "$AWS_REGION"
gh variable set EC2_INSTANCE_ID --body "$INSTANCE_ID"
gh variable set AWS_DEPLOY_ROLE_ARN --body "$DEPLOY_ROLE"
gh variable set DEPLOY_ENABLED --body true
# Add only formatted Terraform and provider lock to Git. Inspect staged list.
git add infra/main.tf infra/.terraform.lock.hcl
git status --short
git diff --cached --stat
# If there are staged changes:
git commit -m 'Lock Terraform provider and format infrastructure'
git push
```

If no staged changes, trigger workflow manually instead: `gh workflow run pipeline.yml --ref main`. Watch run (`gh run list`, `gh run watch RUN_ID`). Confirm the publish job succeeded and the deploy job assumed the role through OIDC, not static AWS keys. Deployment script archives only three Kubernetes manifests and a Bash script, sends them via AWS SSM, polls status, replaces image placeholder with verified GHCR digest and applies namespace/service/deployment. It waits for rollout then checks `/health` and `/version`. It prints DEPLOY_SECONDS (remote deployment runtime, not CI total). If rollout fails, workflow fails; automatic rollback is not implemented. Use manual rollback below. Protect `main` in repo Settings > Rules / Branch protection where available: require PR review if practical, require `validate` status checks, don't use `pull_request_target` for untrusted code, and limit who can edit workflow. For solo lab you may need a merge without a second reviewer; do not lock yourself out. If branch protection prevents later direct pushes, use PRs and merge them instead.

## 8. Understand and verify Kubernetes

In EC2 Session Manager browser terminal:

```bash
sudo /usr/local/bin/k3s kubectl get namespaces
sudo /usr/local/bin/k3s kubectl -n secure-demo get deployment,service,pods -o wide
sudo /usr/local/bin/k3s kubectl -n secure-demo rollout status deploy/secure-api
sudo /usr/local/bin/k3s kubectl -n secure-demo describe deploy secure-api
sudo /usr/local/bin/k3s kubectl -n secure-demo get deployment secure-api -o jsonpath='{.spec.template.spec.containers[0].image}'; echo
IP=$(sudo /usr/local/bin/k3s kubectl -n secure-demo get svc secure-api -o jsonpath='{.spec.clusterIP}')
curl -fsS "http://$IP/health"; echo
curl -fsS "http://$IP/version"; echo
sudo /usr/local/bin/k3s kubectl -n secure-demo logs deployment/secure-api --tail=15
```

Namespace restricted Pod Security enforcement; Deployment requests 100m CPU and 64Mi memory per pod, limits 250m and 128Mi. Non-root UID/GID, dropped Linux capabilities, default seccomp, read-only root filesystem (writable temporary emptyDir), no privilege escalation and service-account token disabled. Two replicas, rolling strategy maxUnavailable=0 and maxSurge=1; readiness every 3s, liveness every 10s. ClusterIP service maps port 80 to container port 8000. No public inbound. `maxUnavailable=0` is a deployment setting, not proof of zero downtime. Service load balancing is not guaranteed perfectly even. For optional browser access, set up SSM port forwarding plus `kubectl port-forward` on the node; not necessary for the resume. Never expose kubeconfig, SSM credentials or public management ports. If the `curl` check fails, inspect pod status and events:

```bash
sudo /usr/local/bin/k3s kubectl -n secure-demo get events --sort-by=.lastTimestamp
sudo /usr/local/bin/k3s kubectl -n secure-demo describe pods
```

`ImagePullBackOff`: package public? correct digest? internet access? `CrashLoopBackOff`: inspect logs, user permissions, memory. Pending: node capacity or scheduling. OIDC AccessDenied: check exact subject format, audience, role ARN and repository variable names. SSM AccessDenied: verify policy document/instance ARNs and agent connectivity. `kubectl rollout status` failing: examine events; do not treat a green CI job alone as deployment success.

## 9. Quantification experiments (run all feasible ones)

Record real results in `evidence/metrics.md` (template below), include date/run links, avoid sensitive data. Evidence directory is gitignored; manually copy sanitized selected results to a docs folder for public portfolio, if desired.

### A. Test count and CI duration

Use 8 tests from JUnit report. Get a run ID and timestamps:

```bash
gh run list --limit 10
gh run view RUN_ID --json createdAt,startedAt,updatedAt,conclusion,jobs,url > evidence/run.json
jq -r '.jobs[] | [.name,.startedAt,.completedAt,.conclusion] | @tsv' evidence/run.json
```

Use actual start-to-finish durations (queue time excluded unless specified). Record at least 3 successful runs if claiming median. Deployment job's remote `DEPLOY_SECONDS` measures from node wait to smoke-test completion. Record cold first deployment separately from subsequent updates.

### B. Container scan and blocked release (do not merge test branch)

Confirm baseline `main` scan passes. Create a PR with a deliberately old dependency in the image (do not run it as a service, do not merge it):

```bash
git checkout -b demo/security-gate
printf '\nurllib3==1.26.5\n' >> requirements.txt
git add requirements.txt
git commit -m 'Lab: validate vulnerability rejection'
git push -u origin demo/security-gate
gh pr create --base main --title 'Lab: demonstrate security gate' --body 'Intentional outdated dependency; do not merge.'
```

Inspect Actions run. A successful negative experiment is: build succeeds, Trivy report contains HIGH/CRITICAL findings and Trivy exits nonzero, validate job fails. PR publish/deploy jobs are independently disabled; do not claim a real production deployment was attempted. The `needs` dependency also blocks downstream jobs when validation fails on main. Count findings from artifact using jq in Step 4. If the database does not report HIGH/CRITICAL for this fixture, use a known affected dependency and verify against the advisory/database; don't fabricate counts. Record clean and blocked run links. Close PR without merging:

```bash
gh pr close demo/security-gate --delete-branch
git switch main
git pull --ff-only
```

If `gh pr close --delete-branch` already switched your branch, `git switch main` is harmless. Never intentionally release the vulnerable image.

### C. Pod distribution and single-pod recovery

On Mac with exported `INSTANCE_ID`/`AWS_REGION` and authorized SSM Run Command access:

```bash
python3 scripts/run_measure.py "$INSTANCE_ID" "$AWS_REGION" observe 100 | tee evidence/steady-state.txt
python3 scripts/run_measure.py "$INSTANCE_ID" "$AWS_REGION" recovery 100 | tee evidence/recovery-1.txt
python3 scripts/run_measure.py "$INSTANCE_ID" "$AWS_REGION" recovery 100 | tee evidence/recovery-2.txt
python3 scripts/run_measure.py "$INSTANCE_ID" "$AWS_REGION" recovery 100 | tee evidence/recovery-3.txt
```

`run_measure.py` sends `measure.sh` through SSM (no SSH). The script calls the ClusterIP Service every ~0.5 seconds, counts successful HTTP responses and shows distinct pod/version identities. In recovery mode, deletes one pod and measures seconds until two non-terminating Ready pods are observed. `-1` means recovery wasn't observed within the sample. Record all runs, including failures, calculate median and worst recovery if all three observed; no 100% uptime claim from small samples. A steady-state sample of 100 calls is not a load test and has no guarantee of even distribution. Sequential requests are not concurrent users. Repeat recovery only after prior rollout is Ready. On failure inspect events; if your IAM caller cannot run SSM, copy `measure.sh` into a temporary file in your SSM browser session and `sudo bash /tmp/measure.sh recovery 100` instead.

### D. Rolling update with request observations

In main branch change a small user-visible field in `app/main.py` or simply add a comment (commit SHA changes APP_VERSION in Docker build). Start from Ready pods. Commit and push or merge PR:

```bash
printf '\n# Rolling update demonstration\n' >> app/main.py
git add app/main.py
git commit -m 'Demonstrate rolling release'
git push
```

Watch Actions. Start a second Mac terminal measurement shortly before deploy job starts (e.g. when publish job starts); make sure exported variables exist in the second terminal or derive them again from Terraform outputs:

```bash
export INSTANCE_ID=$(terraform -chdir=infra output -raw instance_id)
export AWS_REGION=$(terraform -chdir=infra output -raw region)
python3 scripts/run_measure.py "$INSTANCE_ID" "$AWS_REGION" observe 300 | tee evidence/rolling-update.txt
```

To establish the observation covered rollout, look for both old and new commit versions in output and verify rollout success. If deployment starts after measurement ends, repeat with 600 requests or better timing. Compute success rate = successful / total * 100. If all 300 succeeded across both versions, state `300/300 successful HTTP requests during a tested rolling update` rather than `zero downtime guaranteed`. Failure count is valid evidence too.

### E. Manual rollback (optional but useful)

In Session Manager:

```bash
sudo /usr/local/bin/k3s kubectl -n secure-demo rollout history deployment/secure-api
sudo /usr/local/bin/k3s kubectl -n secure-demo rollout undo deployment/secure-api
sudo /usr/local/bin/k3s kubectl -n secure-demo rollout status deployment/secure-api --timeout=240s
IP=$(sudo /usr/local/bin/k3s kubectl -n secure-demo get svc secure-api -o jsonpath='{.spec.clusterIP}')
curl -fsS "http://$IP/version"; echo
```

Confirm previous version SHA is restored. To return to latest release, manually trigger pipeline again on main. Do not claim automated rollback.

### F. Infrastructure count and security controls

```bash
grep -v '^data\.' evidence/terraform-state-list.txt | wc -l
```

Expected 12. Confirm EC2 metadata HttpTokens required, encrypted EBS, zero inbound SG rules in AWS console. Check Docker UID=10001, two pod replicas, readiness/liveness settings. These are directly countable without inventing savings.

## 10. Documentation and resume evidence

Suggested README sections: goal, architecture, tools, GitHub Actions diagram, Terraform resources, Kubernetes security controls, how to reproduce, measurements with actual values, limitations, teardown. Keep screenshots of green and rejected workflow (no tokens), Terraform plan or sanitized resource list, two Ready pods, recovery measurement, rolling update sample and scan artifact. Use GitHub repo and workflow links rather than a permanently running paid instance. `evidence/metrics-template.md` equivalent below; copy to evidence/metrics.md and fill:

| Metric | Actual value | Evidence |
|---|---|---|
| API routes and tests | 3; __/8 passed | JUnit |
| Terraform resources | __ | state list |
| CI/CD jobs | __ | Actions |
| Image size (CI AMD64 MiB) | __ | image-size-bytes.txt / 1048576 |
| Gate finding count | HIGH __, CRITICAL __ | Trivy report |
| Blocked security experiment | __ | PR run |
| Deployment durations | __ seconds | deploy log |
| Ready replicas | __ | kubectl |
| Recovery times | __ / __ / __ seconds | recovery reports |
| Rolling update sample | __ / __ successful, versions __ | rolling-update.txt |
| Rollback confirmed | yes/no | version before/after |

Possible resume points only after verifying:
- Provisioned 12 AWS resources via Terraform, bootstrapping a K3s cluster on EC2 with encrypted storage, IAM and zero inbound security-group rules.
- Implemented a 3-job GitHub Actions CI/CD workflow with 8 automated tests, Docker builds and Trivy HIGH/CRITICAL security gates; published verified images to GHCR and deployed by digest using OIDC and SSM.
- Orchestrated 2 Kubernetes replicas with resource limits, health probes and rolling updates; measured [X]s median pod recovery across 3 trials and [Y]/[Z] successful HTTP requests during a tested release.

Use only observed figures; if a test/step isn't completed, omit it. Avoid claiming a production deployment, high availability, zero vulnerabilities, automated rollback or guaranteed uptime.

## 11. Cleanup (important)

First turn off CI deployment to avoid commands targeting a terminated node:

```bash
gh variable set DEPLOY_ENABLED --body false
# Wait for any in-progress deployment/measurements to finish or cancel them safely.
terraform -chdir=infra plan -destroy
terraform -chdir=infra destroy
```

Read plan, type `yes` only if it targets your lab. Verify EC2 terminated, EBS volume removed, security group/VPC deleted, IAM roles removed. `terraform -chdir=infra state list` should be empty. Check AWS Billing for remaining charges. OIDC provider is shared and intentionally NOT destroyed. If you created it solely for this project and confirmed no other role uses it, optionally remove via IAM console; otherwise leave it. Delete old GHCR packages/artifacts if no longer needed. Remove deploy variables or leave disabled; keep sanitized evidence and source code. The repository remains reproducible via Terraform but you must update the instance ID and role ARN after re-provisioning.

## Official references

- K3s installation and requirements: https://docs.k3s.io/quick-start and https://docs.k3s.io/installation/requirements
- GitHub GHCR publishing: https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images
- GitHub OIDC AWS: https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws
- Immutable subject claims: https://docs.github.com/en/actions/reference/security/oidc
- GitHub Action pinning: https://docs.github.com/en/actions/reference/security/secure-use
- Trivy action: https://github.com/aquasecurity/trivy-action
- Terraform AWS: https://registry.terraform.io/providers/hashicorp/aws/latest/docs
- SSM Run Command: https://docs.aws.amazon.com/systems-manager/latest/userguide/walkthrough-cli.html
- Kubernetes Deployments: https://kubernetes.io/docs/concepts/workloads/controllers/deployment/

Validation status of supplied starter: application tests passed in the authoring environment (8 tests); YAML syntax parsed and Bash syntax checked. Cloud deployment, GitHub Actions, actual Docker image, Terraform provider validation and security scan were not executed against your AWS/GitHub account; do these as described. Dependencies need resolution on your machine before building.
