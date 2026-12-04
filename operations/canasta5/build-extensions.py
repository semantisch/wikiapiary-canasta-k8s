#!/usr/bin/env python3
"""Build the pinned persistent extensions without changing a running installation."""
import argparse
import hashlib
import io
import pathlib
import shutil
import subprocess
import tarfile
import urllib.request
import yaml

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--output', type=pathlib.Path, required=True)
p.add_argument('--composer-phar', type=pathlib.Path, required=True)
args = p.parse_args()
base = pathlib.Path(__file__).resolve().parent
args.output.mkdir(parents=True,exist_ok=False)
sources = args.output/'extensions'
sources.mkdir()
for name, lock in yaml.safe_load((base/'extensions.lock.yaml').read_text()).items():
    repository = lock['repository'].removeprefix('https://github.com/')
    url = f'https://api.github.com/repos/{repository}/tarball/{lock["revision"]}'
    data = urllib.request.urlopen(url,timeout=60).read()
    assert hashlib.sha256(data).hexdigest()==lock['archive_sha256'], name
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as archive:
        members = archive.getmembers()
        prefix = members[0].name.split('/')[0]
        for member in members:
            member.name = name + member.name[len(prefix):]
        archive.extractall(sources,members=members,filter='data')
runtime = args.output/'translate-runtime'
runtime.mkdir()
shutil.copy2(base/'translate-runtime.json',runtime/'composer.json')
shutil.copy2(base/'translate-runtime.lock',runtime/'composer.lock')
subprocess.run(['php',str(args.composer_phar.resolve()),'install','--no-dev','--no-interaction','--no-scripts','--no-plugins','--prefer-dist','--working-dir='+str(runtime)],check=True)
shutil.copytree(runtime/'vendor',sources/'Translate/vendor')
target = args.output/'extensions-rc2.tar.gz'
with tarfile.open(target,'w:gz') as archive:
    for path in sorted(sources.iterdir()):
        archive.add(path,arcname=path.name)
print(target,hashlib.sha256(target.read_bytes()).hexdigest())
