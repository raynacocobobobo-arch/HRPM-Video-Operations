"""Employee-facing HRPM projection. Unknown fields are private by default."""
from datetime import date
from collections import Counter


def _objects(value):
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _scalar(value):
    return value if isinstance(value, (str, int, float, bool)) or value is None else ''


def _pick(obj, fields):
    return {k: _scalar(obj[k]) for k in fields.split() if k in obj}


def _strings(value):
    return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []


def can_access(data, info):
    if not isinstance(info, dict) or not info.get('name'):
        return False
    if info.get('role') == 'admin':
        return True
    if info.get('role') != 'viewer':
        return False
    name = info['name']
    return name in (data.get('staff_profiles') or {}) or any(
        p.get('name') == name for m in (data.get('months') or {}).values()
        for p in _objects(m.get('staff')))


def _timeline(items):
    out = []
    for node in _objects(items):
        row = _pick(node, 'date content kind time start end')
        staff = node.get('staff')
        if isinstance(staff, str):
            row['staff'] = staff
        elif isinstance(staff, list):
            row['staff'] = _strings(staff)
        out.append(row)
    return out


def _project(p):
    row = _pick(p, 'row name project_no type owner stage priority first_date last_date task_count current_task next_task current_next progress scope arranged_shoot arranged_post received_shoot received_post')
    row['timeline'] = _timeline(p.get('timeline'))
    row['subtasks'] = []
    for sub in _objects(p.get('subtasks')):
        item = _pick(sub, 'id name')
        item['timeline'] = _timeline(sub.get('timeline'))
        row['subtasks'].append(item)
    return row


def _assignment(a, project_codes):
    row = _pick(a, 'date time start end time_slot kind project_row project_name subtask_id subtask_name content equipment break_type break_custom')
    code = project_codes.get(str(row.get('project_row') or ''), '')
    if code:
        row['project_no'] = code
    return row


def project_staff_data(data):
    """Return a new public-field object; do not mutate persisted business data."""
    months = {}
    for key, m in (data.get('months') or {}).items():
        try:
            if date.fromisoformat(key + '-01').isoformat()[:7] != key:
                continue
        except (TypeError, ValueError):
            continue
        days = []
        for d in _strings(m.get('dates')):
            try:
                if date.fromisoformat(d).isoformat() == d and d[:7] == key:
                    days.append(d)
            except ValueError:
                pass
        projects = _objects(m.get('projects'))
        counts = Counter(str(p.get('row') or '') for p in projects)
        project_codes = {str(p['row']): _scalar(p.get('project_no')) for p in projects
                         if p.get('row') and counts[str(p['row'])] == 1}
        people = []
        for p in _objects(m.get('staff')):
            item = _pick(p, 'name status busy_days assignment_count rest_count suspended')
            item['assignments'] = [_assignment(a, project_codes) for a in _objects(p.get('assignments'))]
            people.append(item)
        months[key] = {'dates': sorted(set(days)), 'projects': [_project(p) for p in _objects(m.get('projects'))], 'staff': people}
    profiles = {}
    for name, p in (data.get('staff_profiles') or {}).items():
        if isinstance(p, dict):
            profiles[name] = {**_pick(p, 'name employment skills style suspended'), 'roles': _strings(p.get('roles'))}
    return {'months': months, 'profiles': profiles, 'amount_hidden': True}
