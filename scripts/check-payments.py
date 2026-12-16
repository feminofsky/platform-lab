"""Exercise the GHCR policy in disposable kind CI, independent of the GitOps rollout."""
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
K = ['kubectl', '--context=kind-platform-lab', '--request-timeout=45s',
     f'--kubeconfig={ROOT}/terraform/envs/local-kind/kubeconfig', '-n', 'team-a']
POLICY = 'payments-image-signatures'
MESSAGE = 'Payments images must be signed by payments-service delivery.yml on main.'
# Immutable fixtures from payments-service release bac23f9. Keep the release in GHCR.
REPO = 'ghcr.io/feminofsky/payments-service'
INDEX = REPO + '@sha256:94ee5f0af95bc9d492a89c54ebeb452d73650d028e4477b32d676c987ccc5615'
# This runnable AMD64 image has a signed CycloneDX SBOM but no image signature.
CHILD = REPO + '@sha256:6750c8fa988f0a3f43cdaa8969e0f572b6aef045186e53d3f8f7577e29b1a6d2'
BUSYBOX = 'busybox@sha256:adfef5f4800c15bc6e1abf1ea2c6545cf9b4584b28d35014f5b9cd9569b17cdb'


def pod(image):
    return {
        'apiVersion': 'v1', 'kind': 'Pod',
        'metadata': {'generateName': 'payments-check-', 'labels': {'team': 'team-a', 'cost-centre': 'lab'}},
        'spec': {
            'automountServiceAccountToken': False, 'restartPolicy': 'Never', 'activeDeadlineSeconds': 240,
            'securityContext': {'runAsNonRoot': True, 'runAsUser': 65532, 'seccompProfile': {'type': 'RuntimeDefault'}},
            'containers': [{
                'name': 'test', 'image': image,
                'readinessProbe': {'httpGet': {'path': '/readyz', 'port': 8080}, 'periodSeconds': 3},
                'securityContext': {'allowPrivilegeEscalation': False, 'readOnlyRootFilesystem': True,
                                    'capabilities': {'drop': ['ALL']}},
                'resources': {'requests': {'cpu': '10m', 'memory': '16Mi'},
                              'limits': {'cpu': '100m', 'memory': '64Mi'}},
            }],
        },
    }


def expect_denied(label, args, body):
    result = subprocess.run([*K, *args, '--dry-run=server'], input=json.dumps(body),
                            text=True, capture_output=True)
    # A timeout, a missing image or an unrelated rejection must not pass this test.
    if (not result.returncode or POLICY not in result.stderr or MESSAGE not in result.stderr
            or 'https://cyclonedx.org/bom' not in result.stderr):
        raise RuntimeError(f'{label}: expected a missing image signature, got {result.returncode} {result.stderr}')
    print(label, 'rejected by', POLICY, 'with only a signed SBOM')


def main():
    resource = 'imagevalidatingpolicies.policies.kyverno.io/' + POLICY
    subprocess.run([*K, 'wait', '--for=jsonpath={.status.conditionStatus.ready}=true',
                    resource, '--timeout=120s'], check=True)
    live = json.loads(subprocess.check_output([*K, 'get', resource, '-o', 'json']))
    if live['spec']['validationActions'] != ['Deny']:
        raise RuntimeError('Expected Deny')
    admitted = json.loads(subprocess.check_output([*K, 'create', '-f', '-', '-o', 'json'],
                                                 input=json.dumps(pod(INDEX)), text=True))
    name = admitted['metadata']['name']
    try:
        if admitted['spec']['containers'][0]['image'] != INDEX:
            raise RuntimeError('Release digest changed at admission')
        subprocess.run([*K, 'wait', '--for=condition=Ready', 'pod/' + name, '--timeout=100s'], check=True)
        print('Signed release Ready:', INDEX)
        expect_denied('container', ['create', '-f', '-'], pod(CHILD))
        mixed = pod(BUSYBOX)
        mixed['spec']['initContainers'] = [{'name': 'init', 'image': CHILD}]
        expect_denied('init container', ['create', '-f', '-'], mixed)
        expect_denied('ephemeral container', ['patch', 'pod', name, '--subresource=ephemeralcontainers',
                      '--type=merge', '--patch-file=/dev/stdin'],
                      {'spec': {'ephemeralContainers': [{'name': 'debug', 'image': CHILD}]}})
    finally:
        subprocess.run([*K, 'delete', 'pod', name, '--wait=false'], check=True)


if __name__ == '__main__':
    main()
