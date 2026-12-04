#!/usr/bin/env python3
"""Stream a consistent physical DB backup to the existing encrypted repository."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess


def verified_snapshot(snapshots, source_id):
    # restic versions can report the source snapshot using its short ID.
    if len(source_id) < 8:
        raise RuntimeError('Invalid source snapshot ID')
    matches = [s for s in snapshots if 'wikiapiary-db-verified' in s.get('tags', [])
               and any(identifier.startswith(source_id)
                       for identifier in (s.get('original', ''), s['id']))]
    if len(matches) != 1:
        raise RuntimeError('Cannot identify the retagged verified snapshot uniquely')
    return matches[0]['id']


def stream(source, destination, log):
    """Never acknowledge a truncated source merely because its upload succeeded."""
    a = subprocess.Popen(source, stdout=subprocess.PIPE, stderr=log)
    b = subprocess.Popen(destination, stdin=subprocess.PIPE, stdout=log, stderr=log)
    digest, size = hashlib.sha256(), 0
    checkpoint = 5 * 1024**3
    try:
        while chunk := a.stdout.read(8 * 1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
            b.stdin.write(chunk)
            if size >= checkpoint:
                print(json.dumps({'streamed_bytes': size}), flush=True)
                checkpoint += 5 * 1024**3
        b.stdin.close()
        source_code, upload_code = a.wait(), b.wait()
        if source_code or upload_code:
            raise RuntimeError(f'Unverified backup, source exit {source_code}, upload exit {upload_code}')
    except BaseException:
        a.terminate()
        b.terminate()
        a.wait()
        b.wait()
        raise
    return {'sha256': digest.hexdigest(), 'bytes': size}


def main(args):
    os.umask(0o077)
    directory = Path(args.state)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory/'backup.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        kube = ['kubectl', '--kubeconfig', args.kubeconfig, '--server', args.api_server,
                '--request-timeout=20s']
        pod = json.loads(subprocess.check_output(kube + ['-n', 'canasta-wikiapiary-live',
            'get', 'pod', 'canasta-wikiapiary-live-db-0', '-o', 'json']))
        status = next(c for c in pod['status']['containerStatuses'] if c['name'] == 'db')
        if not status['ready']:
            raise RuntimeError('Database is not ready for a consistent backup')
        cid = status['containerID'].removeprefix('containerd://')
        node = json.loads(subprocess.check_output(kube+['get','node',pod['spec']['nodeName'],'-o','json']))
        address = next(a['address'] for a in node['status']['addresses'] if a['type']=='ExternalIP')
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        backup = '''set -eu
umask 077
conf=$(mktemp)
trap 'rm -f -- "$conf"' EXIT
printf '[client]\\nuser=root\\npassword=%s\\n' "$MYSQL_ROOT_PASSWORD" > "$conf"
mariadb-backup --defaults-extra-file="$conf" --backup --stream=xbstream --parallel=2 --startup-wait-timeout=0 --target-dir=/tmp/wikiapiary-backup-''' + stamp
        command = 'set -o pipefail; nice -n 10 ionice -c2 -n7 k3s crictl exec '+shlex.quote(cid)
        command += ' sh -c '+shlex.quote(backup)+' | zstd -T2 -1 -c'
        # Snapshot tagging needs an exclusive repository lock. A concurrent
        # restore is legitimate and must not turn a verified backup into a failure.
        restic = ['sudo', '-n', '/usr/local/sbin/wikibees-restic', '--retry-lock=1h']
        filename = '/wikiapiary/database.xb.zst'
        log_path = directory/(stamp+'.log')
        with log_path.open('wb') as log:
            receipt = stream(['ssh','-o','BatchMode=yes','root@'+address,command],
                restic+['backup','--stdin','--stdin-filename',filename,'--host','wikiapiary-db',
                        '--tag','wikiapiary-db-unverified','--quiet','--json'],log)
        records = [json.loads(line) for line in log_path.read_text().splitlines() if line.startswith('{')]
        snapshot = next(r['snapshot_id'] for r in records if r.get('message_type')=='summary')
        # Failed or interrupted streams retain the unverified tag and are never restore candidates.
        subprocess.run(restic+['tag','--add','wikiapiary-db-verified',
                               '--remove','wikiapiary-db-unverified',snapshot],check=True)
        # Retagging rewrites the snapshot object and therefore changes its ID.
        snapshots = json.loads(subprocess.check_output(restic+['snapshots','--json',
            '--tag','wikiapiary-db-verified','--host','wikiapiary-db']))
        receipt.update(snapshot_id=verified_snapshot(snapshots, snapshot), source_snapshot_id=snapshot,
                       filename=filename, completed_at=datetime.now(timezone.utc).isoformat())
        target = directory/(stamp+'.json')
        target.write_text(json.dumps(receipt,indent=2)+'\n')
        temporary = directory/'latest.json.tmp'
        temporary.write_text(target.read_text())
        temporary.replace(directory/'latest.json')
        print(json.dumps(receipt),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', required=True)
    parser.add_argument('--api-server', required=True)
    parser.add_argument('--state', required=True)
    main(parser.parse_args())
