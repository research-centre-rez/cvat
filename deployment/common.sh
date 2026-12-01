#!/usr/bin/env bash
# Shared shell plumbing only. Ordinary deployment changes belong in docker-compose.cvr.yml.
set +x
set -euo pipefail
umask 077
cvr_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cvr_private=/etc/cvr-cvat
cvr_profile=${CVR_PROFILE:-auto}
cvr_adopt=no
cvr_reuse_data=no
cvr_mode=apply
cvr_services=()
cvr_die() { printf 'STOP: %s\n' "$*" >&2; exit 1; }
cvr_parse() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --portable) cvr_profile=portable ;;
      --stinger) cvr_profile=stinger ;;
      --check) cvr_mode=check ;;
      --apply) [ "${cvr_target:-}" = cvat ] || cvr_die '--apply belongs to deploy_stinger.sh.'; cvr_mode=apply ;;
      --create-admin) [ "${cvr_target:-}" = cvat ] || cvr_die '--create-admin belongs to deploy_stinger.sh.'; cvr_mode=admin ;;
      --adopt-existing) cvr_adopt=yes ;;
      --reuse-data) cvr_reuse_data=yes ;;
      --cpu) [ "${cvr_target:-}" = sam ] || cvr_die '--cpu belongs to deploy_sam.sh.'; cvr_device=cpu ;;
      --gpu) [ "${cvr_target:-}" = sam ] || cvr_die '--gpu belongs to deploy_sam.sh.'; cvr_device=gpu ;;
      --redeploy) [ "${cvr_target:-}" = sam ] || cvr_die '--redeploy belongs to deploy_sam.sh.'; cvr_redeploy=yes ;;
      --help|-h) cvr_mode=help ;;
      --*) cvr_die "Unknown option: $1" ;;
      *) cvr_services+=("$1") ;;
    esac
    shift
  done
}
cvr_init() {
  command -v python3 >/dev/null || cvr_die 'Install Python 3 first.'
  command -v docker >/dev/null || cvr_die 'Install Docker Engine and Compose first.'
  docker compose version >/dev/null || cvr_die 'Docker Compose v2 is required.'
  python3 -c 'import re,sys; v=tuple(map(int,re.search(r"(\d+)\.(\d+)\.(\d+)",sys.argv[1]).groups())); sys.exit(0 if v >= (2,24,4) else 1)' "$(docker compose version --short)" || cvr_die 'Docker Compose 2.24.4 or newer is required.'
  case "$cvr_profile" in
    auto)
      if [ -e "$cvr_private/stinger.env.sh" ] || [ -L "$cvr_private/stinger.env.sh" ]; then
        cvr_profile=stinger
      elif [ "$(hostname -s)" = stinger ]; then
        cvr_die 'Known Stinger host has no private profile. Restore it; do not initialize empty storage. A genuinely NEW server named stinger can explicitly use --portable.'
      else cvr_profile=portable; fi ;;
    portable|stinger) ;;
    *) cvr_die 'CVR_PROFILE must be auto, portable or stinger.' ;;
  esac
  if [ "$cvr_profile" = portable ] && { [ -e "$cvr_private/stinger.env.sh" ] || [ -L "$cvr_private/stinger.env.sh" ]; }; then
    cvr_die 'This machine has a Stinger profile. Portable mode must not initialize another installation here.'
  fi
  while IFS= read -r name; do unset "$name"; done < <(compgen -v COMPOSE_ || true)
  while IFS= read -r name; do unset "$name"; done < <(compgen -v CVR_STINGER_ || true)
  if [ "$cvr_profile" = stinger ]; then
    [ "$(hostname -s)" = stinger ] || cvr_die 'The captured Stinger profile belongs on Stinger, not on a new server.'
    [ "$(id -u)" -eq 0 ] || cvr_die 'Use sudo on existing Stinger.'
    python3 "$cvr_root/deployment/verify.py" profile "$cvr_private"
    source "$cvr_private/stinger.env.sh"
    cvr_base_compose=(docker compose --project-name cvat --project-directory /home/stinger/cvat --env-file /dev/null -f "$cvr_root/docker-compose.stinger.yml")
  else
    [ -f "$cvr_root/.env" ] || cvr_die 'Run: cp .env.example .env ; then set CVAT_HOST and CVAT_BASE_URL.'
    cvr_base_compose=(docker compose --project-name cvat --project-directory "$cvr_root" --env-file "$cvr_root/.env" -f "$cvr_root/docker-compose.yml" -f "$cvr_root/components/serverless/docker-compose.serverless.yml" -f "$cvr_root/deployment/docker-compose.portable.yml")
  fi
  cvr_compose=("${cvr_base_compose[@]}" -f "$cvr_root/docker-compose.cvr.yml")
  cvr_tmp="$(mktemp -d "${TMPDIR:-/tmp}/cvr-cvat.XXXXXXXX")"
  trap 'rm -rf -- "$cvr_tmp"' EXIT
  "${cvr_compose[@]}" config --format json > "$cvr_tmp/model.json" 2> "$cvr_tmp/config.log" || cvr_die "Compose configuration is invalid. Check local settings; resolved values were not printed."
  if [ "$cvr_profile" = stinger ]; then
    "${cvr_base_compose[@]}" config --format json > "$cvr_tmp/base.json" 2>> "$cvr_tmp/config.log" || cvr_die 'Captured Stinger configuration is invalid.'
  fi
  python3 "$cvr_root/deployment/verify.py" model "$cvr_tmp/model.json" "$cvr_profile" "$cvr_tmp/base.json"
}
cvr_engine() {
  [ "$(uname -s)" = Linux ] || cvr_die 'Deployment is supported on Linux x86-64. --check also works without a running engine.'
  docker info >/dev/null 2>&1 || cvr_die 'Docker Engine is unavailable, or your account cannot access it.'
  case "$(docker info --format '{{.Architecture}}')" in x86_64|amd64) ;; *) cvr_die 'This deployment currently supports Linux x86-64 images, not ARM.';; esac
  command -v flock >/dev/null || cvr_die 'Install util-linux (flock) first.'
  exec 9>"$cvr_root/deployment/.deploy.lock"
  flock -n 9 || cvr_die 'Another deployment from this checkout is running.'
}
cvr_guard() {
  python3 "$cvr_root/deployment/verify.py" resources "$cvr_tmp/model.json" "$cvr_profile" "$cvr_adopt" "$cvr_reuse_data"
}
cvr_wait() {
  local limit=${CVR_STARTUP_TIMEOUT:-900}
  local elapsed=0
  printf 'Waiting for CVAT 2.82 startup/migrations (up to %s seconds)...\n' "$limit"
  while [ "$elapsed" -lt "$limit" ]; do
    if "${cvr_compose[@]}" exec -T cvat_server python3 -c 'import json,urllib.request; d=json.load(urllib.request.urlopen("http://127.0.0.1:8080/api/server/about",timeout=5)); assert d["version"]=="2.82.0"' > /dev/null 2>&1; then
      echo 'CVAT backend 2.82.0 is responding. Check browser login and the changed feature.'
      return 0
    fi
    sleep 5
    elapsed=$((elapsed + 5))
  done
  cvr_die 'CVAT did not become ready within the deadline. Containers were left for diagnosis; no automatic downgrade or data deletion was attempted.'
}
