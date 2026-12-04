#!/usr/bin/env python3
"""Exercise the durable semantic index worker only on the migrated clone."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import time
import yaml

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'artifacts'
CRAWLER = ROOT.parent/'wikibees-canasta5-20261204'
sys.path.insert(0,str(CRAWLER/'scripts'))
from deploy_index_batch import build_resources
from deploy_semantic_outbox import build_outbox
from run_index_fleet import validate_receipt

K = ['kubectl','--kubeconfig','/home/vanya/.kube/dobriyai-hosting.yaml',
     '--server=https://46.224.168.43:6443','--request-timeout=12s','-n','canasta-wikiapiary-rc2']


def run(*args, **kwargs):
    return subprocess.run(K+list(args),check=True,**kwargs)


def isolate(resources):
    for resource in resources['items']:
        resource['metadata']['namespace'] = 'canasta-wikiapiary-rc2'
        if resource['kind'] not in ('Job','Deployment'):
            continue
        pod = resource['spec']['template']['spec']
        pod['nodeSelector'] = {'kubernetes.io/hostname':'dobriyai-hosting-3'}
        assert all(v.get('persistentVolumeClaim',{}).get('claimName','rc2-data')=='rc2-data' for v in pod['volumes'])
    return resources


assert json.loads((OUT/'staging-schema-receipt.json').read_text())['content_counts_unchanged']
source = {'spec':{'template':{'spec':yaml.safe_load((OUT/'migrator.yaml').read_text())['spec']}}}
assert ':5.0.0-rc.2@sha256:' in source['spec']['template']['spec']['containers'][0]['image']
targets = json.loads((OUT/'index-pilot-source.json').read_text())
targets += [
    {'page_id':50885,'title':'VideoLAN Wiki','api_url':'https://wiki.videolan.org/api.php'},
    {'page_id':34553,'title':'ArchWiki (de)','api_url':'https://wiki.archlinux.de/api.php'},
]
ids = ','.join(str(int(row['page_id'])) for row in targets)
code = '''$db=\\MediaWiki\\MediaWikiServices::getInstance()->getConnectionProvider()->getPrimaryDatabase();
if($GLOBALS['wgServer']!=='https://localhost:4296')throw new RuntimeException('Not staging');
$rows=[];foreach($db->query('SELECT page_id,page_title,page_latest FROM page WHERE page_id IN ('''+ids+''')',__METHOD__) as $row){$rows[(int)$row->page_id]=(array)$row;}echo json_encode($rows)."\\n";
'''
result = run('exec','-i','rc2-migrator','-c','web','--','sh','-c',
             'cd /var/www/mediawiki/w && php maintenance/run.php eval --wiki=main',
             input=code,text=True,capture_output=True)
rows = next(json.loads(line) for line in result.stdout.splitlines() if line.startswith('{'))
for target in targets:
    row = rows[str(target['page_id'])]
    assert row['page_title'].replace('_',' ')==target['title']
    target['revision'] = int(row['page_latest'])
(OUT/'index-pilot-targets.json').write_text(json.dumps(targets,indent=2)+'\n')
outbox = isolate(build_outbox(copy.deepcopy(source)))
run('apply','-f','-',input=json.dumps(outbox),text=True)
run('rollout','status','deployment/wikibees-semantic-outbox','--timeout=180s')
resources = isolate(build_resources(targets,copy.deepcopy(source),node='dobriyai-hosting-3',
                                    slots=2,semantic_outbox=True,refresh_metadata=True))
name = resources['items'][1]['metadata']['name']
(OUT/'staging-index-job.json').write_text(json.dumps(resources,indent=2)+'\n')
run('apply','-f','-',input=json.dumps(resources),text=True)
while True:
    status = json.loads(subprocess.check_output(K+['get','job',name,'-o','json']))['status']
    if status.get('failed'):
        raise RuntimeError('Index pilot failed. Inspect its retained job logs.')
    if status.get('succeeded'):
        break
    time.sleep(10)
log = subprocess.check_output(K+['logs','job/'+name,'--tail=-1'],text=True)
(OUT/'staging-index-job.log').write_text(log)
counts = validate_receipt(log,targets)
assert counts['review']==0, counts
completion = next(json.loads(line) for line in reversed(log.splitlines()) if line.startswith('{') and json.loads(line).get('complete'))
assert completion['process_batch_limit']==25 and completion['total']==28
(OUT/'staging-index-receipt.json').write_text(json.dumps({'job':name,'counts':counts,'completion':completion},indent=2)+'\n')
print(json.dumps({'job':name,'counts':counts,'process_recycling_verified':True}),flush=True)
