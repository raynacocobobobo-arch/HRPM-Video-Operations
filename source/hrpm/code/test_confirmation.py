from copy import deepcopy
from hrpm_task_confirmation import *

def fixture():
    return {'months': {'2026-07': {'projects': [{'row': 8, 'name': 'Demo', 'project_no': 'D1', 'amount': 4000}], 'staff': [{'name': 'A', 'assignments': [{'date':'2026-07-15','time':'08:00-12:00','kind':'拍摄','content':'shoot','project_row':8,'link_id':'L','custom_amount':800}]}, {'name':'B','assignments': [{'date':'2026-07-15','kind':'休假'}]}]}}}

def a(d): return d['months']['2026-07']['staff'][0]['assignments'][0]
d=fixture(); assert needs_initialization(d); reconcile_tasks(d, {}); assert not needs_initialization(d)
tid=a(d)['task_id']; stamp=confirm_task(d,tid,1,'A'); assert confirm_task(d,tid,1,'A')==stamp
try: confirm_task(d,tid,1,'B'); raise AssertionError('ownership')
except PermissionError: pass
p=public_tasks(d,'A')[0]; assert 'custom_amount' not in p and 'amount' not in p and len(public_tasks(d,'B'))==0
n=deepcopy(d); a(n)['custom_amount']=900; reconcile_tasks(n,d); assert a(n)['confirmed_at']==stamp
n2=deepcopy(n); a(n2)['content']='changed'; reconcile_tasks(n2,n); assert a(n2)['task_id']==tid and a(n2)['task_revision']==2 and 'confirmed_at' not in a(n2)
try: confirm_task(n2,tid,1,'A'); raise AssertionError('stale')
except TaskConflict: pass
n3=deepcopy(n2); a(n3)['content']='shoot'; reconcile_tasks(n3,n2); assert a(n3)['task_revision']==3 and 'confirmed_at' not in a(n3)
# Reconstructed rows with no ID retain confirmation only through unique matching.
n=deepcopy(d); a(n).pop('task_id'); a(n).pop('task_revision'); reconcile_tasks(n,d); assert a(n)['confirmed_at']==stamp
# Duplicated ID and link cannot inherit a confirmed task when ambiguous.
n=deepcopy(d); n['months']['2026-07']['staff'][0]['assignments'].append(deepcopy(a(n))); reconcile_tasks(n,d); rows=n['months']['2026-07']['staff'][0]['assignments']; assert len({x['task_id'] for x in rows})==2 and not any(x.get('confirmed_at') for x in rows)
# Removed task and later recreated task cannot inherit old ID.
n=deepcopy(d); n['months']['2026-07']['staff'][0]['assignments']=[]; reconcile_tasks(n,d); new=fixture(); reconcile_tasks(new,n); assert a(new)['task_id']!=tid
print('9 task identity, privacy and confirmation assertions passed')
# Same-name or same-row projects in different months must not be merged.
tasks = [dict(task_id='a',employee='A',month='2026-07',project_row=8,project_name='Same',kind='拍摄',date='2026-07-15',confirmed_at=''),dict(task_id='b',employee='B',month='2026-07',project_row=8,project_name='Same',kind='剪辑',date='2026-07-16',confirmed_at='2026-07-15'),dict(task_id='c',employee='B',month='2026-08',project_row=8,project_name='Same',kind='包装',date='2026-08-01',confirmed_at=''),dict(task_id='d',employee='A',month='2026-07',project_row=None,project_name='Same',kind='其他',date='2026-07-16',confirmed_at='')]
summary=summarize_tasks(tasks,'2026-07-15')
assert summary['counts']=={'total':4,'confirmed':1,'pending':3,'urgent':2}
assert len(summary['projects'])==2 and summary['unlinked']['pending']==1
assert summary['projects'][0]['phases']['shoot']['pending']==1
assert summary['projects'][0]['phases']['post']['confirmed']==1
assert summary['people'][0]['employee']=='A' and summary['people'][0]['urgent']==2
assert summarize_tasks([], '2026-07-15')['counts']['total']==0
assert public_tasks(d,'A')[0]['project_row']==8
print('7 aggregate assertions passed')
