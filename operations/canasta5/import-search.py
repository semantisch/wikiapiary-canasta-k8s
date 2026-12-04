#!/usr/bin/env python3
"""Restore the verified search snapshot into native-created OpenSearch indices."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse
import requests

ROOT = Path(__file__).resolve().parents[2]


def main(args):
    assert urlparse(args.endpoint).hostname in ('localhost', '127.0.0.1'), 'Use a local authenticated Kubernetes tunnel'
    session = requests.Session()
    session.trust_env = False
    origin = args.endpoint.rstrip('/')

    def request(method, path, **kwargs):
        response = session.request(method, origin+path, timeout=90, **kwargs)
        if not response.ok:
            raise RuntimeError(f'{method} {path}: {response.status_code}: {response.text[:2000]}')
        response.raise_for_status()
        return response.json()

    info = request('GET', '/')
    assert info['version']['distribution'] == 'opensearch'
    assert info['version']['number'] == '3.10.1'
    receipts = []
    directory = args.source
    for source in json.loads((directory/'receipt.json').read_text()):
        path = directory/(source['index']+'.jsonl.gz')
        digest, documents = hashlib.sha256(), []
        with gzip.open(path, 'rb') as stream:
            for line in stream:
                digest.update(line)
                documents.append(json.loads(line))
        assert digest.hexdigest() == source['uncompressed_sha256']
        assert len(documents) == source['documents']
        assert len({d['_id'] for d in documents}) == len(documents)
        alias = source['index'].removesuffix('_first')
        aliases = request('GET', '/_alias/'+alias)
        assert len(aliases) == 1, 'Expected one native-created index per read alias'
        index = next(iter(aliases))
        assert index.startswith(alias+'_'), index
        created, existing = 0, 0
        for offset in range(0, len(documents), 100):
            batch = documents[offset:offset+100]
            current = request('POST', '/'+index+'/_mget', json={'ids': [d['_id'] for d in batch]})['docs']
            missing = []
            for expected, actual in zip(batch, current):
                assert actual['_id'] == expected['_id']
                if actual.get('found'):
                    assert actual['_source'] == expected['_source'], 'Refusing to overwrite an existing different search document'
                    existing += 1
                else:
                    missing.append(expected)
            # External versions protect newer writes racing with this restore.
            # OpenSearch does not support external versioning with create.
            body = ''.join(json.dumps({'index': {'_index': index, '_id': d['_id'],
                          'version': d['_version'], 'version_type': 'external'}})+'\n'
                          +json.dumps(d['_source'], ensure_ascii=False)+'\n' for d in missing)
            result = request('POST', '/_bulk', data=body.encode(), headers={'Content-Type':'application/x-ndjson'}) if missing else {'items':[]}
            assert len(result['items']) == len(missing)
            for item in result['items']:
                status = item['index']['status']
                if status == 201:
                    created += 1
                elif status == 409:
                    existing += 1
                else:
                    raise RuntimeError(json.dumps(item))
            # Also checks conflicts. A later or different document requires explicit review.
            readback = request('POST', '/'+index+'/_mget', json={'ids': [d['_id'] for d in batch]})['docs']
            assert len(readback) == len(batch)
            for expected, actual in zip(batch, readback):
                assert actual.get('found') and actual['_id'] == expected['_id']
                assert actual['_source'] == expected['_source'], 'Search document differs: '+expected['_id']
            if offset % 1000 == 0:
                print(json.dumps({'index': index, 'verified': offset+len(batch)}), flush=True)
        request('POST', '/'+index+'/_refresh')
        count = request('GET', '/'+index+'/_count')['count']
        assert count >= len(documents)
        receipts.append({'index':index, 'source':source, 'created':created,
                         'already_identical':existing, 'all_documents_verified':True, 'total_documents':count})
    (ROOT/('artifacts/search-import-'+args.environment+'-receipt.json')).write_text(json.dumps(receipts,indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint', required=True)
    parser.add_argument('--environment', choices=['staging','production'], required=True)
    parser.add_argument('--source',type=Path,default=ROOT/'artifacts/search-export')
    main(parser.parse_args())
