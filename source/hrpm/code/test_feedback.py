from copy import deepcopy
from hrpm_task_confirmation import *
from test_confirmation import fixture, a

d=fixture(); reconcile_tasks(d, {}); tid=a(d)['task_id']
def fails(exc, fn):
    try: fn()
    except exc: return
    raise AssertionError(exc)
fails(TaskConflict, lambda: apply_feedback(d,tid,1,'A',False,'start'))
fails(PermissionError, lambda: apply_feedback(d,tid,1,'B',False,'issue','conflict'))
fails(PermissionError, lambda: apply_feedback(d,tid,1,'B',True,'complete'))
assert apply_feedback(d,tid,1,'A',False,'issue','conflict')['issue_open']
n=deepcopy(d); reconcile_tasks(n,d); assert public_tasks(n,'A')[0]['issue_open']
assert apply_feedback(d,tid,1,'A',False,'issue','conflict')['issue_open'] and len(d['task_feedback_events'])==1
fails(TaskConflict,lambda: apply_feedback(d,tid,1,'A',False,'issue','different'))
assert not apply_feedback(d,tid,1,'B',True,'resolve')['issue_open']
confirm_task(d,tid,1,'A')
assert apply_feedback(d,tid,1,'A',False,'complete')['execution_status']=='completed'
assert apply_feedback(d,tid,1,'A',False,'complete')['execution_status']=='completed' and len(d['task_feedback_events'])==3
n=deepcopy(d); a(n)['custom_amount']=900; reconcile_tasks(n,d); assert public_tasks(n,'A')[0]['execution_status']=='completed'
n2=deepcopy(n); a(n2)['content']='changed'; reconcile_tasks(n2,n); assert public_tasks(n2,'A')[0]['execution_status']=='pending' and len(n2['task_feedback_events'])==3
fails(TaskConflict,lambda: apply_feedback(n2,tid,1,'A',False,'issue','stale'))
assert execution_summary(public_tasks(d,'A'))=={'pending':0,'accepted':0,'started':0,'completed':1,'issues':0}
assert workbench_tasks(d,'A','2026-07-16')==[]
apply_feedback(n2,tid,2,'A',False,'issue','unresolved'); assert len(workbench_tasks(n2,'A','2026-08-01'))==1
print('16 feedback checks passed')
