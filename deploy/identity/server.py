"""Small same-origin application behind the Identity edge. No public maintenance proxy."""
import json
import re
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Thread
from urllib.parse import urlsplit

from .evidence import FAILURES, Evidence
from .security import CLIENT, AccessError, authenticate, authorize

PUBLIC = {'/deprecations.js': ('deprecations.js', 'text/javascript'),
          '/keycloak-dpop.js': ('keycloak-dpop.js', 'text/javascript'),
          '/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
          '/app.css': ('app.css', 'text/css'), '/keycloak.js': ('keycloak.js', 'text/javascript')}
STATIC = Path(__file__).with_name('ui')


class Handler(BaseHTTPRequestHandler):
    server: 'Server'
    server_version = 'Factory'
    sys_version = ''
    timeout = 12

    def log_message(self, *_args):
        # Never log query strings, authentication headers, codes or upstream errors.
        pass

    def respond(self, status, body, mime='application/json'):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        issuer = urlsplit(self.server.identity['issuer']).netloc
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'private, no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; object-src 'none'; base-uri 'none'; "
                         f"frame-ancestors 'none'; frame-src https://{issuer}; form-action 'self' https://{issuer}; "
                         f"connect-src 'self' https://{issuer}")
        self.end_headers()
        self.wfile.write(body)

    def dispatch(self):
        path = urlsplit(self.path).path
        app = self.server
        if self.command == 'GET':
            if path in PUBLIC:
                file, mime = PUBLIC[path]
                self.respond(200, (STATIC / file).read_bytes(), mime)
                return
            if path == '/health':
                self.respond(200, {'ready': True})
                return
            if path == '/api/config':
                self.respond(200, {k: app.identity[k] for k in ('issuer', 'hostui', 'tools', 'origin')}
                             | {'clientId': CLIENT})
                return
        action = {('GET', '/api/me'): 'profile', ('GET', '/api/evidence'): 'read',
                  ('POST', '/api/verify'): 'verify'}.get((self.command, self.path))
        if not action:
            raise AccessError(404)
        if 'Transfer-Encoding' in self.headers or len(self.headers.get_all('Authorization') or []) != 1:
            raise AccessError(401)
        if action == 'verify' and self.headers.get_all('Origin') != [app.identity['origin']]:
            raise AccessError(403)
        user = authenticate(app.identity, self.headers['Authorization'])
        if action == 'profile':
            self.respond(200, user)
            return
        authorize(user, action)
        if action == 'read':
            self.respond(200, app.evidence.snapshot())
            return
        try:
            length, = self.headers.get_all('Content-Length') or []
            if not 0 < int(length) <= 256 or self.headers.get_content_type() != 'application/json':
                raise ValueError()
            data = json.loads(self.rfile.read(int(length)))
            if (not isinstance(data, dict) or set(data) != {'revision'}
                    or not re.fullmatch('[0-9a-f]{40}', data['revision'])):
                raise ValueError()
        except (TypeError, ValueError):
            raise AccessError(400) from None
        result = app.evidence.verify(data['revision'])
        print(json.dumps({'action': 'factory.verify', 'sub': user['subject'], **result}), flush=True)
        self.respond(202, result)

    def do_GET(self):
        try:
            self.dispatch()
        except AccessError as err:
            self.respond(err.status, {'status': err.status})
        except FAILURES:
            self.respond(503, {'status': 503})

    do_POST = do_GET


class Server(ThreadingHTTPServer):
    def __init__(self, address, config):
        self.identity = config['identity']
        self.evidence = Evidence(config['services'])
        self.slots = BoundedSemaphore(32)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        print('Request failed', type(sys.exc_info()[1]).__name__, file=sys.stderr)


if __name__ == '__main__':
    settings = json.loads(Path('/run/secrets/factory-access').read_text())
    with Server(('0.0.0.0', 8080), settings) as server:
        signal.signal(signal.SIGTERM, lambda *_: Thread(target=server.shutdown, daemon=True).start())
        server.serve_forever()
