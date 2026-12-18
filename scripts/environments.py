"""Preview or propose time-limited lab namespaces. Never contact a cluster."""
import argparse
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
import re
import subprocess
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
NAMESPACES = Path('gitops/apps/team-namespaces.yaml')
PROJECTS = Path('gitops/apps/catalog-projects.yaml')
CATALOG = 'https://github.com/feminofsky/platform-lab-gitops.git'
FIXED = {'team-a': 'a', 'team-b': 'b', 'team-a-research': 'a', 'platform-tools': 'platform'}
TEAMS = ('team-a', 'team-b')
EXPIRY = 'platform-lab.dev/expires-on'
SERVER = 'https://kubernetes.default.svc'


def today():
    return datetime.now(timezone.utc).date()


def validate_label(value):
    if not isinstance(value, str) or not re.fullmatch('[a-z][a-z0-9-]{0,22}[a-z0-9]|[a-z]', value):
        raise ValueError('Use 1-24 lowercase letters, digits or hyphens. Start with a letter and end alphanumeric.')


def manifest(team, slug, cost, expires):
    validate_label(slug)
    validate_label(cost)
    if team not in TEAMS:
        raise ValueError('Unknown team')
    return {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {
        'name': f'{team}-env-{slug}',
        'labels': {'platform/team': team[-1], 'team': team, 'cost-centre': cost,
                   'platform-lab.dev/managed': 'self-service'},
        'annotations': {'argocd.argoproj.io/sync-wave': '1',
                        'argocd.argoproj.io/sync-options': 'Prune=confirm,Delete=confirm',
                        EXPIRY: expires.isoformat()}}}


def inventory(text):
    managed, fixed = {}, {}
    for obj in yaml.safe_load_all(text):
        meta = obj['metadata']
        name, labels = meta['name'], meta['labels']
        if name in managed or name in fixed or obj['kind'] != 'Namespace':
            raise ValueError(f'Duplicate or unexpected object {name}')
        if name in FIXED:
            fixed[name] = labels['platform/team']
            continue
        team, slug = name.split('-env-', 1)
        expiry = date.fromisoformat(meta['annotations'][EXPIRY])
        if obj != manifest(team, slug, labels['cost-centre'], expiry):
            raise ValueError(f'Unexpected metadata or owner for {name}')
        managed[name] = (team, labels['cost-centre'], expiry)
    if fixed != FIXED:
        raise ValueError('Permanent namespace set or ownership changed')
    return managed


def catalog_paths():
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(['git', 'clone', '--no-checkout', '--depth=1', '--branch=main', CATALOG, tmp], check=True)
        return subprocess.check_output(['git', '-C', tmp, 'ls-tree', '-r', '-z', '--name-only',
                                        'HEAD', '--', 'teams'], text=True).split('\0')


def validate_change(before, after, now, paths=catalog_paths):
    removed = before.keys() - after.keys()
    for name, item in after.items():
        if before.get(name) == item:
            continue
        if not now < item[2] <= now + timedelta(days=30):
            raise ValueError('Expiry must be 1-30 days from today (UTC)')
        if name in before and (before[name][:2] != item[:2] or before[name][2] >= item[2]):
            raise ValueError('Renewals must extend expiry without changing owner or cost centre')
    if removed:
        files = paths()
        for name in removed:
            if before[name][2] > now:
                raise ValueError('Only expired environments can be retired')
            prefix = f'teams/{before[name][0]}/{name}/'
            if any(path.startswith(prefix) for path in files):
                raise ValueError(f'Remove workloads under {prefix} in a catalog PR first')


