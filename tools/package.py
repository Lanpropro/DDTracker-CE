"""Build an author candidate from committed files, without importing the plugin."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {'plugin.py', 'plugin.json', 'LICENSE', 'NOTICE.md', 'README.md', 'CHANGELOG.md'}


def build(root, tag=None, owner=None):
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=root)

    commit = git('rev-parse', 'HEAD').decode().strip()
    files = {}
    for row in git('ls-tree', '-rz', commit).split(b'\0'):
        if not row:
            continue
        metadata, name = row.decode().split('\t', 1)
        if name not in REQUIRED | {'icon.png'} and not name.startswith(('src/', 'assets/')):
            continue
        mode, kind, oid = metadata.split()
        if mode not in ('100644', '100755') or kind != 'blob':
            raise ValueError('Only regular files are supported: ' + name)
        if any(p.startswith('.') or p == '__pycache__' for p in name.split('/')) or name.endswith('.pyc'):
            raise ValueError('Remove hidden files or Python caches: ' + name)
        files[name] = git('cat-file', 'blob', oid)
    if missing := REQUIRED - files.keys():
        raise ValueError(f'Missing files: {sorted(missing)}')
    if len(files) > 256 or sum(map(len, files.values())) > 100 * 1024 * 1024:
        raise ValueError('Too many files or package too large')
    data = json.loads(files['plugin.json'])
    plugin_id, version = data['id'], data['version']
    if not re.fullmatch('[a-z][a-z0-9_]{0,63}', plugin_id):
        raise ValueError('Invalid plugin ID')
    for number in (version, data['min_app_version']):
        if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){0,3}', number):
            raise ValueError('Invalid numeric version')
    if tag and (tag != 'v' + version or plugin_id == 'example_plugin'):
        raise ValueError('Set a unique plugin ID and match the tag to plugin.json')
    if owner and data['author'].lower() != owner.lower():
        raise ValueError('Set author to the GitHub repository owner')
    for field in ('name', 'description', 'author'):
        if not data[field].strip():
            raise ValueError('Missing ' + field)
    for field in ('permissions', 'dependencies', 'host_capabilities'):
        if not isinstance(data[field], list) or not all(isinstance(v, str) and v.strip() for v in data[field]):
            raise ValueError('Invalid ' + field)
    if 'icon' in data and (data['icon'] != 'icon.png' or 'icon.png' not in files):
        raise ValueError('Missing icon.png')
    output = root / 'dist'
    output.mkdir(exist_ok=True)
    archive = output / f'{plugin_id}-{version}.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as package:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(f'{plugin_id}/{name}')
            package.writestr(info, content, compress_type=zipfile.ZIP_DEFLATED)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / 'release.md').write_text(
        f'作者候选包，供独立测试和官方审核使用。\n\n源码提交 `{commit}`\n\n'
        f'{archive.name} · {archive.stat().st_size} bytes · SHA-256 `{digest}`\n\n'
        + files['CHANGELOG.md'].decode(), encoding='utf-8')
    return archive


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag')
    parser.add_argument('--owner')
    args = parser.parse_args()
    print(build(ROOT, args.tag, args.owner))
