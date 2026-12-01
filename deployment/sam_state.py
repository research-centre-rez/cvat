#!/usr/bin/env python3
"""Parse Nuclio local JSON output without treating an inventory error as absence."""
import hashlib
import json
from pathlib import Path
import sys


def need(ok, message):
    if not ok:
        raise SystemExit('STOP: ' + message)


def items(path):
    text = Path(path).read_text().strip()
    if text in ('', 'No projects found', 'No functions found'):
        return []  # Nuclio 1.16.3 emits these even with --output json.
    value = json.loads(text)
    if isinstance(value, list):
        return value
    need(isinstance(value, dict), 'Unexpected Nuclio inventory shape.')
    if 'metadata' in value:
        return [value]
    need(all(isinstance(v, dict) and 'metadata' in v for v in value.values()), 'Unexpected Nuclio inventory object.')
    return list(value.values())


def find(values, name):
    selected = [v for v in values if v.get('metadata', {}).get('name') == name]
    need(len(selected) <= 1, 'Multiple Nuclio resources have the same identity.')
    return selected[0] if selected else None


def main():
    action, path = sys.argv[1:3]
    if action == 'checksum':
        digest = hashlib.sha256()
        with open(path, 'rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(chunk)
        need(digest.hexdigest() == sys.argv[3], 'Pinned Nuclio CLI checksum mismatch; nothing executed.')
    elif action == 'containers':
        values = json.loads(Path(path).read_text())
        need(len(values) == 1, 'SAM processor identity is ambiguous.')
        c = values[0]
        labels = c['Config'].get('Labels') or {}
        need(labels.get('nuclio.io/project-name') == sys.argv[3], 'SAM processor belongs to another Nuclio project.')
        need(sys.argv[4] in c['NetworkSettings']['Networks'], 'SAM processor is not attached to the accepted CVAT network.')
        need(labels.get('nuclio.io/platform') == 'local', 'SAM processor is not a verified local Nuclio function.')
        namespace = labels.get('nuclio.io/namespace')
        need(bool(namespace), 'SAM namespace is missing; do not guess it for an existing processor.')
        state = 'running' if c['State']['Running'] else 'stopped'
        if c['State'].get('Health', {}).get('Status') in ('unhealthy', 'starting'):
            state = 'unhealthy'
        host = c.get('HostConfig') or {}
        env = c['Config'].get('Env') or []
        gpu = bool(host.get('DeviceRequests')) or host.get('Runtime') == 'nvidia' or 'NVIDIA_VISIBLE_DEVICES=all' in env
        print(state + ' ' + namespace + (' gpu' if gpu else ' cpu'))
    elif action in ('functions', 'ready'):
        value = find(items(path), sys.argv[3])
        if value:
            project = (value['metadata'].get('labels') or {}).get('nuclio.io/project-name')
            need(project == sys.argv[4], 'Registered SAM belongs to another Nuclio project.')
        if action == 'ready':
            need(value is not None and value.get('status', {}).get('state') == 'ready', 'SAM does not report ready; inference is not accepted.')
        else:
            print('present' if value else 'absent')
    elif action == 'projects':
        print('present' if find(items(path), sys.argv[3]) else 'absent')
    else:
        need(False, 'Unknown SAM verification action.')


if __name__ == '__main__':
    main()
