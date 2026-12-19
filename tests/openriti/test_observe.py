import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import management_observe as obs


class TelemetryTests(unittest.TestCase):
    @patch.object(obs, 'query')
    def test_team_quota_only(self, query):
        query.side_effect = [1, 0.5, 2, 128, 256]
        self.assertEqual(obs.quota('local'), 'Team A namespace quota requests CPU 25.0%, memory 50.0%')
        for call in query.call_args_list:
            expression = call.args[1]
            self.assertIn('namespace="team-a",team="team-a"', expression)
            self.assertIn('timestamp(', expression)
            self.assertNotIn('runtime', expression)

    @patch.object(obs, 'query')
    def test_unhealthy_quota_fails(self, query):
        query.return_value = 0
        with self.assertRaises(ValueError):
            obs.quota('local')
        self.assertEqual(query.call_count, 1)

    @patch.object(obs, 'query')
    def test_zero_denominator_fails(self, query):
        query.side_effect = [1, 1, 0]
        with self.assertRaises(ValueError):
            obs.quota('local')

    @patch.object(obs, 'query')
    def test_runtime_distinguishes_stale_and_drill(self, query):
        query.return_value = 120
        self.assertEqual(obs.runtime('local'), 'Runtime collector stale')
        query.side_effect = [10, 1]
        self.assertEqual(obs.runtime('local'), 'Runtime drill sample only')

    @patch.object(obs, 'query')
    def test_runtime_reports_only_counts_and_mode(self, query):
        query.side_effect = [10, 0, 2., 1., 0., 3., 0]
        self.assertEqual(obs.runtime('local'), 'Platform runtime watch (not a compromise verdict): shells 2, execs 1, unmanaged 0, drops 3')

    @patch.object(obs, 'HTTP')
    def test_strict_single_finite_vector(self, client):
        response = client.open.return_value.__enter__.return_value
        for rows in ([], [{'value': [1, 'NaN']}], [{'value': [1, '1']}, {'value': [1, '2']}]):
            response.read.return_value = json.dumps({'status': 'success', 'data': {'resultType': 'vector', 'result': rows}}).encode()
            with self.assertRaises(ValueError):
                obs.query('http://127.0.0.1:1234', obs.QUOTA_OK)
        response.read.return_value = json.dumps({'status': 'success', 'data': {'resultType': 'vector', 'result': [{'value': [1, '1']}]}}).encode()
        self.assertEqual(obs.query('http://127.0.0.1:1234', obs.QUOTA_OK), 1)

    @patch.object(obs, 'tunnel', side_effect=OSError('private endpoint'))
    def test_missing_source_not_exposed(self, tunnel):
        self.assertEqual(obs.report(obs.quota), 'unavailable')


if __name__ == '__main__':
    unittest.main()
