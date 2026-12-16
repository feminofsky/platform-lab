"""Exercise image admission in the current Git mode on the local kind lab."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
NS = 'signature-' + uuid.uuid4().hex[:10]
POLICY = 'local-image-signatures'
MESSAGE = 'Images from localhost:5001 require a valid platform-lab Cosign signature.'
K = ['kubectl', '--context=kind-platform-lab',
     f'--kubeconfig={ROOT}/terraform/envs/local-kind/kubeconfig', '--request-timeout=40s']


def kubectl(*args):
    return subprocess.check_output([*K, *args], text=True)


def deploy(name, image, deny=False):
    spec = subprocess.check_output(['helm', 'template', name, str(ROOT / 'apps/registry-smoke/chart'),
                                    '--set-string', 'image=' + image], text=True)
    # Keep the Pod running while Kyverno finishes its admission report.
    pod = json.loads(subprocess.check_output([*K, '-n', NS, 'create', '--dry-run=client', '-f', '-', '-o', 'json'],
                                             input=spec, text=True))
    container = pod['spec']['containers'][0]
    container['command'] = ['/bin/sleep', '300']
    pod['spec']['activeDeadlineSeconds'] = 360
    result = subprocess.run([*K, '-n', NS, 'create', '-f', '-', '-o', 'json'],
                            input=json.dumps(pod), text=True, capture_output=True)
    if deny:
        if (not result.returncode or POLICY not in result.stderr or MESSAGE not in result.stderr
                or 'kyverno' not in result.stderr.lower()):
            raise RuntimeError(f'Expected a signature rejection for {image}, got {result.returncode} {result.stderr}')
        print('Unsigned image rejected:', result.stderr.strip())
        return
    if result.returncode:
        raise RuntimeError(result.stderr)
    admitted = json.loads(result.stdout)
    actual = admitted['spec']['containers'][0]['image']
    if actual != image:
        raise RuntimeError(f'Expected {image}, got {actual}')
    try:
        kubectl('-n', NS, 'wait', '--for=condition=Ready', 'pod/' + name, '--timeout=100s')
    except subprocess.CalledProcessError:
        print(kubectl('-n', NS, 'describe', 'pod', name))
        raise
    print(f'{name} Ready using {actual}')
    return admitted['metadata']['uid']


def audit(signed, unsigned):
    expected = {signed: 'pass', unsigned: 'fail'}
    deadline = time.monotonic() + 150
    while True:
        seen = {}
        reports = json.loads(kubectl('-n', NS, 'get', 'policyreports.wgpolicyk8s.io', '-o', 'json'))
        for report in reports['items']:
            uid = report.get('scope', {}).get('uid') or report['metadata']['name']
            for row in report.get('results', []):
                if uid in expected and row['policy'] == POLICY and row['source'] == 'KyvernoImageValidatingPolicy':
                    seen[uid] = row['result'], row.get('message', '')
        if all(uid in seen for uid in expected):
            for uid, want in expected.items():
                print('PolicyReport', 'signed' if uid == signed else 'unsigned', uid, *seen[uid])
                if seen[uid][0] != want or (want == 'fail' and MESSAGE not in seen[uid][1]):
                    raise RuntimeError(f'Expected {want} for {uid}, got {seen[uid]}')
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(f'Expected {expected}, observed {seen}')
        time.sleep(3)


def main(signed, unsigned):
    policy = json.loads(kubectl('get', 'imagevalidatingpolicies.policies.kyverno.io', POLICY, '-o', 'json'))
    mode, = policy['spec']['validationActions']
    record = os.environ.get('RECORD_IMAGE_AUDIT') == 'true'
    path = 'policies/kyverno/local-image-signatures.yaml'
    if record:
        base = os.environ['HELLO_PREVIEW_SHA']
        source = subprocess.check_output(['git', 'show', f'{base}:{path}'], cwd=ROOT, text=True)
        if mode != 'Audit':
            raise RuntimeError('Expected the base policy to be in Audit')
    else:
        source = (ROOT / path).read_text()
    if mode not in ('Audit', 'Deny') or f'validationActions: [{mode}]' not in source:
        raise RuntimeError(f'Unexpected live validation action {mode}')
    print(POLICY, mode, 'signed', signed, 'unsigned', unsigned)
    kubectl('create', 'namespace', NS)
    try:
        good = deploy('signed', signed)
        bad = deploy('unsigned', unsigned, deny=mode == 'Deny')
        if mode == 'Audit':
            audit(good, bad)
            if record:
                (Path(os.environ['RUNNER_TEMP']) / 'audited-images').write_text(f'{signed} {unsigned}\n')
    finally:
        kubectl('delete', 'namespace', NS, '--wait=false')


if __name__ == '__main__':
    main(*sys.argv[1:])
