# CVAT 2.82: the same two scripts on Stinger and new servers

Repository: https://github.com/research-centre-rez/cvat . Feature branch: `portable-v2.82.0-deployment`, based on the verified Stinger baseline commit `3484bcf09eb7787801eec387b676803cb0c2731e` and upstream CVAT 2.82.0 commit `02bd74fde78e00f770b7dfc3c33761ad9ab00095`.

**Ordinary deployment changes go in `docker-compose.cvr.yml`. Both scripts select the correct installation profile automatically. Publishing code does not run a deployment.**

## New Linux server

Supported target: Linux x86-64, Docker Engine 20.10+ with Compose **2.24.4+**, Python 3, curl and util-linux (`flock`). Use a compatible NVIDIA driver and NVIDIA Container Toolkit if GPU SAM is wanted. The scripts do not install system packages, drivers, Docker or firewall rules. Native Windows/macOS/ARM deployment is not claimed; Docker Desktop/WSL variants need separate testing.

```bash
git clone --branch portable-v2.82.0-deployment https://github.com/research-centre-rez/cvat.git cvat
cd cvat
cp .env.example .env
chmod 600 .env
# Edit only CVAT_HOST and CVAT_BASE_URL in .env for a normal installation.
./deploy_stinger.sh
./deploy_sam.sh
./deploy_stinger.sh --create-admin
```

Run as an account with Docker access, or consistently use `sudo` for the deployment commands. Docker-group membership is administrator-equivalent. Do not paste passwords into command arguments or Git. The `.env` file is ignored; the example is tracked. Default HTTP port is 8080. Access CVAT through the exact hostname/URL you configured, not another alias.

The first script uses the unchanged upstream Compose and serverless definitions, a small portable-only override, then `docker-compose.cvr.yml`. It starts all 19 required services, creates the seven upstream named volumes and network, and pulls only missing images. Backend, all workers and UI use the accepted official **digest pins**. It waits up to 15 minutes for the 2.82 backend API to respond while official startup/migrations finish. On a fresh installation there is no account/data until you create an administrator and use CVAT.

The SAM script installs **only** the SAM function and creates its Nuclio project if absent. It selects GPU when an NVIDIA driver/runtime is detected, otherwise CPU; use `--gpu` or `--cpu` to choose explicitly. CPU SAM is heavyweight and slower. It downloads the matching Nuclio CLI **1.16.3** into ignored `deployment/.tools/`, verifies the SHA256 published for the official release asset, and does not replace a global CLI. Internet access and adequate disk/RAM/VRAM are required. Function readiness does not prove real GPU inference: finish by testing SAM in a CVAT task. The upstream SAM build still downloads mutable dependencies/code/weights; it is not a reproducible image build.

Only CVAT HTTP is published by the portable proxy configuration. Nuclio's unauthenticated dashboard is loopback-only. Database/Redis are not published to the host. This is a trusted-network installation recipe, **not** a complete internet-facing TLS/firewall/security configuration. Before exposing it publicly, configure a suitable TLS proxy, authentication/access policy and the corresponding CVAT proxy/CSRF settings. Do not copy Stinger's trusted-proxy CIDR to an unrelated network.

## Existing Stinger

Do **not** initialize fresh storage, overwrite `/home/stinger/cvat`, move the cutover settings files, or copy the private Stinger profile to another server.

On Stinger the scripts automatically load the existing root-only `/etc/cvr-cvat/stinger.env.sh`. No re-entry of its generated values is required. The effective model is the captured **unchanged** `docker-compose.stinger.yml` followed by the **same shared** `docker-compose.cvr.yml`. The captured file remains a compatibility layer, not the template for a new server; ordinary changes belong in the shared override. Its original upstream `x-*` fragments do not drive its explicit services.

Before adopting this feature branch on production, run **only**:

```bash
sudo ./deploy_stinger.sh --check
sudo ./deploy_sam.sh --check
```

These are not inference tests. After review and an agreed application window, the familiar application command is:

```bash
sudo ./deploy_stinger.sh
```

On Stinger this applies only server/UI/OPA/workers, using `--no-deps --no-build --pull never`. It does not start/recreate storage, Nuclio, Traefik or monitoring by default. The existing eight external volumes, network, mounts, private Python settings and trusted-header value are preserved. Shared overrides cannot silently replace those storage/network/mount identities or change the accepted application images. No private profile modification is part of publishing this feature.

