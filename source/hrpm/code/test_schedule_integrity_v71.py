"""V7.1-C: isolated checks of production functions; no data store or network."""
import ast
import unittest
from pathlib import Path
from datetime import datetime
import secrets

names = {"_VideoSyncConflict", "_video_locked_cost_links", "_video_validate_link_input", "_auto_sync_staff_costs", "_parse_rate"}
tree = ast.parse(Path(__file__).with_name("server.py").read_text(encoding="utf-8"))
ns = {"datetime": datetime, "secrets": secrets}
exec(compile(ast.Module(body=[n for n in tree.body if getattr(n, "name", "") in names], type_ignores=[]), "server.py", "exec"), ns)
sync = ns["_auto_sync_staff_costs"]
validate = ns["_video_validate_link_input"]
conflict = ns["_VideoSyncConflict"]
DAY = "2026-07-15"
MONTH = "2026-07"

class IntegrityTests(unittest.TestCase):
    def fixture(self):
        a = {"date": DAY, "project_row": 8, "link_id": "A", "start": "09:00", "end": "12:00", "billing": "半天"}
        b = {"date": DAY, "project_row": 8, "link_id": "B", "start": "13:00", "end": "18:00", "billing": "自定义", "custom_amount": "1000", "subtask_id": "S"}
        p = {"row": 8, "timeline": [{"date": DAY, "staff": "甲", "link_id": "A"}], "subtasks": [{"id": "S", "timeline": [{"date": DAY, "staff": "甲", "link_id": "B"}]}], "costs": []}
        d = {"months": {MONTH: {"projects": [p], "staff": [{"name": "甲", "assignments": [a,b]}]}}, "staff_profiles": {"甲": {"day_rate": "900", "half_day_rate": "450"}}}
        return d,p,a,b

    def test_independent_costs_and_locked_task(self):
        d,p,a,b = self.fixture()
        sync(d,MONTH,DAY,"甲",[a,b])
        self.assertEqual(sum(c["amount"] for c in p["costs"]),1450)
        first = next(c for c in p["costs"] if c["link_id"]=="A")
        first.update(locked=True,amount=500)
        sync(d,MONTH,DAY,"甲",[a,b])
        self.assertEqual(sum(c["amount"] for c in p["costs"]),1500)
        self.assertEqual(len(p["costs"]),2)
        with self.assertRaises(conflict):
            sync(d,MONTH,DAY,"甲",[b])
        self.assertEqual(sum(c["amount"] for c in p["costs"]),1500)

    def test_unlocked_removed_and_legacy_lock(self):
        d,p,a,b = self.fixture()
        sync(d,MONTH,DAY,"甲",[a,b])
        sync(d,MONTH,DAY,"甲",[a])
        self.assertEqual([c["link_id"] for c in p["costs"]],["A"])
        p["costs"][0].update(locked=True)
        p["costs"][0].pop("link_id")
        with self.assertRaises(conflict):
            sync(d,MONTH,DAY,"甲",[a])

    def test_link_scopes(self):
        d,p,a,b = self.fixture()
        validate(d,MONTH,DAY,[a],employee="甲")
        validate(d,MONTH,DAY,[b],row=8,subtask_id="S")
        for blocks, kwargs in [([a,a], {"employee":"甲"}), ([b], {"employee":"甲"}), ([a], {"employee":"乙"}), ([a], {"row":9}), ([{"link_id":"unknown"}], {"row":8})]:
            with self.assertRaises(conflict):
                validate(d,MONTH,DAY,blocks,**kwargs)

if __name__ == "__main__":
    unittest.main()
