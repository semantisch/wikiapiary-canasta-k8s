#!/usr/bin/env python3
"""Functional rehearsal through the isolated HTTPS frontend, with private state."""
import argparse
import email
import email.policy
import json
import pathlib
import re
import secrets
import subprocess
import time
import requests

ROOT = pathlib.Path(__file__).resolve().parents[2]
ORIGIN = 'https://localhost:4296'
API = ORIGIN + '/w/api.php'
PRIVATE = ROOT.parent / 'wikiapiary-canasta5-private-20261204'
KUBE = ['kubectl', '--kubeconfig', '/home/vanya/.kube/dobriyai-hosting.yaml',
        '--server=https://46.224.168.43:6443', '--request-timeout=12s',
        '-n', 'canasta-wikiapiary-rc2']


class Rehearsal:
    def __init__(self):
        self.client = requests.Session()
        self.client.trust_env = False
        self.client.verify = str(ROOT / 'artifacts/staging-tls/stage.crt')
        self.client.headers['User-Agent'] = 'WikiApiary-Upgrade-Rehearsal/1.0 (isolated localhost)'
        path = PRIVATE / 'functional-user.json'
        if not path.exists():
            path.write_text(json.dumps({'username': 'Canasta rehearsal ' + str(int(time.time())),
                                       'password': secrets.token_urlsafe(32)}))
            path.chmod(0o600)
        self.user = json.loads(path.read_text())
        self.evidence = []

    def record(self, name, **details):
        result = {'check': name, **details}
        self.evidence.append(result)
        print(json.dumps(result), flush=True)

    def api(self, **params):
        response = self.client.post(API, data={'format': 'json', 'formatversion': 2, **params}, timeout=90)
        response.raise_for_status()
        value = response.json()
        if 'error' in value:
            raise RuntimeError(f"{params.get('action')}: {value['error'].get('code')}: {value['error'].get('info')}")
        return value

    def token(self, kind='csrf'):
        return self.api(action='query', meta='tokens', type=kind)['query']['tokens'][kind+'token']

    def read(self):
        info = self.api(action='query', meta='siteinfo', siprop='general|extensions')['query']
        assert info['general']['generator'].startswith('MediaWiki 1.47.')
        assert info['general']['server'] == ORIGIN, info['general']['server']
        self.record('runtime', generator=info['general']['generator'],
                    extensions={e['name']: e.get('version') for e in info['extensions']})
        for title in ['Main Page', 'VideoLAN Wiki', 'VideoLAN Wiki/General',
                      'ArchWiki (de)', 'Special:Version', 'Special:UserLogin',
                      'Special:CreateAccount', 'Special:Browse/VideoLAN Wiki']:
            response = self.client.get(ORIGIN+'/w/index.php', params={'title': title}, timeout=90)
            response.raise_for_status()
            assert 'Internal error' not in response.text and 'Fatal error' not in response.text, title
            self.record('page', title=title, status=response.status_code, bytes=len(response.content))
        query = self.api(action='ask', query='[[Category:Website]]|limit=3')
        assert len(query['query']['results']) == 3
        self.record('semantic_query', results=len(query['query']['results']))
        search = self.api(action='query',list='search',srsearch='VideoLAN',srlimit=5)['query']['search']
        assert search, 'Existing full-text search has no matching pages'
        self.record('full_text_search',results=len(search))
        rdf = self.client.get(ORIGIN+'/wiki/Special:ExportRDF/VideoLAN_Wiki', timeout=90)
        rdf.raise_for_status()
        import xml.etree.ElementTree as ET
        root = ET.fromstring(rdf.content)
        assert root.tag.endswith('RDF')
        namespace = 'http://wikiapiary.com/wiki/Special:URIResolver/'
        assert any(node.get('{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about','').startswith(namespace) for node in root.iter())
        self.record('rdf_export', bytes=len(rdf.content),semantic_namespace_preserved=True)

    def register(self):
        params = dict(action='createaccount', username=self.user['username'],
                      password=self.user['password'], retype=self.user['password'],
                      email='rehearsal@staging.invalid', createtoken=self.token('createaccount'),
                      createreturnurl=ORIGIN+'/wiki/Main_Page')
        result = self.api(**params)['createaccount']
        if result['status'] == 'UI':
            questions = {
                'old) MediaWiki logo': 'Sunflower',
                'programming language does Scribunto': 'Lua',
                '{{foo}}': 'Template:Foo',
                'latest changes': 'Special:Recentchanges',
                'online encyclopedia': 'Wikipedia',
                'cow make': 'Moo',
                'cat make': 'Meow',
            }
            fields = {k: v for request in result['requests'] for k, v in request['fields'].items()}
            question = fields.get('captchaInfo', {}).get('value', '')
            answer = next((v for k, v in questions.items() if k in question), None)
            if not answer:
                (PRIVATE/'registration-challenge.json').write_text(json.dumps(result, indent=2))
                raise RuntimeError('Registration challenge requires inspection')
            result = self.api(action='createaccount', createcontinue=1,
                              createtoken=self.token('createaccount'),
                              captchaId=fields['captchaId']['value'], captchaWord=answer)['createaccount']
        if result['status'] != 'PASS':
            (PRIVATE/'registration-result.json').write_text(json.dumps(result, indent=2))
            raise RuntimeError('Registration did not pass')
        self.record('registration', status='PASS', username=self.user['username'])

    def login(self):
        result = self.api(action='clientlogin', username=self.user['username'], password=self.user['password'],
                          logintoken=self.token('login'), loginreturnurl=ORIGIN+'/wiki/Main_Page')['clientlogin']
        assert result['status'] == 'PASS', result.get('messagecode', result['status'])
        user = self.api(action='query', meta='userinfo', uiprop='rights|email')['query']['userinfo']
        assert user['name'] == self.user['username']
        self.record('login', status='PASS', user_id=user['id'])

    def confirm(self):
        script = "import pathlib,json; print(json.dumps([p.read_text() for p in pathlib.Path('/messages').glob('*.eml')]))"
        messages = json.loads(subprocess.check_output(KUBE+['exec','smtp-capture','--','python3','-c',script]))
        for raw in reversed(messages):
            message = email.message_from_string(raw, policy=email.policy.default)
            if 'rehearsal@staging.invalid' not in str(message['To']):
                continue
            for part in message.walk():
                if part.get_content_type() != 'text/plain':
                    continue
                for url in re.findall(r'https://localhost:4296/[^\s<>]+', part.get_content()):
                    if 'Confirm' in url or 'confirm' in url:
                        response = self.client.get(url, timeout=90)
                        response.raise_for_status()
        user = self.api(action='query', meta='userinfo', uiprop='email')['query']['userinfo']
        assert user.get('emailauthenticated'), 'Captured confirmation did not authenticate email'
        self.record('email_confirmation', status='PASS', external_delivery=False)

    def edit(self):
        title = 'WikiApiary upgrade rehearsal ' + str(time.time_ns())
        text = 'Isolated upgrade validation.\n[[Canasta rehearsal status::validated]]\n{{#if:1|Parser functions work}}'
        token = self.token()
        first = self.api(action='edit', title=title, text=text, token=token,
                         summary='Isolated Canasta upgrade validation', createonly=1)['edit']
        assert first['result'] == 'Success'
        second = self.api(action='edit', title=title, text=text, token=token, baserevid=first['newrevid'])['edit']
        assert second.get('nochange') is True
        query_text = '[['+title+']]|?Canasta rehearsal status'
        warm = self.api(action='ask',query=query_text)
        assert 'validated' in warm['query']['results'][title]['printouts']['Canasta rehearsal status']
        changed = self.api(action='edit', title=title, text=text.replace('status::validated','status::updated')+'\nRevision verification.',
                           token=token, baserevid=first['newrevid'])['edit']
        try:
            self.api(action='edit', title=title, text='Stale update must fail', token=token, baserevid=first['newrevid'])
        except RuntimeError as error:
            assert 'editconflict' in str(error)
        else:
            raise AssertionError('Stale edit unexpectedly succeeded')
        query = self.api(action='ask', query=query_text)
        values = query['query']['results'][title]['printouts']['Canasta rehearsal status']
        assert 'updated' in values and 'validated' not in values, values
        self.record('edits_and_semantics', newrevid=changed['newrevid'], unchanged_noop=True,
                    stale_edit_rejected=True,warmed_query_cache_invalidated=True)

    def upload(self):
        import struct
        import zlib
        import hashlib
        def chunk(name, value):
            return struct.pack('!I', len(value))+name+value+struct.pack('!I', zlib.crc32(name+value))
        pixels = (b'\0'+b'\xf5\xb7\x00'*16)*16
        png = b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',16,16,8,2,0,0,0))
        png += chunk(b'IDAT',zlib.compress(pixels))+chunk(b'IEND',b'')
        response = self.client.post(API, data={'format':'json','formatversion':2,'action':'upload',
            'filename':'WikiApiary-upgrade-rehearsal.png','ignorewarnings':1,'token':self.token(),
            'comment':'Isolated upgrade validation fixture'}, files={'file':('fixture.png',png,'image/png')},timeout=90)
        response.raise_for_status()
        result = response.json()
        assert result.get('upload',{}).get('result') == 'Success', result
        url = result['upload']['imageinfo']['url']
        assert url.startswith(ORIGIN+'/'), url
        download = self.client.get(url,timeout=90)
        download.raise_for_status()
        assert download.content == png
        self.record('upload_and_download', status='PASS', sha256=hashlib.sha256(png).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['read', 'register', 'account', 'edit', 'upload'])
    args = parser.parse_args()
    run = Rehearsal()
    if args.phase == 'read':
        run.read()
    elif args.phase == 'register':
        run.register()
    else:
        run.login()
        run.confirm()
        if args.phase == 'edit':
            run.edit()
        if args.phase == 'upload':
            run.upload()
    (ROOT/('artifacts/staging-'+args.phase+'-receipt.json')).write_text(json.dumps(run.evidence, indent=2)+'\n')
