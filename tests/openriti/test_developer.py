import base64
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import management_research as research
import management_status as status


def sample(**params):
    return dict(kind='WorkflowRun', metadata={'namespace': 'default'},
                spec={'workflow': {'kind': 'ClusterWorkflow', 'name': 'request-research',
                                   'parameters': dict({'slug': 'experiment', 'duration': '3d'}, **params)}},
                status={'conditions': [{'type': 'WorkflowSucceeded', 'status': 'True'}]})


class DeveloperTests(unittest.TestCase):
    def test_only_successful_receipts(self):
        self.assertEqual(research.request(sample()), ('experiment', 3))
        for key, attr, value in [('metadata', 'namespace', 'other'), ('status', 'conditions', []),
                                 ('spec', 'workflow', {'kind': 'Workflow', 'name': 'request-research'})]:
            obj = sample()
            obj[key][attr] = value
            self.assertIsNone(research.request(obj))

    def test_no_team_or_path_control(self):
        for change in [dict(slug='../file'), dict(slug='x\nabc'), dict(duration='30d'), dict(team='team-b'),
                       dict(action='retire'), dict(slug='ends-'), dict(duration=3), dict(cost='other')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                research.request(sample(**change))

    @patch.object(research, 'github')
    def test_reviewable_atomic_pair(self, api):
        sources = [dict(type='file', encoding='base64', content=base64.b64encode((ROOT / p).read_bytes()))
                   for p in research.FILES]
        api.side_effect = [[], {'object': {'sha': 'base'}}, *sources, {'sha': 'tree'}, {'sha': 'commit'},
                           {}, {'html_url': 'proposal'}]
        self.assertEqual(research.propose('example-study', 3), 'proposal')
        tree, commit, branch, pr = api.call_args_list[4:]
        self.assertEqual(tree.args, ('git/trees', 'POST'))
        self.assertEqual(tree.kwargs['base_tree'], 'base')
        entries = tree.kwargs['tree']
        self.assertEqual([e['path'] for e in entries], list(map(str, research.FILES)))
        self.assertTrue(all('team-a-env-example-study' in e['content'] for e in entries))
        self.assertIn('cost-centre: research', entries[0]['content'])
        self.assertEqual(commit.kwargs['parents'], ['base'])
        self.assertEqual(branch.kwargs['ref'], 'refs/heads/openriti/research-example-study')
        self.assertEqual(pr.kwargs['base'], 'main')

    @patch.object(research, 'github', return_value=[{'html_url': 'closed'}])
    def test_do_not_reopen_previous_proposal(self, api):
        self.assertEqual(research.propose('experiment', 1), 'Previous proposal closed')
        self.assertEqual(api.call_count, 1)
        self.assertIn('state=all', api.call_args.args[0])

    def test_catalog_has_no_deployer_or_request_pods(self):
        docs = list(yaml.safe_load_all(subprocess.check_output(
            ['kubectl', 'kustomize', str(ROOT / 'platform/openriti/developer')])))
        objects = {o['kind']: o['spec'] for o in docs}
        self.assertFalse(set(objects) & {'Workload', 'Deployment', 'ReleaseBinding', 'ProjectReleaseBinding'})
        self.assertFalse(objects['Component']['autoDeploy'] or objects['Component']['autoBuild'])
        self.assertEqual(objects['ClusterWorkflowTemplate']['templates'],
                         [{'name': 'receipt', 'suspend': {'duration': '2s'}}])
        actions = objects['AuthzRole']['actions']
        self.assertEqual([a for a in actions if not a.endswith(':view')], ['workflowrun:create'])
        self.assertEqual(objects['AuthzRoleBinding']['roleMappings'][0]['conditions'],
                         [{'actions': ['workflowrun:create'], 'expression': 'resource.workflow == "request-research"'}])

    @patch.object(status, 'urlopen')
    @patch.object(status.subprocess, 'check_output')
    def test_two_scoped_gets_and_public_delivery(self, get, url):
        run = dict(head_sha='c'*40, head_branch='main', id=10, conclusion='success')
        url.return_value.__enter__.return_value.read.return_value = json.dumps({'workflow_runs': [run]})
        app = dict(spec=dict(project='team-a-services', destination=dict(namespace='team-a')),
                   status=dict(sync=dict(status='Synced', revision='d'*40), health=dict(status='Healthy')))
        c = dict(name='http', image='ghcr.io/feminofsky/payments-service@sha256:' + 'a'*64)
        deploy = dict(spec=dict(replicas=2, template=dict(spec=dict(containers=[c]))), status=dict(readyReplicas=1))
        get.side_effect = [json.dumps(app), json.dumps(deploy)]
        line = status.summary()
        self.assertIn('Delivery success cccccccccc (run 10)', line)
        self.assertIn('Synced Healthy GitOps dddddddddd', line)
        self.assertIn('1/2 ready, target sha256:aaaaaaaaaaaa', line)
        for call in get.call_args_list:
            self.assertIn('kind-platform-lab', call.args[0])
            self.assertIn('get', call.args[0])

    @patch.object(status, 'build', side_effect=OSError('private error'))
    @patch.object(status, 'read', return_value={'spec': {'raw': 'private'}})
    def test_unavailable_sources_never_expose_errors(self, read, build):
        line = status.summary()
        self.assertNotIn('private', line)
        self.assertEqual(line.count('unavailable'), 3)
