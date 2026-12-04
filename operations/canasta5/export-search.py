#!/usr/bin/env python3
"""Read-only snapshot of existing searchable documents through a local tunnel."""
import gzip
import hashlib
import json
import pathlib
import requests
import time
import argparse

root = pathlib.Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--directory',type=pathlib.Path,default=root/'artifacts/search-export')
args = parser.parse_args()
directory = args.directory
directory.mkdir(exist_ok=True)
session = requests.Session()
session.trust_env = False
origin = 'http://127.0.0.1:43007'
receipts = []
for index in ['mw_wikiapiary_content_first', 'mw_wikiapiary_general_first']:
    final = directory / (index+'.jsonl.gz')
    assert not final.exists(), 'Refusing to overwrite an existing search snapshot'
    response = session.post(origin+'/'+index+'/_search', params={'scroll':'5m'},
                            json={'size':200,'sort':['_doc'],'track_total_hits':True,'version':True},timeout=30)
    response.raise_for_status()
    page = response.json()
    expected = page['hits']['total']['value']
    assert page['hits']['total']['relation'] == 'eq'
    count, seen, digest = 0, set(), hashlib.sha256()
    scroll_id = page['_scroll_id']
    try:
        with gzip.open(str(final)+'.part','wb',compresslevel=1) as stream:
            while page['hits']['hits']:
                assert page.get('timed_out') is not True and page['_shards']['failed'] == 0
                for hit in page['hits']['hits']:
                    assert hit['_index'] == index and hit['_id'] not in seen
                    seen.add(hit['_id'])
                    data = json.dumps({k:hit[k] for k in ('_id','_version','_source')},
                                      ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()+b'\n'
                    digest.update(data)
                    stream.write(data)
                    count += 1
                time.sleep(0.1)
                response = session.post(origin+'/_search/scroll',
                                        json={'scroll':'5m','scroll_id':scroll_id},timeout=30)
                response.raise_for_status()
                page = response.json()
                scroll_id = page['_scroll_id']
        assert count == expected, (count, expected)
        pathlib.Path(str(final)+'.part').rename(final)
        receipt = {'index':index,'documents':count,'uncompressed_sha256':digest.hexdigest(),
                   'archive_bytes':final.stat().st_size}
        receipts.append(receipt)
        print(json.dumps(receipt),flush=True)
    finally:
        session.delete(origin+'/_search/scroll',json={'scroll_id':[scroll_id]},timeout=30).raise_for_status()
(directory/'receipt.json').write_text(json.dumps(receipts,indent=2)+'\n')
