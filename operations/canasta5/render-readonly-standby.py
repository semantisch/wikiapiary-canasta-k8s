#!/usr/bin/env python3
"""Prepare the old runtime for read-only service during the database migration."""
from pathlib import Path
import subprocess
import yaml

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'artifacts'
OUT.mkdir(exist_ok=True)
values = yaml.safe_load((ROOT/'values/prod.yaml').read_text())
assert values['image']['tag'] == '3.5.34@sha256:4f80bcc051a55cd58a28a53406494bb0ada0907292444d10394d453b89b75a0a'
values['phpRuntime'] = {'version':'8.2'}
values['db']['hostOverride'] = 'db-canasta3'
values['configData']['env'].update(MW_ENABLE_JOB_RUNNER='false',MW_ENABLE_SITEMAP='false')
web = values['configData']['web']
web['settings--wikis--main--99DbOverride.php'] = web['settings--wikis--main--99DbOverride.php'].replace('10.43.137.104','db-canasta3')
web['settings--wikis--main--99UpgradeReadOnly.php'] = '''<?php
$wgReadOnly = 'Editing is temporarily paused while WikiApiary is upgraded.';
$wgEnableEmail = false;
$wgEnableUserEmail = false;
'''
path = OUT/'readonly-standby-values.yaml'
path.write_text(yaml.safe_dump(values,sort_keys=False))
docs = list(yaml.safe_load_all(subprocess.check_output([
    'helm','template','canasta-wikiapiary-live',str(ROOT/'charts/canasta'),'-f',str(path)],text=True)))
deployment = next(d for d in docs if d and d['kind']=='Deployment' and d['metadata']['name'].endswith('-web'))
spec = deployment['spec']['template']['spec']
needed = {v['configMap']['name'] for v in spec.get('volumes',[]) if 'configMap' in v}
for container in spec.get('containers',[])+spec.get('initContainers',[]):
    needed.update(s['configMapRef']['name'] for s in container.get('envFrom',[]) if 'configMapRef' in s)
resources = [d for d in docs if d and d['kind']=='ConfigMap' and d['metadata']['name'] in needed]
service = next(d for d in docs if d and d['kind']=='Service' and d['metadata']['name']=='db')
service['metadata']['name'] = 'db-canasta3'
resources.extend([service,deployment])
assert all(d['kind'] in ('ConfigMap','Service','Deployment') for d in resources)
assert len([d for d in resources if d['kind']=='Deployment']) == 1
assert not any(d['metadata']['name']=='db' for d in resources)
(OUT/'readonly-standby.yaml').write_text(yaml.safe_dump_all(resources,sort_keys=False))
print('Rendered old-runtime read-only web resources and a separate database alias. Nothing was applied.')
