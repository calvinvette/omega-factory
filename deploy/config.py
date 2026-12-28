"""Strict, private configuration shared by local Compose and the cluster installer."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / '.env.example'


def parse(text):
    values = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line or line.startswith('#'):
            continue
        key, sep, value = line.partition('=')
        if not sep or not re.fullmatch('[A-Z][A-Z_0-9]+', key) or key in values:
            raise ValueError(f'invalid or duplicate setting on line {number}')
        values[key] = value
    return values


DEFAULTS = parse(TEMPLATE.read_text())
PRIVATE = {k for k, v in DEFAULTS.items() if v == 'GENERATE'}


def env_path():
    return Path(os.environ.get('FACTORY_ENV_FILE') or ROOT / '.env').absolute()


def browser_env(values):
    """Build exact gateway hosts and browser origins from the same validated names."""
    primary = values['PUBLIC_HOST']
    scheme = values.get('PUBLIC_SCHEME', 'http')
    if scheme not in ('http', 'https'):
        raise ValueError('PUBLIC_SCHEME must be http or https')
    if scheme == 'https' and values['BIND_HOST'] != '127.0.0.1':
        raise ValueError('HTTPS requires private backends on 127.0.0.1 and the Platform TLS gateway')
    hosts = list(dict.fromkeys([primary, '127.0.0.1', 'localhost', *values['PUBLIC_ALIASES'].split(',')]))
    for host in hosts:
        if (len(host) > 253 or any(not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                                   for label in host.split('.'))):
            raise ValueError('PUBLIC_HOST and PUBLIC_ALIASES must contain only DNS names or IPv4 addresses')
        if re.fullmatch(r'[0-9.]+', host) and ipaddress.IPv4Address(host).is_unspecified:
            raise ValueError('0.0.0.0 is a bind address. Use a reachable hostname or address for browser links.')
    plane, mlflow = values['PLANE_PORT'], values['MLFLOW_PORT']
    origins = [('http' if h in ('localhost', '127.0.0.1') else scheme) + '://' + h for h in hosts]
    return {
        'FACTORY_GATEWAY_HOSTS': ' '.join(hosts),
        'FACTORY_PLANE_AUTHORITY_RE': primary.replace('.', '[.]') + ':' + plane,
        'FACTORY_PLANE_ORIGINS': ','.join(f'{url}:{plane}' for url in origins),
        'FACTORY_MLFLOW_HOSTS': ','.join(f'{h}:{mlflow}' for h in hosts),
        'FACTORY_MLFLOW_ORIGINS': ','.join(f'{url}:{mlflow}' for url in origins),
    }


def validate(values):
    if set(values) != set(DEFAULTS):
        raise ValueError('unexpected or missing settings, compare the installation with .env.example')
    ports = [v for k, v in values.items() if k.endswith('_PORT')]
    if (any(not re.fullmatch('[1-9][0-9]{3,4}', p) or not 1024 <= int(p) <= 65535 for p in ports)
            or len(set(ports)) != len(ports)):
        raise ValueError('choose distinct unprivileged ports')
    try:
        ipaddress.IPv4Address(values['BIND_HOST'])
    except ValueError:
        raise ValueError('invalid IPv4 bind address') from None
    browser_env(values)
    if not re.fullmatch(r'[\w.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', values['PLANE_ADMIN_EMAIL']):
        raise ValueError('invalid Plane administrator email')
    if len({values[k] for k in PRIVATE}) != len(PRIVATE):
        raise ValueError('private credentials must be distinct')
    for key in PRIVATE:
        if values[key] == 'GENERATE' or not re.fullmatch('[A-Za-z0-9_-]{32,96}', values[key]):
            raise ValueError(f'{key} must be 32-96 URL-safe characters')


def load(*, setup=False, update=None):
    path = env_path()
    if path.is_symlink() or path == TEMPLATE:
        raise ValueError('choose a private regular file')
    if not path.exists() and not setup:
        raise ValueError('run make configure-setup first')
    if path.exists() and (not path.is_file() or path.stat().st_uid != os.getuid()):
        raise ValueError('configuration must be an owned regular file')
    old = path.read_text() if path.exists() else ''
    values = parse(old)
    if setup:
        # Upgrade early development installations while preserving all private values.
        for key in ('MLFLOW_MODE', 'STACK_MLFLOW_URI', 'KUBE_MLFLOW_URI'):
            values.pop(key, None)
        for key, default in DEFAULTS.items():
            if key not in values or (key in PRIVATE and values[key] == 'GENERATE'):
                values[key] = secrets.token_hex(24) if key in PRIVATE else default
    if update:
        key, val = update
        if key in PRIVATE or key not in DEFAULTS:
            raise ValueError('only public settings can be updated through the command line')
        values[key] = val
    validate(values)
    if setup or update:
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as tmp:
            for line in TEMPLATE.read_text().splitlines():
                key = line.partition('=')[0]
                print(f'{key}={values[key]}' if key in DEFAULTS else line, file=tmp)
        try:
            if old:
                os.replace(tmp.name, path)
            elif path.exists():
                raise ValueError('refusing to replace an empty configuration file')
            else:
                os.link(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    if stat.S_IMODE(path.stat().st_mode) != 0o600:
        raise ValueError('use mode 0600 for the configuration file')
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('setup')
    commands.add_parser('status')
    change = commands.add_parser('update')
    change.add_argument('-k', '--key', required=True)
    change.add_argument('-v', '--value', required=True)
    args = parser.parse_args()
    try:
        update = (args.key, args.value) if args.action == 'update' else None
        values = load(setup=args.action == 'setup', update=update)
        print(f'Factory configuration ready, {len(PRIVATE)} private settings, dedicated MLflow on port {values["MLFLOW_PORT"]}')
    except (ValueError, OSError) as error:
        parser.error(str(error))
