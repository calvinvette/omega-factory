"""Optional browser regression. No live credentials or network requests."""
import os
from pathlib import Path
import unittest
from urllib.parse import urlsplit

UI = Path(__file__).resolve().parents[1] / 'deploy' / 'identity' / 'ui'
ORIGIN = 'https://factory.example.test:8445'
NAMES = ['GitLab', 'Jenkins', 'Nexus', 'MLflow', 'Plane', 'Argo CD']


@unittest.skipUnless(os.getenv('FACTORY_TEST_BROWSER') == '1', 'set FACTORY_TEST_BROWSER=1 with Playwright')
class VerificationUI(unittest.TestCase):
    def test_verification_follows_the_requested_revision(self):
        from playwright.sync_api import sync_playwright, expect
        requested = 'a' * 40
        head = requested
        build = 7
        queued = []

        def fixture(route):
            path = urlsplit(route.request.url).path
            if path in ('/', '/app.js', '/app.css'):
                route.fulfill(path=UI / (path[1:] or 'index.html'))
            elif path == '/keycloak.js':
                route.fulfill(content_type='text/javascript', body='''export default class {
                    subject = 'test'; authenticated = true; token = 'fixture';
                    async init() { return true } async updateToken() {}
                }''')
            elif path == '/api/config':
                route.fulfill(json={'issuer': 'https://factory.example.test:8443/realms/omega',
                                    'hostui': 'https://factory.example.test:3000', 'origin': ORIGIN,
                                    'clientId': 'omega-factory-ui', 'tools': [ORIGIN] * len(NAMES)})
            elif path == '/api/me':
                route.fulfill(json={'subject': 'test', 'username': 'Example', 'permissions': ['read', 'verify']})
            elif path == '/api/evidence':
                route.fulfill(json={'revision': head, 'build': build, 'running': False, 'checkedAt': 120,
                                    'checks': [{'ok': True, 'name': n, 'detail': 'Ready'} for n in NAMES]})
            elif path == '/api/verify':
                queued.append(route.request.post_data_json['revision'])
                route.fulfill(status=202, json={'queued': queued[-1]})
            else:
                route.abort()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                page.route('**/*', fixture)
                page.goto(ORIGIN)
                for next_head, message in [('b' * 40, 'main changed'), ('b' * 40, 'Verification completed')]:
                    page.locator('#verify').click()
                    expect(page.locator('#notice')).to_contain_text('Waiting for Jenkins')
                    expect(page.locator('#refresh')).to_be_enabled()
                    self.assertEqual(queued[-1], head)
                    head = next_head
                    build += 1
                    page.locator('#refresh').click()
                    expect(page.locator('#notice')).to_contain_text(message)
                    expect(page.locator('#verify')).to_be_enabled()
                self.assertEqual(queued, [requested, 'b' * 40])
            finally:
                browser.close()
