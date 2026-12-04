#!/usr/bin/env python3
"""Overlap the staging rehearsal with the independently verified production restore."""
import hashlib
import json
import pathlib
import shlex
import subprocess
import time

root = pathlib.Path(__file__).resolve().parents[2]
artifacts = root/'artifacts'
k = ['kubectl','--kubeconfig','/home/vanya/.kube/dobriyai-hosting.yaml',
     '--server=https://2.28.38.15:6443','--request-timeout=12s','-n','canasta-wikiapiary-rc2']
pod = json.loads(subprocess.check_output(k+['get','pod','rc2-storage','-o','json']))
cid = pod['status']['containerStatuses'][0]['containerID'].split('://')[1]
mount = '/var/lib/kubelet/pods/'+pod['metadata']['uid']+'/volumes/kubernetes.io~csi/pvc-fe2c3f14-5615-45de-9728-87276de3dea6/mount'
archive = mount+'/production-backup.xb.zst'
subprocess.run(k+['exec','rc2-storage','--','sh','-c','test ! -e /stage/data && mkdir /stage/data'],check=True)
print('Preparing local rehearsal while the off-server production restore remains a separate release gate',flush=True)
# The remote Python wrapper hashes exactly the compressed bytes consumed by zstd.
remote = '''import hashlib,json,pathlib,subprocess
archive=pathlib.Path('''+repr(archive)+''')
a=subprocess.Popen(['zstd','-dc'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
b=subprocess.Popen(['k3s','crictl','exec','-i','''+repr(cid)+''','mbstream','-x','-C','/stage/data'],stdin=a.stdout)
a.stdout.close()
digest,size=hashlib.sha256(),0
with archive.open('rb') as stream:
 while chunk:=stream.read(8*1024*1024):
  digest.update(chunk);size+=len(chunk);a.stdin.write(chunk)
a.stdin.close()
ar,br=a.wait(),b.wait()
assert ar==0 and br==0,(ar,br)
print(json.dumps({'sha256':digest.hexdigest(),'bytes':size}))
'''
with open(artifacts/'local-restore.log','w') as log:
    result = subprocess.run(['ssh','-o','BatchMode=yes','root@178.104.182.71',
        'python3 -c '+shlex.quote(remote)],stdout=subprocess.PIPE,stderr=log,text=True,check=True)
receipt = json.loads(result.stdout)
print('Local archive extracted, preparing MariaDB redo',flush=True)
with open(artifacts/'local-prepare.log','wb') as log:
    subprocess.run(k+['exec','rc2-storage','--','mariadb-backup','--prepare',
        '--use-memory=1G','--target-dir=/stage/data'],stdout=log,stderr=log,check=True)
subprocess.run(k+['exec','rc2-storage','--','sh','-c','chown -R mysql:mysql /stage/data && chmod 700 /stage/data'],check=True)
receipt.update(prepared=True,source='local consistent archive',completed_at=time.time())
(artifacts/'local-rehearsal-restore-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
subprocess.run(k+['scale','statefulset','canasta-wikiapiary-rc2-db','--replicas=1'],check=True)
print('Local full-data rehearsal database prepared and started',flush=True)
