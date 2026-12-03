#!/bin/sh
# Run against checked-out source only. No live server, secrets, or production data.
set -eu
cd "$(dirname "$0")/.."
for test in preview/test_demo_v7.cjs preview/test_project_identity_v71.cjs preview/test_transfer_v71.cjs preview/test_integrity_center_v71.cjs; do
  node "$test"
done
cd source/hrpm/code
python3 -m py_compile server.py hrpm_task_confirmation.py hrpm_staff_view.py hrpm_agent_runner.py video_schedule_parser.py
for test in test_project_identity_v71.py test_schedule_integrity_v71.py test_transfer_audit_v71.py test_confirmation.py test_feedback.py test_staff_view.py test_agent_runner.py test_agent_integrity_v71.py test_hrpm_http.py; do
  python3 "$test"
done
