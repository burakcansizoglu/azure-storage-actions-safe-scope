#!/usr/bin/env python3
"""Call the real Azure condition-preview evaluator; no storage account mutation."""
import datetime as dt, json, os, pathlib, subprocess, time
SUB=os.environ['AZURE_SUBSCRIPTION_ID']
ROOT=pathlib.Path(__file__).resolve().parents[1];OUT=ROOT/'verification';OUT.mkdir(exist_ok=True)
names=['alpha.json','beta.json','gamma.JSON','notes.txt','folder/delta.json','excluded/skip.json']
url=f'https://management.azure.com/subscriptions/{SUB}/providers/Microsoft.StorageActions/locations/northeurope/previewActions?api-version=2023-01-01'
all_results=[]
for operator in ['endsWith','endsWith_cs']:
    body={'properties':{'action':{'elseBlockExists':False,'if':{'condition':f"[[and(equals(Container.Name, 'fixtures'), {operator}(Name, '.json'))]]"}},'container':{'name':'fixtures','metadata':[]},'blobs':[{'name':name,'metadata':[],'tags':[{'key':'stage','value':'raw'}],'properties':[{'key':'BlobType','value':'BlockBlob'},{'key':'AccessTier','value':'Hot'},{'key':'Content-Length','value':'64'}]} for name in names]}}
    path=OUT/f'preview-{operator}-request.json';path.write_text(json.dumps(body,indent=2),encoding='utf-8')
    start=time.monotonic();p=subprocess.run(['az','rest','--method','post','--url',url,'--body','@'+str(path),'--subscription',SUB,'--output','json','--only-show-errors'],capture_output=True,text=True,timeout=120)
    result={'checked_at':dt.datetime.now(dt.timezone.utc).isoformat(),'operator':operator,'api_version':'2023-01-01','region':'northeurope','elapsed_seconds':round(time.monotonic()-start,3),'exit_code':p.returncode}
    if p.returncode:result['error']=p.stderr
    else:
        value=json.loads(p.stdout);result['response']=value
        actual={b['name']:b.get('matchedBlock') for b in value['properties']['blobs']}
        expected={name:('If' if (name.lower().endswith('.json') if operator=='endsWith' else name.endswith('.json')) else 'None') for name in names}
        result['expected']=expected;result['actual']=actual;result['passed']=actual==expected
    (OUT/f'preview-{operator}-response.json').write_text(json.dumps(result,indent=2),encoding='utf-8');all_results.append(result)
    print(json.dumps({k:v for k,v in result.items() if k!='response'}),flush=True)
(OUT/'condition-preview-results.json').write_text(json.dumps({'evidence_type':'Actual Azure previewActions API responses to synthetic object metadata; not an assignment scan or mutation run','results':all_results},indent=2),encoding='utf-8')
if any(r['exit_code'] or not r.get('passed') for r in all_results):raise SystemExit(1)
