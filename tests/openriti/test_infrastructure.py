import base64
import json
from pathlib import Path
import subprocess
import sys
import os
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import infrastructure_review as review


def run(name='example', profile='compute-small'):
    return {'kind': 'WorkflowRun', 'metadata': {'namespace': 'infrastructure'},
            'spec': {'workflow': {'kind': 'ClusterWorkflow', 'name': 'request-infrastructure',
                                  'parameters': {'request_id': name, 'profile': profile}}},
            'status': {'conditions': [{'type': 'WorkflowSucceeded', 'status': 'True'}]}}


class InfrastructureTests(unittest.TestCase):
    def setUp(self):
        self.old = (ROOT / review.APPROVALS).read_text()

    def test_approved_inventory_append_only(self):
        entries = review.parse(self.old)
        if (ROOT / '.git').is_dir() and subprocess.run(
                ['git', 'cat-file', '-e', 'HEAD^1:' + review.APPROVALS], cwd=ROOT,
                stderr=subprocess.DEVNULL).returncode == 0:
            previous = review.parse(subprocess.check_output(
                ['git', 'show', 'HEAD^1:' + review.APPROVALS], cwd=ROOT, text=True))
            self.assertTrue(previous.items() <= entries.items())
        self.assertTrue(review.FIXTURES.items() <= entries.items())
        if (ROOT / '.git').is_dir() and subprocess.run(
                ['git', 'cat-file', '-e', 'HEAD^1:' + review.PROFILE_FILE], cwd=ROOT,
                stderr=subprocess.DEVNULL).returncode == 0:
            prior = json.loads(subprocess.check_output(
                ['git', 'show', 'HEAD^1:' + review.PROFILE_FILE], cwd=ROOT, text=True))
            self.assertTrue(prior.items() <= review.PROFILES.items(), 'Existing profiles are immutable')

    def test_limits_and_profiles(self):
        for extra in ['bad/slug compute-small', 'bad  --destroy', 'new compute-large',
                      'lab-compute compute-medium', 'one compute-small\ntwo compute-medium',
                      'one network-isolated\ntwo network-isolated\nthree network-isolated']:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                review.parse(self.old + extra + '\n')

    def test_rejects_other_workflows_and_failed_runs(self):
        obj = run()
        self.assertEqual(review.request(obj), ('example', 'compute-small'))
        obj['metadata']['namespace'] = 'default'
        self.assertIsNone(review.request(obj))
        obj = run()
        obj['status']['conditions'] = []
        self.assertIsNone(review.request(obj))
        obj = run()
        obj['spec']['workflow']['name'] = 'request-scratch'
        self.assertIsNone(review.request(obj))

    def test_rejects_extra_fields_and_untrusted_values(self):
        for obj in [run('../bad'), run('okay', 'custom-image'), run('bad\nname')]:
            with self.assertRaises(ValueError):
                review.request(obj)
        obj = run()
        obj['spec']['workflow']['parameters']['team'] = 'team-b'
        with self.assertRaises(ValueError):
            review.request(obj)

    @patch.object(review, 'github')
    def test_proposal_can_only_append_review_file(self, api):
        def blob(data):
            return dict(type='file', encoding='base64', sha='old', content=base64.b64encode(data.encode()).decode())
        api.side_effect = [{'object': {'sha': 'base'}}, blob(json.dumps(review.PROFILES)),
                           blob(self.old), [], {}, {}, {'html_url': 'review'}]
        self.assertEqual(review.propose('example', 'database-dev'), 'review')
        branch, write, pr = api.call_args_list[-3:]
        self.assertEqual(branch.kwargs['sha'], 'base')
        self.assertEqual(write.args, ('contents/' + review.APPROVALS, 'PUT'))
        self.assertEqual(base64.b64decode(write.kwargs['content']).decode(), self.old + 'example database-dev\n')
        self.assertEqual(pr.kwargs['base'], 'main')

    @patch.object(review, 'github')
    def test_closed_pr_not_reopened(self, api):
        def blob(data):
            return dict(type='file', encoding='base64', content=base64.b64encode(data.encode()).decode())
        api.side_effect = [{'object': {'sha': 'base'}}, blob(json.dumps(review.PROFILES)),
                           blob(self.old), [{'html_url': 'closed'}]]
        self.assertEqual(review.propose('example', 'database-dev'), 'Previous proposal closed')
        self.assertEqual(api.call_count, 4)

    def test_runner_exact_approval_gate(self):
        # Execute the real shell logic using a projected-volume fixture and fake Terraform.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            module, work, bin_dir = root / 'module', root / 'work', root / 'bin'
            snapshot = module / 'revision'
            for p in (snapshot, work, bin_dir):
                p.mkdir(parents=True)
            (module / '..data').symlink_to(snapshot)
            src = ROOT / review.CATALOG
            for name in ('main.tf', 'profiles.json', '.terraform.lock.hcl', 'approved.txt'):
                (snapshot / name).write_bytes((src / name).read_bytes())
            fake = bin_dir / 'terraform'
            fake.write_text('#!/bin/sh\necho "$1" >> "$TRACE"\nif [ "$1" = init ]; then printf "%s\\n" "$@" > "$INIT_TRACE"; fi\n')
            fake.chmod(0o755)
            script = root / 'runner.sh'
            script.write_text((src / 'run.sh').read_text().replace('/module/', str(module) + '/').replace('/work', str(work)))
            trace = root / 'trace'
            init_trace = root / 'init-trace'
            base = dict(os.environ, PATH=str(bin_dir) + ':' + os.environ['PATH'], TRACE=str(trace), INIT_TRACE=str(init_trace))
            for name, profile, expected in [('new-id', 'compute-small', ['init', 'plan']),
                                             ('new-id-123', 'compute-small', ['init', 'plan']),
                                             ('lab-compute', 'compute-medium', ['init', 'plan']),
                                             ('lab-compute', 'compute-small', ['init', 'plan', 'apply'])]:
                trace.write_text('')
                subprocess.run(['sh', str(script)], env=dict(base, TF_VAR_request_id=name, TF_VAR_profile=profile),
                               check=True, stdout=subprocess.PIPE)
                self.assertEqual(trace.read_text().splitlines(), expected)
                self.assertIn('-backend-config=secret_suffix=infra-' + name + '-receipt', init_trace.read_text().splitlines())
            trace.write_text('')
            bad = subprocess.run(['sh', str(script)], env=dict(base, TF_VAR_request_id='bad/id', TF_VAR_profile='compute-small'))
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(trace.read_text(), '')

    def test_rendered_isolation(self):
        # Parse the actual Kustomize rendering, not just individual source manifests.
        import yaml
        objects = list(yaml.safe_load_all(subprocess.check_output(
            ['kubectl', 'kustomize', str(ROOT / review.CATALOG)])))
        role = next(o for o in objects if o['kind'] == 'Role' and o['metadata']['name'] == 'infrastructure-create')
        self.assertEqual(role['metadata']['namespace'], 'lab-infrastructure')
        self.assertTrue(all(r['verbs'] == ['get', 'create'] for r in role['rules']))
        self.assertEqual({res for r in role['rules'] for res in r['resources']}, {'configmaps', 'deployments', 'networkpolicies'})
        wf = next(o for o in objects if o['kind'] == 'ClusterWorkflow')
        schema = wf['spec']['parameters']['openAPIV3Schema']
        self.assertEqual(set(schema['properties']['profile']['enum']), set(review.PROFILES))
        self.assertEqual(wf['spec']['runTemplate']['spec']['serviceAccountName'], 'workflow-sa')
        binding = next(o for o in objects if o['kind'] == 'AuthzRoleBinding')
        self.assertEqual(binding['spec']['roleMappings'][0]['conditions'][0]['expression'],
                         'resource.workflow == "request-infrastructure"')
        self.assertEqual(binding['metadata']['namespace'], 'infrastructure')
        for name in ('infrastructure-create', 'infrastructure-backend'):
            rb = next(o for o in objects if o['kind'] == 'RoleBinding' and o['metadata']['name'] == name)
            self.assertEqual(rb['subjects'], [{'kind': 'ServiceAccount', 'name': 'workflow-sa', 'namespace': 'workflows-infrastructure'}])
        net = next(o for o in objects if o['kind'] == 'NetworkPolicy')
        self.assertEqual(net['spec'], {'podSelector': {}, 'policyTypes': ['Ingress', 'Egress']})
