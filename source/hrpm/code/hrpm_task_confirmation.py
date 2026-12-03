"""HRPM assignment acknowledgement. No finance or notification side effects."""
import json
import secrets
from collections import Counter, defaultdict
from datetime import date, timedelta, datetime, timezone


class TaskConflict(Exception):
    pass


def _items(data):
    for month, m in data.get('months', {}).items():
        projects = {str(p.get('row')): p for p in m.get('projects', [])}
        for person in m.get('staff', []):
            for a in person.get('assignments', []):
                if a.get('kind') == '休假':
                    continue
                p = projects.get(str(a.get('project_row')), {})
                fields = [month, person.get('name', ''), a.get('date', ''),
                          a.get('start', ''), a.get('end', ''), a.get('time', ''),
                          a.get('time_slot', ''), a.get('kind', ''),
                          a.get('project_row', ''), p.get('project_no', ''),
                          p.get('name', a.get('project_name', '')),
                          a.get('subtask_id'), a.get('subtask_name', ''),
                          a.get('content', ''), a.get('equipment', ''),
                          a.get('break_type', ''), a.get('break_custom', '')]
                sig = json.dumps(fields, ensure_ascii=False, separators=(',', ':'))
                yield month, person.get('name', ''), a, p, sig


def _valid_meta(a):
    return (isinstance(a.get('task_id'), str) and a['task_id'].startswith('task_')
            and type(a.get('task_revision')) is int and a['task_revision'] > 0)


def needs_initialization(data):
    rows = list(_items(data))
    ids = Counter(a.get('task_id') for _, _, a, _, _ in rows)
    return any(not _valid_meta(a) or ids[a.get('task_id')] != 1 for _, _, a, _, _ in rows)


def reconcile_tasks(data, previous):
    """Only trust persisted metadata. Preserve unambiguous IDs; reset on change."""
    before, after = list(_items(previous)), list(_items(data))
    old_ids, old_links, old_sig = defaultdict(list), defaultdict(list), defaultdict(list)
    for item in before:
        m, name, a, p, sig = item
        if not _valid_meta(a):
            continue
        old_ids[a['task_id']].append(item)
        if a.get('link_id'):
            old_links[str(a['link_id'])].append(item)
        old_sig[sig].append(item)
    ids = Counter(a.get('task_id') for _, _, a, _, _ in after)
    links = Counter(str(a['link_id']) for _, _, a, _, _ in after if a.get('link_id'))
    sigs = Counter(sig for _, _, _, _, sig in after)
    used = set()
    for m, name, a, p, sig in after:
        candidates = []
        tid, link = a.get('task_id'), str(a.get('link_id') or '')
        if tid and ids[tid] == 1:
            candidates.append(old_ids[tid])
        if link and links[link] == 1:
            candidates.append(old_links[link])
        if sigs[sig] == 1:
            candidates.append(old_sig[sig])
        old = None
        for matches in candidates:
            if len(matches) == 1:
                item = matches[0]
                oid = item[2]['task_id']
                if len(old_ids[oid]) == 1 and oid not in used:
                    old = item
                    break
        for k in ('task_id', 'task_revision', 'confirmed_at', 'confirmed_by'):
            a.pop(k, None)
        if old:
            prev, prev_sig = old[2], old[4]
            tid = prev['task_id']
            used.add(tid)
            a['task_id'] = tid
            a['task_revision'] = prev['task_revision'] + (sig != prev_sig)
            if sig == prev_sig and prev.get('confirmed_at') and prev.get('confirmed_by') == name:
                a['confirmed_at'] = prev['confirmed_at']
                a['confirmed_by'] = name
        else:
            a['task_id'] = 'task_' + secrets.token_hex(16)
            a['task_revision'] = 1


def public_tasks(data, name=None, since=None):
    result = []
    for month, who, a, p, _ in _items(data):
        if (name is not None and who != name) or (since and str(a.get('date', '')) < since):
            continue
        if not _valid_meta(a):
            continue
        result.append({'task_id': a['task_id'], 'revision': a['task_revision'],
                       'month': month, 'employee': who, 'date': a.get('date', ''),
                       'time': a.get('time') or '-'.join([a.get('start', ''), a.get('end', '')]),
                       'kind': a.get('kind', ''), 'project_row': p.get('row'),
                       'project_no': p.get('project_no', ''),
                       'project_name': p.get('name', a.get('project_name', '')),
                       'subtask': a.get('subtask_name', ''), 'content': a.get('content', ''),
                       'confirmed_at': a.get('confirmed_at', '')})
    return sorted(result, key=lambda t: (t['date'], t['time'], t['employee'], t['task_id']))


def confirm_task(data, task_id, revision, employee):
    matches = [(who, a) for _, who, a, _, _ in _items(data) if a.get('task_id') == task_id]
    if len(matches) != 1 or matches[0][0] != employee:
        raise PermissionError('任务不存在或不属于当前员工')
    who, a = matches[0]
    if type(revision) is not int or a.get('task_revision') != revision:
        raise TaskConflict('任务已变更，请刷新后重新确认')
    if not a.get('confirmed_at'):
        a['confirmed_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
        a['confirmed_by'] = who
    return a['confirmed_at']


def summarize_tasks(tasks, today):
    """Aggregate actual assigned tasks, not inferred staffing requirements."""
    tomorrow = (date.fromisoformat(today) + timedelta(days=1)).isoformat()
    counts = {"total": 0, "confirmed": 0, "pending": 0, "urgent": 0}
    people, projects = {}, {}
    unlinked = dict(counts)

    def add(bucket, task):
        bucket["total"] += 1
        if task.get("confirmed_at"):
            bucket["confirmed"] += 1
        else:
            bucket["pending"] += 1
            if task.get("date") in (today, tomorrow):
                bucket["urgent"] += 1

    for task in tasks:
        add(counts, task)
        person = people.setdefault(task["employee"], {"employee": task["employee"], **{k: 0 for k in counts}})
        add(person, task)
        row = task.get("project_row")
        if row is None or row == "":
            add(unlinked, task)
            continue
        key = (task["month"], str(row))
        project = projects.setdefault(key, {"month": task["month"], "project_row": row,
            "project_no": task.get("project_no", ""), "project_name": task.get("project_name", ""),
            **{k: 0 for k in counts}, "phases": {phase: {k: 0 for k in counts} for phase in ("shoot", "post", "other")}})
        phase = "shoot" if task.get("kind") == "拍摄" else "post" if task.get("kind") in ("剪辑", "包装") else "other"
        add(project, task)
        add(project["phases"][phase], task)
    order = lambda x: (-x["urgent"], -x["pending"])
    return {"counts": counts, "people": sorted(people.values(), key=order),
            "projects": sorted(projects.values(), key=order), "unlinked": unlinked}
