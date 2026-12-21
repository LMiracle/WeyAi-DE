"""Render the two production manifests from RC.4 pins and verified host descriptors."""
import json
import re
import subprocess
from pathlib import Path


def digest(value):
    if not re.fullmatch('sha256:[0-9a-f]{64}', value):
        raise ValueError('invalid image digest')
    return value


def resolve(expected, local):
    expected, local = digest(expected), digest(local)
    result = subprocess.check_output(['docker','image','inspect','-f','{{.Id}} {{.Os}}/{{.Architecture}}',local],text=True)
    if result.strip()!=local+' linux/amd64':
        raise ValueError('wrong platform or image ID')
    if local != expected:
        manifest=json.loads(subprocess.check_output(['ctr','-n','moby','content','get',local]))
        if manifest['config']['digest'] != expected:
            raise ValueError('archive config does not match local OCI manifest')
    return local


def render(template, pins, actual):
    for role, expected in pins.items():
        if expected in template:
            template=template.replace(digest(expected),digest(actual[role]))
    return template


if __name__=='__main__':
    import argparse
    cli=argparse.ArgumentParser(description='Read-only: emit a verified Compose file on stdout')
    cli.add_argument('role',choices=('control','node'))
    cli.add_argument('worker',help='verified worker image ID from the execution host')
    cli.add_argument('--path',type=Path,default=Path('/data/weyai-de'))
    args=cli.parse_args()
    src=Path(__file__).parent
    pins=json.loads((src.parent/'rc4/images.json').read_text())
    roles=('im','member','server') if args.role=='control' else ('server','candidate')
    actual={role:resolve(pins[role],(args.path/('pin-'+role)).read_text().strip()) for role in roles}
    if args.role=='node' and actual['candidate']!=args.worker:
        raise ValueError('different worker digest')
    actual['candidate']=digest(args.worker)
    print(render((src/(args.role+'.yaml')).read_text(),pins,actual))
