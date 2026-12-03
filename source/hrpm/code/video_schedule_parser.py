#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parse 恩万视频部排期 Excel into normalized JSON for dashboard use."""
import json
import re
import posixpath
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, date
from pathlib import Path

NS = {
    'main': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
}

TIME_LABELS = {'8:00前','8:00-9:00','9:00-10:00','10:00-11:00','11:00-12:00','12:00-13:00','13:00-14:00','14:00-15:00','15:00-16:00','16:00-17:00','17:00-18:00','18:00后','时间'}
PROJECT_STAGES = ['未排期','筹备中','拍摄中','剪辑中','修改中','待交付','已完成','暂停/取消']
REST_WORDS = ('休','病假','请假','法定假','休半天')
SHOOT_WORDS = ('拍摄','补拍','航拍','勘景','堪景','选角','会议','采访','手术','门诊','婚礼','A机位','B机位','女方','男方','摇臂','典礼')
EDIT_WORDS = ('剪辑','包装','修改','调色','粗剪','精剪','出片','交片','DEMO','demo','小样','长片','短片','快剪')
PREP_WORDS = ('脚本','分镜','策划','设计','沟通','对接','筹备','整理','素材','文案','方案','准备')
DONE_WORDS = ('AC','已交','交片','终稿','出片')
CANCEL_WORDS = ('取消','暂停')


def excel_date(value):
    try:
        n = float(value)
        if 30000 < n < 60000:
            return (datetime(1899, 12, 30) + timedelta(days=n)).date().isoformat()
    except Exception:
        pass
    return ''


def colrow(ref):
    m = re.match(r'([A-Z]+)(\d+)', ref)
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)), col


def shared_strings(z):
    ss = []
    if 'xl/sharedStrings.xml' not in z.namelist():
        return ss
    root = ET.fromstring(z.read('xl/sharedStrings.xml'))
    for si in root.findall('main:si', NS):
        ss.append(''.join(t.text or '' for t in si.iter('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t')))
    return ss


def workbook_sheets(z):
    wb = ET.fromstring(z.read('xl/workbook.xml'))
    rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
    id_to_target = {rel.attrib['Id']: rel.attrib['Target'] for rel in rels}
    sheets = []
    for s in wb.findall('main:sheets/main:sheet', NS):
        rid = s.attrib['{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id']
        target = id_to_target[rid]
        if target.startswith('/'):
            target = posixpath.normpath(target.lstrip('/'))
        elif not target.startswith('xl/'):
            target = posixpath.normpath(posixpath.join('xl', target))
        sheets.append((s.attrib['name'], target))
    return sheets


def load_cells(z, target, ss):
    root = ET.fromstring(z.read(target))
    rows = {}
    maxr = maxc = 0
    def val(c):
        t = c.attrib.get('t')
        if t == 'inlineStr':
            return ''.join(x.text or '' for x in c.iter('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t')).strip()
        v = c.find('main:v', NS)
        if v is None:
            return ''
        text = (v.text or '').strip()
        if t == 's':
            try:
                return ss[int(text)].strip()
            except Exception:
                return text
        return text
    for c in root.iter('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c'):
        v = val(c)
        if v != '':
            r, co = colrow(c.attrib['r'])
            rows.setdefault(r, {})[co] = v
            maxr = max(maxr, r)
            maxc = max(maxc, co)
    return rows, maxr, maxc


def date_columns(rows):
    out = []
    for co, v in sorted(rows.get(6, {}).items()):
        d = excel_date(v)
        if d:
            out.append((co, d))
    return out


def infer_stage(texts, type_value=''):
    joined = ' '.join(t for t in texts if t)
    if any(w in joined or w in type_value for w in CANCEL_WORDS):
        return '暂停/取消'
    if any(w in joined for w in DONE_WORDS):
        return '已完成'
    # later keywords should not hide active shooting if shooting is present today-like block
    if any(w in joined for w in EDIT_WORDS):
        return '剪辑中'
    if any(w in joined for w in SHOOT_WORDS):
        return '拍摄中'
    if any(w in joined for w in PREP_WORDS):
        return '筹备中'
    return '未排期' if not joined.strip() else '筹备中'


def parse_project_sheet(sheet_name, rows, maxr, dates):
    col_to_date = dict(dates)
    projects = []
    for r in range(8, maxr + 1):
        name = rows.get(r, {}).get(1, '').strip()
        if not name:
            continue
        pno = rows.get(r, {}).get(2, '').strip()
        typ = rows.get(r, {}).get(3, '').strip()
        owner = rows.get(r, {}).get(4, '').strip()
        timeline = []
        task_texts = []
        for co, d in dates:
            v = rows.get(r, {}).get(co, '').strip()
            if v:
                task_texts.append(v)
                timeline.append({'date': d, 'content': v})
        stage = infer_stage(task_texts, typ)
        first_date = timeline[0]['date'] if timeline else ''
        last_date = timeline[-1]['date'] if timeline else ''
        upcoming = [t for t in timeline if t['date'] >= date.today().isoformat()]
        current = upcoming[0]['content'] if upcoming else (timeline[-1]['content'] if timeline else '')
        progress = 0
        if timeline and dates:
            progress = min(100, round(len({t['date'] for t in timeline}) / max(1, len(dates)) * 100))
        projects.append({
            'row': r,
            'name': name,
            'project_no': pno,
            'type': typ,
            'owner': owner,
            'stage': stage,
            'timeline': timeline,
            'task_count': len(timeline),
            'first_date': first_date,
            'last_date': last_date,
            'current_task': current,
            'progress': progress,
            'manual_note': '',
            'priority': '普通',
        })
    return projects


