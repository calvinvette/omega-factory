"""Factory access uses project-specific observers even in development."""
import unittest

from deploy.config import PRIVATE, ROOT


class Observers(unittest.TestCase):
    def test_observers_are_not_administrators(self):
        self.assertTrue({'JENKINS_READER_PASSWORD', 'NEXUS_READER_PASSWORD', 'PLANE_READER_TOKEN'} <= PRIVATE)
        init = (ROOT / 'deploy/jenkins/init.groovy').read_text()
        self.assertNotIn('FullControlOnceLoggedIn', init)
        self.assertIn("permissions.add(Jenkins.ADMINISTER, PermissionEntry.user('admin'))", init)
        self.assertIn('permissions.add(Jenkins.READ, reader)', init)
        self.assertIn('(Item.READ): [reader]', init)
        self.assertNotIn('Item.BUILD', init)
        self.assertNotIn('Item.CONFIGURE', init)
        self.assertIn('matrix-auth ', (ROOT / 'deploy/jenkins/plugins.lock').read_text())
