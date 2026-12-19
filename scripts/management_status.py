"""Read a fixed service and publish only a bounded summary to its OpenRiti description."""
import argparse
from datetime import datetime, timezone
import json
import re
import subprocess
import time
from urllib.request import Request, urlopen

from storage_review import K, ROOT

WORKLOAD = ['kubectl', '--kubeconfig', str(ROOT / 'terraform/envs/local-kind/kubeconfig'),
            '--context', 'kind-platform-lab', '--request-timeout=8s']
RUNS = ('https://api.github.com/repos/feminofsky/payments-service/actions/workflows/'
        'delivery.yml/runs?branch=main&per_page=1')
COMPONENT = 'components.openchoreo.dev/payments-service'
DESCRIPTION = 'openchoreo.dev/description'


def build():
    with urlopen(Request(RUNS, headers={'User-Agent': 'platform-lab'}), timeout=8) as response:
        run = json.load(response)['workflow_runs'][0]
    result = run['conclusion'] or run['status']
    if (run['head_branch'] != 'main' or not re.fullmatch('[a-f0-9]{40}', run['head_sha'])
            or not re.fullmatch('[a-z_]{1,24}', result) or type(run['id']) is not int):
        raise ValueError('Unexpected build')
    return f"{result} {run['head_sha'][:10]} (run {run['id']})"


def read(namespace, resource):
    return json.loads(subprocess.check_output([*WORKLOAD, '-n', namespace, 'get', resource,
                                               '-o', 'json'], stderr=subprocess.DEVNULL))


def argo():
    app = read('argocd', 'applications.argoproj.io/team-a-payments')
    status = app['status']
    sync, health = status['sync']['status'], status['health']['status']
    rev = status['sync']['revision']
    if (app['spec']['project'] != 'team-a-services' or app['spec']['destination']['namespace'] != 'team-a'
            or sync not in ('Synced', 'OutOfSync', 'Unknown')
            or health not in ('Healthy', 'Progressing', 'Degraded', 'Suspended', 'Missing', 'Unknown')
            or not re.fullmatch('[a-f0-9]{40}', rev)):
        raise ValueError('Unexpected Argo application')
    return f'{sync} {health} GitOps {rev[:10]}'


def deployment():
    deploy = read('team-a', 'deployment.apps/payments-http')
    spec = deploy['spec']
    image, = [c['image'] for c in spec['template']['spec']['containers'] if c['name'] == 'http']
    match = re.fullmatch(r'ghcr\.io/feminofsky/payments-service@sha256:([0-9a-f]{64})', image)
    ready, desired = deploy.get('status', {}).get('readyReplicas', 0), spec['replicas']
    if not match or type(ready) is not int or type(desired) is not int:
        raise ValueError('Unexpected deployment')
    return f'{ready}/{desired} ready, target sha256:{match[1][:12]}'


def summary():
    fields = [datetime.now(timezone.utc).strftime('Team A snapshot %Y-%m-%d %H:%M UTC')]
    for label, reader in [('Delivery', build), ('Argo CD', argo), ('Payments', deployment)]:
        try:
            value = reader()
        except (OSError, subprocess.CalledProcessError, KeyError, IndexError, TypeError, ValueError):
            value = 'unavailable'
        fields.append(f'{label} {value}')
    return ' | '.join(fields)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--publish', action='store_true', help='Update the management catalog description')
    cli.add_argument('--watch', action='store_true')
    cli.add_argument('--observability', action='store_true', help='Include Team A quota telemetry')
    cli.add_argument('--require-observability', action='store_true', help='Fail if Team A quota telemetry is missing')
    cli.add_argument('--require-workload', action='store_true', help='Fail when either cluster read fails')
    args = cli.parse_args()
    while True:
        line = summary()
        if args.observability or args.require_observability:
            # Import here to avoid a circular import at module load time.
            from management_observe import report, quota, UNAVAILABLE
            capacity = report(quota)
            line += ' | Capacity ' + capacity
            if args.require_observability and capacity == UNAVAILABLE:
                raise SystemExit('Team A quota telemetry unavailable')
        print(line, flush=True)
        if args.require_workload and ('Argo CD unavailable' in line or 'Payments unavailable' in line):
            raise SystemExit('Payments workload unavailable')
        if args.publish:
            subprocess.run([*K, '-n', 'default', 'annotate', COMPONENT, '--overwrite',
                            DESCRIPTION + '=' + line], check=True)
        if not args.watch:
            break
        time.sleep(120)


if __name__ == '__main__':
    main()