def parse_staff_sheet(sheet_name, rows, maxr, dates):
    people = []
    # person row is first row of a 12-row time block; col2 usually 8:00前/时间
    for r in range(7, maxr + 1):
        name = rows.get(r, {}).get(1, '').strip()
        time_label = rows.get(r, {}).get(2, '').strip()
        if name and (time_label in TIME_LABELS or r == 7):
            people.append((r, name))
    staff = []
    for idx, (start, name) in enumerate(people):
        end = people[idx + 1][0] - 1 if idx + 1 < len(people) else min(maxr, start + 11)
        assignments = []
        rest_count = 0
        for rr in range(start, end + 1):
            time_label = rows.get(rr, {}).get(2, '').strip() or rows.get(start, {}).get(2, '').strip()
            if time_label == '时间':
                time_label = ''
            for co, d in dates:
                v = rows.get(rr, {}).get(co, '').strip()
                if not v:
                    continue
                kind = '休假' if any(w in v for w in REST_WORDS) else ('拍摄' if any(w in v for w in SHOOT_WORDS) else ('后期' if any(w in v for w in EDIT_WORDS) else '其他'))
                if kind == '休假':
                    rest_count += 1
                assignments.append({'date': d, 'time': time_label, 'content': v, 'kind': kind})
        busy_days = len({a['date'] for a in assignments if a['kind'] != '休假'})
        today_items = [a for a in assignments if a['date'] == date.today().isoformat()]
        future_items = [a for a in assignments if a['date'] >= date.today().isoformat() and a['kind'] != '休假']
        status = '休假' if today_items and all(a['kind'] == '休假' for a in today_items) else ('忙碌' if today_items else ('待安排' if future_items else '空闲'))
        staff.append({
            'name': name,
            'status': status,
            'assignment_count': len(assignments),
            'busy_days': busy_days,
            'rest_count': rest_count,
            'today': today_items,
            'next_assignment': future_items[0] if future_items else None,
            'assignments': assignments,
        })
    return staff


def month_key_from_dates(dates, fallback):
    if dates:
        return dates[0][1][:7]
    m = re.search(r'(\d+)', fallback)
    return f'未知-{m.group(1)}' if m else fallback


def build_summary(months):
    all_projects = []
    all_staff = {}
    for mk, m in months.items():
        for p in m.get('projects', []):
            all_projects.append((mk, p))
        for s in m.get('staff', []):
            acc = all_staff.setdefault(s['name'], {'name': s['name'], 'assignment_count': 0, 'busy_days': 0, 'months': []})
            acc['assignment_count'] += s.get('assignment_count', 0)
            acc['busy_days'] += s.get('busy_days', 0)
            acc['months'].append(mk)
    by_stage = {}
    by_type = {}
    by_owner = {}
    for mk, p in all_projects:
        by_stage[p['stage']] = by_stage.get(p['stage'], 0) + 1
        by_type[p.get('type') or '未填类型'] = by_type.get(p.get('type') or '未填类型', 0) + 1
        by_owner[p.get('owner') or '未填负责人'] = by_owner.get(p.get('owner') or '未填负责人', 0) + 1
    return {
        'month_count': len(months),
        'project_count': len(all_projects),
        'staff_count': len(all_staff),
        'by_stage': by_stage,
        'by_type': by_type,
        'by_owner': by_owner,
        'staff_totals': sorted(all_staff.values(), key=lambda x: x['assignment_count'], reverse=True),
    }


def parse_workbook(path):
    path = str(path)
    with zipfile.ZipFile(path) as z:
        ss = shared_strings(z)
        sheets = workbook_sheets(z)
        loaded = {}
        for name, target in sheets:
            loaded[name] = load_cells(z, target, ss)
        months = {}
        # pair 项目N with 人员N
        for name in [s[0] for s in sheets if s[0].startswith('项目')]:
            suffix = name.replace('项目', '')
            staff_name = '人员' + suffix
            rows, maxr, maxc = loaded[name]
            dates = date_columns(rows)
            mk = month_key_from_dates(dates, name)
            month = months.setdefault(mk, {
                'month': mk,
                'project_sheet': name,
                'staff_sheet': staff_name if staff_name in loaded else '',
                'dates': [d for _, d in dates],
                'projects': [],
                'staff': [],
            })
            month['projects'] = parse_project_sheet(name, rows, maxr, dates)
            if staff_name in loaded:
                srows, smaxr, _ = loaded[staff_name]
                sdates = date_columns(srows)
                if not dates:
                    month['dates'] = [d for _, d in sdates]
                month['staff'] = parse_staff_sheet(staff_name, srows, smaxr, sdates)
    data = {
        'version': '1.0',
        'source_file': Path(path).name,
        'imported_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'months': dict(sorted(months.items())),
    }
    data['summary'] = build_summary(data['months'])
    return data


if __name__ == '__main__':
    import sys
    if len(sys.argv) < 2:
        print('usage: video_schedule_parser.py <xlsx> [out.json]')
        sys.exit(2)
    data = parse_workbook(sys.argv[1])
    if len(sys.argv) >= 3:
        Path(sys.argv[2]).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
