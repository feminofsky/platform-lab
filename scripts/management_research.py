"""Preview OpenRiti research requests, or publish review PRs from an operator host."""
import argparse
import base64
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

import environments as env
from storage_review import K, ROOT, github

FILES = (env.NAMESPACES, env.PROJECTS)
DAYS = {'1d': 1, '3d': 3, '7d': 7}


def request(obj):
    if obj.get('kind') != 'WorkflowRun' or obj.get('metadata', {}).get('namespace') != 'default':
        return None
    workflow = obj.get('spec', {}).get('workflow', {})
    if workflow.get('kind') != 'ClusterWorkflow' or workflow.get('name') != 'request-research':
        return None
    if not any(c.get('type') == 'WorkflowSucceeded' and c.get('status') == 'True'
               for c in obj.get('status', {}).get('conditions', [])):
        return None
    p = workflow.get('parameters')
    if not isinstance(p, dict) or set(p) != {'slug', 'duration'}:
        raise ValueError('Unexpected parameters')
    slug, ttl = p['slug'], p['duration']
    if not isinstance(slug, str) or not re.fullmatch('[a-z][a-z0-9-]{1,22}[a-z0-9]', slug):
        raise ValueError('Invalid slug')
    if not isinstance(ttl, str) or ttl not in DAYS:
        raise ValueError('Invalid duration')
    return slug, DAYS[ttl]


def generate(root, slug, days):
    return env.change(root, 'request', 'team-a', slug, cost='research', days=days)


def propose(slug, days):
    branch = 'openriti/research-' + slug
    previous = github('pulls?state=all&head=feminofsky:' + branch + '&base=main')
    if previous:
        return 'Previous proposal ' + previous[0]['html_url']
    base = github('git/ref/heads/main')['object']['sha']
    # Read both inputs at the same immutable revision. Never execute fetched code.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for path in FILES:
            item = github(f'contents/{path}?ref={base}')
            if item['type'] != 'file' or item['encoding'] != 'base64' or 'target' in item:
                raise ValueError('Unexpected manifest source')
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(base64.b64decode(item['content']))
        changes, name, _, expiry = generate(root, slug, days)
    title = f'Request {name} until {expiry}'
    # A single commit makes the namespace and exact AppProject destination atomic.
    tree = github('git/trees', 'POST', base_tree=base, tree=[
        dict(path=str(path), type='blob', mode='100644', content=changes[path]) for path in FILES])
    commit = github('git/commits', 'POST', tree=tree['sha'], parents=[base], message=title)
    github('git/refs', 'POST', ref='refs/heads/' + branch, sha=commit['sha'])
    return github('pulls', 'POST', title=title, base='main', head=branch,
                  body=f'OpenRiti lab request for Team A, cost centre research, expiry {expiry} UTC. '
                       'Confirm requester, capacity, expiry and the single destination grant. '
                       'Retirement is reviewed separately.')['html_url']


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--publish', action='store_true', help='Open public platform PRs through gh')
    cli.add_argument('--watch', action='store_true')
    args = cli.parse_args()
    seen = set()
    while True:
        runs = json.loads(subprocess.check_output([*K, '-n', 'default', 'get',
                          'workflowruns.openchoreo.dev', '-o', 'json']))['items']
        for obj in runs:
            try:
                pair = request(obj)
                if not pair or pair in seen:
                    continue
                if args.publish:
                    print(propose(*pair), flush=True)
                else:
                    _, name, _, expiry = generate(ROOT, *pair)
                    print(f'Would propose {name} until {expiry} UTC', flush=True)
                seen.add(pair)
            except ValueError as exc:
                print('Skipped request:', exc, flush=True)
        if not args.watch:
            break
        time.sleep(60)


if __name__ == '__main__':
    main()
