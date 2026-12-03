#!/usr/bin/env python3
"""Isolated loopback smoke test. Never point it at production data or a live server."""
import os
import sys
import json
import shutil
import tempfile
import threading
import types
import importlib.util
import secrets
import http.client
from pathlib import Path
from datetime import date, timedelta

SOURCE = Path(__file__).resolve().parent

def main():
    with tempfile.TemporaryDirectory(prefix="hrpm-smoke-") as tmp:
        root = Path(tmp)
        code = root / "code"
        code.mkdir()
        for name in ("server.py", "hrpm_task_confirmation.py", "hrpm_staff_view.py", "video_schedule_parser.py"):
            shutil.copy2(SOURCE / name, code / name)
        # All source paths and home-relative paths resolve to temporary storage.
        os.environ["HOME"] = str(root)
        os.environ["USERPROFILE"] = str(root)
        os.environ.pop("HRPM_AGENT_READ_TOKEN", None)
        sys.path.insert(0, str(code))
        # The separate expense module is not part of this HRPM snapshot.
        # No expense-flow route is called; use an empty stub only in this smoke test.
        sys.modules["expense_flow"] = types.ModuleType("expense_flow")
        spec = importlib.util.spec_from_file_location("hrpm_smoke_server", code / "server.py")
        svc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(svc)
        assert Path(svc.VIDEO_DIR).resolve().is_relative_to(root.resolve())
        Path(svc.VIDEO_DIR).mkdir(parents=True)
        Path(svc.VIDEO_DASHBOARD_FILE).write_text("ADMIN TEST PAGE", encoding="utf-8")
        Path(svc.VIDEO_STAFF_FILE).write_text("STAFF TEST PAGE", encoding="utf-8")
        today = svc._video_today()
        month = today[:7]
        data = {"months": {month: {"dates": [today], "projects": [
            {"row": 8, "name": "虚构测试项目", "project_no": "DEMO-1", "amount": 5000, "timeline": [], "costs": []}],
            "staff": [{"name": "测试甲", "assignments": [{"date": today, "kind": "拍摄", "time": "09:00-12:00",
                "content": "虚构任务", "project_row": 8, "link_id": "L1", "custom_amount": 450}]},
                {"name": "测试乙", "assignments": [{"date": today, "kind": "剪辑", "time": "14:00-17:00",
                "content": "虚构剪辑任务", "project_row": 8, "link_id": "L2"}]}]}}, "staff_profiles": {}}
        Path(svc.VIDEO_DATA_FILE).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        svc.sessions = {"a": {"name": "测试甲", "role": "viewer"},
                        "b": {"name": "测试乙", "role": "viewer"},
                        "admin": {"name": "测试管理", "role": "admin"},
                        "client": {"name": "测试甲方", "role": "client"},
                        "unknown": {"name": "未关联账号", "role": "viewer"}}
        httpd = svc.ThreadingServer(("127.0.0.1", 0), svc.CRMHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        prefix = "/api/video-schedule/"
        def req(route, expected, session=None, body=None, token=None, origin=None):
            headers = {}
            if session: headers["Cookie"] = "session=" + session
            if token: headers["Authorization"] = "Bearer " + token
            if origin: headers["Origin"] = origin
            payload = None
            if body is not None:
                headers["Content-Type"] = "application/json"
                payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
            try:
                conn.request("POST" if body is not None else "GET", prefix + route, payload, headers)
                resp = conn.getresponse()
                raw = resp.read()
                assert resp.status == expected, (route, expected, resp.status, raw[:300])
                return json.loads(raw)
            finally:
                conn.close()
        try:
            req("agent-workbench", 503)
            req("task-workbench", 401)
            req("task-workbench", 403, "client")
            req("data", 403, "client")
            req("data", 403, "unknown")
            req("communications", 403, "a")
            req("settlement", 403, "a")
            req("project-update", 403, "a", {"month": month, "row": 8, "field": "amount", "value": 0})
            public = req("data", 200, "a")
            assert public["amount_hidden"] is True and "amount" not in public["months"][month]["projects"][0]
            assert "custom_amount" not in public["months"][month]["staff"][0]["assignments"][0]
            assert public["months"][month]["staff"][0]["assignments"][0]["project_no"] == "DEMO-1"
            assert req("data", 200, "admin")["months"][month]["projects"][0]["amount"] == 5000
            for session, expected in (("a", b"STAFF TEST PAGE"), ("admin", b"ADMIN TEST PAGE")):
                conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
                try:
                    conn.request("GET", "/video-schedule", headers={"Cookie": "session=" + session})
                    response = conn.getresponse()
                    assert response.status == 200 and response.read() == expected
                finally:
                    conn.close()
            own = req("task-workbench", 200, "a")["tasks"]
            assert len(own) == 1 and own[0]["employee"] == "测试甲"
            assert "amount" not in own[0] and "custom_amount" not in own[0]
            assert own[0]["project_no"] == "DEMO-1"
            task = {"task_id": own[0]["task_id"], "revision": own[0]["revision"]}
            assert len(req("task-workbench", 200, "admin")["tasks"]) == 2
            req("task-confirm", 403, "b", task)
            req("task-confirm", 403, "a", task, origin="https://invalid.example")
            req("task-feedback", 409, "a", {**task, "action": "complete"})
            req("task-feedback", 200, "a", {**task, "action": "issue", "note": "虚构异常"})
            req("task-feedback", 200, "a", {**task, "action": "issue", "note": "虚构异常"})
            assert len(svc.load_video_data_file()["task_feedback_events"]) == 1
            req("task-feedback", 403, "b", {**task, "action": "resolve"})
            req("task-feedback", 403, "admin", {**task, "action": "complete"})
            token = secrets.token_hex(32)
            os.environ["HRPM_AGENT_READ_TOKEN"] = token
            req("agent-workbench", 401, token="wrong")
            agent = req("agent-workbench", 200, token=token)
            assert agent["execution"]["issues"] == 1 and all("issue_note" not in t for t in agent["tasks"])
            req("task-feedback", 200, "admin", {**task, "action": "resolve"})
            one = req("task-confirm", 200, "a", task)
            two = req("task-confirm", 200, "a", task)
            assert one["confirmed_at"] == two["confirmed_at"]
            req("task-feedback", 200, "a", {**task, "action": "complete"})
            assert req("task-workbench", 200, "admin")["execution"]["completed"] == 1
            # Simulate existing backend schedule writes in the isolated store.
            with svc._VIDEO_WRITE_LOCK:
                d = svc.load_video_data_file()
                d["months"][month]["staff"][0]["assignments"][0]["custom_amount"] = 600
                svc.save_video_data_file(d)
            assert req("task-workbench", 200, "a")["tasks"][0]["execution_status"] == "completed"
            with svc._VIDEO_WRITE_LOCK:
                d = svc.load_video_data_file()
                d["months"][month]["staff"][0]["assignments"][0]["content"] = "虚构变更"
                svc.save_video_data_file(d)
            req("task-confirm", 409, "a", task)
            after = req("task-workbench", 200, "a")["tasks"][0]
            assert after["revision"] == task["revision"] + 1 and after["execution_status"] == "pending"
            assert svc.load_video_data_file()["months"][month]["projects"][0]["amount"] == 5000
            # No name-based association in read view, even if text contains a project name.
            with svc._VIDEO_WRITE_LOCK:
                d = svc.load_video_data_file()
                d["months"][month]["staff"][0]["assignments"].append(
                    {"date": today, "kind": "其他", "content": "虚构测试项目 内部事项"})
                svc.save_video_data_file(d)
            admin_data = req("data", 200, "admin")
            extra = next(a for s in admin_data["months"][month]["staff"] for a in s["assignments"]
                         if a["content"] == "虚构测试项目 内部事项")
            assert not extra.get("project_row")
            req("integrity-audit", 403, "a")
            before = Path(svc.VIDEO_DATA_FILE).read_bytes()
            audit = req("integrity-audit", 200, "admin")
            assert audit["read_only"] and audit["counts"]["unassigned_project"] >= 1
            assert Path(svc.VIDEO_DATA_FILE).read_bytes() == before
            assert req("agent-workbench", 200, token=token)["integrity"]["critical"] >= 1
            print("PASS: isolated HRPM HTTP confirmation/feedback/Agent/audit checks")
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)

if __name__ == "__main__":
    main()
