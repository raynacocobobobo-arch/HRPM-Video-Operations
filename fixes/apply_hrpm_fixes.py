#!/usr/bin/env python3
"""Apply the audited HRPM baseline bug fixes; no credentials or business data included."""
from pathlib import Path
import sys

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'source' / 'hrpm'
PATCHES = {
    'code/server.py': [
        ('                day_items = [a for a in person.get("assignments", []) if a.get("date") == old_day]\n                targets = [day_items[index]] if 0 <= index < len(day_items) else day_items',
         '                _recompute_video_staff_member(person)\n                day_items = [a for a in person.get("assignments", []) if a.get("date") == old_day]\n                if index != -1 and not 0 <= index < len(day_items):\n                    self._send_json({"error": "排期索引无效，请刷新后重试"}, 400); return\n                targets = day_items if index == -1 else [day_items[index]]'),
        ('                new_data = parse_workbook(upload_path)\n',
         '                new_data = parse_workbook(upload_path)\n                if not any(m.get("dates") for m in new_data.get("months", {}).values()):\n                    self._send_json({"error": "Excel 未识别到有效排期日期，原数据未修改"}, 400); return\n'),
    ],
    'code/video_schedule_parser.py': [
        ('import re\n', 'import re\nimport posixpath\n'),
        ("        if not target.startswith('xl/'):\n            target = 'xl/' + target", "        if target.startswith('/'):\n            target = posixpath.normpath(target.lstrip('/'))\n        elif not target.startswith('xl/'):\n            target = posixpath.normpath(posixpath.join('xl', target))"),
    ],
    'code/video_schedule_dashboard.html': [
        ('_foldedCache[p.row]', '_foldedCache[JSON.stringify([mk,p.row])]'),
        ('let cy=new Date().getFullYear();let years=[...new Set([...dataYears,cy,cy+1,cy+2])].sort();', 'let cy=new Date().getFullYear();let years=[...new Set([...dataYears,String(cy),String(cy+1),String(cy+2)])].sort();'),
        ('let curYM=new Date().toISOString().slice(0,7);', "let now=new Date(),curYM=now.getFullYear()+'-'+String(now.getMonth()+1).padStart(2,'0');"),
        ('${JSON.stringify(d)},${i},${JSON.stringify(a)})', '${JSON.stringify(d)},${(s.assignments||[]).filter(x=>x.date===d).indexOf(a)},${JSON.stringify(a)})'),
        ("mv=Object.assign({},DRAG_STAFF.blk,{link_id:''})", "mv=Object.assign(assignmentToBlock(DRAG_STAFF.blk||{}),{link_id:''})"),
        ('a.date===day&&!a.subtask_id', 'a.date===day&&a.subtask_id==null'),
    ],
}
EXPECTED = {('_foldedCache[p.row]'):2, 'a.date===day&&!a.subtask_id':2}

def main():
    prepared = {}
    for name, pairs in PATCHES.items():
        path = ROOT / name
        original = path.read_bytes().decode('utf-8')
        # Preserve original newline convention.
        sep = '\r\n' if '\r\n' in original else '\n'
        s = original.replace('\r\n', '\n')
        for old, new in pairs:
            count = s.count(old)
            if count != EXPECTED.get(old, 1):
                raise SystemExit(f'Baseline mismatch: {name}, expected {EXPECTED.get(old, 1)} occurrence(s), found {count}; no files changed')
            s = s.replace(old, new)
        prepared[path] = s.replace('\n', sep).encode('utf-8')
    for path, data in prepared.items():
        path.write_bytes(data)
        print('Patched:', path)

if __name__ == '__main__':
    main()
