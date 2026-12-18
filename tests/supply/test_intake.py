import base64
import copy
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import intake


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 12, 18)
        self.digest = 'sha256:' + 'a' * 64
        self.pin = dict(source='cgr.dev/chainguard/wolfi-base', amd64=self.digest, arm64='sha256:' + 'b' * 64)
        self.doc = {'images': {'wolfi-base': self.pin}, 'exceptions': []}
        self.item = self.entries()[self.digest]
        self.meta = dict(RepoDigests=[self.item['source']], ImageConfig=dict(architecture='amd64', os='linux'),
                         OS=dict(Family='wolfi'))
        self.hit = dict(PkgName='test', InstalledVersion='1', VulnerabilityID='CVE-2026-1234', Severity='HIGH')
        self.result = {'Class': 'os-pkgs', 'Packages': [{'Name': 'test'}], 'Vulnerabilities': []}
        self.report = dict(Metadata=self.meta, Results=[self.result])
        self.ex = dict(package='test', version='1', cve='CVE-2026-1234', digest=self.digest,
                       ticket='TEST-1', reason='Test fixture', owner='test', issued='2026-12-18', expires='2027-01-01')

    def entries(self):
        return intake.catalog(self.doc, self.day)

    def test_source_and_platform(self):
        intake.evaluate(self.report, self.item)
        for change in [dict(RepoDigests=[]), dict(ImageConfig=dict(os='linux', architecture='arm64')),
                       dict(OS=dict(Family='alpine')), dict(OS=dict(Family='wolfi', EOSL=True))]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                intake.evaluate(dict(self.report, Metadata={**self.meta, **change}), self.item)
        self.result['Packages'] = []
        with self.assertRaises(ValueError):
            intake.evaluate(self.report, self.item)

    def test_invalid_pin(self):
        for field, value in [('source', 'example.org/wolfi-base'), ('amd64', 'latest'), ('arm64', self.digest)]:
            with self.subTest(field=field), patch.dict(self.pin, {field: value}), self.assertRaises(ValueError):
                self.entries()

    def test_severity(self):
        for level in ('MEDIUM', 'LOW'):
            self.result['Vulnerabilities'] = [dict(self.hit, Severity=level)]
            intake.evaluate(self.report, self.item)
        for level in ('HIGH', 'CRITICAL', 'UNKNOWN', ''):
            self.result['Vulnerabilities'] = [dict(self.hit, Severity=level)]
            with self.subTest(level=level), self.assertRaisesRegex(ValueError, 'blocked'):
                intake.evaluate(self.report, self.item)

    def test_exact_high_only(self):
        self.doc['exceptions'] = [self.ex]
        entries = self.entries()
        self.assertFalse(entries[self.pin['arm64']]['exceptions'])
        approved = entries[self.digest]
        self.result['Vulnerabilities'] = [self.hit]
        intake.evaluate(self.report, approved)
        for change in [dict(Severity='CRITICAL'), dict(InstalledVersion='2'), dict(PkgName='other'),
                       dict(VulnerabilityID='CVE-2026-9999')]:
            with self.subTest(change=change), patch.dict(self.hit, change), self.assertRaisesRegex(ValueError, 'blocked'):
                intake.evaluate(self.report, approved)
        self.result['Vulnerabilities'] = []
        with self.assertRaisesRegex(ValueError, 'no longer match'):
            intake.evaluate(self.report, approved)

    def test_exception_scope_and_dates(self):
        for change in [dict(issued='2026-12-19'), dict(issued='2026-12-17', expires='2026-12-18'),
                       dict(expires='2027-01-02'), dict(ticket=' '), dict(digest='unknown'), dict(cve='*')]:
            self.doc['exceptions'] = [dict(self.ex, **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.entries()
        self.doc['exceptions'] = [self.ex, copy.copy(self.ex)]
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.entries()

    def test_policy_drift_and_expiry(self):
        self.doc['exceptions'] = [self.ex]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'policy.yaml'
            path.write_text(intake.POLICY.read_text())
            with patch.object(intake, 'POLICY', path):
                with self.assertRaises(ValueError):
                    intake.policy(self.entries())
                intake.policy(self.entries(), update=True)
                intake.policy(self.entries())
                self.assertIn("time.now() < timestamp('2027-01-01T00:00:00Z')", path.read_text())

    def test_fresh_database(self):
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        info = dict(Version='test', VulnerabilityDB=dict(UpdatedAt='2026-12-17T04:01:00.123456789Z'))
        self.assertEqual(intake.freshness(info, now)['scannerVersion'], 'test')
        for invalid in ('2026-12-15T23:59:59Z', '2026-12-19T00:00:00Z', ''):
            info['VulnerabilityDB']['UpdatedAt'] = invalid
            with self.assertRaises(ValueError):
                intake.freshness(info, now)

    def test_statement_substitution(self):
        pred = {'decision': 'allow'}
        statement = dict(subject=[dict(digest={'sha256': self.digest[7:]})], predicate=pred)
        raw = json.dumps(dict(payload=base64.b64encode(json.dumps(statement).encode()).decode()))
        intake.verify_statement(raw, self.digest, pred)
        for digest, expected in [(self.pin['arm64'], pred), (self.digest, {'decision': 'deny'})]:
            with self.assertRaises(ValueError):
                intake.verify_statement(raw, digest, expected)