**The earlier ad-hoc enable-marker files are not used by these replacement entry points. Running the apply command is an actual deployment action, not another check. Do not run it just to install/publish the source changes.**

A separately reviewed Nuclio or proxy configuration change can target exactly its service:

```bash
sudo ./deploy_stinger.sh --apply nuclio
# Or: sudo ./deploy_stinger.sh --apply traefik
```

Storage/monitoring changes need a separate infrastructure procedure. No command uses orphan cleanup, Compose down, force recreation, volume renewal/removal or automatic downgrade.

`sudo ./deploy_sam.sh` leaves the existing verified running SAM processor untouched. A changed source/device needs explicit `--redeploy`; this builds/deploys SAM only and can replace its processor. Existing Stinger uses its installed matching nuctl and captured project/network/Redis settings, not a downloaded replacement CLI. The processor's actual namespace is preserved. If the processor itself is absent, first confirm the namespace and add `CVR_STINGER_SAM_NAMESPACE` to the private profile as part of a reviewed recovery; the helper will not guess it or create a substitute Stinger project. Both CPU/GPU source files declare a 128 MiB request limit; this is not proof of the live processor's current limit.

## Maintenance

For Jara's one-line service change, branch from this feature branch (or the baseline after it is reviewed/merged), edit `docker-compose.cvr.yml`, and target the PR back to the appropriate deployment branch—not the stale `develop`. The same setting is then available on Stinger and portable installations. If a setting is intrinsically machine-specific, put it in the portable/local or Stinger-specific layer instead. Compose merges mappings by key and mounts by container target; ports are otherwise merged, not simply replaced.

`--check` renders/validates configuration without an engine on the CVAT helper. SAM `--check` reads running containers but never invokes nuctl, downloads, repairs or deploys. Re-running portable deployment reuses its labelled volumes/containers; only missing images are pulled. Source changes are not automatically baked into the official images: application-code changes need a separate custom image plan.

CVAT upgrades are deliberate: back up, select/review the new upstream source, update the shared image pins and version checks, reconcile overrides, then migrate in an agreed window. Existing mismatched application images cause refusal rather than an implicit upgrade/downgrade. Infrastructure image tags remain the upstream 2.82 choices; `--pull missing` avoids refreshing already-cached mutable tags, but a later completely fresh install can resolve them differently. For image-identical recovery, retain the verified image archives/digests as well as the source release.

## Recovering a deleted checkout or replacing a server

Git restores source/configuration templates, not tasks, users, annotations, keys or local secrets. Keep the local configuration and database/media/keys backups separately.

A portable installation created by these helpers carries an ownership label. If its checkout disappears but Docker resources remain, clone the same release, restore `.env`, and rerun the scripts. For older unlabelled **verified compatible 2.82** portable containers, `--adopt-existing` is an explicit adoption option; it never removes another deployment or bypasses version/data-mapping checks. If only orphan/restored same-version volumes remain, `--reuse-data` acknowledges that their version and backups were checked. It does not restore archives or verify data contents. Do not use these recovery flags as an upgrade shortcut.

For existing Stinger recovery, restore its private profile, required bind-mounted settings/configuration, exact images and data before selecting the Stinger profile. A full replacement/recovery requires a separately reviewed restore plan; running the fresh profile would create a different empty installation, not recover Stinger.

## Verification status

The included `python3 deployment/test_deployment.py` uses real Docker Compose normalization and synthetic values, plus isolated command mocks for lifecycle/service scope, collisions, data-reuse checks and SAM behavior. It needs the Compose CLI but does not need a running daemon or production data. Check-only commands and these tests do not install a stack.

This feature has **not yet passed a real empty Linux-server CVAT startup plus SAM inference test**. The development Mac's Docker daemon was unavailable. Do not claim universal machine compatibility or production adoption until those runtime checks are completed. No production service was deployed/restarted during development.

## References

- Compose merging: https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/
- CVAT serverless installation: https://docs.cvat.ai/docs/administration/community/advanced/installation_automatic_annotation/
- Pinned serverless definition: `components/serverless/docker-compose.serverless.yml` (Nuclio 1.16.3; the guide's older CLI example is not the selected version).
- Official Nuclio 1.16.3 asset: https://github.com/nuclio/nuclio/releases/download/1.16.3/nuctl-1.16.3-linux-amd64
- SHA256: `519df095e6e6f400093814bd45695242cebb3fa62e3dc96b3ec3929f4313ed9f`.
