"""Exercise recovery paths without administrator credentials or a shared cluster."""
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError

from deploy import bootstrap
from deploy.config import ROOT
from deploy.jenkins import build
from deploy.k8s.cluster import Cluster

SHA = 'a' * 40
DIGEST = 'b' * 64


class Recovery(unittest.TestCase):
    def test_replay_only_finishes_one_active_matching_running_run(self):
        for status, source, lifecycle, count, updates in [
            ('RUNNING', build.PROJECT, 'active', 1, 1), ('FINISHED', build.PROJECT, 'active', 1, 0),
            ('FAILED', build.PROJECT, 'active', 1, None), ('KILLED', build.PROJECT, 'active', 1, None),
            ('RUNNING', 'other', 'active', 1, None), ('RUNNING', build.PROJECT, 'deleted', 1, None),
            ('RUNNING', build.PROJECT, 'active', 2, None),
        ]:
            with self.subTest(status=status, source=source, lifecycle=lifecycle, count=count):
                tags = {'mlflow.source.git.commit': SHA, 'mlflow.source.name': source, 'factory.sha256': DIGEST}
                run = {'info': {'experiment_id': '1', 'run_id': 'r', 'status': status, 'lifecycle_stage': lifecycle},
                       'data': {'tags': [{'key': k, 'value': v} for k, v in tags.items()]}}
                replies = [json.dumps({'experiment': {'experiment_id': '1'}}), json.dumps({'runs': [run] * count}), '{}']
                with patch.object(build, 'request', side_effect=replies) as request:
                    if updates is None:
                        with self.assertRaises(ValueError):
                            build.tracking('http://factory-mlflow:5000', SHA, {}, DIGEST)
                    else:
                        self.assertEqual(build.tracking('http://factory-mlflow:5000', SHA, {}, DIGEST), 'r')
                self.assertEqual(request.call_count, 2 + (updates or 0))
                if updates:
                    self.assertEqual(request.call_args.kwargs['data']['status'], 'FINISHED')

    def test_hook_requires_both_a_valid_match_and_a_rejected_token(self):
        runtime = Mock(values={'GITLAB_WEBHOOK_TOKEN': 'expected'})
        runtime.url.return_value = 'http://jenkins:8080'
        denied = HTTPError('http://jenkins', 404, 'missing', {}, None)
        matched = json.dumps({'jobs': {'factory-verify': {
            'triggered': True, 'id': 0, 'resolvedVariables': {'REVISION': SHA, 'GIT_REF': 'refs/heads/main',
                                                              'PROJECT_PATH': build.PROJECT, 'EVENT': 'push'},
        }}})
        with patch.object(bootstrap, 'request', side_effect=[matched, denied]) as send:
            bootstrap.check_hook(runtime, SHA)
        good, bad = send.call_args_list
        self.assertEqual(good.args, bad.args)
        self.assertEqual(good.kwargs['data'], bad.kwargs['data'])
        self.assertEqual(good.kwargs['data']['after'], SHA)
        for call in (good, bad):
            self.assertEqual(call.kwargs['headers']['gwt-dry-run'], 'true')
        self.assertNotEqual(good.kwargs['headers']['X-Gitlab-Token'], bad.kwargs['headers']['X-Gitlab-Token'])
        for replies in ([denied], ['{}'], [matched, matched]):
            with patch.object(bootstrap, 'request', side_effect=replies), self.assertRaises((HTTPError, ValueError)):
                bootstrap.check_hook(runtime, SHA)

    def test_forward_continues_consuming_kubectl_output_after_readiness(self):
        render = Mock(namespace='factory', public={'JENKINS_PORT': '8180'},
                      settings={'forward': {'jenkins': 'jenkins'}, 'ports': {'jenkins': 8080}})
        render.ns.return_value = 'factory'
        cluster = Cluster('isolated', render)
        with tempfile.TemporaryDirectory() as directory:
            completed = Path(directory) / 'complete'
            # Write much more than one pipe buffer before reporting success.
            cluster.command = [sys.executable, '-u', '-c',
                               "import pathlib, signal, sys\n"
                               "print('Forwarding from 127.0.0.1:8180 -> 8080')\n"
                               "sys.stdout.write('Handling connection for 8180\\n' * 131072)\n"
                               "pathlib.Path(sys.argv[1]).touch()\nsignal.pause()", str(completed)]
            with cluster.forward() as processes:
                deadline = time.monotonic() + 3
                while not completed.exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(completed.exists(), 'undrained kubectl output blocked the forward')
            self.assertIsNotNone(processes[0].poll())

    def test_plane_rejects_promoted_bot_before_using_token(self):
        for drift in ('workspace', 'project', 'instance', 'superuser', None):
            with self.subTest(drift=drift):
                db, license_models = MagicMock(), MagicMock()
                owner = Mock(username='factory-operator', id=1)
                bot = Mock(username='factory-jenkins', is_active=True, is_staff=False, is_superuser=drift == 'superuser')
                db.User.objects.filter.return_value.first.side_effect = [owner, bot]
                db.Workspace.objects.get_or_create.return_value = Mock(id=2, owner_id=1), False
                db.Project.objects.get_or_create.return_value = Mock(), False
                db.Profile.objects.get_or_create.return_value = Mock(is_onboarded=True), False
                admins = license_models.InstanceAdmin.objects
                admins.filter.side_effect = lambda user, **kw: Mock(exists=lambda: user is owner or drift == 'instance')
                for model, level in [(db.WorkspaceMember, 'workspace'), (db.ProjectMember, 'project')]:
                    model.objects.get_or_create.side_effect = [(Mock(role=20, is_active=True), False),
                                                              (Mock(role=20 if drift == level else 15, is_active=True), False)]
                token = db.APIToken.objects.get_or_create
                token.return_value = Mock(token='plane_api_token', workspace_id=2, is_active=True), False
                modules = {'django.core.cache': Mock(), 'django.db': Mock(transaction=Mock(atomic=lambda f: f)),
                           'plane.db.models': db, 'plane.license.models': license_models}
                config = dict(PLANE_ADMIN_EMAIL='x', PLANE_ADMIN_PASSWORD='a', PLANE_BOT_PASSWORD='b', PLANE_API_TOKEN='token')
                with patch.dict(sys.modules, modules), patch('sys.stdin', io.StringIO(json.dumps(config))):
                    if drift:
                        with self.assertRaises(ValueError):
                            runpy.run_path(str(ROOT / 'deploy/plane.py'))
                        token.assert_not_called()
                    else:
                        runpy.run_path(str(ROOT / 'deploy/plane.py'))
                        token.assert_called_once()
