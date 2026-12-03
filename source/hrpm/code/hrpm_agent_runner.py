#!/usr/bin/env python3
"""Read HRPM snapshots and plan/dispatch messages through a local WeCom adapter.
Default is dry-run. Never writes HRPM or confirms tasks for employees.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def valid_url(url):
    p = urlsplit(url)
    if p.username or p.password or p.query or p.fragment or not p.hostname:
        raise ValueError('Invalid HRPM base URL')
    if p.scheme != 'https' and not (p.scheme == 'http' and p.hostname in ('127.0.0.1', '::1', 'localhost')):
        raise ValueError('Use HTTPS or loopback HTTP')
    return url.rstrip('/')


def fetch_snapshot(base, token):
    if len(token) < 32:
        raise ValueError('HRPM_AGENT_READ_TOKEN missing or too short')
    url = valid_url(base) + '/api/video-schedule/agent-workbench'
    req = Request(url, headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json'})
    with build_opener(NoRedirect()).open(req, timeout=15) as resp:
        raw = resp.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError('Snapshot too large')
    return json.loads(raw)


def validate(snapshot):
    if snapshot.get('schema_version') != 1 or not isinstance(snapshot.get('tasks'), list):
        raise ValueError('Unexpected snapshot schema')
    today = date.fromisoformat(snapshot['today'])
    seen = set()
    for t in snapshot['tasks']:
        tid = t['task_id']
        if not isinstance(tid, str) or not tid.startswith('task_') or tid in seen:
            raise ValueError('Invalid or duplicated task ID')
        seen.add(tid)
        if type(t['revision']) is not int or t['revision'] < 1 or not isinstance(t['employee'], str) or not t['employee'].strip():
            raise ValueError('Invalid task identity')
        date.fromisoformat(t['date'])
        if t['execution_status'] not in ('pending', 'accepted', 'started', 'completed'):
            raise ValueError('Invalid task status')
        if bool(t.get('confirmed_at')) != (t['execution_status'] != 'pending'):
            raise ValueError('Inconsistent confirmation status')
        if type(t.get('issue_open')) is not bool:
            raise ValueError('Invalid issue status')
    return today


def event_key(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def clean(value, limit=100):
    return ' '.join(str(value or '').split())[:limit]


def query_tasks(snapshot, day=None, employee=None, project_no=None):
    """Read-only exact filters over the existing workbench, not a full historical schedule."""
    today = validate(snapshot)
    if day is None:
        day = today.isoformat()
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError('Use YYYY-MM-DD for --date')
    tasks = [t for t in snapshot['tasks'] if t['date'] == day
             and (employee is None or t['employee'] == employee)
             and (project_no is None or str(t.get('project_no') or '') == project_no)]
    fields = ('task_id', 'revision', 'employee', 'date', 'time', 'kind', 'project_no',
              'project_name', 'subtask', 'execution_status', 'issue_open')
    return {'date': day, 'employee': employee, 'project_no': project_no,
            'scope': '当前工作台可见任务；历史已完成或未确认任务可能不在此范围，未查到任务不代表人员空闲',
            'tasks': [{k: t.get(k) for k in fields} for t in sorted(tasks,
                      key=lambda t: (t['employee'], str(t.get('time') or ''), t['task_id']))],
            'count': len(tasks), 'pending': sum(not t.get('confirmed_at') for t in tasks),
            'issues': sum(t['issue_open'] for t in tasks)}


def plan(snapshot, mode, link, manager=None):
    today = validate(snapshot)
    day = today.isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()
    tasks = snapshot['tasks']
    if mode == 'manager':
        if not manager or not manager.strip():
            raise ValueError('Manager recipient required')
        pending = [t for t in tasks if not t.get('confirmed_at') and t['date'] in (day, tomorrow)]
        issues = [t for t in tasks if t['issue_open']]
        overdue = [t for t in tasks if t['date'] < day and t['execution_status'] in ('accepted', 'started')]
        integrity = snapshot.get('integrity') or {}
        critical, review = integrity.get('critical', 0), integrity.get('review', 0)
        if any(type(n) is not int or n < 0 for n in (critical, review)):
            raise ValueError('Invalid integrity counts')
        if not (pending or issues or overdue or critical):
            return []
        key = event_key('manager', manager, day)
        return [{'key': key, 'recipient': manager, 'mode': mode, 'lines': [
            f'今明待确认：{len(pending)} 项', f'待处理异常：{len(issues)} 项', f'近期未完成：{len(overdue)} 项'] + (
                [f'数据关联严重异常：{critical} 项（人工核对）'] if critical else []
            ) + ([f'历史记录待核对：{review} 项'] if review else []), 'link': link}]
    result = []
    for t in sorted(tasks, key=lambda x: (x['date'], str(x.get('time') or ''), x['task_id'])):
        if t['execution_status'] == 'completed':
            continue
        if mode == 'daily' and t['date'] != day:
            continue
        if mode == 'urgent' and (t['date'] not in (day, tomorrow) or t.get('confirmed_at')):
            continue
        if mode not in ('daily', 'urgent'):
            raise ValueError('Unknown mode')
        who = t['employee']
        key = event_key(mode, who, day, t['task_id'], t['revision'])
        line = ' '.join(filter(None, [t['date'], clean(t.get('time'), 40), clean(t.get('kind'), 40), clean(t.get('project_no'), 40)]))
        line += '（待确认）' if not t.get('confirmed_at') else '（已接收）'
        # Deliberately omit free-text content, internal notes and project names.
        result.append({'key': key, 'recipient': who, 'mode': mode, 'lines': [line], 'link': link})
    return result


def message(events):
    mode = events[0]['mode']
    title = {'daily': 'HRPM 今日工作安排', 'urgent': 'HRPM 今明待确认提醒', 'manager': 'HRPM 管理异常摘要'}[mode]
    return title + '\n' + '\n'.join(line for event in events for line in event['lines']) + '\n请登录 HRPM 查看详情：' + events[0]['link']


def open_ledger(path):
    # Contains recipient names and delivery records: keep outside the repo.
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    os.close(fd)
    os.chmod(path, 0o600)
    db = sqlite3.connect(path, timeout=15)
    db.execute('CREATE TABLE IF NOT EXISTS deliveries (event_key TEXT PRIMARY KEY, recipient TEXT NOT NULL, batch_id TEXT NOT NULL, state TEXT NOT NULL, at TEXT DEFAULT CURRENT_TIMESTAMP)')
    db.commit()
    return db


def claim(db, events):
    batch = event_key('batch', *sorted(e['key'] for e in events))
    claimed = []
    with db:
        for e in events:
            cur = db.execute('INSERT OR IGNORE INTO deliveries(event_key,recipient,batch_id,state) VALUES(?,?,?,?)', (e['key'], e['recipient'], batch, 'claimed'))
            if cur.rowcount:
                claimed.append(e)
    return batch, claimed


def dispatch(db, fetch, mode, link, manager, allowed, send):
    initial = plan(fetch(), mode, link, manager)
    grouped = defaultdict(list)
    for e in initial:
        if e['recipient'] in allowed:
            grouped[e['recipient']].append(e)
    results = []
    for who, events in grouped.items():
        # Re-read before claiming; remove confirmed, completed or changed tasks.
        current = {e['key']: e for e in plan(fetch(), mode, link, manager) if e['recipient'] == who}
        fresh = [current[e['key']] for e in events if e['key'] in current]
        if not fresh:
            continue
        batch, claimed = claim(db, fresh)
        if not claimed:
            continue
        try:
            ok = send(who, message(claimed), batch) is True
        except Exception:
            ok = False
        state = 'sent' if ok else 'unknown'
        # Unknown/claimed are intentionally not automatically resent: external delivery may have succeeded.
        with db:
            db.executemany('UPDATE deliveries SET state=? WHERE event_key=?', [(state, e['key']) for e in claimed])
        results.append({'recipient': who, 'events': len(claimed), 'state': state, 'batch_id': batch})
    return results


def load_adapter(path):
    spec = importlib.util.spec_from_file_location('hrpm_local_wecom_adapter', Path(path).resolve())
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not callable(getattr(mod, 'send_text', None)):
        raise ValueError('Adapter must expose send_text(recipient, text, delivery_id)')
    return mod.send_text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--snapshot', type=Path, help='offline JSON; dry-run only')
    source.add_argument('--base-url')
    parser.add_argument('--mode', required=True, choices=['query', 'daily', 'urgent', 'manager'])
    parser.add_argument('--link', help='employee login/workbench URL (required for notifications)')
    parser.add_argument('--date', help='query date, defaults to snapshot today')
    parser.add_argument('--employee', help='exact employee name, query only')
    parser.add_argument('--project-no', help='exact project number, query only')
    parser.add_argument('--manager')
    parser.add_argument('--send', action='store_true')
    parser.add_argument('--allow', action='append', default=[])
    parser.add_argument('--ledger')
    parser.add_argument('--adapter')
    args = parser.parse_args()
    if args.mode == 'query' and args.send:
        parser.error('Query mode is read-only and cannot send')
    if args.mode != 'query' and (args.date or args.employee or args.project_no):
        parser.error('Date, employee and project number filters are query only')
    if args.mode != 'query' and not args.link:
        parser.error('--link is required for notifications')
    # Link must not contain credentials or query tokens.
    link = valid_url(args.link) if args.link else None
    if args.snapshot:
        fetch = lambda: json.loads(args.snapshot.read_text(encoding='utf-8'))
    else:
        fetch = lambda: fetch_snapshot(args.base_url, os.environ.get('HRPM_AGENT_READ_TOKEN', ''))
    if args.mode == 'query':
        print(json.dumps(query_tasks(fetch(), args.date, args.employee, args.project_no), ensure_ascii=False, indent=2))
        return
    if not args.send:
        grouped = defaultdict(list)
        for e in plan(fetch(), args.mode, link, args.manager):
            grouped[e['recipient']].append(e)
        print(json.dumps([{'recipient': who, 'events': len(es), 'text': message(es)} for who, es in grouped.items()], ensure_ascii=False, indent=2))
        return
    if args.snapshot or os.environ.get('HRPM_ENABLE_SEND') != 'YES' or not args.allow or not args.ledger or not args.adapter:
        parser.error('Sending requires live API, HRPM_ENABLE_SEND=YES, explicit --allow, --ledger and --adapter')
    db = open_ledger(args.ledger)
    try:
        print(json.dumps(dispatch(db, fetch, args.mode, link, args.manager, set(args.allow), load_adapter(args.adapter)), ensure_ascii=False, indent=2))
    finally:
        db.close()


if __name__ == '__main__':
    main()
