"""Preview successful catalog plans, or propose immutable Git approval additions."""
import argparse
import base64
from collections import Counter
import json
import re
import subprocess
import time

from storage_review import K, ROOT, github

CATALOG = 'platform/openriti/infrastructure/'
APPROVALS = CATALOG + 'approved.txt'
PROFILE_FILE = CATALOG + 'profiles.json'
PROFILES = json.loads((ROOT / PROFILE_FILE).read_text())
FIXTURES = {'lab-compute': 'compute-small', 'lab-network': 'network-isolated',
            'lab-bucket': 'object-storage-standard'}


def values(name, profile, profiles=PROFILES):
    if not isinstance(name, str) or not re.fullmatch('[a-z][a-z0-9-]{1,22}[a-z0-9]', name):
        raise ValueError('Invalid request identifier')
    if not isinstance(profile, str) or profile not in profiles:
        raise ValueError('Invalid profile')
    return name, profile


def parse(data, profiles=PROFILES):
    entries = {}
    for line in data.splitlines():
        fields = line.split(' ')
        if len(fields) != 2:
            raise ValueError('Malformed approval')
        name, profile = values(*fields, profiles=profiles)
        if name in entries:
            raise ValueError('Duplicate approval')
        entries[name] = profile
    modes = Counter(profiles[p][0] for p in entries.values())
    if len(entries) > 8 or modes['lab-compute'] > 2 or modes['lab-network'] > 3:
        raise ValueError('Lab approval budget exceeded')
    if not FIXTURES.items() <= entries.items():
        raise ValueError('Required lab fixtures missing')
    return entries


def request(obj):
    if obj.get('kind') != 'WorkflowRun' or obj.get('metadata', {}).get('namespace') != 'infrastructure':
        return None
    wf = obj.get('spec', {}).get('workflow', {})
    if wf.get('kind') != 'ClusterWorkflow' or wf.get('name') != 'request-infrastructure':
        return None
    if not any(c.get('type') == 'WorkflowSucceeded' and c.get('status') == 'True'
               for c in obj.get('status', {}).get('conditions', [])):
        return None
    params = wf.get('parameters')
    if not isinstance(params, dict) or set(params) != {'request_id', 'profile'}:
        raise ValueError('Unexpected request fields')
    return values(params['request_id'], params['profile'])


def propose(name, profile):
    values(name, profile)
    base = github('git/ref/heads/main')['object']['sha']
    # Both policy inputs are pinned to the same immutable revision.
    def content(path):
        result = github(f'contents/{path}?ref={base}')
        if result.get('type') != 'file' or result.get('encoding') != 'base64':
            raise ValueError('Unexpected Git catalog source')
        return result, base64.b64decode(result['content']).decode()
    _, raw_profiles = content(PROFILE_FILE)
    profiles = json.loads(raw_profiles)
    if profiles != PROFILES:
        raise ValueError('Local catalog is out of date; update from main')
    file, old = content(APPROVALS)
    entries = parse(old, profiles)
    if name in entries:
        return 'Already catalogued; changes require separate operator review.'
    new = old.rstrip('\n') + f'\n{name} {profile}\n'
    parse(new, profiles)
    branch = 'openriti/infra-' + name
    previous = github('pulls?state=all&head=feminofsky:' + branch + '&base=main')
    if previous:
        return 'Previous proposal ' + previous[0]['html_url']
    title = f'Approve lab infrastructure {name} ({profile})'
    github('git/refs', 'POST', ref='refs/heads/' + branch, sha=base)
    github('contents/' + APPROVALS, 'PUT', message=title, branch=branch, sha=file['sha'],
           content=base64.b64encode(new.encode()).decode())
    mode, cpu, memory = profiles[profile]
    return github('pulls', 'POST', title=title, base='main', head=branch,
                  body=f'Synthetic Team A research request. Mode: {mode}; CPU {cpu}; memory {memory}. '
                       'OCI price is unpriced and no cloud resource will be provisioned. '
                       'Verify ownership, capacity and plan before merging; rerun after Argo sync.')['html_url']


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--publish', action='store_true', help='Create public review PRs; requires operator approval')
    cli.add_argument('--watch', action='store_true')
    args = cli.parse_args()
    seen = set()
    while True:
        cm = json.loads(subprocess.check_output([*K, '-n', 'workflows-infrastructure', 'get',
                         'cm/infrastructure-module', '-o', 'json']))
        if json.loads(cm['data']['profiles.json']) != PROFILES:
            raise SystemExit('Local catalog differs from the running catalog')
        approved = parse(cm['data']['approved.txt'])
        runs = json.loads(subprocess.check_output([*K, '-n', 'infrastructure', 'get',
                            'workflowruns.openchoreo.dev', '-o', 'json']))['items']
        for obj in runs:
            try:
                pair = request(obj)
                if not pair or pair in seen or pair[0] in approved:
                    continue
                name, profile = pair
                parse(cm['data']['approved.txt'].rstrip('\n') + f'\n{name} {profile}\n')
                print(propose(*pair) if args.publish else f'Would propose {name} {profile}', flush=True)
                seen.add(pair)
            except ValueError as exc:
                print('Skipped request:', exc, flush=True)
        if not args.watch:
            break
        time.sleep(60)


if __name__ == '__main__':
    main()
