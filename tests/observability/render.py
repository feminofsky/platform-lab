"""Validate the lab's privilege boundary and the quota reader's explicit inventory."""
import json
from pathlib import Path
import re
from subprocess import check_output
import sys
import yaml

sys.path.insert(0, 'platform/observability/files')
from observer import quantity


def render(chart):
    return list(yaml.safe_load_all(check_output(['helm', 'template', chart, 'platform/' + chart])))


assert [quantity(x) for x in ('5m', '1', '256Mi', '8Gi', '30M')] == [0.005, 1, 2**28, 2**33, 30000000]
roles = render('quota-readers')
expected = yaml.safe_load(Path('platform/observability/values.yaml').read_text())['teams']
assert len(roles) == len(expected) * 2
for kind in ('Role', 'RoleBinding'):
    assert {r['metadata']['namespace'] for r in roles if r['kind'] == kind} == set(expected)
for role in roles:
    if role['kind'] == 'Role':
        assert role['rules'] == [dict(apiGroups=[''], verbs=['get'], resources=['resourcequotas'], resourceNames=['team-quota'])]
    else:
        assert role['roleRef']['name'] == 'read-team-quota' and role['roleRef']['kind'] == 'Role'
        assert role['subjects'] == [dict(kind='ServiceAccount', name='observer', namespace='observability')]
for obj in render('observability'):
    if obj['kind'] == 'Service':
        assert obj['spec']['type'] == 'ClusterIP'
    if obj['kind'] == 'ConfigMap':
        assert json.loads(obj['data']['lab.json'])['uid'] == 'lab-sre'
    if obj['kind'] != 'Deployment':
        continue
    pod = obj['spec']['template']['spec']
    assert pod['automountServiceAccountToken'] == (obj['metadata']['name'] == 'observer')
    assert pod['securityContext']['runAsNonRoot']
    for container in pod['containers']:
        assert re.search('@sha256:[a-f0-9]{64}$', container['image'])
        assert container['securityContext']['readOnlyRootFilesystem']
        assert container['securityContext']['capabilities']['drop'] == ['ALL']
        if container['name'] == 'tempo':
            assert {'name': 'tempo', 'mountPath': '/var/tempo'} in container['volumeMounts']
