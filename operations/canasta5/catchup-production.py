#!/usr/bin/env python3
"""Catch up the unopened production candidate with a verified physical increment."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'artifacts'
K = ['kubectl', '--kubeconfig', '/home/vanya/.kube/dobriyai-hosting.yaml',
     '--server=https://46.224.168.43:6443', '--request-timeout=12s', '-n', 'canasta-wikiapiary-live']


def get(*args):
    return json.loads(subprocess.check_output(K+list(args)+['-o','json']))


def main(args):
    base = json.loads((OUT/'production-base-restore-receipt.json').read_text())
    assert base['prepared'] and base['started'] is False
    source = get('get','pod','canasta-wikiapiary-live-db-0')
    target = get('get','pod','canasta5-db-restore')
    assert source['spec']['nodeName'] == target['spec']['nodeName'] == 'dobriyai-hosting-2'
    assert target['spec']['containers'][0]['command'] == ['sleep','infinity']
    assert target['spec']['volumes'][0]['persistentVolumeClaim']['claimName'] == 'wikiapiary-db-canasta5'
    assert any(v.get('persistentVolumeClaim',{}).get('claimName') == 'db-data-canasta-wikiapiary-live-db-0'
               for v in source['spec']['volumes']), 'Source is no longer the original database volume'
    for pod in get('get','pods')['items']:
        if pod['metadata']['name'] == 'canasta5-db-restore':
            continue
        assert not any(v.get('persistentVolumeClaim',{}).get('claimName') == 'wikiapiary-db-canasta5'
                       for v in pod['spec'].get('volumes',[])), 'Candidate database has already been opened'
    db_status = source['status']['containerStatuses'][0]
    assert db_status['ready']
    if args.phase == 'final':
        deployments = get('get','deployments')['items']
        writers = ('-web','-jobrunner','semantic-outbox','cache-rewarm-worker')
        for item in deployments:
            if item['metadata']['name'].endswith(writers):
                if args.readonly_web and item['metadata']['name'].endswith('-web'):
                    continue
                assert item['spec']['replicas'] == 0 and item['status'].get('replicas',0) == 0, item['metadata']['name']
        assert not get('get','jobs')['items'] or all(j['status'].get('active',0)==0 for j in get('get','jobs')['items'])
        for unit in ['wikibees-manager.service','wikibees-identities.service','wikibees-index-metadata.service']:
            status = subprocess.run(['systemctl','is-active',unit],capture_output=True,text=True)
            assert status.stdout.strip() in ('inactive','failed'), unit
        if args.readonly_web:
            old_image = 'ghcr.io/canastawiki/canasta:3.5.34@sha256:4f80bcc051a55cd58a28a53406494bb0ada0907292444d10394d453b89b75a0a'
            readers = get('get','pods','-l','app.kubernetes.io/component=web')['items']
            assert readers
            probe = "echo json_encode(['readonly'=>(bool)$GLOBALS['wgReadOnly'],'jobs'=>getenv('MW_ENABLE_JOB_RUNNER'),'db'=>$GLOBALS['wgDBserver']]) . \"\\n\";\n"
            for pod in readers:
                assert pod['spec']['containers'][0]['image'] == old_image
                result = subprocess.run(K+['exec','-i',pod['metadata']['name'],'-c','web','--','sh','-c',
                    'cd /var/www/mediawiki/w && php maintenance/run.php eval --wiki=main'],input=probe,text=True,capture_output=True,check=True)
                observed = next(json.loads(line) for line in result.stdout.splitlines() if line.startswith('{'))
                assert observed == {'readonly':True,'jobs':'false','db':'db-canasta3'}, observed
            readonly = subprocess.check_output(K+['exec','canasta-wikiapiary-live-db-0','-c','db','--','sh','-c',
                'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mariadb -uroot -N -B -e "SELECT @@global.read_only"'],text=True)
            assert readonly.strip() == '1', 'Original database must reject application writes'
    cid = db_status['containerID'].split('://')[1]
    dest_cid = target['status']['containerStatuses'][0]['containerID'].split('://')[1]
    volume = next(v for v in target['spec']['volumes'] if v['name']=='data')
    pvc = get('get','pvc',volume['persistentVolumeClaim']['claimName'])
    mount = '/var/lib/kubelet/pods/'+target['metadata']['uid']+'/volumes/kubernetes.io~csi/'+pvc['spec']['volumeName']+'/mount'
    checkpoints = subprocess.check_output(K+['exec','canasta5-db-restore','--','cat','/restore/data/mariadb_backup_checkpoints'],text=True)
    checkpoint = dict(line.split(' = ',1) for line in checkpoints.strip().splitlines())
    assert checkpoint['backup_type'] in ('log-applied','full-prepared'), checkpoint
    lsn = int(checkpoint['to_lsn'])
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    name = 'increment-'+args.phase+'-'+stamp
    archive = mount+'/'+name+'.xb.zst'
    script = '''set -eu
umask 077
conf=$(mktemp)
trap 'rm -f -- "$conf"' EXIT
printf '[client]\\nuser=root\\npassword=%s\\n' "$MYSQL_ROOT_PASSWORD" > "$conf"
mariadb-backup --defaults-extra-file="$conf" --backup --stream=xbstream --parallel=2 --startup-wait-timeout=0 --incremental-lsn='''+str(lsn)+' --target-dir=/tmp/'+name
    command = 'set -euo pipefail; mountpoint -q '+shlex.quote(mount)+'; test ! -e '+shlex.quote(archive)
    command += '; umask 077; k3s crictl exec '+shlex.quote(cid)+' sh -c '+shlex.quote(script)
    command += ' | zstd -T2 -1 -c > '+shlex.quote(archive+'.part')
    command += '; mv '+shlex.quote(archive+'.part')+' '+shlex.quote(archive)
    ssh = ['ssh','-o','BatchMode=yes','root@65.108.211.161']
    print(json.dumps({'phase':args.phase,'from_lsn':lsn,'event':'backup_started'}),flush=True)
    with (OUT/(name+'.log')).open('wb') as log:
        subprocess.run(ssh+[command],stdout=log,stderr=log,check=True)
    # Commit the whole increment off-server before applying it to the candidate.
    restic = ['sudo','-n','/usr/local/sbin/wikibees-restic','--retry-lock=1h']
    with (OUT/(name+'-offsite.log')).open('wb') as log:
        a = subprocess.Popen(ssh+['cat '+shlex.quote(archive)],stdout=subprocess.PIPE,stderr=log)
        b = subprocess.Popen(restic+['backup','--stdin','--stdin-filename','/wikiapiary/'+name+'.xb.zst',
                             '--tag','wikiapiary-canasta5-increment','--quiet','--json'],stdin=subprocess.PIPE,stdout=log,stderr=log)
        digest, size = hashlib.sha256(), 0
        try:
            while chunk := a.stdout.read(8*1024*1024):
                digest.update(chunk)
                size += len(chunk)
                b.stdin.write(chunk)
            b.stdin.close()
            ar,br = a.wait(),b.wait()
            assert ar == 0 and br == 0, (ar,br)
        except BaseException:
            a.terminate()
            b.terminate()
            raise
    lines = (OUT/(name+'-offsite.log')).read_text().splitlines()
    summary = next(json.loads(line) for line in lines if line.startswith('{') and json.loads(line).get('message_type')=='summary')
    # Read the increment back from the independent repository and verify all
    # compressed bytes before applying redo to the unopened candidate.
    subprocess.run(ssh+['mkdir '+shlex.quote(mount+'/'+name)],check=True)
    command = 'set -euo pipefail; zstd -dc | k3s crictl exec -i '+shlex.quote(dest_cid)
    command += ' mbstream -x -C /restore/'+name
    with (OUT/(name+'-apply.log')).open('wb') as log:
        a = subprocess.Popen(restic+['dump',summary['snapshot_id'],'/wikiapiary/'+name+'.xb.zst'],stdout=subprocess.PIPE,stderr=log)
        b = subprocess.Popen(ssh+[command],stdin=subprocess.PIPE,stdout=log,stderr=log)
        restored_digest, restored_size = hashlib.sha256(), 0
        try:
            while chunk := a.stdout.read(8*1024*1024):
                restored_digest.update(chunk)
                restored_size += len(chunk)
                b.stdin.write(chunk)
            b.stdin.close()
            ar,br = a.wait(),b.wait()
            assert ar == 0 and br == 0, (ar,br)
        except BaseException:
            a.terminate()
            b.terminate()
            raise
        assert restored_digest.digest() == digest.digest() and restored_size == size
        subprocess.run(K+['exec','canasta5-db-restore','--','mariadb-backup','--prepare',
                         '--use-memory=1G','--target-dir=/restore/data','--incremental-dir=/restore/'+name],
                       stdout=log,stderr=log,check=True)
    subprocess.run(K+['exec','canasta5-db-restore','--','sh','-c','chown -R mysql:mysql /restore/data && chmod 700 /restore/data'],check=True)
    updated = subprocess.check_output(K+['exec','canasta5-db-restore','--','cat','/restore/data/mariadb_backup_checkpoints'],text=True)
    result = {'phase':args.phase,'from_lsn':lsn,'checkpoints':updated,'archive_sha256':digest.hexdigest(),
              'archive_bytes':size,'snapshot_id':summary['snapshot_id'],'filename':'/wikiapiary/'+name+'.xb.zst',
              'prepared':True,'started':False,'completed_at':time.time()}
    (OUT/(name+'-receipt.json')).write_text(json.dumps(result,indent=2)+'\n')
    (OUT/('production-'+args.phase+'-checkpoint.json')).write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase',choices=['intermediate','final'],required=True)
    parser.add_argument('--readonly-web',action='store_true',help='Keep only verified old-runtime read-only web pods serving during the final checkpoint')
    main(parser.parse_args())