def validate_render(objects, managed):
    expected = {(f'team-{v}-services' if v != 'platform' else 'platform-services', k)
                for k, v in FIXED.items()}
    expected.update((team + '-services', name) for name, (team, _, _) in managed.items())
    seen = []
    for obj in objects:
        project = obj['metadata']['name']
        if obj['kind'] != 'AppProject' or project not in {p for p, _ in expected}:
            continue
        for dest in obj['spec']['destinations']:
            if dest != {'server': SERVER, 'namespace': dest['namespace']}:
                raise ValueError('Only exact in-cluster grants are allowed')
            seen.append((project, dest['namespace']))
    if len(seen) != len(expected) or set(seen) != expected:
        raise ValueError('Namespace ownership and AppProject grants differ')
    namespaces = [o for o in objects if o['kind'] == 'Namespace' and
                  o['metadata']['name'] not in (*FIXED, 'hello', 'kyverno', 'observability')]
    if len(namespaces) != len(managed):
        raise ValueError('Unexpected rendered namespace count')
    for obj in namespaces:
        name = obj['metadata']['name']
        team, cost, expiry = managed[name]
        if obj != manifest(team, name.split('-env-', 1)[1], cost, expiry):
            raise ValueError(f'Rendered namespace changed for {name}')


def check_pr(objects):
    current = inventory((ROOT / NAMESPACES).read_text())
    validate_render(objects, current)
    if os.getenv('GITHUB_EVENT_NAME') == 'pull_request':
        old = subprocess.check_output(['git', 'show', f'HEAD^1:{NAMESPACES}'], cwd=ROOT, text=True)
        validate_change(inventory(old), current, today())


def change(root, action, team, slug, *, cost=None, days=7, now=None, paths=catalog_paths):
    now = now or today()
    validate_label(slug)
    if team not in TEAMS or action not in ('request', 'renew', 'retire'):
        raise ValueError('Unknown action or team')
    name = f'{team}-env-{slug}'
    raw = (root / NAMESPACES).read_text()
    before = inventory(raw)
    if action == 'request':
        if name in before:
            raise ValueError(f'{name} already exists')
        validate_label(cost)
    else:
        if name not in before:
            raise ValueError(f'Unknown managed namespace {name}')
        cost = before[name][1]
    expiry = now + timedelta(days=days)
    docs = [doc for doc in raw.split('---\n') if yaml.safe_load(doc)['metadata']['name'] != name]
    if action != 'retire':
        docs.append(yaml.safe_dump(manifest(team, slug, cost, expiry), sort_keys=False))
    updated = '---\n'.join(docs)
    after = inventory(updated)
    validate_change(before, after, now, paths)

    projects = (root / PROJECTS).read_text().split('---\n')
    for i, doc in enumerate(projects):
        if yaml.safe_load(doc)['metadata']['name'] != team + '-services':
            continue
        grant = f'    - server: {SERVER}\n      namespace: {name}\n'
        marker = '  clusterResourceWhitelist: []\n'
        if action == 'request':
            projects[i] = doc.replace(marker, grant + marker)
        elif action == 'retire':
            projects[i] = doc.replace(grant, '')
    results = {NAMESPACES: updated, PROJECTS: '---\n'.join(projects)}
    objects = list(yaml.safe_load_all(updated)) + list(yaml.safe_load_all(results[PROJECTS]))
    validate_render(objects, after)
    return results, name, cost, after[name][2] if name in after else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['request', 'renew', 'retire', 'report'])
    parser.add_argument('--team', choices=TEAMS)
    parser.add_argument('--slug')
    parser.add_argument('--cost-centre')
    parser.add_argument('--days', type=int, choices=range(1, 31), default=7)
    parser.add_argument('--write', action='store_true', help='Write local manifests for a review branch')
    args = parser.parse_args()
    if args.action == 'report':
        expired = []
        for name, (team, cost, expiry) in sorted(inventory((ROOT / NAMESPACES).read_text()).items()):
            if today() >= expiry:
                expired.append(name)
            print(name, team, cost, expiry, 'EXPIRED' if name in expired else 'active')
        if expired:
            raise SystemExit('Renew or review for retirement: ' + ', '.join(expired))
        print('No expired environments')
        return
    results, name, cost, expiry = change(ROOT, args.action, args.team, args.slug,
                                         cost=args.cost_centre, days=args.days)
    print(f'{args.action} {name} | {args.team}-services | {cost} | expires {expiry or "retired"}')
    if expiry:
        print(f'{args.team}-devs: view | default deny + DNS | 2 CPU / 4Gi requests | 10 pods')
    else:
        print('Review live workloads and volumes before approving namespace pruning in Argo CD.')
    if args.write:
        for path, content in results.items():
            (ROOT / path).write_text(content)
    else:
        print('Preview only. No files changed.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f'Environment request failed: {error}')
