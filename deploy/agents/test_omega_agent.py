"""Offline tests. `omega_agent.py verify` exercises both real services."""

import sys
import unittest
from unittest.mock import Mock, call, patch

import omega_agent as agent


class MemoryPolicy(unittest.TestCase):
    def setUp(self):
        self.scope = agent.Scope('project', 'user', 'agent')

    def test_requires_explicit_consent_for_storage_and_retrieval(self):
        for enabled in (False, 'false', 1):
            memory = agent.Memory(self.scope, long_term=enabled)
            with self.assertRaises(PermissionError):
                memory.remember('summary', source='user')
            with self.assertRaises(PermissionError):
                memory.recall()

    def test_scope_retention_and_provenance_checked_before_connecting(self):
        for value in ('', 'a b', None, 'a' * 129):
            with self.assertRaises(ValueError):
                agent.Scope('project', value, 'agent')
        memory = agent.Memory(self.scope, long_term=True)
        for ttl in (-1, 0, True, 1.5, 10**9):
            with self.assertRaises(ValueError):
                memory.checkpoint('thread', 'summary', ttl=ttl)
            with self.assertRaises(ValueError):
                memory.remember('summary', source='user', ttl=ttl)
        with self.assertRaises(ValueError):
            memory.remember('summary', source='raw prompt')
        with self.assertRaises(ValueError):
            memory.recall(limit=10000)
        with self.assertRaises(ValueError):
            memory.checkpoint('thread', ' ')

    @patch.object(agent, '_cursor')
    def test_redact_before_writing(self, cursor):
        memory = agent.Memory(self.scope, long_term=True, redact=lambda s: s.replace('secret', 'safe'))
        memory.checkpoint('thread', 'secret')
        memory.remember('secret', source='user')
        self.assertNotIn('secret', repr(cursor.mock_calls))
        self.assertEqual(repr(cursor.mock_calls).count('safe'), 2)


class Tracing(unittest.TestCase):
    def test_nesting_error_safety_and_context_reset(self):
        sdk = Mock()
        root, ok, failed = Mock(), Mock(), Mock()
        sdk.start_span_no_context.side_effect = [root, ok, failed]
        with patch.dict(sys.modules, mlflow=sdk):
            with self.assertRaisesRegex(ValueError, 'secret error'):
                with agent.agent_turn() as trace_id:
                    self.assertEqual(trace_id, root.trace_id)
                    result = agent.call_tool('lookup', str.upper, 'secret')
                    self.assertEqual(result, 'SECRET')
                    with agent.tool_call('retry'):
                        raise ValueError('secret error')
            with self.assertRaises(RuntimeError):
                agent.call_tool('lookup', str.upper, 'secret')
        self.assertEqual(sdk.start_span_no_context.call_args_list, [
            call('agent', span_type='AGENT', parent_span=None),
            call('lookup', span_type='TOOL', parent_span=root),
            call('retry', span_type='TOOL', parent_span=root),
        ])
        ok.end.assert_called_once_with(status='OK')
        failed.end.assert_called_once_with(status='ERROR')
        root.end.assert_called_once_with(status='ERROR')
        for obj in (sdk, root, ok, failed):
            self.assertNotIn('secret', repr(obj.mock_calls).lower())
