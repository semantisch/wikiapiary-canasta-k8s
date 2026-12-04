#!/usr/bin/env python3
"""Stream a hot physical backup to the isolated attached volume, no local bulk files."""
import json, pathlib, shlex, subprocess
root = pathlib.Path(__file__).resolve().parents[2]
k = ['kubectl', '--kubeconfig', '/home/vanya/.kube/dobriyai-hosting.yaml', '--server=https://2.28.38.15:6443', '--request-timeout=12s']
def pod(ns, name):
    return json.loads(subprocess.check_output(k+['-n',ns,'get','pod',name,'-o','json']))
source = pod('canasta-wikiapiary-live','canasta-wikiapiary-live-db-0')
cid = source['status']['containerStatuses'][0]['containerID'].split('://')[1]
dest = pod('canasta-wikiapiary-rc2','rc2-storage')
assert dest['status']['phase']=='Running'
mount = '/var/lib/kubelet/pods/'+dest['metadata']['uid']+'/volumes/kubernetes.io~csi/pvc-fe2c3f14-5615-45de-9728-87276de3dea6/mount'
backup_script = '''umask 077
printf '[client]\\nuser=root\\npassword=%s\\n' "$MYSQL_ROOT_PASSWORD" > /tmp/rc2-backup.cnf
exec mariadb-backup --defaults-extra-file=/tmp/rc2-backup.cnf --backup --stream=xbstream --parallel=2 --target-dir=/tmp/wikiapiary-rc2-initial --startup-wait-timeout=0'''
source_cmd = 'set -o pipefail; nice -n 10 ionice -c2 -n7 k3s crictl exec '+shlex.quote(cid)+' sh -c '+shlex.quote(backup_script)+' | zstd -T2 -1 -c'
dest_cmd = 'set -eu; mountpoint -q '+shlex.quote(mount)+'; umask 077; test ! -e '+shlex.quote(mount+'/production-backup.xb.zst')+'; cat > '+shlex.quote(mount+'/production-backup.xb.zst.part')
log = open(root/'artifacts/physical-backup.log','wb')
a = subprocess.Popen(['ssh','-o','BatchMode=yes','root@65.108.211.161',source_cmd],stdout=subprocess.PIPE,stderr=log)
b = subprocess.Popen(['ssh','-o','BatchMode=yes','root@178.104.182.71',dest_cmd],stdin=a.stdout,stderr=log)
a.stdout.close()
br=b.wait(); ar=a.wait();log.close()
if ar or br: raise SystemExit(f'Backup failed: source={ar}, destination={br}, partial archive retained')
subprocess.run(['ssh','-o','BatchMode=yes','root@178.104.182.71','mv '+shlex.quote(mount+'/production-backup.xb.zst.part')+' '+shlex.quote(mount+'/production-backup.xb.zst')],check=True)
print('Physical backup stream completed successfully',flush=True)
