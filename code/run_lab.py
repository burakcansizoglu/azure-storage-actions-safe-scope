#!/usr/bin/env python3
"""Bounded Azure Storage Actions fixture lab. No keys, SAS or production data."""
from __future__ import annotations
import argparse, base64, csv, datetime as dt, json, os, pathlib, subprocess, sys, time, uuid

SUB=os.environ['AZURE_SUBSCRIPTION_ID']
ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'verification'; OUT.mkdir(parents=True,exist_ok=True)
LEDGER=OUT/'resource-ledger.json'
API_TASK='2023-01-01'; API_ASSIGN='2026-04-01'
ARM='https://management.azure.com'
def now(): return dt.datetime.now(dt.timezone.utc).isoformat()
def write(name,obj): (OUT/name).write_text(json.dumps(obj,indent=2),encoding='utf-8')
def save(state): write('resource-ledger.json',state)
def az(args,label=None,okay=False):
    cmd=['az',*args,'--subscription',SUB,'--output','json','--only-show-errors']
    start=time.monotonic(); p=subprocess.run(cmd,capture_output=True,text=True,timeout=300)
    record={'at':now(),'command':cmd,'exit_code':p.returncode,'seconds':round(time.monotonic()-start,3)}
    if p.returncode:
        record['stderr']=p.stderr
        if label: write(label,record)
        if not okay: raise RuntimeError(f"Azure command failed: {' '.join(args[:4])}: {p.stderr[:1200]}")
        return None
    val=json.loads(p.stdout) if p.stdout.strip() else None
    record['result']=val
    if label: write(label,record)
    return val
def rest(method,url,body=None,label=None,okay=False):
    args=['rest','--method',method,'--url',url]
    if body is not None:
        p=OUT/'request-body.json';p.write_text(json.dumps(body),encoding='utf-8');args+=['--body','@'+str(p)]
    return az(args,label,okay)
def poll_resource(url,label,max_s=300):
    deadline=time.monotonic()+max_s
    while True:
        v=rest('get',url,label=label)
        status=v.get('properties',{}).get('provisioningState')
        if status in ('Succeeded',None): return v
        if status in ('Failed','Canceled'):raise RuntimeError('Provisioning '+status)
        if time.monotonic()>deadline:raise TimeoutError('Provisioning timed out')
        print('Provisioning:',status,flush=True);time.sleep(10)
def base(s):return f"{ARM}/subscriptions/{SUB}/resourceGroups/{s['resource_group']}"
def taskurl(s):return base(s)+f"/providers/Microsoft.StorageActions/storageTasks/{s['task']}?api-version={API_TASK}"
def accountid(s):return f"/subscriptions/{SUB}/resourceGroups/{s['resource_group']}/providers/Microsoft.Storage/storageAccounts/{s['account']}"
def assignmenturl(s,name):return ARM+accountid(s)+f"/storageTaskAssignments/{name}?api-version={API_ASSIGN}"
def blob_cmd(s,args):return ['storage',*args,'--account-name',s['account'],'--auth-mode','login']
def caller_oid():
    # Read only the caller's oid claim in memory. Never print/save the bearer token.
    p=subprocess.run(['az','account','get-access-token','--resource','https://management.azure.com/','--subscription',SUB,'--output','json','--only-show-errors'],capture_output=True,text=True,timeout=60)
    if p.returncode:raise RuntimeError('Existing ARM authentication could not identify the caller')
    token=json.loads(p.stdout)['accessToken']; segment=token.split('.')[1]
    claims=json.loads(base64.urlsafe_b64decode(segment+'='*(-len(segment)%4)))
    return claims['oid']
def tags(s):
    vals=[]
    for name in s['fixture_names']:
        v=az(blob_cmd(s,['blob','tag','list','--container-name','fixtures','--name',name]))
        vals.append({'name':name,'tags':v})
    return vals
