import json
import os
from pathlib import Path
import time
from urllib.request import Request,urlopen
from uuid import uuid4


def main():
    base='http://127.0.0.1:'+os.environ.get('ARM_HTTP_PORT','8000')
    file=Path(__file__).resolve().parents[1]/'.local-postgres/compose/bootstrap-credentials.json'
    token=json.loads(file.read_text(encoding='utf-8'))[0]['token']
    def call(path,data=None):
        request=Request(base+path,data=json.dumps(data).encode() if data is not None else None,
                        headers={'X-API-Key':token,'Content-Type':'application/json'})
        with urlopen(request,timeout=5) as response:
            return json.load(response)
    for _ in range(45):
        try:
            ready=call('/ready')
            if ready['worker']=='recent_heartbeat':
                break
        except Exception:
            time.sleep(2)
    else:
        raise RuntimeError('Compose API/worker did not become ready')
    created=call('/v1/requests',{'external_id':'compose-smoke-'+uuid4().hex,'text':'Potreban je pristup nalogu za jednog korisnika.'})
    path='/v1/requests/'+created['id']
    assert call(path+'/process',{})['status']=='queued'
    for _ in range(30):
        row=call(path)
        if row['status']=='awaiting_review':
            break
        time.sleep(1)
    assert row['status']=='awaiting_review'
    assert row['result']['trace']['llm_calls']==0
    approved=call(path+'/review',{'expected_version':row['version'],'decision':'approve','draft':'Synthetic Compose verification.'})
    assert approved['status']=='approved'
    print('Compose HTTP smoke passed: real API, PostgreSQL, background worker and explicit approval; no model calls.')


if __name__=='__main__':
    main()
