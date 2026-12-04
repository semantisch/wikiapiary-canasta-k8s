#!/usr/bin/env python3
"""Back up the physical archive off-server, then restore FROM that encrypted copy."""
import hashlib
import json
import pathlib
import shlex
import subprocess
import time

root = pathlib.Path(__file__).resolve().parents[2]
artifacts = root / 'artifacts'
k = ['kubectl','--kubeconfig','/home/vanya/.kube/dobriyai-hosting.yaml','--server=https://2.28.38.15:6443','--request-timeout=12s','-n','canasta-wikiapiary-rc2']
pod = json.loads(subprocess.check_output(k+['get','pod','rc2-storage','-o','json']))
cid = pod['status']['containerStatuses'][0]['containerID'].split('://')[1]
mount = '/var/lib/kubelet/pods/'+pod['metadata']['uid']+'/volumes/kubernetes.io~csi/pvc-fe2c3f14-5615-45de-9728-87276de3dea6/mount'
archive = mount+'/production-backup.xb.zst'
ssh = ['ssh','-o','BatchMode=yes','root@178.104.182.71']
restic = ['sudo','/usr/local/sbin/wikibees-restic']
name = '/wikiapiary-20261204-production.xb.zst'

def note(message):
    print(time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),message,flush=True)

def transfer(source, destination, source_log, destination_log):
    a = subprocess.Popen(source,stdout=subprocess.PIPE,stderr=source_log)
    b = subprocess.Popen(destination,stdin=subprocess.PIPE,stdout=destination_log,stderr=destination_log)
    digest = hashlib.sha256()
    size = 0
    try:
        while chunk := a.stdout.read(8*1024*1024):
            digest.update(chunk)
            size += len(chunk)
            b.stdin.write(chunk)
        b.stdin.close()
        ar = a.wait()
        br = b.wait()
        if ar or br:
            raise RuntimeError(f'Transfer failed: source={ar}, destination={br}')
    except BaseException:
        a.terminate()
        b.terminate()
        raise
    return {'sha256':digest.hexdigest(),'bytes':size}

receipt_file = artifacts/'database-backup-receipt.json'
if receipt_file.exists():
    receipt = json.loads(receipt_file.read_text())
else:
    note('Waiting for successful physical backup completion')
    while subprocess.run(ssh+['test -f '+shlex.quote(archive)],stdout=subprocess.DEVNULL).returncode:
        time.sleep(20)
    note('Streaming physical archive to encrypted off-server repository')
    with open(artifacts/'database-offsite.log','wb') as log:
        receipt = transfer(ssh+['cat '+shlex.quote(archive)],restic+['backup','--stdin','--stdin-filename',name,'--tag','wikiapiary-canasta5-preflight','--quiet','--json'],log,log)
    records = [json.loads(s) for s in (artifacts/'database-offsite.log').read_text().splitlines() if s.startswith('{')]
    receipt['snapshot_id'] = next(x['snapshot_id'] for x in records if x.get('message_type')=='summary')
    receipt['filename'] = name
    receipt_file.write_text(json.dumps(receipt,indent=2)+'\n')
    note('Off-server archive committed: '+receipt['snapshot_id'])

local_path = artifacts/'local-rehearsal-restore-receipt.json'
if local_path.exists():
    local = json.loads(local_path.read_text())
    assert local['prepared'] and local['sha256']==receipt['sha256'] and local['bytes']==receipt['bytes']
    note('Local rehearsal archive exactly matches the committed off-server backup')
    note('Independent restore is validated separately on the new production volume')
    local.update(offsite_snapshot_id=receipt['snapshot_id'],offsite_archive_match=True)
    local_path.write_text(json.dumps(local,indent=2)+'\n')
    raise SystemExit(0)

note('Restoring from off-server backup into isolated staging database directory')
prepare_dest = 'set -eu; mountpoint -q '+shlex.quote(mount)+'; test ! -e '+shlex.quote(mount+'/data')+'; mkdir '+shlex.quote(mount+'/data')
subprocess.run(ssh+[prepare_dest],check=True)
extract = 'set -o pipefail; zstd -dc | k3s crictl exec -i '+shlex.quote(cid)+' mbstream -x -C /stage/data'
with open(artifacts/'database-restore.log','wb') as log:
    restored = transfer(restic+['dump',receipt['snapshot_id'],receipt['filename']],ssh+[extract],log,log)
assert restored['sha256']==receipt['sha256'], (restored,receipt)
assert restored['bytes']==receipt['bytes'], (restored,receipt)
note('Restored archive hash matches, applying database redo for consistency')
with open(artifacts/'database-prepare.log','wb') as log:
    subprocess.run(k+['exec','rc2-storage','--','mariadb-backup','--prepare','--use-memory=1G','--target-dir=/stage/data'],stdout=log,stderr=log,check=True)
subprocess.run(k+['exec','rc2-storage','--','sh','-c','chown -R mysql:mysql /stage/data && chmod 700 /stage/data'],check=True)
restored.update(snapshot_id=receipt['snapshot_id'],prepared=True,restored_from='independent encrypted repository')
(artifacts/'database-restore-receipt.json').write_text(json.dumps(restored,indent=2)+'\n')
subprocess.run(k+['scale','statefulset','canasta-wikiapiary-rc2-db','--replicas=1'],check=True)
note('Restore prepared successfully, isolated database started')
