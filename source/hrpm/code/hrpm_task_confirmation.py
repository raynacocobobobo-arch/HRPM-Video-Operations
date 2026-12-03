"""HRPM assignment acknowledgement. No finance or notification side effects."""
import json
import secrets
from copy import deepcopy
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
        for k in ('task_id', 'task_revision', 'confirmed_at', 'confirmed_by', 'task_feedback'):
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
            if sig == prev_sig and isinstance(prev.get('task_feedback'), dict):
                a['task_feedback'] = deepcopy(prev['task_feedback'])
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
                       'confirmed_at': a.get('confirmed_at', ''),
                       **feedback_view(a)})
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


def feedback_view(a):
    f = a.get('task_feedback') or {}
    issue = f.get('issue') or {}
    return {'execution_status': 'completed' if f.get('completed_at') else 'started' if f.get('started_at') else 'accepted' if a.get('confirmed_at') else 'pending',
            'started_at': f.get('started_at', ''), 'completed_at': f.get('completed_at', ''),
            'issue_open': bool(issue and not issue.get('resolved_at')),
            'issue_note': issue.get('note', '') if not issue.get('resolved_at') else '',
            'issue_at': issue.get('at', '') if not issue.get('resolved_at') else ''}


def workbench_tasks(data, employee, today):
    # Include ongoing recent work and all still-open issues; do not flood staff with imported history.
    cutoff = (date.fromisoformat(today) - timedelta(days=7)).isoformat()
    return [t for t in public_tasks(data, employee) if t['date'] >= today or t['issue_open']
            or (t['date'] >= cutoff and t['confirmed_at'] and t['execution_status'] != 'completed')]


def apply_feedback(data, tid, revision, actor, is_admin, action, note=''):
    if action not in ('start', 'complete', 'issue', 'resolve') or not isinstance(note, str) or len(note.strip()) > 500:
        raise ValueError('反馈操作或内容无效（最多500字）')
    matches = [(who, a) for _, who, a, _, _ in _items(data) if a.get('task_id') == tid]
    if len(matches) != 1:
        raise PermissionError('任务不存在或无权限')
    who, a = matches[0]
    if actor != who and not (is_admin and action == 'resolve'):
        raise PermissionError('只能反馈本人任务；管理员仅可处理异常')
    if type(revision) is not int or a.get('task_revision') != revision:
        raise TaskConflict('任务已变更，请刷新后重新提交')
    f = a.setdefault('task_feedback', {})
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    note = note.strip()
    issue = f.get('issue') or {}
    if action in ('start', 'complete') and not a.get('confirmed_at'):
        raise TaskConflict('请先确认接收任务')
    if action == 'start':
        if f.get('started_at') or f.get('completed_at'):
            return feedback_view(a)
        f['started_at'] = now
    elif action == 'complete':
        if f.get('completed_at'):
            return feedback_view(a)
        f['completed_at'] = now
    elif action == 'issue':
        if not note:
            raise ValueError('请填写异常说明')
        if issue and not issue.get('resolved_at'):
            if issue.get('note') == note:
                return feedback_view(a)
            raise TaskConflict('已有未处理异常，请先处理原反馈')
        f['issue'] = {'note': note, 'at': now, 'actor': actor}
    else:
        if not issue or issue.get('resolved_at'):
            return feedback_view(a)
        issue['resolved_at'], issue['resolved_by'] = now, actor
    data.setdefault('task_feedback_events', []).append({'task_id': tid, 'revision': revision,
        'employee': who, 'actor': actor, 'action': action, 'at': now, 'note': note if action == 'issue' else ''})
    return feedback_view(a)


def execution_summary(tasks):
    counts = {'pending': 0, 'accepted': 0, 'started': 0, 'completed': 0, 'issues': 0}
    for t in tasks:
        counts[t['execution_status']] += 1
        counts['issues'] += bool(t['issue_open'])
    return counts
