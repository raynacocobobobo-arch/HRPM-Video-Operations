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
