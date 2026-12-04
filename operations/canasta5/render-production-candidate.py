#!/usr/bin/env python3
"""Prepare private candidate resources without changing any public service selector."""
import copy
from pathlib import Path
import subprocess
import yaml

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'artifacts'
OUT.mkdir(exist_ok=True)
documents = list(yaml.safe_load_all(subprocess.check_output([
    'helm','template','canasta-wikiapiary',str(ROOT/'charts/canasta'),
    '-f',str(ROOT/'values/prod.yaml'),'-f',str(ROOT/'values/canasta5-rc2.yaml')],text=True)))
namespace = 'canasta-wikiapiary-live'
configmaps = {d['metadata']['name']:copy.deepcopy(d) for d in documents if d and d['kind']=='ConfigMap'}
names = {name:name+'-candidate' for name in configmaps}
for name, resource in configmaps.items():
    resource['metadata']['name'] = names[name]
    resource['metadata'].pop('annotations',None)
    if 'settings--wikis--main--99DbOverride.php' in resource.get('data',{}):
        resource['data']['settings--wikis--main--99DbOverride.php'] = resource['data']['settings--wikis--main--99DbOverride.php'].replace('10.43.137.104','db-canasta5')
        resource['data']['settings--wikis--main--99UpgradeReadOnly.php'] = '''<?php
$wgReadOnly = getenv('WIKIAPIARY_SCHEMA_UPDATER') === 'true'
    ? false : 'Editing is temporarily paused while WikiApiary is upgraded.';
$wgEnableEmail = false;
$wgEnableUserEmail = false;
$wgCachePrefix = 'wikiapiary_canasta5_candidate';
$wgCookiePrefix = 'wikiapiary_canasta5_candidate';
$wgPingback = false;
'''
    if name.endswith('-env'):
        resource['data'].update(MW_ENABLE_JOB_RUNNER='false',MW_ENABLE_SITEMAP='false')
    if name.endswith('-db-config'):
        resource['data']['my.cnf'] = resource['data']['my.cnf'].replace('innodb_buffer_pool_size = 6G','innodb_buffer_pool_size = 4G')
        resource['data']['my.cnf'] += '\nmyisam_sort_buffer_size = 1G\n'

configmaps['upgrade-tools'] = {'apiVersion':'v1','kind':'ConfigMap',
    'metadata':{'name':'canasta5-upgrade-tools','namespace':namespace},
    'data':{'prepare-search-migration.php':(ROOT/'operations/canasta5/prepare-search-migration.php').read_text()}}


def private_spec(kind, suffix):
    resource = next(d for d in documents if d and d['kind']==kind and d['metadata']['name'].endswith(suffix))
    spec = copy.deepcopy(resource['spec']['template']['spec'])
    spec['automountServiceAccountToken'] = False
    spec['restartPolicy'] = 'Never'
    for volume in spec.get('volumes',[]):
        if volume.get('configMap',{}).get('name') in names:
            volume['configMap']['name'] = names[volume['configMap']['name']]
    for container in spec.get('containers',[])+spec.get('initContainers',[]):
        for source in container.get('envFrom',[]):
            if source.get('configMapRef',{}).get('name') in names:
                source['configMapRef']['name'] = names[source['configMapRef']['name']]
        for item in container.get('env',[]):
            if item['name'] == 'MYSQL_HOST':
                item['value'] = 'db-canasta5'
    return spec


db = private_spec('StatefulSet','-db')
db['restartPolicy'] = 'Always'
db['terminationGracePeriodSeconds'] = 120
db['containers'][0]['resources'] = {'requests':{'cpu':'500m','memory':'2Gi'},'limits':{'cpu':'3','memory':'8Gi'}}
db_label = {'app':'wikiapiary-canasta5-candidate-db'}
database = {'apiVersion':'v1','kind':'Pod','metadata':{'name':'canasta5-candidate-db','namespace':namespace,'labels':db_label},'spec':db}
service = {'apiVersion':'v1','kind':'Service','metadata':{'name':'db-canasta5','namespace':namespace},
           'spec':{'selector':db_label,'ports':[{'name':'mysql','port':3306,'targetPort':3306}]}}
