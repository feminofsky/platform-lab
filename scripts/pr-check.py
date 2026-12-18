"""Fast checks and a conservative choice of which PRs require a kind run."""
from pathlib import Path
import ast
import os
import sys
import subprocess
import yaml
from environments import check_pr

for script in Path('scripts').glob('*.sh'):
    subprocess.run(['bash', '-n', str(script)], check=True)
for script in Path('scripts').glob('*.py'):
    ast.parse(script.read_text(), filename=str(script))
for workflow in Path('.github/workflows').glob('*.yml'):
    yaml.safe_load(workflow.read_text())
objects = list(yaml.safe_load_all(subprocess.check_output(['kubectl', 'kustomize', 'gitops/apps'])))
check_pr(objects)
subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_environments.py'], check=True)
projects = {o['metadata']['name']: o['spec'] for o in objects if o['kind'] == 'AppProject'}
namespaces = {o['metadata']['name']: o['metadata'].get('labels', {}).get('platform/team')
              for o in objects if o['kind'] == 'Namespace'}
seen = set()
for obj in objects:
    if obj['kind'] != 'ApplicationSet':
        continue
    name = obj['metadata']['name']
    team = name.removesuffix('-services')
    template = obj['spec']['template']['spec']
    project = projects[name]
    gen, = obj['spec']['generators']
    expected = 'platform/*' if team == 'platform' else f'teams/{team}/*/*'
    if (template['project'] != name or project.get('clusterResourceWhitelist') or
            project['sourceRepos'] != ['https://github.com/feminofsky/platform-lab-gitops.git'] or
            template['source']['repoURL'] != project['sourceRepos'][0] or
            gen['git']['repoURL'] != project['sourceRepos'][0] or
            gen['git']['directories'] != [{'path': expected}]):
        raise SystemExit(f'Untrusted catalog configuration for {name}')
    for dest in project['destinations']:
        ns = dest['namespace']
        if (ns in seen or namespaces.get(ns) != team.removeprefix('team-') or
                dest['server'] != 'https://kubernetes.default.svc'):
            raise SystemExit(f'Unsafe destination {ns} in {name}')
        seen.add(ns)
if seen != {ns for ns, label in namespaces.items() if label}:
    raise SystemExit('Every team namespace must belong to exactly one catalog project')

for path in Path('gitops/apps/hello').glob('*.yaml'):
    for obj in yaml.safe_load_all(path.read_text()):
        if obj['kind'] not in ('Service', 'ConfigMap', 'Deployment') or obj['metadata']['name'] != 'hello':
            raise SystemExit(f'Unexpected hello resource in {path}')
        if obj['kind'] == 'Deployment':
            spec = obj['spec']
            if not 1 <= spec['replicas'] <= 10:
                raise SystemExit('Expected 1 to 10 hello replicas')
            for c in spec['template']['spec']['containers']:
                if '@sha256:' not in c['image'] or c.get('securityContext', {}).get('privileged'):
                    raise SystemExit('Expected digest-pinned, non-privileged hello containers')

# Never skip the full suite for mixed changes, unexpected paths or a rename
# out of a sensitive directory. Compare against the PR merge commit's first parent.
full = True
if os.getenv('GITHUB_EVENT_NAME') == 'pull_request':
    diff = subprocess.check_output(['git', 'diff', '--no-renames', '--name-only', '-z', 'HEAD^1', 'HEAD'])
    paths = [p.decode() for p in diff.split(b'\0') if p]
    def quick(path):
        return (path == 'README.md' or path.startswith('docs/') or
                path in {'gitops/apps/hello/deployment.yaml', 'gitops/apps/hello/service.yaml'}
                and Path(path).is_file())
    full = not paths or not all(map(quick, paths))
print('Full kind verification required:', full)
if 'GITHUB_OUTPUT' in os.environ:
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        print('full=' + str(full).lower(), file=output)
