"""Bounded kind-only security observations. The watcher never mutates workloads."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
K = ['kubectl', '--kubeconfig', str(ROOT / 'terraform/envs/local-kind/kubeconfig'), '--context', 'kind-platform-lab']
DRILL = 'runtime-drill'
SCOPES = ('team-a', 'team-b', 'team-a-research', 'platform-tools', 'hello', DRILL)
AUDIT = '/var/log/lab-audit/events.log'
IMAGE = 'library/bash:5.3@sha256:86e6fc84d9b6aee1501da6eeaf3b5c89b7c3dc2b57de12fa4c642d02f8b66fd1'
SHELLS = {'sh', 'bash', 'ash', 'dash', 'zsh', 'ksh'}


def run(*cmd, data=None, check=True):
    return subprocess.run(cmd, input=data, capture_output=True, text=True, timeout=100, check=check)


def k(ns, *args, data=None):
    return run(*K, '-n', ns, *args, data=data).stdout


def get(ns, *args):
    return json.loads(k(ns, 'get', *args, '-o', 'json'))


def create(obj):
    return json.loads(k(DRILL, 'create', '-f', '-', '-o', 'json', data=json.dumps(obj)))


def records(lines):
    for raw in lines.splitlines():
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def shell_events(lines):
    for record in records(lines):
        process = (record.get('process_exec') or record.get('processExec') or {}).get('process', {})
        pod = process.get('pod') or {}
        if pod.get('namespace') in SCOPES and Path(process.get('binary', '')).name in SHELLS:
            yield pod['namespace'], pod['name'], pod.get('uid')


def audit_events(lines, since):
    for event in records(lines):
        ref = event.get('objectRef') or {}
        if ref.get('namespace') not in SCOPES or ref.get('resource') != 'pods':
            continue
        if ref.get('subresource') != 'exec' or event.get('stage') not in ('ResponseStarted', 'ResponseComplete'):
            continue
        try:
            stamp = datetime.fromisoformat(event['requestReceivedTimestamp'].replace('Z', '+00:00'))
        except (KeyError, ValueError):
            continue
        if stamp >= since and event.get('user', {}).get('username') and event.get('auditID'):
            yield event['auditID'], ref['namespace'], ref.get('name'), event.get('responseStatus', {}).get('code', 0)


def unmanaged(pod):
    meta = pod['metadata']
    return (meta['namespace'] in SCOPES and pod.get('status', {}).get('phase') == 'Running'
            and not any(owner.get('controller') for owner in meta.get('ownerReferences', [])))


def drops(lines, scopes):
    for line in lines.splitlines():
        # Only count policy drops originating from a scoped Pod, never arbitrary TCP timeouts.
        if 'DROPPED' in line and 'policy' in line.lower():
            match = re.search(r'([a-z0-9-]+)/([a-z0-9.-]+):\d+(?:\s+\(ID:[^)]+\))?\s+[-=x!<>]+\s+', line)
            if match and match[1] in scopes:
                yield match[1], match[2]


def audit_log():
    ctx = 'colima-platform-lab' if sys.platform == 'darwin' else 'default'
    docker = ['docker', '--context', ctx]
    node = 'platform-lab-control-plane'
    if run(*docker, 'inspect', '-f', '{{index .Config.Labels "io.x-k8s.kind.cluster"}}', node).stdout.strip() != 'platform-lab':
        raise RuntimeError('Unexpected control plane')
    return run(*docker, 'exec', node, 'tail', '-n', '5000', AUDIT).stdout


def agents(label):
    return {p['spec']['nodeName']: p['metadata']['name'] for p in get('kube-system', 'pods', '-l', label)['items']
            if p['status']['phase'] == 'Running' and not p['metadata'].get('deletionTimestamp')}


def tetragon(pod):
    return k('kube-system', 'logs', pod, '-c', 'export-stdout', '--since=2m', '--tail=1000')


def hubble(pod):
    return k('kube-system', 'exec', pod, '-c', 'cilium-agent', '--', 'hubble', 'observe',
             '--since', '2m', '--last', '500', '--verdict', 'DROPPED', '--output', 'compact')


# Pass only counters to the tokenless metrics container. No host logs or arguments leave the reader.
WRITE = """import json,os,sys,time
data=json.load(sys.stdin)
data['timestamp']=int(time.time())
with open('/tmp/security.new','w') as f:
    json.dump(data,f)
