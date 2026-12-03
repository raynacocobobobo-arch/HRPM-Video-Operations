"""Isolated unit tests of actual server definitions; no production imports or data."""
import ast
import json
import unittest
from pathlib import Path

source = Path(__file__).with_name("server.py").read_text(encoding="utf-8")
tree = ast.parse(source)
names = {"_VideoSyncConflict", "_ensure_video_project_uids", "_video_copy_target",
         "_preserve_video_billing", "_upsert_staff_assignment", "_enrich_video_links"}
namespace = {"json": json, "_ensure_video_defaults": lambda data: data}
exec(compile(ast.Module(body=[n for n in tree.body if getattr(n, "name", "") in names], type_ignores=[]), "server.py", "exec"), namespace)
ensure = namespace["_ensure_video_project_uids"]
target = namespace["_video_copy_target"]
upsert = namespace["_upsert_staff_assignment"]
conflict = namespace["_VideoSyncConflict"]

class IdentityTests(unittest.TestCase):
    def fixture(self):
        return {"months": {"2026-07": {"projects": [
            {"row": 1, "name": "同名", "project_no": "A"},
            {"row": 2, "name": "同名", "project_no": "B"},
            {"row": 3, "name": "无号"},
            {"row": 4, "project_no": "D"}, {"row": 5, "project_no": "D"}]},
            "2026-08": {"projects": [{"row": 8, "name": "改名", "project_no": "A"},
            {"row": 3, "name": "无号"}, {"row": 4, "project_no": "D"}]}}}

    def test_legacy_groups(self):
        d = ensure(self.fixture())
        a, b, c, x, y = d["months"]["2026-07"]["projects"]
        aa, cc, xx = d["months"]["2026-08"]["projects"]
        uid = lambda p: p["project_uid"]
        self.assertEqual(uid(a), uid(aa))
        self.assertNotEqual(uid(a), uid(b))
        self.assertNotEqual(uid(c), uid(cc))
        self.assertEqual(len({uid(x), uid(y), uid(xx)}), 3)
        self.assertEqual(d, ensure(self.fixture()))
        before = uid(a)
        a["project_no"] = "CHANGED"
        ensure(d)
        self.assertEqual(before, uid(a))
        self.assertIs(target(a, [aa]), aa)

    def test_copy_conflict(self):
        p = {"project_uid": "U", "project_no": "A"}
        self.assertIsNone(target(p, []))
        with self.assertRaises(conflict):
            target(p, [{"project_uid": "V", "project_no": "A"}])
        with self.assertRaises(conflict):
            target(p, [p.copy(), p.copy()])

    def test_existing_identity_not_guessed(self):
        d = self.fixture()
        d["months"]["2026-07"]["projects"][0]["project_uid"] = "explicit"
        ensure(d)
        self.assertNotEqual(d["months"]["2026-08"]["projects"][0]["project_uid"], "explicit")

    def test_billing_preserved_exact_link(self):
        old = {"date": "2026-07-15", "project_row": 8, "link_id": "L", "equipment": "自带设备",
               "billing": "自定义", "custom_amount": "0", "break_type": "自定义", "break_custom": "1"}
        person = {"assignments": [old]}
        upsert(person, "2026-07-15", "L", "09:00", "12:00", "拍摄", "修改", 8, "P")
        rec = person["assignments"][0]
        for k in ("equipment", "billing", "custom_amount", "break_type", "break_custom"):
            self.assertEqual(rec[k], old[k])
        self.assertEqual(rec["content"], "修改")
        upsert(person, "2026-07-15", "L", "09:00", "12:00", "拍摄", "修改", 9, "Q")
        self.assertNotIn("custom_amount", person["assignments"][0])

    def test_read_view_explicit_only(self):
        day = "2026-07-15"
        a = {"date": day, "content": "同名项目 内部工作"}
        b = {"date": day, "project_row": 8, "content": "明确任务"}
        c = {"date": day, "project_row": 9, "content": "重复行号"}
        projects = [{"row": 8, "name": "同名项目"}, {"row": 7, "name": "同名项目"},
                    {"row": 9, "name": "重复"}, {"row": 9, "name": "重复2"}]
        d = {"months": {"2026-07": {"projects": projects, "staff": [{"name": "甲", "assignments": [a,b,c]}]}}}
        namespace["_enrich_video_links"](d)
        self.assertFalse(a.get("project_row"))
        self.assertEqual(len(projects[0]["staff_by_date"][day]), 1)
        self.assertFalse(projects[1]["staff_by_date"])
        self.assertFalse(projects[2]["staff_by_date"])
        self.assertFalse(projects[3]["staff_by_date"])

    def test_unlinked_subtask_and_zero_billing(self):
        day = "2026-07-15"
        child = {"date": day, "project_row": 8, "subtask_id": "S", "content": "旧子任务"}
        main = {"date": day, "project_row": 8, "link_id": "L", "billing": "自定义",
                "custom_amount": 0, "equipment": "自带设备"}
        person = {"assignments": [child, main]}
        upsert(person, day, "L", "09:00", "12:00", "拍摄", "新内容", 8, "P")
        self.assertIn(child, person["assignments"])
        rec = next(a for a in person["assignments"] if a.get("link_id") == "L")
        self.assertEqual(rec["custom_amount"], 0)
        self.assertEqual(rec["billing"], "自定义")
        self.assertEqual(rec["equipment"], "自带设备")

if __name__ == "__main__":
    unittest.main()
