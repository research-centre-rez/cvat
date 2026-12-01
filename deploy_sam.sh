#!/usr/bin/env bash
# Deploy only SAM. Never builds/restarts CVAT or bulk-deploys other functions.
set +x
set -euo pipefail
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/deployment/common.sh"
cvr_device=auto
cvr_redeploy=no
cvr_target=sam
cvr_parse "$@"
if [ "$cvr_mode" = help ]; then
  echo 'Usage: ./deploy_sam.sh [--check | --redeploy] [--cpu | --gpu] [--portable | --stinger]'
  echo 'Default: preserve existing SAM; install it if absent on a new portable installation.'
  exit 0
fi
[ "${#cvr_services[@]}" -eq 0 ] || cvr_die 'SAM does not accept service names.'
[ "$cvr_mode" != admin ] || cvr_die 'Use deploy_stinger.sh --create-admin instead.'
cvr_init
cvr_engine
function_name=pth-facebookresearch-sam-vit-h
if [ "$cvr_profile" = stinger ]; then
  [ "${CVR_STINGER_SAM_RUNTIME_CAPTURED:-no}" = yes ] || cvr_die 'Stinger SAM runtime settings were not captured.'
  project=$CVR_STINGER_SAM_PROJECT
  expected_network=$CVR_STINGER_SAM_NETWORK
  redis_host=$CVR_STINGER_SAM_REDIS_HOST
  redis_port=$CVR_STINGER_SAM_REDIS_PORT
else
  project=cvat
  expected_network=cvat_cvat
  redis_host=cvat_redis_ondisk
  redis_port=6666
fi
namespace=nuclio
network=$(python3 "$cvr_root/deployment/verify.py" sam-network cvat_server nuclio cvat_redis_ondisk)
[ "$network" = "$expected_network" ] || cvr_die 'Actual SAM network differs from the selected deployment profile.'
ids=$(docker ps -aq --filter "label=nuclio.io/function-name=$function_name")
if [ -z "$ids" ]; then ids=$(docker ps -aq --filter "name=^/nuclio-$function_name$"); fi
if [ -n "$ids" ]; then
  # Audit project/network identity, and report running/stopped without invoking nuctl.
  docker container inspect $ids > "$cvr_tmp/sam-containers.json"
  state_info=$(python3 "$cvr_root/deployment/sam_state.py" containers "$cvr_tmp/sam-containers.json" "$project" "$network")
  read -r state actual_namespace actual_device <<< "$state_info"
  if [ "$cvr_device" = auto ]; then cvr_device=$actual_device; fi
  if [ "$cvr_profile" = stinger ]; then namespace=$actual_namespace;
  else [ "$actual_namespace" = "$namespace" ] || cvr_die 'Existing SAM namespace differs from the portable installation.'; fi
  if [ "$state" = running ] && [ "$cvr_redeploy" != yes ]; then
    echo 'Existing SAM processor is running and was left untouched. Device/source edits require --redeploy. This is not an inference test.'
    exit 0
  fi
  [ "$cvr_mode" != check ] || cvr_die 'SAM exists but is not running. No deployment attempted.'
  [ "$cvr_redeploy" = yes ] || cvr_die 'A stopped SAM processor exists. Review it; use --redeploy explicitly to replace it.'
else
  [ "$cvr_mode" != check ] || cvr_die 'No SAM processor found. Check mode did not download or deploy anything.'
  [ "$cvr_profile" != stinger ] || [ "$cvr_redeploy" = yes ] || cvr_die 'SAM is missing on existing Stinger; explicit --redeploy is required.'
  if [ "$cvr_profile" = stinger ]; then
    namespace=${CVR_STINGER_SAM_NAMESPACE:-}
    [ -n "$namespace" ] || cvr_die 'Missing Stinger processor: confirm its namespace and set CVR_STINGER_SAM_NAMESPACE in the private profile before recovery.'
  fi
fi
cvr_guard
if [ "$cvr_device" = auto ]; then
  if command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1 && docker info --format '{{json .Runtimes}}' | grep -q '"nvidia"'; then cvr_device=gpu; else cvr_device=cpu; fi
fi
if [ "$cvr_device" = gpu ]; then
  command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1 || cvr_die 'Install/configure the NVIDIA driver first; no driver changes are made by this script.'
  docker info --format '{{json .Runtimes}}' | grep -q '"nvidia"' || cvr_die 'Configure NVIDIA Container Toolkit for Docker first, or explicitly use --cpu.'
  config="$cvr_root/serverless/pytorch/facebookresearch/sam/nuclio/function-gpu.yaml"
