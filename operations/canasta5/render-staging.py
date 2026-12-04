#!/usr/bin/env python3
"""Render an isolated full-data rehearsal. No live volumes or endpoints are used."""
import copy
import pathlib
import subprocess
import yaml

root = pathlib.Path(__file__).resolve().parents[2]
artifacts = root / 'artifacts'
node = {'kubernetes.io/hostname': 'dobriyai-hosting-3'}
v = yaml.safe_load((root / 'values/prod.yaml').read_text())
v['instance']['id'] = 'wikiapiary-rc2'
v['site'] = {'primaryHost': 'localhost', 'additionalHosts': []}
v['argocd'] = {'repoURL': ''}
v['ingress'] = {'enabled': False, 'edge': {'enabled': False}, 'bunkerweb': {'enabled': False}}
v['sharedNfs'] = {'enabled': False}
v['mail'] = {'existingSecret': ''}
v['cacheWarmer'].update(enabled=False, workerEnabled=False, suspend=True, backgroundSuspend=True)
v['jobrunner']['enabled'] = False
v['web'].update(replicaCount=0, nodeSelector=node, spreadAcrossNodes=False)
v['web']['resources'] = {'requests': {'cpu':'250m','memory':'512Mi'}, 'limits': {'cpu':'2','memory':'2Gi'}}
for key in ('caddy', 'varnish', 'redis'):
    v[key].update(nodeSelector=node, replicaCount=1, spreadAcrossNodes=False)
v['varnish'].update(storageSize='128M', warmHomepageBeforeReady=False, resources={'requests':{'cpu':'100m','memory':'256Mi'},'limits':{'cpu':'500m','memory':'512Mi'}})
v['redis']['nodeSelector']={'kubernetes.io/hostname':'dobriyai-hosting-13'}
v['db'].update(nodeSelector=node, hostOverride='db', image='mariadb:11.4@sha256:611a2fcc5fa7c6ceb8644c6f74b25ede004ff6c3a6b38c8f8c23d3bbf6c26430')
v['db']['resources'] = {'requests': {'cpu':'500m','memory':'2Gi'}, 'limits': {'cpu':'3','memory':'4Gi'}}
v['elasticsearch'].update(nodeSelector={'kubernetes.io/hostname':'dobriyai-hosting-13'}, javaOpts='-Xms512m -Xmx512m', storage='10Gi')
v['elasticsearch']['resources'] = {'requests': {'cpu':'100m','memory':'768Mi'}, 'limits': {'cpu':'1','memory':'1500Mi'}}
v['elasticsearch']['enabled'] = False
v['imagePullSecrets'] = []
for p in v['persistence'].values():
    p.update(storageClass='local-path', accessMode='ReadWriteOnce', volumeName='')
