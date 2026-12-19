import base64
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import storage_review as review


def sample():
    return dict(kind='WorkflowRun', metadata={'namespace': 'default'},
                spec={'workflow': {'kind': 'ClusterWorkflow', 'name': 'request-scratch',
                                   'parameters': {'claim': 'team-one', 'size': '2Gi'}}},
                status={'conditions': [{'type': 'WorkflowSucceeded', 'status': 'True'}]})


class ReviewTests(unittest.TestCase):
    def test_approved_inventory(self):
        path = ROOT / review.APPROVALS
        actual = review.parse(path.read_text())
        self.assertEqual(actual['payments-scratch'], '1Gi')
        if (ROOT / '.git').is_dir() and subprocess.run(
                ['git', 'cat-file', '-e', 'HEAD^1:' + review.APPROVALS], cwd=ROOT, stderr=subprocess.DEVNULL).returncode == 0:
            previous = review.parse(subprocess.check_output(['git', 'show', 'HEAD^1:' + review.APPROVALS],
                                                            cwd=ROOT, text=True))
            self.assertTrue(previous.items() <= actual.items(), 'Storage approvals are append-only')

    def test_limits_and_injection(self):
        for line in ('bad/claim 1Gi', 'tom 3Gi', 'foo 1Gi --destroy', '-oops 1Gi', 'abc 1Gi\nabc 2Gi',
                     'abc 2Gi\ndef 2Gi\nghi 2Gi', 'abc 1Gi\ndef 1Gi\nghi 1Gi\njkl 1Gi'):
            with self.subTest(line=line), self.assertRaises(ValueError):
                review.parse('payments-scratch 1Gi\n' + line)

    def test_only_completed_storage_plans(self):
        obj = sample()
        self.assertEqual(review.requested(obj), ('team-one', '2Gi'))
        for key, field, value in [('metadata', 'namespace', 'other'), ('status', 'conditions', []),
                                  ('spec', 'workflow', {'name': 'other', 'kind': 'ClusterWorkflow'})]:
            with patch.dict(obj[key], {field: value}):
                self.assertIsNone(review.requested(obj))

    @patch.object(review, 'github')
    def test_only_proposes_the_approved_file(self, api):
        fixture = base64.b64encode(b'payments-scratch 1Gi\n').decode()
        api.side_effect = [{'object': {'sha': 'base'}}, {'sha': 'old', 'content': fixture}, [],
                           {}, {}, {'html_url': 'proposed'}]
        self.assertEqual(review.propose('team-one', '2Gi'), 'proposed')
        create, write, pr = api.call_args_list[3:]
        self.assertEqual(create.kwargs['sha'], 'base')
        self.assertEqual(write.args, ('contents/' + review.APPROVALS, 'PUT'))
        self.assertEqual(base64.b64decode(write.kwargs['content']), b'payments-scratch 1Gi\nteam-one 2Gi\n')
        self.assertEqual(pr.args, ('pulls', 'POST'))
        self.assertEqual(pr.kwargs['base'], 'main')

    @patch.object(review, 'github')
    def test_no_duplicate_or_resize(self, api):
        fixture = base64.b64encode(b'payments-scratch 1Gi\n').decode()
        api.side_effect = [{'object': {'sha': 'base'}}, {'sha': 'old', 'content': fixture}]
        self.assertIn('Already', review.propose('payments-scratch', '2Gi'))
        self.assertEqual(api.call_count, 2)

    def test_auth_seed_rejects_changed_source(self):
        with self.assertRaisesRegex(ValueError, 'Unexpected'):
            runpy.run_path(str(ROOT / 'scripts/management-seed.py'))['seed'](b'changed')

    def test_portal_role_and_executor(self):
        objects = list(yaml.safe_load_all(subprocess.check_output(
            ['kubectl', 'kustomize', str(ROOT / 'platform/openriti/storage')])))
        role = next(x for x in objects if x['kind'] == 'AuthzRole')
        self.assertEqual(set(role['spec']['actions']), {'workflow:view', 'workflowrun:view', 'workflowrun:create'})
        binding = next(x for x in objects if x['kind'] == 'AuthzRoleBinding')
        self.assertEqual(binding['spec']['roleMappings'][0]['conditions'][0]['expression'],
                         'resource.workflow == "request-scratch"')
        storage = next(x for x in objects if x['kind'] == 'Role' and x['metadata']['namespace'] == 'lab-storage')
        self.assertEqual(storage['rules'][0]['verbs'], ['get', 'create'])
        self.assertEqual(storage['rules'][0]['resources'], ['persistentvolumeclaims'])
