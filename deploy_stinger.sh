#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
private=/etc/cvr-cvat
[ "$(hostname -s)" = stinger ] || { echo 'STOP: this profile is for Stinger.'; exit 1; }
[ "$(id -u)" -eq 0 ] || { echo 'Run with sudo on Stinger.'; exit 1; }
[ -r "$private/stinger.env.sh" ] || { echo 'STOP: private Stinger profile is unavailable.'; exit 1; }
[ "$(stat -c '%u:%a' "$private")" = 0:700 ] && [ "$(stat -c '%u:%a' "$private/stinger.env.sh")" = 0:600 ] || { echo 'STOP: private profile ownership/permissions differ.'; exit 1; }
while IFS= read -r name; do unset "$name"; done < <(compgen -v CVR_STINGER_ || true)
while IFS= read -r name; do unset "$name"; done < <(compgen -v COMPOSE_ || true)
source "$private/stinger.env.sh"
compose=(docker compose --project-name cvat --project-directory /home/stinger/cvat --env-file /dev/null -f "$here/docker-compose.stinger.yml")
mode=${1:---apply}
[ "$#" -eq 0 ] || shift
case "$mode" in
  --check) [ "$#" -eq 0 ] || exit 2 ;;
  --apply) ;;
  *) echo 'Usage: sudo ./deploy_stinger.sh [--check | --apply [service ...]]'; exit 2 ;;
esac
"${compose[@]}" config --format json > "$private/last-resolved.json" 2> "$private/last-check.log" || { echo 'Configuration invalid; private diagnostics retained. Nothing deployed.'; exit 1; }
if [ "$mode" = --check ]; then echo 'compose_syntax=valid; production_change=none'; exit 0; fi
[ -f "$private/DEPLOYMENT_ENABLED" ] || { echo 'Deployment is not enabled yet. Baseline review and explicit approval are still required.'; exit 1; }
if [ "$#" -eq 0 ]; then read -r -a services <<< "$CVR_STINGER_APPLICATION_SERVICES"; else services=("$@"); fi
for service in "${services[@]}"; do
  case " $CVR_STINGER_APPLICATION_SERVICES " in
    *" $service "*) ;;
    *) [ "$service" = nuclio ] && [ -f "$private/NUCLIO_CHANGE_ENABLED" ] || { echo 'STOP: requested service is outside the approved application scope.'; exit 1; } ;;
  esac
done
python3 - "$private/last-resolved.json" <<'PY'
import json, os, sys
m=json.load(open(sys.argv[1]))
backend=os.environ['CVR_STINGER_APPROVED_BACKEND_IMAGE']; ui=os.environ['CVR_STINGER_APPROVED_UI_IMAGE']
if m['services']['cvat_server'].get('image') != backend or m['services']['cvat_ui'].get('image') != ui:
    raise SystemExit('STOP: application image change needs a separate upgrade review.')
for name,s in m['services'].items():
    if name.startswith('cvat_worker_') and s.get('image') != backend:
        raise SystemExit('STOP: worker image differs from the approved backend.')
    if set(s) & {'build','develop','post_start','pre_stop'}:
        raise SystemExit('STOP: build/lifecycle hooks are not approved.')
if any(v.get('external') is not True for kind in ('volumes','networks') for v in m.get(kind,{}).values()):
    raise SystemExit('STOP: this existing-server profile must reuse external storage/networks.')
PY
"${compose[@]}" up -d --no-deps --no-build --pull never "${services[@]}" > "$private/last-deploy.log" 2>&1 || { echo 'Deployment failed; inspect private diagnostics on Stinger. No automatic downgrade attempted.'; exit 1; }
printf 'Applied only the requested services. Check login, existing data and the changed feature.\n'