v['configData']['db']['my.cnf'] = v['configData']['db']['my.cnf'].replace('innodb_buffer_pool_size = 6G','innodb_buffer_pool_size = 2G')
web = v['configData']['web']
web['settings--wikis--main--99DbOverride.php'] = web['settings--wikis--main--99DbOverride.php'].replace('10.43.137.104','db')
web['settings--wikis--main--99StagingIsolation.php'] = '''<?php
$wgServer = 'https://localhost:4296';
$wgCanonicalServer = $wgServer;
$wgCookieDomain = '';
$wgCookiePrefix = 'wikiapiary_rc2';
$smwgNamespace = 'http://wikiapiary.com/wiki/Special:URIResolver/';
$wgSMTP = [ 'host' => 'smtp-capture', 'port' => 1025, 'auth' => false ];
$wgEnableEmail = true;
$wgEnableUserEmail = true;
$wgPasswordSender = 'wikiapiary@staging.invalid';
$wgEmergencyContact = 'wikiapiary@staging.invalid';
$wgPingback = false;
$wgShowExceptionDetails = true;
$wgShowDBErrorBacktrace = true;
'''
v['configData']['env'].update(MW_ENABLE_JOB_RUNNER='false', MW_ENABLE_SITEMAP='false')
values = artifacts / 'staging-values.yaml'
values.write_text(yaml.safe_dump(v, sort_keys=False))
rendered = subprocess.check_output(['helm','template','wikiapiary-rc2',str(root/'charts/canasta'),'-f',str(values),'-f',str(root/'values/canasta5-rc2.yaml')],text=True)
docs = []
subpaths = {'images':'shared/images','user-extensions':'shared/extensions','user-skins':'shared/skins','public-assets':'shared/public-assets','cache-warm':'shared/cache-warm','db-data':'data'}
for d in yaml.safe_load_all(rendered):
    if not d or d['kind'] in ('PersistentVolumeClaim','PersistentVolume','Ingress','Application','NetworkPolicy'):
        continue
    assert d['metadata'].get('namespace') == 'canasta-wikiapiary-rc2', d['metadata']
    if d['kind'] in ('Deployment','StatefulSet'):
        spec = d['spec']['template']['spec']
        if d['metadata']['name'].endswith('-opensearch'):
            spec['nodeSelector'] = {'kubernetes.io/hostname': 'dobriyai-hosting-13'}
        if d['metadata']['name'].endswith('-db'):
            d['spec'].pop('volumeClaimTemplates',None)
            if not any(x['name']=='db-data' for x in spec.get('volumes',[])):
                spec.setdefault('volumes',[]).append({'name':'db-data','persistentVolumeClaim':{'claimName':'rc2-data'}})
            d['spec']['replicas'] = 0  # Start only after backup preparation succeeds.
        for volume in spec.get('volumes',[]):
            if volume['name'] in subpaths and 'persistentVolumeClaim' in volume:
                volume['persistentVolumeClaim'] = {'claimName':'rc2-data'}
        for c in spec.get('containers',[]) + spec.get('initContainers',[]):
            for mount in c.get('volumeMounts',[]):
                if mount['name'] in subpaths:
                    # Preserve nested subPath mounts only for ConfigMaps, never live files.
                    if mount['name'] == 'db-data' and mount['mountPath'] == '/volume':
                        mount.pop('subPath',None)
                    elif mount['name'] == 'db-data' and mount['mountPath'] == '/var/lib/mysql-temp':
                        mount['subPath'] = 'temporary'
                    else:
                        mount['subPath'] = subpaths[mount['name']]
                    mount['name'] = 'rc2-data'
        # A PVC is one volume per pod, with several subPath mounts.
        shared = [x for x in spec.get('volumes',[]) if x['name'] in subpaths and 'persistentVolumeClaim' in x]
        if shared:
            spec['volumes'] = [x for x in spec['volumes'] if x not in shared]
            spec['volumes'].append({'name':'rc2-data','persistentVolumeClaim':{'claimName':'rc2-data'}})
    docs.append(d)
out = yaml.safe_dump_all(docs,sort_keys=False)
assert '10.43.137.104' not in out
assert 'wikiapiary-live-rwx' not in out
assert 'namespace: canasta-wikiapiary-live' not in out
(artifacts/'staging.yaml').write_text(out)
web_deployment = next(d for d in docs if d['kind']=='Deployment' and d['metadata']['name'].endswith('-web'))
shell_spec = copy.deepcopy(web_deployment['spec']['template']['spec'])
shell_spec['initContainers'] = [c for c in shell_spec['initContainers'] if c['name']!='wait-for-db']
container = shell_spec['containers'][0]
container['command'] = ['/bin/bash','-c','/create-symlinks.sh; mkdir -p /mediawiki/cache/main; chown -R www-data:www-data /mediawiki/config /mediawiki/cache; exec sleep infinity']
for key in ('startupProbe','readinessProbe','livenessProbe','lifecycle'):
    container.pop(key,None)
pod = {'apiVersion':'v1','kind':'Pod','metadata':{'name':'rc2-migrator','namespace':'canasta-wikiapiary-rc2'},'spec':shell_spec}
(artifacts/'migrator.yaml').write_text(yaml.safe_dump(pod,sort_keys=False))
baseline = copy.deepcopy(pod)
baseline['metadata']['name'] = 'rc2-baseline'
c = baseline['spec']['containers'][0]
c['image'] = v['image']['repository'] + ':' + v['image']['tag']
for mount in c['volumeMounts']:
    mount['mountPath'] = mount['mountPath'].replace('/etc/php/8.4/','/etc/php/8.2/')
    if mount.get('subPath')=='shared/extensions':
        mount['subPath']='shared/extensions-canasta3'
(artifacts/'baseline.yaml').write_text(yaml.safe_dump(baseline,sort_keys=False))
print(f'Rendered {len(docs)} isolated staging resources, database and web initially stopped')
