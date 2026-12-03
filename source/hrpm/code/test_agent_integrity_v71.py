"""Minimal manager summary regression (run python3 test_agent_integrity_v71.py)."""
import unittest
from hrpm_agent_runner import plan

class SummaryTests(unittest.TestCase):
    def test_critical_only(self):
        snapshot={"schema_version":1,"today":"2026-07-15","tasks":[],"integrity":{"critical":3,"review":3}}
        result=plan(snapshot,"manager","https://example.invalid","manager")
        self.assertEqual(len(result),1)
        self.assertIn("数据关联严重异常：3 项（人工核对）",result[0]["lines"])
    def test_review_only_no_notification(self):
        snapshot={"schema_version":1,"today":"2026-07-15","tasks":[],"integrity":{"critical":0,"review":190}}
        self.assertEqual(plan(snapshot,"manager","https://example.invalid","manager"),[])
    def test_legacy_snapshot(self):
        self.assertEqual(plan({"schema_version":1,"today":"2026-07-15","tasks":[]},"manager","https://example.invalid","manager"),[])
if __name__=="__main__": unittest.main()