else
  config="$cvr_root/serverless/pytorch/facebookresearch/sam/nuclio/function.yaml"
fi
if [ "$cvr_profile" = stinger ]; then
  command -v nuctl >/dev/null || cvr_die 'Existing Stinger requires its matching nuctl installation; nothing was downloaded.'
  nuctl_bin=$(command -v nuctl)
else
  # Match upstream's dashboard 1.16.3. Install locally, never overwrite a host CLI.
  nuctl_bin="$cvr_root/deployment/.tools/nuctl-1.16.3-linux-amd64"
  checksum=519df095e6e6f400093814bd45695242cebb3fa62e3dc96b3ec3929f4313ed9f
  if [ ! -f "$nuctl_bin" ]; then
    command -v curl >/dev/null || cvr_die 'curl is required to download the pinned Nuclio CLI.'
    mkdir -p -- "$(dirname -- "$nuctl_bin")"
    curl --fail --location --retry 2 --proto '=https' --tlsv1.2 'https://github.com/nuclio/nuclio/releases/download/1.16.3/nuctl-1.16.3-linux-amd64' -o "$cvr_tmp/nuctl"
    python3 "$cvr_root/deployment/sam_state.py" checksum "$cvr_tmp/nuctl" "$checksum"
    chmod 700 "$cvr_tmp/nuctl"
    mv -- "$cvr_tmp/nuctl" "$nuctl_bin"
  fi
  python3 "$cvr_root/deployment/sam_state.py" checksum "$nuctl_bin" "$checksum"
fi
log=$(mktemp "${TMPDIR:-/tmp}/cvr-sam-deploy.log.XXXXXXXX")
if ! "$nuctl_bin" get functions --platform local --namespace "$namespace" --output json > "$cvr_tmp/functions.json" 2> "$log"; then
  cvr_die "Nuclio function inventory failed. No deployment attempted. Private diagnostic log: $log"
fi
registered=$(python3 "$cvr_root/deployment/sam_state.py" functions "$cvr_tmp/functions.json" "$function_name" "$project")
if [ "$registered" = present ] && [ "$cvr_redeploy" != yes ]; then
  cvr_die 'SAM is registered but its running processor was not confirmed. Use --redeploy only after reviewing its state.'
fi
"$nuctl_bin" get projects --platform local --namespace "$namespace" --output json > "$cvr_tmp/projects.json" 2>> "$log" || cvr_die "Nuclio project inventory failed. Private log: $log"
present=$(python3 "$cvr_root/deployment/sam_state.py" projects "$cvr_tmp/projects.json" "$project")
if [ "$present" = absent ]; then
  [ "$cvr_profile" != stinger ] || cvr_die 'Captured Stinger Nuclio project is missing; no replacement project created.'
  "$nuctl_bin" create project "$project" --platform local --namespace "$namespace" >> "$log" 2>&1 || cvr_die "Nuclio project creation failed. Private log: $log"
fi
platform_config=$(python3 -c 'import json,sys; print(json.dumps({"attributes":{"network":sys.argv[1]}}))' "$network")
echo "Deploying SAM ($cvr_device only); dependencies and model weights may take a while. Private log: $log"
"$nuctl_bin" deploy "$function_name" --project-name "$project" --namespace "$namespace" --path "$(dirname -- "$config")" --file "$config" --platform local --env "CVAT_FUNCTIONS_REDIS_HOST=$redis_host" --env "CVAT_FUNCTIONS_REDIS_PORT=$redis_port" --platform-config "$platform_config" --readiness-timeout 900 >> "$log" 2>&1 || cvr_die "SAM deployment failed. CVAT was not changed. Private log: $log"
"$nuctl_bin" get functions "$function_name" --platform local --namespace "$namespace" --output json > "$cvr_tmp/function-ready.json" 2>> "$log" || cvr_die "Could not verify SAM state. Private log: $log"
python3 "$cvr_root/deployment/sam_state.py" ready "$cvr_tmp/function-ready.json" "$function_name" "$project"
echo 'SAM reports ready. CVAT was not rebuilt/redeployed. Finish with a real SAM interaction in an existing CVAT task; readiness is not inference acceptance.'