web = private_spec('Deployment','-web')
web['initContainers'] = [c for c in web['initContainers'] if c['name']!='wait-for-db']
container = web['containers'][0]
# Rehearsed extensions remain separate from the old installation's mounts.
# Background cache-warming queues and caches must not cross the database fence.
for volume in web['volumes']:
    if volume['name'] == 'user-extensions':
        volume['persistentVolumeClaim'] = {'claimName':'wikiapiary-db-canasta5'}
    elif volume['name'] == 'cache-warm':
        volume.pop('persistentVolumeClaim')
        volume['emptyDir'] = {}
for mount in container['volumeMounts']:
    if mount['name'] == 'user-extensions':
        mount['subPath'] = 'candidate-extensions'
    if mount['name'] in ('images','user-extensions','user-skins','public-assets'):
        mount['readOnly'] = True
container['envFrom'] = [source for source in container.get('envFrom',[]) if 'secretRef' not in source]
container['name'] = 'updater'
container['env'].append({'name':'WIKIAPIARY_SCHEMA_UPDATER','value':'true'})
container['command'] = ['/bin/bash','-c']
container['args'] = ['''set -eu
/create-symlinks.sh
mkdir -p /mediawiki/cache/main
chown -R www-data:www-data /mediawiki/config /mediawiki/cache
cd /var/www/mediawiki/w
printf "require '/upgrade-tools/prepare-search-migration.php';\\n" | php maintenance/run.php eval --wiki=main > /upgrade/production-search-preparation.log 2>&1
set +e
runuser -u www-data -- php maintenance/run.php update --wiki=main --quick --skip-optimize > /upgrade/production-schema.log 2>&1
result=$?
printf '%s\\n' "$result" > /upgrade/production-schema.exit.tmp
mv /upgrade/production-schema.exit.tmp /upgrade/production-schema.exit
exit "$result"
''']
for key in ('startupProbe','readinessProbe','livenessProbe','lifecycle'):
    container.pop(key,None)
container['resources'] = {'requests':{'cpu':'250m','memory':'512Mi'},'limits':{'cpu':'2','memory':'2Gi'}}
container['volumeMounts'].append({'name':'upgrade-log','mountPath':'/upgrade','subPath':'operations'})
container['volumeMounts'].append({'name':'upgrade-tools','mountPath':'/upgrade-tools','readOnly':True})
web['volumes'].append({'name':'upgrade-log','persistentVolumeClaim':{'claimName':'wikiapiary-db-canasta5'}})
web['volumes'].append({'name':'upgrade-tools','configMap':{'name':'canasta5-upgrade-tools'}})
job = {'apiVersion':'batch/v1','kind':'Job','metadata':{'name':'canasta5-production-schema','namespace':namespace},
       'spec':{'backoffLimit':0,'template':{'metadata':{'labels':{'app':'wikiapiary-canasta5-updater'}},'spec':web}}}
assert database['spec']['volumes'][0]['persistentVolumeClaim']['claimName'] == 'wikiapiary-db-canasta5'
assert service['spec']['selector'] == {'app':'wikiapiary-canasta5-candidate-db'}
assert not any('app.kubernetes.io/component' in r['metadata'].get('labels',{}) for r in [database,job])
# Separate files require explicit ordered execution after the final checkpoint.
(OUT/'candidate-configmaps.yaml').write_text(yaml.safe_dump_all(configmaps.values(),sort_keys=False))
(OUT/'candidate-database.yaml').write_text(yaml.safe_dump_all([service,database],sort_keys=False))
(OUT/'candidate-schema-job.yaml').write_text(yaml.safe_dump(job,sort_keys=False))
print('Rendered private candidate database and durable updater. No resources were applied.')
