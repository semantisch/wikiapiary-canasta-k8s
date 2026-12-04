#!/usr/bin/env python3
"""Verify an existing bot login survives the upgrade without editing any page."""
import argparse
import json
import os
from pathlib import Path
import requests
import time

os.umask(0o077)
ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT.parent/'wikiapiary-canasta5-private-20261204'
API = 'https://wikiapiary.dobriy.ai/w/api.php'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('phase',choices=['before','after'])
args = parser.parse_args()
client = requests.Session()
client.trust_env = False
client.headers['User-Agent'] = 'WikiApiary-Upgrade-Validation/1.0 (+https://dev.wikiapiary.com; wikiapiary@dobriy.ai)'


def call(**data):
    time.sleep(0.3)
    response = client.post(API,data={'format':'json','formatversion':2,**data},timeout=45)
    response.raise_for_status()
    value = response.json()
    if 'error' in value:
        raise RuntimeError(value['error'].get('code','API error'))
    return value


path = PRIVATE/'production-session.json'
if args.phase == 'before':
    credentials = json.loads(Path('/etc/wikibees/wikiapiary-bot.json').read_text())
    token = call(action='query',meta='tokens',type='login')['query']['tokens']['logintoken']
    login = call(action='login',lgname=credentials['username'],lgpassword=credentials['password'],lgtoken=token)['login']
    assert login['result']=='Success', login['result']
    user = call(action='query',meta='userinfo')['query']['userinfo']
    assert user['id']>0
    path.write_text(json.dumps({'user_id':user['id'],'cookies':[{'name':c.name,'value':c.value,
        'domain':c.domain,'path':c.path,'secure':c.secure,'expires':c.expires} for c in client.cookies]}))
    path.chmod(0o600)
else:
    saved = json.loads(path.read_text())
    for cookie in saved['cookies']:
        client.cookies.set_cookie(requests.cookies.create_cookie(**cookie))
    user = call(action='query',meta='userinfo')['query']['userinfo']
    assert user['id']==saved['user_id'] and 'anon' not in user, 'Pre-upgrade session did not survive'
runtime = call(action='query',meta='siteinfo',siprop='general')['query']['general']['generator']
if args.phase == 'after':
    assert runtime.startswith('MediaWiki 1.47.')
receipt = {'phase':args.phase,'authenticated':True,'user_id':user['id'],'generator':runtime,'pages_modified':False}
(ROOT/('artifacts/production-session-'+args.phase+'.json')).write_text(json.dumps(receipt,indent=2)+'\n')
print(json.dumps(receipt))
