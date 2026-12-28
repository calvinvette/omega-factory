"""Factory's confidential resource server. Never infer access from email or headers."""
import json
import re
import time
from urllib.parse import urlencode
from uuid import UUID

from ..jenkins.build import basic, request

CLIENT = 'omega-factory-ui'
RESOURCE = 'omega-factory'
ACTIONS = {'factory-operator': ('read', 'verify'), 'factory-viewer': ('read',)}


class AccessError(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__(status)


def actor(data, issuer, now):
    if (not isinstance(data, dict) or data.get('active') is not True or data.get('iss') != issuer
            or data.get('typ') != 'Bearer' or data.get('aud') != RESOURCE or data.get('azp') != CLIENT
            or data.get('email_verified') is not True or type(data.get('exp')) is not int or data['exp'] <= now):
        raise AccessError(401)
    try:
        sub = str(UUID(data['sub']))
        roles = data.get('realm_access', {}).get('roles', [])
    except (AttributeError, KeyError, TypeError, ValueError):
        raise AccessError(401) from None
    if sub != data['sub'] or not isinstance(roles, list) or not all(isinstance(r, str) for r in roles):
        raise AccessError(401)
    role = next((key for key in ACTIONS if key in roles), None)
    name = data.get('preferred_username')
    return {'subject': sub, 'username': name[:100] if isinstance(name, str) and name else sub,
            'role': role, 'permissions': list(ACTIONS[role]) if role else []}


def authenticate(settings, header):
    match = re.fullmatch(r'Bearer ([a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+)', header or '')
    if not match or len(header) > 16384:
        raise AccessError(401)
    issuer = settings['issuer']
    try:
        result = request('POST', issuer + '/protocol/openid-connect/token/introspect',
                         headers={**basic(RESOURCE, settings['secret']),
                                  'Content-Type': 'application/x-www-form-urlencoded'},
                         data=urlencode({'token': match[1]}).encode(), timeout=5)
        data = json.loads(result)
    except (OSError, ValueError):
        raise AccessError(503) from None
    return actor(data, issuer, time.time())


def authorize(user, action):
    if action not in ACTIONS.get(user.get('role'), ()):
        raise AccessError(403)
