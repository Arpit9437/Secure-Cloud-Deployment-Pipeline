#!/usr/bin/env bash
set -euo pipefail

IMAGE_DIGEST="$1"
APP_VERSION="$2"
STARTED_AT=$(date +%s)

mkdir -p /tmp/secure-cloud-deployment
cp /tmp/k8s/*.yaml /tmp/secure-cloud-deployment/

sed -i "s|__IMAGE_DIGEST__|${IMAGE_DIGEST}|g" /tmp/secure-cloud-deployment/deployment.yaml
sed -i "s|__APP_VERSION__|${APP_VERSION}|g" /tmp/secure-cloud-deployment/deployment.yaml

/usr/local/bin/k3s kubectl apply -f /tmp/secure-cloud-deployment/namespace.yaml
/usr/local/bin/k3s kubectl apply -f /tmp/secure-cloud-deployment/service.yaml
/usr/local/bin/k3s kubectl apply -f /tmp/secure-cloud-deployment/deployment.yaml
/usr/local/bin/k3s kubectl -n secure-demo rollout status deployment/secure-api --timeout=240s

IP=$(/usr/local/bin/k3s kubectl -n secure-demo get service secure-api -o jsonpath='{.spec.clusterIP}')
curl -fsS "http://${IP}/health" >/dev/null
curl -fsS "http://${IP}/version"

ELAPSED=$(( $(date +%s) - STARTED_AT ))
echo "DEPLOY_SECONDS=${ELAPSED}"
