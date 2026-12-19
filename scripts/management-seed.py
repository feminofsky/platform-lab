"""Initialise the isolated lab's OIDC identity once. No generated values in Git, flags or state."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import subprocess
import yaml

CP = 'openchoreo-control-plane'
SOURCE = 'cb627b5ac7580b5cdc57b019dc2561edb4ef8278cc070e7717a656c39a937b92'


def seed(raw):
    if hashlib.sha256(raw).hexdigest() != SOURCE:
        raise ValueError('Unexpected upstream identity template')
    data = yaml.safe_load(raw)['bootstrap']['scripts']
    schema, admin, *others = yaml.safe_load_all(data['50-user-schema-and-users.yaml'])
    group = next(x for x in others if x.get('name') == 'admins')
    developer = next(x for x in others if x.get('attributes', {}).get('username') == 'developer@openchoreo.dev')
    team = next(x for x in others if x.get('name') == 'developers')
    team.update(name='scratch-requesters', description='Lab storage, Team A service visibility and research requests')
    dev_password = 'Dev!' + secrets.token_hex(20)
    developer['credentials']['password'] = dev_password
    schema['allowSelfRegistration'] = False
    password = 'Lab!' + secrets.token_hex(20)
    admin['credentials']['password'] = password
    client = yaml.safe_load(data['51-backstage-app.yaml'])
    cfg = client['inboundAuthConfig'][0]['config']
    cfg['clientSecret'] = secrets.token_hex(32)
    cfg['redirectUris'] = ['http://localhost:7007/api/auth/openchoreo-auth/handler/frame']
    cors = yaml.safe_load(data['49-cors.yaml'])
    cors['value']['allowedOrigins'] = ['http://localhost:7007']
    return [('thunder', 'identity-seed', {
        '49-cors.yaml': yaml.safe_dump(cors),
        '50-users.yaml': yaml.safe_dump_all([schema, admin, developer, group, team]),
        '51-app.yaml': yaml.safe_dump(client),
        'login': password, 'developer-login': dev_password,
    }), (CP, 'backstage-secrets', {
        'backend-secret': secrets.token_urlsafe(36),
        'client-secret': cfg['clientSecret'], 'jenkins-api-key': 'unused',
    })]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('file', type=Path)
    args = parser.parse_args()
    objects = seed(args.file.read_bytes())
    k = ['kubectl', '--context=kind-platform-management']
    exists = [bool(subprocess.check_output([*k, '-n', ns, 'get', 'secret', name,
                                            '--ignore-not-found', '-o', 'name'])) for ns, name, _ in objects]
    if all(exists):
        return
    if any(exists):
        raise SystemExit('Incomplete management identity. Refusing to replace credentials.')
    for ns, name, fields in objects:
        obj = dict(apiVersion='v1', kind='Secret', metadata=dict(name=name, namespace=ns),
                   immutable=True, stringData=fields)
        result = subprocess.run([*k, 'create', '-f', '-'], input=json.dumps(obj), text=True,
                                stderr=subprocess.PIPE)
        if result.returncode:
            raise SystemExit('Could not seed lab identity')


if __name__ == '__main__':
    main()
