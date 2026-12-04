#!/usr/bin/env python3
"""Upgrade only the restored staging database and preserve comparison evidence."""
import json
import copy
import yaml
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'artifacts'
K = ['kubectl', '--kubeconfig', '/home/vanya/.kube/dobriyai-hosting.yaml',
     '--server=https://46.224.168.43:6443', '--request-timeout=12s',
     '-n', 'canasta-wikiapiary-rc2']
JOB_NAME = 'rc2-schema-upgrade-combined'


def run(args, **kw):
    return subprocess.run(K + args, check=True, **kw)


def inventory(pod, filename):
    run(['cp', str(ROOT/'operations/canasta5/database-inventory.php'), pod+':/tmp/database-inventory.php', '-c', 'web'])
    result = run(['exec', '-i', pod, '-c', 'web', '--', 'runuser', '-u', 'www-data', '--',
                  'sh', '-c', 'cd /var/www/mediawiki/w && php maintenance/run.php eval --wiki=main'],
                 input="try { require '/tmp/database-inventory.php'; } catch (Throwable $e) { fwrite(STDERR, $e->getMessage()); exit(1); }\n", text=True, capture_output=True)
    (OUT/(filename+'.log')).write_text(result.stdout + result.stderr)
    value = next(json.loads(line) for line in result.stdout.splitlines() if line.startswith('{'))
    assert len(value['hash_samples']) == 200
    (OUT/(filename+'.json')).write_text(json.dumps(value, indent=2)+'\n')
    return value


while not (OUT/'local-rehearsal-restore-receipt.json').exists():
    time.sleep(20)
local = json.loads((OUT/'local-rehearsal-restore-receipt.json').read_text())
offsite = json.loads((OUT/'database-backup-receipt.json').read_text())
assert local['prepared'] and local['sha256'] == offsite['sha256'] and local['bytes'] == offsite['bytes']
run(['rollout','status','statefulset/canasta-wikiapiary-rc2-db','--timeout=300s'])
run(['wait', '--for=condition=Ready', 'pod/canasta-wikiapiary-rc2-db-0', '--timeout=300s'])
# This is the isolated clone. Production retains its query timeout throughout rehearsal.
run(['exec', 'canasta-wikiapiary-rc2-db-0', '--', 'sh', '-c',
     'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mariadb -uroot -e "SET GLOBAL max_statement_time=0"'])
print('Capturing old-runtime content counts and 200 semantic identity samples', flush=True)
before = json.loads((OUT/'database-before.json').read_text()) if (OUT/'database-before.json').exists() else inventory('rc2-baseline', 'database-before')
started = time.time()
print('Running the native updater as a durable Kubernetes Job', flush=True)
pod = yaml.safe_load((OUT/'migrator.yaml').read_text())
spec = copy.deepcopy(pod['spec'])
spec['restartPolicy'] = 'Never'
spec['automountServiceAccountToken'] = False
container = spec['containers'][0]
container['command'] = ['/bin/bash','-c']
container['args'] = ["""set -eu
/create-symlinks.sh
mkdir -p /mediawiki/cache/main
chown -R www-data:www-data /mediawiki/config /mediawiki/cache
cd /var/www/mediawiki/w
printf "require '/upgrade-tools/prepare-search-migration.php';\\n" | php maintenance/run.php eval --wiki=main > /upgrade/staging-search-preparation.log 2>&1
set +e
runuser -u www-data -- php maintenance/run.php update --wiki=main --quick --skip-optimize > /upgrade/staging-schema-combined.log 2>&1
result=$?
printf '%s\\n' "$result" > /upgrade/staging-schema-combined.exit.tmp
mv /upgrade/staging-schema-combined.exit.tmp /upgrade/staging-schema-combined.exit
exit "$result"
"""]
container['volumeMounts'].append({'name':'rc2-data','mountPath':'/upgrade','subPath':'operations'})
container['volumeMounts'].append({'name':'upgrade-tools','mountPath':'/upgrade-tools','readOnly':True})
spec['volumes'].append({'name':'upgrade-tools','configMap':{'name':'rc2-upgrade-tools'}})
config = {'apiVersion':'v1','kind':'ConfigMap','metadata':{'name':'rc2-upgrade-tools','namespace':'canasta-wikiapiary-rc2'},
          'data':{'prepare-search-migration.php':(ROOT/'operations/canasta5/prepare-search-migration.php').read_text()}}
run(['apply','-f','-'],input=json.dumps(config),text=True)
job = {'apiVersion':'batch/v1','kind':'Job','metadata':{'name':JOB_NAME,'namespace':'canasta-wikiapiary-rc2'},
       'spec':{'backoffLimit':0,'template':{'metadata':{'labels':{'app':'wikiapiary-schema-upgrade'}},'spec':spec}}}
(OUT/'staging-schema-job.yaml').write_text(yaml.safe_dump(job,sort_keys=False))
run(['apply','-f',str(OUT/'staging-schema-job.yaml')])
while True:
    try:
        status = json.loads(subprocess.check_output(K+['get','job',JOB_NAME,'-o','json']))['status']
    except subprocess.CalledProcessError:
        time.sleep(15)
        continue
    if status.get('failed'):
        raise RuntimeError('Native updater job failed, inspect the durable log before retrying')
    if status.get('succeeded'):
        break
    time.sleep(15)
run(['cp','rc2-storage:/stage/operations/staging-schema-combined.log',str(OUT/'staging-update-complete.log')])
result = run(['exec','rc2-storage','--','cat','/stage/operations/staging-schema-combined.exit'],capture_output=True,text=True)
assert result.stdout.strip() == '0'
print('Durable updater receipt confirmed, comparing content and semantic identities', flush=True)
after = inventory('rc2-migrator', 'database-after')
assert before['content'] == after['content'], (before['content'], after['content'])
assert before['hash_samples'] == after['hash_samples'], 'Semantic identity sample changed'
assert before['search_samples'] == after['search_samples'], 'Full-text index content sample changed'
receipt = {'schema_update_seconds': time.time()-started, 'content_counts_unchanged': True,
           'semantic_identity_samples_unchanged': len(after['hash_samples']),
           'search_content_samples_unchanged': len(after['search_samples']), 'runtime': after['generator']}
(OUT/'staging-schema-receipt.json').write_text(json.dumps(receipt, indent=2)+'\n')
print(json.dumps(receipt), flush=True)
