"""Check the portal's actual service identity against the local catalog. No tokens in logs."""
import base64
from contextlib import contextmanager
import json
import re
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler

K = ['kubectl', '--context', 'kind-platform-management']
client = build_opener(ProxyHandler({}))


@contextmanager
def tunnel(namespace, service, port):
    process = subprocess.Popen([*K, '-n', namespace, 'port-forward', '--address', '127.0.0.1',
                                'svc/' + service, ':' + str(port)], stdout=subprocess.PIPE, text=True)
    try:
        match = re.search(r'127[.]0[.]0[.]1:([0-9]+)', process.stdout.readline())
        if not match:
            raise RuntimeError('Could not open ' + service)
        yield 'http://127.0.0.1:' + match.group(1)
    finally:
        process.terminate()
        process.wait(timeout=10)


with tunnel('thunder', 'thunder-service', 8090) as oidc, tunnel(
        'openchoreo-control-plane', 'openchoreo-api', 8080) as api:
    endpoint = api + '/api/v1/clusterworkflows/request-scratch'
    try:
        client.open(endpoint, timeout=8)
    except HTTPError as exc:
        if exc.code not in (401, 403):
            raise
    else:
        raise SystemExit('Unauthenticated catalog request unexpectedly allowed')
    secret = subprocess.check_output([*K, '-n', 'openchoreo-control-plane', 'get', 'secret', 'backstage-secrets',
                                      '-o', 'jsonpath={.data.client-secret}'])
    payload = urlencode(dict(grant_type='client_credentials', client_id='openchoreo-backstage-client',
                             client_secret=base64.b64decode(secret).decode())).encode()
    token = json.load(client.open(oidc + '/oauth2/token', payload, timeout=10))['access_token']
    request = Request(endpoint, headers={'Authorization': 'Bearer ' + token})
    for attempt in range(12):
        try:
            result = json.load(client.open(request, timeout=10))
            break
        except HTTPError:
            if attempt == 11:
                raise
            time.sleep(5)
    if result['metadata']['name'] != 'request-scratch':
        raise SystemExit('Incorrect catalog entry')
    print('Verified OIDC catalog reader and anonymous denial')

    for resource in ('clusterworkflows/request-infrastructure', 'clusterworkflows/request-research', 'namespaces/default/projects/team-a',
                     'namespaces/default/components/payments-service'):
        req = Request(api + '/api/v1/' + resource, headers={'Authorization': 'Bearer ' + token})
        with client.open(req, timeout=10) as response:
            entity = json.load(response)
        if entity['metadata']['name'] != resource.split('/')[-1]:
            raise SystemExit('Unexpected developer catalog resource')
    annotations = entity['metadata']['annotations']
    if (entity['spec']['owner']['projectName'] != 'team-a'
            or annotations['github.com/project-slug'] != 'feminofsky/payments-service'
            or not annotations['openchoreo.dev/description'].startswith('Team A snapshot ')):
        raise SystemExit('Missing payments identity or status snapshot')
    print('Verified Team A, payments snapshot and research form through the portal service identity')
