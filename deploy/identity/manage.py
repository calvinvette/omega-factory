"""Optional Podman companion for the dedicated Factory development project."""
import argparse
import json
import shutil
import tempfile
from pathlib import Path
from subprocess import CalledProcessError
from time import sleep

from ..config import ROOT, env_path, load
from ..local import NETWORK, Local
from .provision import HOME, prepare

IMAGE = 'localhost/omega-factory-access:local'
NAME = 'omega-factory-access'
HERE = Path(__file__).resolve().parent


def enabled():
    return env_path() == ROOT / '.env' and (HOME / 'identity.json').is_file()


def build(runtime):
    # Never make the parent deployment directory, .env or bootstrap scripts part of the context.
    with tempfile.TemporaryDirectory() as tmp:
        context = Path(tmp)
        for name in ('Containerfile', 'security.py', 'evidence.py', 'server.py'):
            shutil.copy(HERE / name, context / name)
        shutil.copy(HERE.parent / 'jenkins' / 'build.py', context / 'build.py')
        (context / 'ui').mkdir()
        for name in ('index.html', 'app.js', 'app.css'):
            shutil.copy(HERE / 'ui' / name, context / 'ui' / name)
        runtime.run('build', '-t', IMAGE, '-f', str(context / 'Containerfile'), tmp)


def identity_network(identity):
    project = identity.pop('identityProject', 'omega-identity')
    if project not in ('omega-identity', 'omega-identity-production'):
        raise ValueError('Unknown Identity project')
    return project + '_apps'


def up(runtime):
    if runtime.engine != 'podman' or not enabled():
        raise ValueError('Connect the default local Podman deployment with omega-identity first')
    config = prepare(runtime)
    apps = identity_network(config['identity'])
    runtime.run('network', 'exists', apps)
    runtime.run('secret', 'create', '--replace', NAME, '-', input=json.dumps(config).encode(), capture_output=True)
    runtime.run('run', '-d', '--replace', '--name', NAME, '--read-only', '--restart=unless-stopped',
                '--cap-drop=all', '--security-opt=no-new-privileges', '--pids-limit=128', '--memory=192m',
                '--network', NETWORK, '--network', apps + ':alias=' + NAME,
                '--secret', NAME + ',target=factory-access,uid=65532,gid=65532,mode=0400', IMAGE)
    for _ in range(20):
        try:
            runtime.run('exec', NAME, 'python', '-B', '-c',
                        'import urllib.request as u; u.urlopen("http://127.0.0.1:8080/health",timeout=2)',
                        capture_output=True)
            print('Factory access ready at ' + config['identity']['origin'])
            return
        except CalledProcessError:
            sleep(.25)
    raise RuntimeError('Factory access failed its private health check')


def stop(runtime):
    if runtime.engine == 'podman' and env_path() == ROOT / '.env':
        runtime.run('stop', '--ignore', '--time', '20', NAME)
        runtime.run('rm', '--ignore', NAME)
        runtime.run('secret', 'rm', '--ignore', NAME)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('up', 'build', 'stop'))
    opts = parser.parse_args()
    runtime = Local(load())
    if opts.command == 'stop':
        stop(runtime)
    else:
        build(runtime)
        if opts.command == 'up':
            with runtime.connect():
                up(runtime)


if __name__ == '__main__':
    main()
