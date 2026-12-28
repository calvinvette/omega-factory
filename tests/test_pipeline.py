import hashlib
import json
import unittest
from unittest.mock import patch

from deploy.jenkins import build

SHA = 'a' * 40
MARKER = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'factory-evidence'},
          'data': {'message': 'Synthetic candidate'}}


class Pipeline(unittest.TestCase):
    def test_marker_only_and_deterministic_evidence(self):
        blob = json.dumps(MARKER).encode()
        data = build.evidence(SHA, blob)
        self.assertEqual(data, build.evidence(SHA, blob))
        self.assertEqual(json.loads(data)['sha256'], hashlib.sha256(blob).hexdigest())
        self.assertNotIn(b'Synthetic candidate', data)
        for top in ({'kind': 'Secret'}, {'metadata': {'namespace': 'prod', 'name': 'factory-evidence'}},
                    {'data': {'nested': {}}}, {'binaryData': {}}):
            with self.assertRaises(ValueError):
                build.evidence(SHA, json.dumps({**MARKER, **top}).encode())

    def test_wrong_project_branch_event_and_revision_fail_before_network(self):
        event = {'PROJECT_PATH': 'root/factory-demo', 'REVISION': SHA, 'GIT_REF': 'refs/heads/main', 'EVENT': 'push'}
        self.assertEqual(build.revision(event), SHA)
        for bad in ({'PROJECT_PATH': 'private/other'}, {'GIT_REF': 'refs/heads/topic'},
                    {'EVENT': 'merge_request'}, {'REVISION': '0' * 40}, {'REVISION': '-x'}):
            with self.assertRaises(ValueError):
                build.revision({**event, **bad})

    def test_duplicate_publication_is_read_only_and_conflicts_fail_closed(self):
        with patch.object(build, 'request', return_value=b'same') as request:
            build.publish('http://nexus', 'password', SHA, b'same')
            self.assertEqual(request.call_count, 1)
            self.assertEqual(request.call_args.args[0], 'GET')
            with self.assertRaisesRegex(ValueError, 'mismatch'):
                build.publish('http://nexus', 'password', SHA, b'different')
            self.assertTrue(all(call.args[0] == 'GET' for call in request.call_args_list))

    def test_publication_checks_written_bytes(self):
        with patch.object(build, 'request', side_effect=[None, b'', b'wrong']) as request:
            with self.assertRaises(ValueError):
                build.publish('http://nexus', 'password', SHA, b'right')
            self.assertEqual([c.args[0] for c in request.call_args_list], ['GET', 'PUT', 'GET'])