def deploy():
    if LEDGER.exists():
        old=json.loads(LEDGER.read_text())
        if not old.get('cleanup_verified') and old['subscription']!=SUB:raise RuntimeError('An unfinished ledger belongs to another subscription; inspect before retry')
        if not old.get('cleanup_verified') and az(['group','exists','--name',old['resource_group']]): raise RuntimeError('Existing ledger group still exists; inspect before retry')
        write('previous-attempt-'+old['location']+'.json',old)
    stamp=dt.datetime.now(dt.timezone.utc).strftime('%m%d%H%M')
    s={'run_id':'nx-blog-20261211-az','created_at':now(),'subscription':SUB,'location':os.environ.get('AZURE_LOCATION','northeurope'),'resource_group':os.environ.get('AZURE_RESOURCE_GROUP','nx-blog-storage-actions-lab-20261211'),'account':'nxblogsa'+stamp+uuid.uuid4().hex[:4],'task':'nxblogtask'+stamp,'providers':{},'fixture_names':['alpha.json','beta.json','gamma.JSON','notes.txt','folder/delta.json','excluded/skip.json'],'cleanup_verified':False}
    original_path=OUT/'provider-original-states.json'
    originals=json.loads(original_path.read_text()) if original_path.exists() else (old.get('providers',{}) if 'old' in locals() else {})
    save(s)
    for provider in ('Microsoft.Storage','Microsoft.StorageActions'):
        v=az(['provider','show','--namespace',provider],provider.replace('.','-')+'-before.json');originals.setdefault(provider,v['registrationState']);original_path.write_text(json.dumps(originals,indent=2));s['providers'][provider]=originals[provider];save(s)
        if v['registrationState']!='Registered':
            az(['provider','register','--namespace',provider])
            deadline=time.monotonic()+360
            while True:
                state=az(['provider','show','--namespace',provider])['registrationState']
                if state=='Registered':break
                if time.monotonic()>deadline:raise TimeoutError('Provider registration timeout: '+provider)
                print('Registering',provider,state,flush=True);time.sleep(10)
    exists=az(['group','exists','--name',s['resource_group']])
    if exists:
        existing=az(['group','show','--name',s['resource_group']],'resource-group.json')
        if existing.get('tags',{}).get('RunId')!=s['run_id']:raise RuntimeError('Existing resource group is not owned by this lab')
        if az(['resource','list','--resource-group',s['resource_group']]):raise RuntimeError('Existing lab resource group is not empty')
    else:az(['group','create','--name',s['resource_group'],'--location',s['location'],'--tags','RunId='+s['run_id'],'Purpose=NextrazenBlogLab','DeleteAfterLab=true'],'resource-group.json')
    s['resource_group_created']=True;save(s)
    az(['storage','account','create','--name',s['account'],'--resource-group',s['resource_group'],'--location',s['location'],'--sku','Standard_LRS','--kind','StorageV2','--allow-blob-public-access','false','--allow-shared-key-access','false','--https-only','true','--min-tls-version','TLS1_2','--default-action','Allow','--bypass','AzureServices','--tags','RunId='+s['run_id'],'Purpose=NextrazenBlogLab'],'storage-account.json')
    # Assign data-plane access only inside this newly created lab account.
    uid=caller_oid()
    s['caller_object_id']=uid;save(s)
    az(['role','assignment','create','--assignee-object-id',uid,'--assignee-principal-type','User','--role','Storage Actions Blob Data Operator','--scope',accountid(s)],'caller-data-role.json')
    deadline=time.monotonic()+300
    while True:
        result=az(blob_cmd(s,['container','create','--name','fixtures']),okay=True)
        if result is not None:break
        if time.monotonic()>deadline:raise TimeoutError('Data role propagation timeout')
        print('Waiting for lab-scoped blob data role',flush=True);time.sleep(10)
    az(blob_cmd(s,['container','create','--name','reports']),'report-container.json')
    for i,name in enumerate(s['fixture_names']):
        p=OUT/f'fixture-{i}.txt';p.write_text(json.dumps({'synthetic':True,'fixture':name,'record':i}),encoding='utf-8')
        az(blob_cmd(s,['blob','upload','--container-name','fixtures','--name',name,'--file',str(p),'--overwrite','true','--tags','stage=raw']),'fixture-upload-'+str(i)+'.json')
    write('blob-tags-before.json',tags(s))
    body={'identity':{'type':'SystemAssigned'},'location':s['location'],'tags':{'RunId':s['run_id'],'Purpose':'NextrazenBlogLab'},'properties':{'description':'Synthetic canary tags; no delete or immutability operation','enabled':True,'action':{'if':{'condition':"[[and(equals(Container.Name, 'fixtures'), endsWith_cs(Name, '.json'))]]",'operations':[{'name':'SetBlobTags','parameters':{'stage':'raw','review':'canary'},'onSuccess':'continue','onFailure':'break'}]}}}}
    (ROOT/'code/task.json').write_text(json.dumps(body,indent=2),encoding='utf-8')
    rest('put',taskurl(s),body,'task-create-response.json');task=poll_resource(taskurl(s),'task-ready.json')
    principal=task['identity']['principalId'];s['task_principal_id']=principal;save(s)
    az(['role','assignment','create','--assignee-object-id',principal,'--assignee-principal-type','ServicePrincipal','--role','Storage Actions Blob Data Operator','--scope',accountid(s)],'task-data-role.json')
    s['ready_for_assignment_at']=now();save(s)
    write('portal-links.json',{'resource_group':f"https://portal.azure.com/#@/resource/subscriptions/{SUB}/resourceGroups/{s['resource_group']}/overview",'storage_account':f"https://portal.azure.com/#@/resource{accountid(s)}/overview",'task':f"https://portal.azure.com/#@/resource/subscriptions/{SUB}/resourceGroups/{s['resource_group']}/providers/Microsoft.StorageActions/storageTasks/{s['task']}/overview"})
    print(json.dumps({'stage':'deployed','resource_group':s['resource_group'],'account':s['account'],'task':s['task'],'location':s['location']}),flush=True)
