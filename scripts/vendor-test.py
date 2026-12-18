"""Check the live, Git-managed policies without modifying team applications."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess

from intake import CATALOG, PREFIX, ROOT, catalog, require, run

NS = 'intake-' + secrets.token_hex(6)
K = ['kubectl', '--kubeconfig', ROOT / 'terraform/envs/local-kind/kubeconfig', '--context', 'kind-platform-lab',
     '-n', NS, '--request-timeout=60s']
RULE = 'team-image-sources'
PROOF = 'vendor-evidence'


def submit(*cmd, obj, denial=None, namespace=NS):
    reply = subprocess.run([*K[:-2], namespace, K[-1], *cmd], text=True, capture_output=True, input=json.dumps(obj), timeout=90)
    if denial:
        policy, message = denial
        require(reply.returncode and policy in reply.stderr and message in reply.stderr and 'kyverno' in reply.stderr.lower(),
                f'Expected {policy} denial, got {reply.returncode} {reply.stderr}')
        print('Verified denial by', policy)
    else:
        require(reply.returncode == 0, reply.stderr)


def container(image):
    return dict(name='main', image=image, command=['/usr/bin/sleep', '240'],
                resources=dict(requests=dict(cpu='5m', memory='8Mi'), limits=dict(cpu='100m', memory='32Mi')),
                securityContext=dict(readOnlyRootFilesystem=True, allowPrivilegeEscalation=False,
                                     capabilities={'drop': ['ALL']}))


def pod(image):
    return dict(apiVersion='v1', kind='Pod', metadata=dict(name='approved', labels={'team': 'platform', 'cost-centre': 'lab'}),
                spec=dict(automountServiceAccountToken=False, activeDeadlineSeconds=300, restartPolicy='Never',
                          containers=[container(image)], securityContext=dict(runAsNonRoot=True, runAsUser=65532,
                                                                           seccompProfile={'type':'RuntimeDefault'})))


def missing_evidence(item):
    # A fresh CI-only repository with a valid image signature but no attestations.
    repo = PREFIX + 'negative-' + NS
    ref = repo + '@' + item['target'].split('@')[1]
    run('crane', 'copy', item['target'], repo + ':probe')
    keys = Path(os.environ['RUNNER_TEMP']) / 'lab-cosign'
    run('cosign', 'sign', '--yes', '--key', keys / 'cosign.key', '--signing-config', ROOT / 'scripts/cosign-local.json',
        ref, env=dict(os.environ, COSIGN_PASSWORD=(keys / 'passphrase').read_text().strip()))
    run('cosign', 'verify', '--key', keys / 'cosign.pub', '--insecure-ignore-tlog', ref, capture=True)
    submit('create', '--dry-run=server', '-f', '-', obj=pod(ref), namespace='default',
           denial=(PROOF, 'Vendor images require'))


def exercise(item):
    ref = item['target']
    deny = (RULE, 'Team Pods require')
    create = ['create', '--dry-run=server', '-f', '-']
    submit(*create, obj=pod(item['source']), denial=deny)
    mixed = pod(ref)
    mixed['spec']['initContainers'] = [dict(container(item['source']), name='setup')]
    submit(*create, obj=mixed, denial=deny)
    if os.getenv('GITHUB_ACTIONS') == 'true':
        missing_evidence(item)
    submit('create', '-f', '-', obj=pod(ref))
    run(*K, 'wait', 'pod/approved', '--for=condition=Ready', '--timeout=120s')
    actual = run(*K, 'get', 'pod/approved', '-o', 'jsonpath={.spec.containers[0].image}', capture=True)
    require(actual == ref, 'Unexpected admitted digest')
    print('Approved vendor digest running', actual)
    debug = dict(name='debug', image=item['source'], securityContext=container(ref)['securityContext'])
    submit('patch', 'pod', 'approved', '--subresource=ephemeralcontainers', '--type=merge', '--patch-file=/dev/stdin',
           '--dry-run=server', obj={'spec': {'ephemeralContainers': [debug]}}, denial=deny)


def main():
    for kind, name in [('validatingpolicies', RULE), ('imagevalidatingpolicies', PROOF)]:
        run(*K, 'wait', f'{kind}.policies.kyverno.io/{name}',
            '--for=jsonpath={.status.conditionStatus.ready}=true', '--timeout=150s')
    arch = run(*K, 'get', 'node', 'platform-lab-worker', '-o', 'jsonpath={.status.nodeInfo.architecture}', capture=True)
    entries = catalog(json.loads(CATALOG.read_text()), datetime.now(timezone.utc).date())
    item = next(i for i in entries.values() if i['name'] == 'wolfi-base' and i['arch'] == arch)
    submit('create', '-f', '-', obj={'apiVersion':'v1','kind':'Namespace',
           'metadata': {'name':NS,'labels':{'platform/team': NS, 'pod-security.kubernetes.io/enforce':'restricted'}}})
    try:
        run(*K, 'wait', '--for=create', 'resourcequota/team-quota', '--timeout=120s')
        exercise(item)
    finally:
        run(*K, 'delete', 'namespace', NS, '--wait=false')


if __name__ == '__main__':
    main()
