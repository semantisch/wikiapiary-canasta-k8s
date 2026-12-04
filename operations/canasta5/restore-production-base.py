#!/usr/bin/env python3
"""Seed the NEW production volume only. Never starts or changes the live DB."""
import hashlib
import json
import pathlib
import shlex
import subprocess
import time

root = pathlib.Path(__file__).resolve().parents[2]
artifacts = root / 'artifacts'
k = ['kubectl','--kubeconfig','/home/vanya/.kube/dobriyai-hosting.yaml',
     '--server=https://2.28.38.15:6443','--request-timeout=12s',
     '-n','canasta-wikiapiary-live']
while not (artifacts/'database-backup-receipt.json').exists():
    time.sleep(20)
receipt = json.loads((artifacts/'database-backup-receipt.json').read_text())
pod = json.loads(subprocess.check_output(k+['get','pod','canasta5-db-restore','-o','json']))
assert pod['status']['phase'] == 'Running'
assert pod['spec']['volumes'][0]['persistentVolumeClaim']['claimName'] == 'wikiapiary-db-canasta5'
cid = pod['status']['containerStatuses'][0]['containerID'].split('://')[1]
subprocess.run(k+['exec','canasta5-db-restore','--','sh','-c',
    'test ! -e /restore/data && mkdir /restore/data'],check=True)
source = ['sudo','/usr/local/sbin/wikibees-restic','dump',receipt['snapshot_id'],receipt['filename']]
destination = ['ssh','-o','BatchMode=yes','root@65.108.211.161',
    'set -o pipefail; zstd -dc | k3s crictl exec -i '+shlex.quote(cid)+' mbstream -x -C /restore/data']
print('Restoring independently backed-up database into dedicated production candidate volume',flush=True)
with open(artifacts/'production-base-restore.log','wb') as log:
    a = subprocess.Popen(source,stdout=subprocess.PIPE,stderr=log)
    b = subprocess.Popen(destination,stdin=subprocess.PIPE,stdout=log,stderr=log)
    digest, size = hashlib.sha256(), 0
    try:
        while chunk := a.stdout.read(8*1024*1024):
            digest.update(chunk)
            size += len(chunk)
            b.stdin.write(chunk)
        b.stdin.close()
        ar, br = a.wait(), b.wait()
        if ar or br:
            raise RuntimeError(f'Restore failed: source={ar}, destination={br}')
    except BaseException:
        a.terminate()
        b.terminate()
        raise
assert digest.hexdigest() == receipt['sha256'] and size == receipt['bytes']
print('Archive checksum verified, preparing the base before incremental catch-up',flush=True)
with open(artifacts/'production-base-prepare.log','wb') as log:
    subprocess.run(k+['exec','canasta5-db-restore','--','mariadb-backup','--prepare',
        '--use-memory=1G','--target-dir=/restore/data'],stdout=log,stderr=log,check=True)
subprocess.run(k+['exec','canasta5-db-restore','--','sh','-c',
    'chown -R mysql:mysql /restore/data && chmod 700 /restore/data'],check=True)
result = receipt | {'prepared': True, 'started': False,
    'claim': 'wikiapiary-db-canasta5', 'needs_final_incremental': True}
(artifacts/'production-base-restore-receipt.json').write_text(json.dumps(result,indent=2)+'\n')
print('Production candidate base prepared. Live database remains unchanged.',flush=True)
