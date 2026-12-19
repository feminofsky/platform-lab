"""Turn successful OpenRiti plans into review-only GitHub proposals from a trusted operator host."""
import argparse
import base64
import json
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
APPROVALS = 'platform/openriti/storage/approved.txt'
REPO = 'feminofsky/platform-lab'
CLAIM = re.compile(r'[a-z][a-z0-9-]{1,28}[a-z0-9]')
K = ['kubectl', '--kubeconfig', str(ROOT / 'terraform/envs/local-management/kubeconfig'),
     '--context', 'kind-platform-management']


def values(claim, size):
    if not isinstance(claim, str) or not CLAIM.fullmatch(claim) or size not in ('1Gi', '2Gi'):
        raise ValueError('Invalid scratch name or size')
    return claim, size


def parse(text):
    entries = {}
    for line in text.splitlines():
        claim, size = line.split(' ')
        values(claim, size)
        if claim in entries:
            raise ValueError('Duplicate claim')
        entries[claim] = size
    if len(entries) > 4 or sum(int(size[0]) for size in entries.values()) > 6:
        raise ValueError('Lab claim count or capacity exceeded')
    if entries.get('payments-scratch') != '1Gi':
        raise ValueError('Missing lab fixture')
    return entries


def requested(obj):
    if obj.get('kind') != 'WorkflowRun' or obj['metadata'].get('namespace') != 'default':
        return None
    wf = obj['spec']['workflow']
    if wf.get('kind') != 'ClusterWorkflow' or wf.get('name') != 'request-scratch':
        return None
    if not any(x['type'] == 'WorkflowSucceeded' and x['status'] == 'True'
               for x in obj.get('status', {}).get('conditions', [])):
        return None
    params = wf['parameters']
    return values(params['claim'], params['size'])


def github(path, method='GET', **body):
    cmd = ['gh', 'api', '--hostname', 'github.com', '-X', method, 'repos/' + REPO + '/' + path]
    if body:
        cmd.extend(['--input', '-'])
    return json.loads(subprocess.check_output(cmd, text=True, input=json.dumps(body) if body else None))


def propose(claim, size):
    values(claim, size)
    base = github('git/ref/heads/main')['object']['sha']
    file = github('contents/' + APPROVALS + '?ref=' + base)
    text = base64.b64decode(file['content']).decode()
    if claim in parse(text):
        return 'Already catalogued. Resizes require operator review.'
    content = text.rstrip('\n') + f'\n{claim} {size}\n'
    parse(content)
    branch = f'openriti/scratch-{claim}-{size}'
    previous = github('pulls?state=all&head=feminofsky:' + branch + '&base=main')
    if previous:
        return 'Previous proposal ' + previous[0]['html_url']
    title = f'Approve lab scratch claim {claim} ({size})'
    github('git/refs', 'POST', ref='refs/heads/' + branch, sha=base)
    github('contents/' + APPROVALS, 'PUT', message=title, branch=branch, sha=file['sha'],
           content=base64.b64encode(content.encode()).decode())
    return github('pulls', 'POST', title=title, base='main', head=branch,
                  body='A lab OpenRiti plan completed. Check ownership and quota before merging. '
                       'Rerun the same request after Argo CD sync to apply.')['html_url']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish', action='store_true', help='Create public PRs in the platform repository')
    parser.add_argument('--watch', action='store_true', help='Poll every 60 seconds')
    args = parser.parse_args()
    seen = set()
    while True:
        entries = json.loads(subprocess.check_output([*K,
            '-n', 'workflows-default', 'get', 'cm', 'storage-module', '-o', 'json']))
        approved = parse(entries['data']['approved.txt'])
        for obj in json.loads(subprocess.check_output([*K, '-n', 'default', 'get', 'workflowruns.openchoreo.dev', '-o', 'json']))['items']:
            pair = requested(obj)
            if not pair or pair in seen or pair[0] in approved:
                continue
            print(propose(*pair) if args.publish else 'Would propose ' + ' '.join(pair), flush=True)
            seen.add(pair)
        if not args.watch:
            break
        time.sleep(60)


if __name__ == '__main__':
    main()