def run(s,kind):
    name='nexmock' if kind=='MockRun' else 'nexreal'
    start=(dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=45)).isoformat().replace('+00:00','Z')
    body={'properties':{'taskId':taskurl(s).split('?')[0].removeprefix(ARM),'enabled':True,'description':'Six synthetic objects; reversible tag operation','executionContext':{'trigger':{'type':kind,'parameters':{'startOn':start}},'target':{'prefix':['fixtures/'],'excludePrefix':['fixtures/excluded/']}},'report':{'prefix':'reports'}}}
    # Resume a queued assignment without moving its scheduled time or duplicating a run.
    existing=rest('get',assignmenturl(s,name),label=name+'-resume-check.json',okay=True)
    if existing is None:
        write(name+'-request.json',body)
        rest('put',assignmenturl(s,name),body,name+'-create.json');poll_resource(assignmenturl(s,name),name+'-ready.json')
    else:
        p=existing['properties']
        assert p['taskId'].lower()==body['properties']['taskId'].lower(),'Existing assignment belongs to another task'
        assert p['executionContext']['target']==body['properties']['executionContext']['target'],'Existing assignment target differs'
        assert p['executionContext']['trigger']['type']==kind,'Existing assignment trigger differs'
        print('Resuming existing',kind,'assignment',name,flush=True)
    reporturl=assignmenturl(s,name).split('?')[0]+f'/reports?api-version={API_ASSIGN}'
    timeout_s=int(os.environ.get('AZURE_ASSIGNMENT_TIMEOUT_SECONDS','2700'))
    if not 60<=timeout_s<=3600:raise ValueError('Assignment timeout must be 60..3600 seconds')
    deadline=time.monotonic()+timeout_s
    last_progress=0
    while True:
        report=rest('get',reporturl,label=name+'-reports-latest.json'); values=report.get('value',[])
        if values:
            p=values[-1].get('properties',{});status=p.get('runStatus') or p.get('status')
            print(kind,json.dumps(p),flush=True)
            if p.get('finishTime') or status in ('Succeeded','Completed','Failed','Canceled'):
                s[kind]={'finished_at':now(),'report':values[-1]};save(s)
                if p.get('runResult')!='Succeeded': raise RuntimeError('Assignment did not succeed: '+json.dumps(p))
                break
        elif time.monotonic()-last_progress>=60:
            print(kind,'queued; no service report yet',now(),flush=True);last_progress=time.monotonic()
        if time.monotonic()>deadline:raise TimeoutError(f'Assignment run did not finish in {timeout_s} seconds')
        time.sleep(20)
    after=tags(s);write('blob-tags-after-'+kind.lower()+'.json',after)
    if kind=='MockRun':
        before=json.loads((OUT/'blob-tags-before.json').read_text());assert after==before,'Mock run modified tags'
    else:
        expected={'alpha.json','beta.json','folder/delta.json'}
        for row in after:
            actual=row['tags'].get('review')=='canary'
            assert actual==(row['name'] in expected),f"Unexpected mutation decision: {row}"
    write(kind.lower()+'-assertions.json',{'status':'passed','verified_at':now(),'fixture_count':len(after),'expected_operated_objects':3,'mock_did_not_mutate':kind=='MockRun','predicate':'Container fixtures AND case-sensitive .json suffix; excluded prefix excluded'})
    # Save actual report blobs to the local archive before deletion.
    blobs=az(blob_cmd(s,['blob','list','--container-name','reports']),'report-blob-index.json')
    dest=OUT/'reports';dest.mkdir(exist_ok=True)
    for i,b in enumerate(blobs):
        suffix=pathlib.Path(b['name']).suffix.lower() or '.bin'
        az(blob_cmd(s,['blob','download','--container-name','reports','--name',b['name'],'--file',str(dest/f'{kind.lower()}-{i}{suffix}'),'--overwrite','true']))
    print(json.dumps({'stage':kind+'-verified','fixture_count':len(after)}),flush=True)