os.replace('/tmp/security.new','/tmp/security.json')
"""


def publish(values):
    k('observability', 'exec', '-i', 'deploy/telemetry', '-c', 'synthetic', '--',
      'python3', '-c', WRITE, data=json.dumps(values))
    print('Runtime sample', values, flush=True)


def sample():
    workers = {'platform-lab-worker', 'platform-lab-worker2', 'platform-lab-worker3'}
    sensors = agents('app.kubernetes.io/name=tetragon')
    cnies = agents('k8s-app=cilium')
    if set(sensors) != workers or not workers <= set(cnies):
        raise RuntimeError('Expected all three worker sensors')
    now = datetime.now(timezone.utc)
    scopes = SCOPES[:-1]
    events = set(audit_events(audit_log(), now - timedelta(minutes=2)))
    publish(dict(shells=sum(1 for node in workers for ev in shell_events(tetragon(sensors[node])) if ev[0] in scopes),
                 execs=len({ev[0] for ev in events if ev[1] in scopes}),
                 unmanaged=sum(unmanaged(p) for ns in scopes for p in get(ns, 'pods')['items']),
                 drops=sum(1 for node in workers for _ in drops(hubble(cnies[node]), scopes)),
                 drill=0))


def fixture(name, command):
    return {'apiVersion': 'v1', 'kind': 'Pod', 'metadata': {'name': name,
            'labels': {'team': 'platform', 'cost-centre': 'lab', 'case': name}},
            'spec': {'restartPolicy': 'Never', 'activeDeadlineSeconds': 420, 'terminationGracePeriodSeconds': 1,
                     'automountServiceAccountToken': False, 'nodeSelector': {'accelerator': 'sim-gpu'},
                     'securityContext': {'runAsUser': 65532, 'runAsNonRoot': True,
                                         'seccompProfile': {'type': 'RuntimeDefault'}},
                     'containers': [{'name': 'test', 'image': IMAGE, 'command': command,
                                     'securityContext': {'allowPrivilegeEscalation': False,
                                                         'capabilities': {'drop': ['ALL']},
                                                         'readOnlyRootFilesystem': True},
                                     'resources': {'requests': {'cpu': '5m', 'memory': '8Mi'},
                                                   'limits': {'cpu': '100m', 'memory': '32Mi'}}}]}}


def gate(pod, name, uid, shells, audits):
    meta = pod['metadata']
    return bool(re.fullmatch('candidate-[a-f0-9]{12}', name) and uid and meta['namespace'] == DRILL
                and meta['name'] == name and meta['uid'] == uid and meta['labels'].get('case') == name
                and unmanaged(pod) and not meta.get('ownerReferences') and not meta.get('deletionTimestamp')
                and (DRILL, name, uid) in shells
                and any(ns == DRILL and target == name and 100 <= code < 300 for _, ns, target, code in audits))


def eventually(test, message, tries=20):
    for _ in range(tries):
        if test():
            return
        time.sleep(2)
    raise RuntimeError(message)


def exercise():
    nonce = secrets.token_hex(6)
    name = 'candidate-' + nonce
    control = 'control-' + nonce
    server = 'server-' + nonce
    create({'apiVersion': 'cilium.io/v2', 'kind': 'CiliumNetworkPolicy',
            'metadata': {'name': 'isolate-fixture'},
            'spec': {'endpointSelector': {'matchLabels': {'case': name, 'quarantine': nonce}},
                     'ingressDeny': [{'fromEntities': ['all']}], 'egressDeny': [{'toEntities': ['all']}]}})
    create({'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'site'}, 'data': {'index.html': server}})
    web = fixture(server, ['/bin/busybox', 'httpd', '-f', '-p', '8080', '-h', '/site'])
    web['spec']['volumes'] = [{'name': 'site', 'configMap': {'name': 'site'}}]
    web['spec']['containers'][0]['volumeMounts'] = [{'name': 'site', 'mountPath': '/site', 'readOnly': True}]
    web['spec']['containers'][0]['image'] = 'busybox:1.37.0@sha256:adfef5f4800c15bc6e1abf1ea2c6545cf9b4584b28d35014f5b9cd9569b17cdb'
    create(web)
    for client in [name, control]:
        create(fixture(client, ['/bin/sleep', '400']))
    k(DRILL, 'wait', '--for=condition=Ready', 'pods', '--all', '--timeout=90s')
    ip = get(DRILL, 'pod', server)['status']['podIP']
    uid = get(DRILL, 'pod', name)['metadata']['uid']
    node = 'platform-lab-worker3'
    sensor = agents('app.kubernetes.io/name=tetragon')[node]
    agent = agents('k8s-app=cilium')[node]

    def reachable(client):
        answer = run(*K, '-n', DRILL, 'exec', client, '--', '/usr/bin/wget', '-q', '-T', '2',
                     '-O', '-', f'http://{ip}:8080/', check=False)
        return answer.returncode == 0 and answer.stdout.strip() == server

    eventually(lambda: reachable(name) and reachable(control), 'Fixture connectivity failed before isolation')
    start = datetime.now(timezone.utc) - timedelta(seconds=3)
    k(DRILL, 'exec', name, '--', '/usr/local/bin/bash', '-c', 'true')

    def detected():
        shells = list(shell_events(tetragon(sensor)))
        audits = list(audit_events(audit_log(), start))
        print('Matching shell and exec evidence:', (DRILL, name, uid) in shells,
              any(r[2] == name and 100 <= r[3] < 300 for r in audits), flush=True)
        return gate(get(DRILL, 'pod', name), name, uid, shells, audits)

    eventually(detected, 'No matching eBPF shell, unmanaged Pod UID and successful API exec')
    # Compare and set protects against a namesake replacement between the read and the patch.
    k(DRILL, 'patch', 'pod', name, '--type=json', '-p', json.dumps([
        {'op': 'test', 'path': '/metadata/uid', 'value': uid},
        {'op': 'test', 'path': '/metadata/labels/case', 'value': name},
        {'op': 'add', 'path': '/metadata/labels/quarantine', 'value': nonce}]))
    eventually(lambda: not reachable(name) and (DRILL, name) in set(drops(hubble(agent), [DRILL])),
               'Hubble did not confirm the candidate policy drop')
    if not reachable(control):
        raise RuntimeError('Control Pod connectivity regressed')
    print('Verified eBPF shell + audit exec + unmanaged UID, Hubble policy drop and unaffected control')
    publish(dict(shells=1, execs=1, unmanaged=1, drops=1, drill=1))


VERIFY = """import json, urllib.request
with urllib.request.urlopen('http://127.0.0.1:9090/api/v1/query?query=lab_runtime_drill', timeout=5) as r:
    values=json.load(r)['data']['result']
    print(int(len(values)==1 and values[0]['value'][1]=='1'))
"""


def drill():
    # Create is deliberately outside the cleanup block. Never adopt an existing namespace.
    namespace = create({'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': DRILL,
                        'labels': {'pod-security.kubernetes.io/enforce': 'restricted'}}})
    try:
        exercise()
        eventually(lambda: k('observability', 'exec', 'deploy/telemetry', '-c', 'synthetic', '--',
                             'python3', '-c', VERIFY).strip() == '1', 'Prometheus did not scrape drill results')
        print('Verified the runtime dashboard metric in Prometheus')
    finally:
        if get(DRILL, 'namespace', DRILL)['metadata']['uid'] != namespace['metadata']['uid']:
            raise RuntimeError('Namespace UID changed, refusing cleanup')
        k(DRILL, 'delete', 'namespace', DRILL, '--wait=false')


if __name__ == '__main__':
    if sys.argv[1:] == ['test']:
        drill()
    elif sys.argv[1:] == ['watch']:
        while True:
            sample()
            time.sleep(30)
    else:
        raise SystemExit('Use test or watch')
