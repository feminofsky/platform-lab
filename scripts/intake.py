"""Scan reviewed child manifests before any promotion to the lab registry."""
import argparse
import base64
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'supply-chain/catalog.json'
POLICY = ROOT / 'policies/kyverno/team-image-sources.yaml'
PREFIX = 'localhost:5001/platform-lab/vendor/'
TYPE = 'https://platform-lab.dev/attestations/intake/v1'
ARCHES = ('amd64', 'arm64')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def catalog(doc, today):
    require(set(doc) == {'images', 'exceptions'} and isinstance(doc['exceptions'], list), 'Unexpected catalog format')
    entries = {}
    for name, item in doc['images'].items():
        require(re.fullmatch('[a-z0-9][a-z0-9-]{0,45}', name), 'Invalid name')
        require(set(item) == {'source', *ARCHES} and item['source'] == 'cgr.dev/chainguard/' + name,
                'Only named Chainguard public images are supported')
        for arch in ARCHES:
            digest = item[arch]
            require(re.fullmatch('sha256:[a-f0-9]{64}', digest) and digest not in entries, 'Expected unique child digests')
            entries[digest] = dict(name=name, arch=arch, source=item['source'] + '@' + digest,
                                   target=PREFIX + name + '@' + digest, exceptions=[])
    require(entries, 'Empty image catalog')
    for ex in doc['exceptions']:
        require(set(ex) == {'digest', 'package', 'version', 'cve', 'ticket', 'owner', 'reason', 'issued', 'expires'},
                'Incomplete risk exception')
        require(all(isinstance(v, str) and v.strip() for v in ex.values()), 'Empty exception field')
        require(ex['digest'] in entries and re.fullmatch('CVE-[0-9]{4}-[0-9]{4,}', ex['cve']),
                'Unknown digest or CVE')
        start, end = date.fromisoformat(ex['issued']), date.fromisoformat(ex['expires'])
        require(start <= today < end <= start + timedelta(days=14), 'Expired, future or excessive risk exception')
        group = entries[ex['digest']]['exceptions']
        require(not any(key(x) == key(ex) for x in group), 'Duplicate exception')
        group.append(ex)
    return entries


def key(ex):
    return ex['package'], ex['version'], ex['cve']


def policy(entries, update=False):
    original = POLICY.read_text()
    before, rest = original.split('        // BEGIN reviewed images\n')
    _, after = rest.split('        // END reviewed images\n')
    clauses = []
    for item in entries.values():
        condition = "c.image == '" + item['target'] + "'"
        if item['exceptions']:
            until = min(date.fromisoformat(x['expires']) for x in item['exceptions'])
            condition += f" && time.now() < timestamp('{until}T00:00:00Z')"
        clauses.append('          (' + condition + ') ||\n')
    expected = before + '        // BEGIN reviewed images\n' + ''.join(clauses) + '        // END reviewed images\n' + after
    if update:
        POLICY.write_text(expected)
    require(update or original == expected, 'Run python3 scripts/intake.py render and review the policy diff')


def evaluate(report, item):
    meta = report['Metadata']
    require(item['source'] in meta['RepoDigests'] and meta['ImageConfig']['architecture'] == item['arch']
            and meta['ImageConfig']['os'] == 'linux', 'Image source or platform mismatch')
    require(meta['OS']['Family'] == 'wolfi' and not meta['OS'].get('EOSL'), 'Unknown or unsupported OS')
    require(any(r.get('Class') == 'os-pkgs' and r.get('Packages') for r in report['Results']), 'Missing package inventory')
    accepted = {key(e) for e in item['exceptions']}
    used, blocked = set(), set()
    for result in report['Results']:
        for v in result.get('Vulnerabilities') or []:
            finding = v['PkgName'], v['InstalledVersion'], v['VulnerabilityID']
            if v['Severity'] == 'HIGH' and finding in accepted:
                used.add(finding)
            elif v['Severity'] not in ('LOW', 'MEDIUM'):
                blocked.add((v['Severity'], *finding))
    require(not blocked, f"Promotion blocked for {item['source']}: {sorted(blocked)}")
    require(accepted == used, 'Remove exceptions that no longer match a HIGH finding')


def run(*args, capture=False, env=None):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE if capture else None,
                          text=True, env=env, timeout=300).stdout


