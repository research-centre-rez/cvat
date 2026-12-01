#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
private=/etc/cvr-cvat
function_name=pth-facebookresearch-sam-vit-h
[ "$(hostname -s)" = stinger ] || { echo 'STOP: this profile is for Stinger.'; exit 1; }
[ "$(id -u)" -eq 0 ] || { echo 'Run with sudo on Stinger.'; exit 1; }
mode=${1:---ensure}
[ "$#" -le 1 ] || exit 2
case "$mode" in --ensure|--check|--redeploy) ;; *) echo 'Usage: sudo ./deploy_sam.sh [--check | --redeploy]'; exit 2;; esac
ids=$(docker ps --filter "label=nuclio.io/function-name=$function_name" --format '{{.ID}}')
if [ -z "$ids" ]; then ids=$(docker ps --filter "name=^/nuclio-$function_name$" --format '{{.ID}}'); fi
if [ "$mode" != --redeploy ]; then
  [ -n "$ids" ] || { echo 'A running SAM processor was not confirmed. No start, rebuild or redeployment attempted.'; exit 1; }
  echo 'Existing SAM processor is running; CVAT and SAM were left untouched. This is not an inference test.'
  exit 0
fi
[ -f "$private/SAM_REDEPLOYMENT_ENABLED" ] || { echo 'SAM redeployment is not enabled. It needs its own review and approval.'; exit 1; }
[ -r "$private/stinger.env.sh" ] || { echo 'STOP: private Stinger profile is unavailable.'; exit 1; }
[ "$(stat -c '%u:%a' "$private")" = 0:700 ] && [ "$(stat -c '%u:%a' "$private/stinger.env.sh")" = 0:600 ] || { echo 'STOP: private profile ownership/permissions differ.'; exit 1; }
while IFS= read -r name; do unset "$name"; done < <(compgen -v CVR_STINGER_ || true)
source "$private/stinger.env.sh"
[ "$CVR_STINGER_SAM_RUNTIME_CAPTURED" = yes ] || { echo 'STOP: accepted SAM network/Redis settings were not captured.'; exit 1; }
command -v nuctl >/dev/null || { echo 'STOP: nuctl is unavailable; nothing installed or changed.'; exit 1; }
config="$here/serverless/pytorch/facebookresearch/sam/nuclio/function-gpu.yaml"
[ -f "$config" ] || { echo 'STOP: SAM source is unavailable.'; exit 1; }
platform_config=$(python3 -c 'import json,os; print(json.dumps({"attributes":{"network":os.environ["CVR_STINGER_SAM_NETWORK"]}}))')
nuctl get project "$CVR_STINGER_SAM_PROJECT" --platform local > "$private/last-sam.log" 2>&1 || { echo 'STOP: existing SAM project was not accessible. Nothing created or deployed.'; exit 1; }
nuctl deploy --project-name "$CVR_STINGER_SAM_PROJECT" --path "$(dirname "$config")" --file "$config" --platform local --env "CVAT_FUNCTIONS_REDIS_HOST=$CVR_STINGER_SAM_REDIS_HOST" --env "CVAT_FUNCTIONS_REDIS_PORT=$CVR_STINGER_SAM_REDIS_PORT" --platform-config "$platform_config" >> "$private/last-sam.log" 2>&1 || { echo 'SAM deployment failed; private diagnostics retained. CVAT was not rebuilt or redeployed.'; exit 1; }
echo 'SAM deployment submitted. A separate CVAT SAM inference check is required.'
