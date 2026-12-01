#!/usr/bin/env bash
# Same entry point on an empty Linux server and on the existing Stinger server.
set +x
set -euo pipefail
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/deployment/common.sh"
cvr_target=cvat
cvr_parse "$@"
if [ "$cvr_mode" = help ]; then
  echo 'Usage: ./deploy_stinger.sh [--check | --apply [service ...] | --create-admin] [--portable | --stinger]'
  echo 'Recovery only: --adopt-existing (matching unlabelled 2.82 containers), --reuse-data (verified 2.82 orphan/restored volumes).'
  exit 0
fi
cvr_init
if [ "$cvr_mode" = check ]; then
  echo "profile=$cvr_profile; compose_configuration=valid; container_changes=none"
  exit 0
fi
cvr_engine
cvr_guard
if [ "$cvr_mode" = admin ]; then
  "${cvr_compose[@]}" exec cvat_server python3 manage.py createsuperuser
  exit 0
fi
if [ "${#cvr_services[@]}" -eq 0 ]; then
  if [ "$cvr_profile" = stinger ]; then
    read -r -a cvr_services <<< "$CVR_STINGER_APPLICATION_SERVICES"
  else
    while IFS= read -r service; do cvr_services+=("$service"); done < <("${cvr_compose[@]}" config --services)
  fi
fi
[ "${#cvr_services[@]}" -gt 0 ] || cvr_die 'The selected service list is empty.'
for service in "${cvr_services[@]}"; do
  python3 "$cvr_root/deployment/verify.py" service "$cvr_tmp/model.json" "$service"
  if [ "$cvr_profile" = stinger ]; then
    case " $CVR_STINGER_APPLICATION_SERVICES " in
      *" $service "*) ;;
      *) case "$service" in
           nuclio|traefik) ;; # Explicit service selection only; never in the default list.
           *) cvr_die 'Stinger storage/monitoring is excluded. Use a separately reviewed infrastructure procedure.';;
         esac ;;
    esac
  fi
done
if [ "$cvr_profile" = stinger ]; then
  echo 'Existing Stinger: applying only the selected services; no pulls, builds, dependencies or cleanup.'
  "${cvr_compose[@]}" up -d --no-deps --no-build --pull never "${cvr_services[@]}"
else
  echo 'Portable installation: downloading missing images and reconciling the selected CVAT stack.'
  "${cvr_compose[@]}" up -d --no-build --pull missing "${cvr_services[@]}"
fi
case " ${cvr_services[*]} " in *' cvat_server '*) cvr_wait;; esac
echo 'Deployment command completed. No volumes, orphan containers or unrelated services were removed.'
