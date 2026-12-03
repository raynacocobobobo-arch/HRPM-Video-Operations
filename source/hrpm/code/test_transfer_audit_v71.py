"""Run with python3 test_transfer_audit_v71.py; no production data."""
import ast, unittest
from pathlib import Path
from datetime import date, datetime
import secrets
names = {"_VideoSyncConflict","_video_transfer_assignment","_video_integrity_audit","_video_validate_link_input","_valid_video_month_day","_upsert_project_timeline_node","_auto_sync_staff_costs","_video_locked_cost_links","_parse_rate"}
tree = ast.parse(Path(__file__).with_name("server.py").read_text(encoding="utf-8"))
ns = {"date": date, "datetime": datetime, "secrets": secrets, "_recompute_video_staff_member": lambda s: None, "_sync_video_project_dates": lambda p: None}
exec(compile(ast.Module(body=[n for n in tree.body if getattr(n,"name","") in names], type_ignores=[]),"server.py","exec"),ns)
transfer, audit, conflict = (ns[k] for k in ("_video_transfer_assignment","_video_integrity_audit","_VideoSyncConflict"))
class Tests(unittest.TestCase):
    def fixture(self):
        a={"date":"2026-07-15","project_row":8,"link_id":"L","start":"09:00","end":"12:00","kind":"拍摄","content":"测试","billing":"自定义","custom_amount":"500","equipment":"自带设备"}
        p={"row":8,"project_uid":"U","timeline":[{"date":a["date"],"staff":"甲","link_id":"L"}],"costs":[]}
        d={"months":{"2026-07":{"projects":[p],"staff":[{"name":"甲","assignments":[a]},{"name":"乙","assignments":[]}],"dates":[a["date"]]}},"staff_profiles":{"甲":{"day_rate":"900","half_day_rate":"450"},"乙":{"day_rate":"800","half_day_rate":"400"}}}
        return d,p,a
    def test_transfer(self):
        d,p,a=self.fixture()
        ns["_auto_sync_staff_costs"](d,"2026-07",a["date"],"甲",[a])
        transfer(d,"2026-07","甲","乙","2026-07-15","2026-07-16","L",a.copy())
        self.assertEqual(p["timeline"][0]["staff"],"乙")
        self.assertEqual(p["costs"][0]["amount"],400)
        self.assertEqual(len(p["costs"]),1)
        self.assertEqual(audit(d)["total"],0)
    def test_stale_and_orphan(self):
        d,p,a=self.fixture()
        with self.assertRaises(conflict): transfer(d,"2026-07","甲","乙","2026-07-15","2026-07-16","L",dict(a,content="旧"))
        p["timeline"]=[]
        self.assertEqual(audit(d)["counts"]["missing_or_duplicate_link"],1)
    def test_locked(self):
        d,p,a=self.fixture()
        ns["_auto_sync_staff_costs"](d,"2026-07",a["date"],"甲",[a])
        p["costs"][0]["locked"]=True
        with self.assertRaises(conflict): transfer(d,"2026-07","甲","乙","2026-07-15","2026-07-16","L",a.copy())
if __name__=="__main__": unittest.main()
