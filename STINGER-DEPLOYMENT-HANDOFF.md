# Stinger CVAT 2.82 deployment baseline

Repository: https://github.com/research-centre-rez/cvat
Baseline branch: `stinger-v2.82.0-baseline`, based on upstream CVAT 2.82.0
commit `02bd74fde78e00f770b7dfc3c33761ad9ab00095`.

Use `docker-compose.stinger.yml` for this installation's service configuration.
The initial export was derived from the saved deployment and validated by resolving
both files with Docker Compose and comparing their complete models. The final
handoff additionally preserves the colleague's live Traefik setting described below.
Ordinary settings,
image pins, container mount targets and service names remain readable. Private
values use meaningful CVR_STINGER_* variables loaded from `/etc/cvr-cvat/stinger.env.sh`.
Never commit or distribute that root-only profile, runtime settings snapshots or
resolved configuration. The original upstream docker-compose.yml remains source
reference; it is not the Stinger deployment recipe.

Edit the explicit entries under `services:`. The retained `x-*` extension blocks
are comparison/reference fragments; this normalized file has no anchors applying
them to services, so editing those fragments alone does not change a service.

Once baseline review and explicit deployment enablement are completed, the familiar
workflow on this already-configured Stinger server is:

```
git clone --branch stinger-v2.82.0-baseline https://github.com/research-centre-rez/cvat.git cvat-stinger
cd cvat-stinger
sudo ./deploy_stinger.sh
sudo ./deploy_sam.sh
```

There is no build of my-cvat: the application uses the accepted official image pins.
Stinger's existing private configuration is reused for each checkout; do not re-enter
or publish its values. This profile is not a clean-server installer or bare-metal
recovery procedure. On a replacement server restore/configure the private profile,
settings files, images and data first.

During preparation, deployment is DISABLED. `sudo ./deploy_stinger.sh --check`
checks syntax without starting anything. The application helper will later apply only
the explicit application service list, without dependencies, builds, pulls, force
recreation, volume renewal/removal or orphan cleanup. Other services are excluded.
A Nuclio configuration change requires an explicit service selection and separate
enablement; it is not part of the default application operation. No deployment,
SAM function, Git commit or push occurred during baseline preparation.

The SAM helper leaves a detected already-running SAM processor untouched, rather
than rebuilding CVAT or every function. `sudo ./deploy_sam.sh --check` checks only
processor presence, NOT inference/GPU compatibility. A separately approved
`sudo ./deploy_sam.sh --redeploy` deploys only SAM, using captured network and Redis
settings. It can download dependencies/weights and change the processor; it is not
an automatic rollback or image-identical restore. Project/namespace, dashboard
access, GPU and SAM functional checks remain part of that separate review.

The accepted staged SAM maxRequestBodySize scalar was transplanted into the
upstream function-gpu.yaml. This records source intent, not proof of the active
processor's effective limit. Existing CVR runtime settings remain mounted at their
current production paths; root-only backup copies were preserved under /etc/cvr-cvat.
No private module contents were copied to Git.

The preserved SAM source limit is 134217728 bytes (128 MiB); its inherited `32MB`
inline comment is outdated. No SAM deployment was performed to apply this value.

On 1 December 2026, the operator confirmed full resolved configuration equality,
successful private runtime-settings capture, a valid `deploy_stinger.sh --check`,
and a running existing processor with `deploy_sam.sh --check`. Production was
unchanged. These checks do not certify inference or absence of live-container drift.

The operator also confirmed the colleague's uncommitted
`TRAEFIK_ENTRYPOINTS_WEB_FORWARDEDHEADERS_TRUSTEDIPS` setting in the old Compose
file and the running Traefik container environment. It was absent from the saved
deployment manifest. The final source includes that setting through a new private
profile variable captured from the existing container. This preserves declared
runtime configuration; it is not a new proxy trust/security certification.
Traefik has not been restarted and is excluded from the application helper's scope.

For Jara's change, branch from `stinger-v2.82.0-baseline`, edit
`docker-compose.stinger.yml`, and target the pull request to this baseline branch
in the CVR fork, not the stale `develop` branch. The baseline deliberately uses
the accepted upstream source and official application images, not the old custom
my-cvat build. Application-code changes require a separate image-build plan;
they are not applied just by running these configuration helpers.

Before enabling any deployment, review the exact proposed change, reconcile the
affected live services (and function project/namespace if SAM is affected), and
test with isolated values/storage. Publishing this baseline does not enable or
run a production deployment and does not merge it into the fork's old default branch.
Do not run test containers with this production profile or production volumes.
Prepare Jara's change on a feature branch and review/merge it before manual application.
