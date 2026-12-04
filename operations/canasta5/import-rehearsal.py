#!/usr/bin/env python3
"""Exercise native writes, interrupted delivery and replay on the isolated clone."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT.parent/'wikiapiary-canasta5-private-20261204'
os.umask(0o077)
os.environ['SSL_CERT_FILE'] = str(ROOT/'artifacts/staging-tls/stage.crt')
sys.path.insert(0,str(ROOT.parent/'wikibees-canasta5-20261204/src'))
from wikibees.wikiapiary_import import RevisionSink

CONFIG = {'enabled':True,'endpoint':'https://localhost:4296/w/api.php',
          'credentials_file':'/etc/wikibees/wikiapiary-bot.json',
          'mysql_credentials_file':str(PRIVATE/'stage-metrics.json'),
          'journal_path':str(PRIVATE/'staging-import-journal.sqlite'),
          'request_interval':0.1,'read_method':'POST','ipv4_only':True}
FIXTURES = ['ef0eeda57866c1056c82258f234e5015acb86bf2ed3b64dd7104fad89f9faaa2',
            '2c3b04fccf2cfbf1792b3ef10ea71eb48b175c4b4b19b395e13ef19f15fbe8d9']


def revisions(oid):
    with sqlite3.connect(CONFIG['journal_path']) as db:
        return {row[0]:json.loads(row[1])['newrevid'] for row in db.execute(
            'SELECT title,receipt FROM writes WHERE oid=? AND receipt IS NOT NULL',(oid,))}


async def main():
    import pymysql
    import requests
    assert CONFIG['endpoint'].startswith('https://localhost:4296/')
    metrics = json.loads(Path(CONFIG['mysql_credentials_file']).read_text())
    assert metrics['host'] == '127.0.0.1' and metrics['port'] == 43306
    with pymysql.connect(**metrics,connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT @@hostname')
            assert cursor.fetchone()[0] == 'canasta-wikiapiary-rc2-db-0'
    response = requests.post(CONFIG['endpoint'],data={'action':'query','meta':'siteinfo','format':'json'},
                             verify=os.environ['SSL_CERT_FILE'],timeout=30)
    response.raise_for_status()
    general = response.json()['query']['general']
    assert general['server'] == 'https://localhost:4296' and general['generator'].startswith('MediaWiki 1.47.')
    results = []
    for source_id in FIXTURES:
        fixture_path = PRIVATE/('import-rehearsal-'+source_id+'.json')
        if fixture_path.exists():
            fixture = json.loads(fixture_path.read_text())
        else:
            original = json.loads((PRIVATE/(source_id+'.json')).read_text())
            observation = deepcopy(original['observation'])
            observation['checked_at'] = datetime.now(timezone.utc).isoformat()
            for component in observation['components'].values():
                if component.get('fresh'):
                    component['checked_at'] = observation['checked_at']
                    component['observed_at'] = observation['checked_at']
            observation['components']['general']['data']['sitename'] += ' (isolated upgrade validation)'
            observation['components']['statistics']['data']['pages'] += 1
            oid = hashlib.sha256(json.dumps(observation,sort_keys=True).encode()).hexdigest()
            # A deliberate staging fixture, never a claim of a new source crawl
            # or a new production catalogue delivery.
            fixture = {'observation':observation,'oid':oid,'source_observation':source_id,
                'synthetic_staging_fixture':True,'catalogue_receipt':{
                    'observation_id':oid,'json_verified':True,'rdf_verified':True,
                    'staging_fixture':True,'source_catalogue_receipt':original['receipt']}}
            fixture_path.write_text(json.dumps(fixture,indent=2)+'\n')
        observation, oid = fixture['observation'], fixture['oid']
        sink = RevisionSink(CONFIG)
        dry = await sink.publish(observation,oid,catalogue_receipt=fixture['catalogue_receipt'],dry_run=True)
        assert any(e['changes'] for e in dry['edits']), 'Fixture must exercise an actual changed field'
        assert dry['metrics'], 'Fixture must exercise native historical metric insertion'
        native_metrics = sink.write_metrics
        def interrupted(metrics,check_only=False):
            if not check_only:
                raise RuntimeError('injected interruption after native page writes')
            return native_metrics(metrics,check_only)
        sink.write_metrics = interrupted
        try:
            await sink.publish(observation,oid,catalogue_receipt=fixture['catalogue_receipt'])
        except RuntimeError as error:
            assert str(error) == 'injected interruption after native page writes', str(error)
        else:
            raise AssertionError('Fault injection did not occur')
        saved = revisions(oid)
        assert saved, 'Native writes must exist before testing recovery'
        recovered = await RevisionSink(CONFIG).publish(observation,oid,catalogue_receipt=fixture['catalogue_receipt'])
        assert recovered['verified'] and recovered['metrics']
        assert revisions(oid) == saved, 'Recovery created extra revisions'
        replay = await RevisionSink(CONFIG).publish(observation,oid,catalogue_receipt=fixture['catalogue_receipt'])
        assert replay['verified'] and revisions(oid) == saved
        result = {'title':observation['seed']['wikiapiary'][0]['title'],
            'synthetic_staging_fixture':True,'source_observation':source_id,
            'interruption_recovered':True,'replay_created_no_revisions':True,'receipt':recovered}
        results.append(result)
        print(json.dumps({k:v for k,v in result.items() if k!='receipt'}),flush=True)
    (ROOT/'artifacts/staging-import-receipt.json').write_text(json.dumps(results,indent=2)+'\n')


if __name__ == '__main__':
    asyncio.run(main())