def freshness(version, now):
    updated = version['VulnerabilityDB']['UpdatedAt']
    require(updated.endswith('Z'), 'Expected a UTC vulnerability DB timestamp')
    timestamp = datetime.strptime(updated.split('.')[0].rstrip('Z'), '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc)
    require(timedelta() <= now - timestamp <= timedelta(hours=48), 'Stale or future vulnerability DB')
    return {'scannerVersion': version['Version'], 'dbUpdatedAt': updated}


def scan(item, folder):
    require(not any(k.startswith('TRIVY_') for k in os.environ), 'Unset TRIVY_* overrides before scanning')
    ref = item['source']
    print('Scanning', ref, item['arch'], flush=True)
    report = folder / 'report.json'
    sbom = folder / 'sbom.cdx.json'
    run('trivy', 'image', '--config=', '--ignorefile=', '--image-src', 'remote', '--scanners', 'vuln',
        '--platform', 'linux/' + item['arch'], '--list-all-pkgs', '--format', 'json', '--output', report, ref)
    db = freshness(json.loads(run('trivy', 'version', '--format', 'json', capture=True)), datetime.now(timezone.utc))
    evaluate(json.loads(report.read_text()), item)
    run('trivy', 'convert', '--config=', '--format', 'cyclonedx', '--output', sbom, report)
    data = json.loads(sbom.read_text())
    require(data['bomFormat'] == 'CycloneDX' and data['components'] and data['metadata']['component']['name'] == ref,
            'Invalid CycloneDX inventory')
    receipt = {**item, **db, 'decision': 'allow', 'scanner': 'trivy', 'timestamp': datetime.now(timezone.utc).isoformat(),
               'sbomSha256': hashlib.sha256(sbom.read_bytes()).hexdigest(),
               'catalogSha256': hashlib.sha256(CATALOG.read_bytes()).hexdigest()}
    (folder / 'intake.json').write_text(json.dumps(receipt, indent=2) + '\n')


def verify_statement(raw, digest, predicate):
    for line in raw.splitlines():
        statement = json.loads(base64.b64decode(json.loads(line)['payload']))
        if (statement.get('predicate') == predicate and
                any(s['digest'].get('sha256') == digest[7:] for s in statement['subject'])):
            return
    raise ValueError('No verified attestation matches the current evidence and digest')


def promote(item, folder, keys):
    ref = item['target']
    repo, digest = ref.split('@')
    tag = repo + ':pin-' + digest[7:]
    run('crane', 'copy', item['source'], tag)
    require(run('crane', 'digest', tag, capture=True).strip() == digest, 'Registry changed the digest')
    env = dict(os.environ)
    if os.getenv('GITHUB_ACTIONS') == 'true':
        env['COSIGN_PASSWORD'] = (keys / 'passphrase').read_text().strip()
    signing = ['--yes', '--key', keys / 'cosign.key', '--signing-config', ROOT / 'scripts/cosign-local.json']
    verify = ['--key', keys / 'cosign.pub', '--insecure-ignore-tlog']
    for kind, filename in [('cyclonedx', 'sbom.cdx.json'), (TYPE, 'intake.json')]:
        path = folder / filename
        run('cosign', 'attest', *signing, '--type', kind, '--predicate', path, ref, env=env)
        proof = run('cosign', 'verify-attestation', *verify, '--type', kind, ref, capture=True)
        verify_statement(proof, digest, json.loads(path.read_text()))
    run('cosign', 'sign', *signing, ref, env=env)
    run('cosign', 'verify', *verify, ref, capture=True)
    print('Verified promotion', ref, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['render', 'check', 'scan', 'promote'])
    parser.add_argument('--arch', choices=ARCHES)
    args = parser.parse_args()
    entries = catalog(json.loads(CATALOG.read_text()), datetime.now(timezone.utc).date())
    policy(entries, args.action == 'render')
    if args.action in ('render', 'check'):
        return
    selected = [e for e in entries.values() if not args.arch or e['arch'] == args.arch]
    with TemporaryDirectory() as work:
        for item in selected:
            folder = Path(work) / item['name'] / item['arch']
            folder.mkdir(parents=True)
            scan(item, folder)
        if args.action == 'promote':
            keys = Path(os.environ['LAB_KEYS'])
            require((keys / 'cosign.pub').is_file() and (keys / 'cosign.key').is_file(), 'Run make smoke first')
            for item in selected:
                promote(item, Path(work) / item['name'] / item['arch'], keys)
        if os.getenv('GITHUB_ACTIONS') == 'true':
            import shutil
            shutil.copytree(work, Path(os.environ['RUNNER_TEMP']) / 'intake', ignore=shutil.ignore_patterns('report.json'))


if __name__ == '__main__':
    main()
