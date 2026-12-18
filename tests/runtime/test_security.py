from datetime import datetime, timezone
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch

import yaml
sys.path.insert(0, 'scripts')
import runtime as r


class Runtime(unittest.TestCase):
    def setUp(self):
        self.name = 'candidate-123456789abc'
        self.pod = r.fixture(self.name, ['sleep', '60'])
        self.pod['metadata'].update(namespace=r.DRILL, uid='current')
        self.pod['status'] = {'phase': 'Running'}
        self.shells = [(r.DRILL, self.name, 'current')]
        self.audits = [('id', r.DRILL, self.name, 101)]

    def test_fail_closed(self):
        def allowed():
            return r.gate(self.pod, self.name, 'current', self.shells, self.audits)
        self.assertTrue(allowed())
        self.audits = [('id', r.DRILL, self.name, 403)]
        self.assertFalse(allowed())
        self.audits = [('id', r.DRILL, self.name, 200)]
        self.shells = [(r.DRILL, self.name, 'old')]
        self.assertFalse(allowed())
        self.shells = [(r.DRILL, self.name, 'current')]
        for key, value in [('uid','replacement'), ('namespace','team-a'), ('ownerReferences',[{'controller': True}]),
                           ('name','different'), ('labels',{})]:
            with patch.dict(self.pod['metadata'], {key:value}):
                self.assertFalse(allowed())

    def test_existing_namespace_is_never_adopted(self):
        with patch.object(r,'create',side_effect=RuntimeError), patch.object(r,'k') as k:
            with self.assertRaises(RuntimeError):
                r.drill()
            k.assert_not_called()

    def test_event_parsers(self):
        row = dict(process_exec=dict(process=dict(binary='/usr/local/bin/bash',
                   pod=dict(name=self.name, namespace=r.DRILL, uid='current'))))
        self.assertEqual(list(r.shell_events(json.dumps(row))), self.shells)
        self.assertFalse(list(r.shell_events(json.dumps(row).replace('bash','server'))))
        line = f'time: {r.DRILL}/{self.name}:38472 (ID:34567) <> runtime-drill/server:8080 (ID:8891) Policy denied DROPPED (TCP)'
        self.assertEqual(list(r.drops(line,[r.DRILL])), [(r.DRILL, self.name)])
        self.assertFalse(list(r.drops(line,['team-a'])))
        self.assertFalse(list(r.drops(line.replace('Policy denied','Unknown'),[r.DRILL])))

    def test_audit_age_and_redaction(self):
        event = dict(auditID='id',stage='ResponseStarted',requestReceivedTimestamp='2026-01-02T00:00:00Z',
                     user={'username':'user'},requestURI='sensitive',responseStatus={'code':101},
                     objectRef=dict(namespace=r.DRILL,name=self.name,resource='pods',subresource='exec'))
        self.assertEqual(list(r.audit_events(json.dumps(event),datetime(2026,1,1,tzinfo=timezone.utc))),self.audits)
        self.assertFalse(list(r.audit_events(json.dumps(event),datetime(2026,1,3,tzinfo=timezone.utc))))
        policy=yaml.safe_load(Path('platform/runtime/audit.yaml').read_text())
        self.assertTrue(all(rule['level'] in ('Metadata','None') for rule in policy['rules']))
        chart=yaml.safe_load(Path('platform/runtime/tetragon.yaml').read_text())
        mask=json.loads(chart['tetragon']['fieldFilters'])
        self.assertEqual(mask['action'],'INCLUDE')
        self.assertEqual(mask['fields'].split(','),['process.binary','process.pod.namespace','process.pod.name','process.pod.uid'])
