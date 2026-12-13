#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-observe}"
COUNT="${2:-100}"
IP=$(/usr/local/bin/k3s kubectl -n secure-demo get service secure-api -o jsonpath='{.spec.clusterIP}')

if [[ "$MODE" == "recovery" ]]; then
  POD=$(/usr/local/bin/k3s kubectl -n secure-demo get pods -l app=secure-api \
    -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}' | head -n 1)
  echo "DELETED_POD=$POD"
  /usr/local/bin/k3s kubectl -n secure-demo delete pod "$POD" --wait=false
fi

SUCCESS=0
declare -A IDENTITIES
START=$(date +%s)
for ((i=1; i<=COUNT; i++)); do
  RESPONSE=$(curl -fsS "http://${IP}/version" 2>/dev/null || true)
  if [[ -n "$RESPONSE" ]]; then
    SUCCESS=$((SUCCESS + 1))
  fi
  if [[ "$MODE" == "recovery" && $((i % 4)) -eq 0 ]]; then
    READY=$(/usr/local/bin/k3s kubectl -n secure-demo get pods -l app=secure-api \
      --field-selector=status.phase=Running \
      --no-headers 2>/dev/null | awk '$2 ~ /2\\/2/ {n++} END {print n+0}')
    if [[ "$READY" -ge 2 ]]; then
      ELAPSED=$(( $(date +%s) - START ))
      echo "RECOVERY_SECONDS=$ELAPSED"
      break
    fi
  fi
  sleep 0.5
done

echo "SUCCESS=$SUCCESS"
echo "TOTAL_REQUESTS=$COUNT"
