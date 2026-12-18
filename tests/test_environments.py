"""Use temporary files and the same Kustomize renderer as platform CI."""
from datetime import date, timedelta
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import uuid

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import environments as env


SLUG = "ci-" + uuid.uuid4().hex[:10]


class Environments(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copytree(ROOT / 'gitops/apps', self.root / 'gitops/apps')
        self.now = date(2027, 1, 1)

    def change(self, action='request', team='team-a', slug=SLUG, **kwargs):
        results, name, _, _ = env.change(self.root, action, team, slug, now=self.now,
                                          cost='research-42', **kwargs)
        for path, content in results.items():
            (self.root / path).write_text(content)
        objects = list(yaml.safe_load_all(subprocess.check_output(
            ['kubectl', 'kustomize', str(self.root / 'gitops/apps')])))
        env.validate_render(objects, env.inventory(results[env.NAMESPACES]))
        return name

    def test_request_renew_expire_remove(self):
        old = [(self.root / file).read_bytes() for file in (env.NAMESPACES, env.PROJECTS)]
        name = self.change()
        self.assertEqual(name, 'team-a-env-' + SLUG)
        with self.assertRaises(ValueError):
            self.change()
        self.change('renew', days=14)
        with self.assertRaises(ValueError):
            self.change('renew', days=12)
        with self.assertRaises(ValueError):
            self.change('retire', paths=lambda: [])
        self.now += timedelta(days=14)
        with self.assertRaisesRegex(ValueError, 'Remove workloads'):
            self.change('retire', paths=lambda: [f'teams/team-a/{name}/api/kustomization.yaml'])
        self.change('retire', paths=lambda: [])
        self.assertEqual(old, [(self.root / file).read_bytes() for file in (env.NAMESPACES, env.PROJECTS)])

    def test_boundary_and_budget(self):
        for bad in ['../test', 'a/b', '', '-bad', 'UPPER', 'x' * 25, 'a\nb']:
            with self.assertRaises(ValueError):
                self.change(slug=bad)
        for days in [0, -1, 31]:
            with self.assertRaises(ValueError):
                self.change(days=days)
        with self.assertRaises(ValueError):
            self.change(team='platform')
        self.change(team='team-b')
        self.change()
        file = self.root / env.NAMESPACES
        with self.assertRaises(ValueError):
            env.inventory(file.read_text().replace('Prune=confirm', 'Prune=true'))
        with self.assertRaises(ValueError):
            env.inventory(file.read_text().replace('team: team-b', 'team: team-a'))
        with self.assertRaises(ValueError):
            env.inventory(file.read_text().replace('name: team-a\n', 'name: kube-system\n'))
        grants = self.root / env.PROJECTS
        grants.write_text(grants.read_text().replace('namespace: team-b-env-' + SLUG, 'namespace: team-a-env-' + SLUG))
        with self.assertRaises(ValueError):
            self.change(slug='another')
