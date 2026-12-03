"""Run isolated regressions against patched server.py using synthetic data only."""
import ast, copy, datetime, functools, json, os, pathlib, tempfile, threading, time, types, unittest, sys
ROOT = pathlib.Path(sys.argv.pop(1)) if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parents[1]/'source'/'hrpm'
TREE = ast.parse((ROOT/'code'/'server.py').read_text())
NAMES = {'_VIDEO_WRITE_LOCK', '_VideoSyncConflict', '_video_locked', 'load_video_data_file', 'save_video_data_file', '_petro_clear_hrpm_refs', '_pull_eos_to_hrpm'}


def env_for(td):
    nodes = [n for n in TREE.body if getattr(n, 'name', None) in NAMES or isinstance(n, ast.Assign) and any(isinstance(t,ast.Name) and t.id=='_VIDEO_WRITE_LOCK' for t in n.targets)]
    # The early sync function references the lock only when called.
    env = dict(os=os, json=json, tempfile=tempfile, threading=threading, wraps=functools.wraps, datetime=datetime.datetime, date=datetime.date, VIDEO_DIR=td, VIDEO_DATA_FILE=os.path.join(td,'data.json'), _pc_num=lambda x:float(x or 0))
    exec(compile(ast.Module(body=nodes,type_ignores=[]),'<isolated server functions>','exec'),env)
    return env


class Regression(unittest.TestCase):
    def test_atomic_save_and_failure(self):
        with tempfile.TemporaryDirectory() as td:
            e=env_for(td);save=e['save_video_data_file'];load=e['load_video_data_file'];data={'months':{},'value':1}
            save(data);self.assertEqual(load(),data)
            with self.assertRaises(TypeError):save({'invalid':object()})
            self.assertEqual(load(),data);self.assertFalse(list(pathlib.Path(td).glob('*.tmp')))
            save({'months':{},'value':2});self.assertEqual(load()['value'],2)
            self.assertGreaterEqual(len(list((pathlib.Path(td)/'backups').glob('*.bak'))),1)
    def test_request_transaction_lock(self):
        from urllib.parse import urlparse
        with tempfile.TemporaryDirectory() as td:
            e=env_for(td);e.update(urlparse=urlparse,_tp_of_path=lambda p: p.startswith('/api/cai1/'))
            method=next(n for n in ast.walk(TREE) if isinstance(n,ast.FunctionDef) and n.name=='do_POST')
            exec(compile(ast.Module(body=[method],type_ignores=[]),'<isolated request wrapper>','exec'),e)
            e['save_video_data_file']({'count':0});entered=threading.Event();release=threading.Event();second=threading.Event();errors=[]
            def run1():
                d=e['load_video_data_file']();entered.set();release.wait(2);d['count']+=1;e['save_video_data_file'](d)
            def run2():
                second.set();d=e['load_video_data_file']();d['count']+=1;e['save_video_data_file'](d)
            def worker(path,fn):
                try:e['do_POST'](types.SimpleNamespace(path=path,_do_post_impl=fn))
                except BaseException as exc:errors.append(exc)
            a=threading.Thread(target=worker,args=('/api/video-schedule/staff-day-save',run1));b=threading.Thread(target=worker,args=('/api/cai1/resync',run2));a.start();self.assertTrue(entered.wait(1));b.start();self.assertFalse(second.wait(.1));release.set();a.join(2);b.join(2)
            self.assertFalse(errors);self.assertFalse(a.is_alive() or b.is_alive());self.assertTrue(second.is_set());self.assertEqual(e['load_video_data_file']()['count'],2)
    def test_sync_scope_and_ambiguity(self):
        with tempfile.TemporaryDirectory() as td:
            e=env_for(td);save=e['save_video_data_file'];load=e['load_video_data_file'];clear=e['_petro_clear_hrpm_refs'];Conflict=e['_VideoSyncConflict']
            node={'date':'2026-12-01','content':'拍摄'};other={'date':'2026-12-02','content':'拍摄'};ref={'month':'2026-12','name':'测试项目','date':node['date'],'content':node['content']}
            data={'months':{'2026-12':{'projects':[{'name':'测试项目','timeline':[node,other]},{'name':'其他项目','timeline':[]}]}}}
            save(data);clear([ref]);got=load()['months']['2026-12']['projects'];self.assertEqual(got[0]['timeline'],[other]);self.assertEqual(len(got),2)
            for nodes in ([node,node],[dict(node,link_id='test')]):
                bad=copy.deepcopy(data);bad['months']['2026-12']['projects'][0]['timeline']=nodes;save(bad)
                with self.assertRaises(Conflict):clear([ref])
                self.assertEqual(load(),bad)
            save(data)
            with self.assertRaises(Conflict):clear([ref,{'name':'bad'}])
            self.assertEqual(load(),data)
    def test_eos_missing_key(self):
        with tempfile.TemporaryDirectory() as td:
            e=env_for(td);e['save_video_data_file']({'months':{'2026-12':{'projects':[{'row':8,'project_no':'T-001','eos_id':'None'}]}}})
            ok,msg=e['_pull_eos_to_hrpm']({'id':'T-002','name':'虚构项目'},'2026-12');self.assertEqual((ok,msg),(True,'ok'))
            self.assertEqual(len(e['load_video_data_file']()['months']['2026-12']['projects']),2)
            self.assertEqual(e['_pull_eos_to_hrpm']({'id':'T-002','name':'虚构项目'},'2026-12'),(True,'already'))


if __name__=='__main__': unittest.main(verbosity=2)
