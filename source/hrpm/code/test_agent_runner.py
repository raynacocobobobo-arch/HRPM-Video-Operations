import copy
import tempfile
import unittest
from pathlib import Path
from hrpm_agent_runner import plan, dispatch, open_ledger, validate, valid_url

LINK = 'https://hrpm.example.test/video-schedule'

def fixture():
    def task(i, employee, day, state='pending', issue=False):
        return dict(task_id='task_'+i, revision=1, employee=employee, date=day,
                    time='09:00-12:00', kind='拍摄', project_no='D-'+i,
                    content='PRIVATE', execution_status=state, issue_open=issue,
                    confirmed_at='' if state=='pending' else '2026-07-15T00:00:00Z')
    return dict(schema_version=1, today='2026-07-15', tasks=[
        task('a','A','2026-07-15'), task('b','A','2026-07-16'),
        task('c','B','2026-07-15','accepted'), task('d','B','2026-07-15','completed'),
        task('e','C','2026-07-14','started',True), task('f','A','2026-07-20')])

class Tests(unittest.TestCase):
    def test_filters(self):
        d=fixture(); self.assertEqual(len(plan(d,'daily',LINK)),2)
        self.assertEqual(len(plan(d,'urgent',LINK)),2)
        self.assertNotIn('PRIVATE',str(plan(d,'urgent',LINK)))
        self.assertEqual(len(plan(d,'manager',LINK,'M')),1)
    def test_invalid(self):
        d=fixture(); d['tasks'].append(d['tasks'][0])
        with self.assertRaises(ValueError): validate(d)
        with self.assertRaises(ValueError): valid_url('http://example.com')
    def test_dedup_and_version(self):
        d=fixture(); calls=[]
        with tempfile.TemporaryDirectory() as p:
            db=open_ledger(Path(p)/'ledger.db')
            def send(*a): calls.append(a); return True
            run=lambda:dispatch(db,lambda:d,'urgent',LINK,None,{'A'},send)
            self.assertEqual(run()[0]['events'],2); self.assertEqual(run(),[])
            d['tasks'][0]['revision']=2
            self.assertEqual(run()[0]['events'],1); self.assertEqual(len(calls),2)
            db.close()
    def test_confirmation_race(self):
        d=fixture(); newer=copy.deepcopy(d)
        newer['tasks'][0].update(execution_status='accepted',confirmed_at='yes')
        snaps=iter([d,newer]); calls=[]
        with tempfile.TemporaryDirectory() as p:
            db=open_ledger(Path(p)/'ledger.db')
            self.assertEqual(dispatch(db,lambda:next(snaps),'urgent',LINK,None,{'A'},lambda *a:calls.append(a) or True)[0]['events'],1)
            self.assertNotIn('D-a',calls[0][1]); db.close()
    def test_unknown_never_auto_retries(self):
        d=fixture(); calls=[]
        with tempfile.TemporaryDirectory() as p:
            db=open_ledger(Path(p)/'ledger.db')
            def send(*a): calls.append(a); raise RuntimeError('uncertain')
            run=lambda:dispatch(db,lambda:d,'urgent',LINK,None,{'A'},send)
            self.assertEqual(run()[0]['state'],'unknown'); self.assertEqual(run(),[])
            self.assertEqual(len(calls),1); db.close()
    def test_allowlist(self):
        with tempfile.TemporaryDirectory() as p:
            db=open_ledger(Path(p)/'ledger.db')
            self.assertEqual(dispatch(db,fixture,'urgent',LINK,None,{'B'},lambda *a:True),[]); db.close()

if __name__=='__main__': unittest.main()
