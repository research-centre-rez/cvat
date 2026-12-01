#!/usr/bin/env python3
"""Read-only checks. Never starts, removes, restores or migrates a resource."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from urllib.parse import urlparse


def need(ok, message):
    if not ok:
        raise SystemExit('STOP: ' + message)


def load(path):
    return json.loads(Path(path).read_text())


def inspect(kind, name):
    result = subprocess.run(['docker', kind, 'inspect', name], capture_output=True, text=True)
    if result.returncode:
        # A daemon error is not proof that a resource is absent.
        error = result.stderr.lower()
        need('no such' in error or 'not found' in error, 'Docker resource inspection failed; no mutation attempted.')
        return None
    return json.loads(result.stdout)[0]


def mounts(service):
    return {m['target']: (m['type'], m.get('source'), m.get('read_only', False))
            for m in service.get('volumes', []) if m['type'] in ('volume', 'bind')}


def model(m, profile, baseline):
    services = m['services']
    backend = services['cvat_server']['image']
    need('@sha256:' in backend and '@sha256:' in services['cvat_ui']['image'], 'Backend/UI must use reviewed digest pins.')
    for name, service in services.items():
        need(not set(service).intersection({'build', 'develop', 'post_start', 'pre_stop'}), 'Build/lifecycle hooks require a separate deployment plan.')
        if name.startswith('cvat_worker_'):
            need(service['image'] == backend, 'All workers must use the same backend image.')
    if profile == 'stinger':
        need(backend == os.environ['CVR_STINGER_APPROVED_BACKEND_IMAGE'], 'Stinger backend image change requires a separately planned upgrade.')
        need(services['cvat_ui']['image'] == os.environ['CVR_STINGER_APPROVED_UI_IMAGE'], 'Stinger UI image change requires a separately planned upgrade.')
        need(set(services) == set(baseline['services']), 'Changing Stinger service inventory needs separate review.')
        for kind in ('volumes', 'networks'):
            need(m.get(kind) == baseline.get(kind), 'Stinger storage/network identities must not change.')
            need(all(v.get('external') is True for v in m.get(kind, {}).values()), 'Stinger must reuse only external storage/network.')
        for name, old in baseline['services'].items():
            new = services[name]
            need(mounts(old) == mounts(new), 'Stinger data/configuration mounts must not change through the shared override.')
            need(old.get('networks') == new.get('networks'), 'Stinger service network attachments must not change.')
    else:
        host = services['traefik']['environment']['CVAT_HOST']
        need(bool(re.fullmatch(r'[A-Za-z0-9_.-]+', host)), 'CVAT_HOST must be a hostname or IPv4 address without scheme, port or path.')
        url = urlparse(services['cvat_server']['environment']['CVAT_BASE_URL'])
        need(url.scheme in ('http', 'https') and bool(url.hostname) and not url.username and not url.password, 'CVAT_BASE_URL must be an absolute HTTP(S) URL, without credentials.')
        need(url.hostname == host, 'CVAT_HOST must match the hostname in CVAT_BASE_URL.')
        need(not any(v.get('external') for v in m.get('volumes', {}).values()), 'Portable mode creates/owns its named volumes; do not point it at Stinger external volumes.')


def resources(m, profile, adopt, reuse):
    existing = {}
    for name, service in m['services'].items():
        container = inspect('container', service.get('container_name', name))
        if not container:
            continue
        labels = container['Config'].get('Labels') or {}
        need(labels.get('com.docker.compose.project') == 'cvat' and labels.get('com.docker.compose.service') == name,
             'A CVAT container name belongs to another deployment; nothing was adopted or removed.')
        if profile == 'portable':
            need(labels.get('org.cvr.cvat.profile') == 'portable' or adopt == 'yes',
                 'Existing unlabelled CVAT containers found. Use the correct existing profile, or --adopt-existing only for a verified compatible portable installation.')
        if name == 'cvat_server' or name == 'cvat_ui' or name.startswith('cvat_worker_'):
            expected = inspect('image', service['image'])
            need(expected is not None and container['Image'] == expected['Id'],
                 'Existing application image differs. This command is not an automatic CVAT upgrade/downgrade; plan the version change and backup separately.')
        actual = {v['Destination']: v for v in container.get('Mounts', [])}
        for mount in service.get('volumes', []):
            if mount['type'] != 'volume':
                continue
            definition = m['volumes'][mount['source']]
            expected_name = definition['name']
            need(mount['target'] in actual and actual[mount['target']].get('Name') == expected_name,
                 'Existing persistent volume mapping differs; refusing to attach different data.')
        existing[name] = container
    found_volumes = []
    for key, definition in m.get('volumes', {}).items():
        volume = inspect('volume', definition['name'])
        if profile == 'stinger':
            need(volume is not None, 'A required Stinger external volume is missing.')
        elif volume:
            labels = volume.get('Labels') or {}
            need(labels.get('com.docker.compose.project') == 'cvat' and labels.get('com.docker.compose.volume') == key,
                 'An existing volume is not owned by this Compose project; no automatic adoption.')
            found_volumes.append(key)
    if profile == 'portable' and found_volumes and 'cvat_db' not in existing:
        need(reuse == 'yes', 'Persistent data exists without its database container. For a VERIFIED same-version restore/recovery, use --reuse-data; otherwise plan the restore/upgrade first.')
    for key, definition in m.get('networks', {}).items():
        network = inspect('network', definition['name'])
        if profile == 'stinger':
            need(network is not None, 'The required Stinger external network is missing.')
        elif network:
            labels = network.get('Labels') or {}
            need(labels.get('com.docker.compose.project') == 'cvat' and labels.get('com.docker.compose.network') == key,
                 'The target network belongs to another deployment; nothing was changed.')


def main():
    action = sys.argv[1]
    if action == 'profile':
        folder = Path(sys.argv[2])
        for path, mode in ((folder, 0o700), (folder / 'stinger.env.sh', 0o600)):
            need(not path.is_symlink(), 'Stinger private configuration must not be a symlink.')
            s = path.stat()
            need(s.st_uid == 0 and stat.S_IMODE(s.st_mode) == mode, 'Stinger private profile ownership/permissions differ.')
        need((folder / 'stinger.env.sh').is_file(), 'Stinger profile is not a regular file.')
    elif action == 'model':
        m = load(sys.argv[2])
        model(m, sys.argv[3], load(sys.argv[4]) if sys.argv[3] == 'stinger' else None)
    elif action == 'resources':
        resources(load(sys.argv[2]), *sys.argv[3:6])
    elif action == 'service':
        need(sys.argv[3] in load(sys.argv[2])['services'], 'Unknown service name.')
    elif action == 'sam-network':
        # Select the one actual network shared by server, Nuclio and function Redis.
        names = sys.argv[2:5]
        containers = [inspect('container', name) for name in names]
        need(all(containers), 'Run deploy_stinger.sh first; CVAT/Nuclio/Redis are not present.')
        for c in containers:
            labels = c['Config'].get('Labels') or {}
            need(labels.get('com.docker.compose.project') == 'cvat', 'SAM dependencies belong to another Docker project.')
            need(c['State']['Running'], 'A required CVAT/Nuclio/Redis container is not running.')
        networks = set(containers[0]['NetworkSettings']['Networks'])
        for c in containers[1:]:
            networks.intersection_update(c['NetworkSettings']['Networks'])
        need(len(networks) == 1, 'The SAM network is ambiguous or missing; no deployment attempted.')
        print(next(iter(networks)))
    else:
        need(False, 'Unknown verification action.')


if __name__ == '__main__':
    main()