def cleanup(s):
    result={'started_at':now(),'resource_group':s['resource_group'],'provider_restorations':{},'lab_data_role_assignments_deleted':[],'lab_data_role_assignments_already_absent':[],'lab_assignments_deleted':[]}
    # Remove assignment references before deleting the task/account or its data permissions.
    for name in ('nexmock','nexreal'):
        existing=rest('get',assignmenturl(s,name),okay=True)
        if existing:
            if existing['properties']['taskId'].lower()!=taskurl(s).split('?')[0].removeprefix(ARM).lower():raise RuntimeError('Cleanup assignment ownership mismatch')
            # The CLI follows the async operation to terminal success; plain DELETE acceptance is insufficient.
            # Serialize deletions because both assignments update the same task's reference list.
            az(['storage','account','task-assignment','delete','--account-name',s['account'],'--resource-group',s['resource_group'],'--name',name,'--yes'],'cleanup-'+name+'-delete.json')
            references_url=taskurl(s).split('?')[0]+'/storageTaskAssignments?api-version='+API_TASK
            deadline=time.monotonic()+600
            expected_id=assignmenturl(s,name).split('?')[0].removeprefix(ARM).lower()
            while True:
                refs=rest('get',references_url,label='cleanup-'+name+'-references-latest.json')['value']
                if not any(r['id'].lower()==expected_id for r in refs):break
                if time.monotonic()>deadline:raise TimeoutError('Deleted assignment still referenced by task; preserve account/RG')
                time.sleep(10)
            result['lab_assignments_deleted'].append(name)
    # Storage RP deletion is asynchronous and updates references in Storage Actions RP.
    # Keep both the account and task RG alive until those task-side references disappear.
    task=rest('get',taskurl(s),okay=True)
    if task:
        if task.get('tags',{}).get('RunId')!=s['run_id']:raise RuntimeError('Cleanup task ownership mismatch')
        references_url=taskurl(s).split('?')[0]+'/storageTaskAssignments?api-version='+API_TASK
        deadline=time.monotonic()+600
        while True:
            refs=rest('get',references_url,label='cleanup-task-references-latest.json')['value']
            if not refs:break
            if time.monotonic()>deadline:raise TimeoutError('Task-side assignment references remain; preserve account/RG and retry cleanup after reconciliation')
            print('Waiting for task-side assignment references to disappear',flush=True);time.sleep(10)
        result['task_assignment_references_remaining']=0
        rest('delete',taskurl(s),label='cleanup-task-delete.json')
        deadline=time.monotonic()+300
        while True:
            current=rest('get',taskurl(s),label='cleanup-task-absence-latest.json',okay=True)
            if current is None:
                check=json.loads((OUT/'cleanup-task-absence-latest.json').read_text())
                if not any(code in check.get('stderr','') for code in ('ResourceNotFound','ResourceGroupNotFound','Not Found')):raise RuntimeError('Task absence was not confirmed by a NotFound response')
                break
            if time.monotonic()>deadline:raise TimeoutError('Task deletion not yet confirmed; preserve account/RG')
            time.sleep(10)
        result['task_absent_before_account_deletion']=True
    # Delete only data-role grants whose recorded scope is this exact owned account.
    # Subscription Owner/delegation assignments created by the user are never targets.
    current_roles={r['id'].lower():r for r in az(['role','assignment','list','--all'],'cleanup-data-roles-before.json')}
    tracked_role_ids=set()
    for filename in ('task-data-role.json','caller-data-role.json'):
        path=OUT/filename
        if not path.exists():continue
        role=json.loads(path.read_text()).get('result') or {}
        if role.get('scope','').lower()!=accountid(s).lower():continue
        if not role.get('roleDefinitionId','').lower().endswith('/4bad4d9e-2a13-4888-94bb-c8432f6f3040'):raise RuntimeError('Unexpected role definition in lab cleanup record')
        tracked_role_ids.add(role['id'].lower())
        current=current_roles.get(role['id'].lower())
        if current is None:
            result['lab_data_role_assignments_already_absent'].append(role['id'])
            continue
        if current.get('scope','').lower()!=accountid(s).lower() or not current.get('roleDefinitionId','').lower().endswith('/4bad4d9e-2a13-4888-94bb-c8432f6f3040'):raise RuntimeError('Current role assignment is not the owned lab data grant')
        if role.get('principalId') and current.get('principalId')!=role['principalId']:raise RuntimeError('Current role assignment principal differs from lab record')
        az(['role','assignment','delete','--ids',current['id']])
        result['lab_data_role_assignments_deleted'].append(current['id'])
    if s.get('resource_group_created'):
        actual=az(['group','show','--name',s['resource_group']],okay=True)
        if actual and actual.get('tags',{}).get('RunId')!=s['run_id']:raise RuntimeError('Cleanup ownership mismatch; refusing group delete')
        if actual:az(['group','delete','--name',s['resource_group'],'--yes','--no-wait'])
        deadline=time.monotonic()+600
        while az(['group','exists','--name',s['resource_group']]):
            if time.monotonic()>deadline:raise TimeoutError('Resource group deletion not confirmed')
            print('Waiting for owned resource group deletion',flush=True);time.sleep(15)
    result['resource_group_absent']=not az(['group','exists','--name',s['resource_group']])
    remaining=az(['resource','list','--tag','RunId='+s['run_id']],'cleanup-tagged-resource-query.json')
    result['tagged_resources_remaining']=len(remaining)
    assignments=az(['role','assignment','list','--all'])
    result['lab_data_role_assignments_remaining']=[r['id'] for r in assignments if r['id'].lower() in tracked_role_ids]
    for provider,original in s['providers'].items():
        resources=[r for r in az(['resource','list']) if r.get('type','').lower().startswith(provider.lower()+'/')]
        if original=='NotRegistered' and not resources:
            az(['provider','unregister','--namespace',provider]);result['provider_restorations'][provider]='Unregistration requested; no remaining provider resources'
        else:result['provider_restorations'][provider]='Preserved; shared provider use or originally registered'
    result['completed_at']=now();result['status']='passed' if result['resource_group_absent'] and not remaining and not result['lab_data_role_assignments_remaining'] else 'failed'
    write('cleanup-receipt.json',result);s['cleanup_verified']=result['status']=='passed';s['cleanup_at']=now();save(s)
    print(json.dumps(result),flush=True)
def main():
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['deploy','mock','real','cleanup']);a=p.parse_args()
    if a.stage=='deploy':
        prior=LEDGER.read_text() if LEDGER.exists() else None
        try:deploy()
        except Exception:
            # A preflight refusal must not delete an already-running lab from its old ledger.
            if LEDGER.exists() and LEDGER.read_text()!=prior:
                try:cleanup(json.loads(LEDGER.read_text()))
                except Exception as e:write('cleanup-error.json',{'error':str(e),'at':now()})
            raise
    else:
        s=json.loads(LEDGER.read_text())
        if s['subscription']!=SUB:raise RuntimeError('Subscription differs from ledger')
        if a.stage=='cleanup':cleanup(s)
        else:run(s,'MockRun' if a.stage=='mock' else 'RunOnce')
if __name__=='__main__':main()
