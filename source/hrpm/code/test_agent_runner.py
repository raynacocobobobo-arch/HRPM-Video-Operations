import copy
import tempfile
import unittest
from pathlib import Path
from hrpm_agent_runner import plan, dispatch, open_ledger, validate, valid_url, query_tasks, message
import json
import subprocess
import sys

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
    def test_query_and_project_number(self):
        d=fixture(); original=copy.deepcopy(d)
        result=query_tasks(d)
        self.assertEqual(result['count'],3)
        self.assertEqual(result['pending'],1)
        self.assertEqual(query_tasks(d,'2026-07-16','A','D-b')['count'],1)
        self.assertEqual(query_tasks(d,'2026-07-16','B')['count'],0)
        self.assertEqual(query_tasks(d,'2026-07-15','A','D')['count'],0)
        self.assertNotIn('PRIVATE',str(result))
        self.assertIn('不代表人员空闲',result['scope'])
        self.assertEqual(d,original)
        with self.assertRaises(ValueError): query_tasks(d,'2026-07-32')

    def test_cli_read_only(self):
        with tempfile.TemporaryDirectory() as p:
            path=Path(p)/'snapshot.json'
            path.write_text(json.dumps(fixture()),encoding='utf-8')
            cmd=[sys.executable,str(Path(__file__).with_name('hrpm_agent_runner.py')),
                 '--snapshot',str(path),'--mode','query','--employee','A']
            result=subprocess.run(cmd,capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(result.stdout)['count'],1)
            bad=subprocess.run(cmd+['--send'],capture_output=True,text=True)
            self.assertNotEqual(bad.returncode,0)

    def test_notification_examples(self):
        d=fixture()
        text=message(plan(d,'urgent',LINK))
        self.assertIn('D-a',text)
        self.assertIn('D-b',text)
        self.assertNotIn('D-c',text)
        self.assertNotIn('PRIVATE',text)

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
