import unittest
from copy import deepcopy
from hrpm_staff_view import can_access, project_staff_data


def fixture():
    return {'unknown': 'secret', 'task_feedback_events': [{'note': 'private'}],
            'staff_profiles': {'A': {'employment': '全职', 'roles': ['摄影师', {'phone': 'private'}], 'phone': 'private', 'day_rate': 'private', 'unknown': 'private'}, 'Idle': {'employment': '兼职'}},
            'months': {'2026-07': {'dates': ['2026-07-15', '2026-08-01', '2026-07-15'],
                'projects': [{'row': 8, 'name': 'Demo', 'amount': 500, 'eos_client': 'private', 'manual_note': 'private', 'costs': [{'amount': 100}], 'timeline': [{'date': '2026-07-15', 'content': 'shoot', 'staff': ['A', {'note': 'private'}], 'unknown': 'private'}], 'subtasks': [{'id': 's1', 'name': 'Cut', 'note': 'private', 'timeline': [{'date': '2026-07-15', 'content': 'cut', 'amount': 30}]}]}],
                'staff': [{'name': 'A', 'assignments': [{'date': '2026-07-15', 'kind': '拍摄', 'content': 'shoot', 'project_row': 8, 'custom_amount': 100, 'task_feedback': {'issue': {'note': 'private'}}, 'unknown': 'private'}], 'next_assignment': {'amount': 1}}]}}}


class StaffViewTests(unittest.TestCase):
    def test_access(self):
        d = fixture()
        for name in ('A', 'Idle'):
            self.assertTrue(can_access(d, {'name': name, 'role': 'viewer'}))
        self.assertTrue(can_access(d, {'name': 'Manager', 'role': 'admin'}))
        for info in (None, {'name': 'B', 'role': 'viewer'}, {'name': 'A', 'role': 'client'}, {'name': 'A', 'role': 'other'}):
            self.assertFalse(can_access(d, info))

    def test_allowlist(self):
        d = fixture(); old = deepcopy(d); result = project_staff_data(d)
        self.assertEqual(d, old)
        self.assertNotIn('private', str(result)); self.assertNotIn('secret', str(result))
        m = result['months']['2026-07']; p = m['projects'][0]
        self.assertEqual(m['dates'], ['2026-07-15'])
        self.assertEqual(p['timeline'][0]['staff'], ['A'])
        self.assertEqual(p['subtasks'][0]['timeline'][0]['content'], 'cut')
        self.assertEqual(m['staff'][0]['assignments'][0]['project_row'], 8)
        self.assertEqual(result['profiles']['A']['roles'], ['摄影师'])

    def test_nested_injection(self):
        d = fixture(); d['months']['2026-07']['projects'][0]['name'] = {'amount': 900}
        self.assertEqual(project_staff_data(d)['months']['2026-07']['projects'][0]['name'], '')

    def test_assignment_project_number(self):
        d = fixture()
        m = d['months']['2026-07']
        m['projects'][0]['project_no'] = 'DEMO-001'
        a = m['staff'][0]['assignments'][0]
        a['project_no'] = 'STALE'
        m['staff'][0]['assignments'].append({'content': 'Demo', 'project_no': 'STALE'})
        assignments = lambda: project_staff_data(d)['months']['2026-07']['staff'][0]['assignments']
        self.assertEqual(assignments()[0]['project_no'], 'DEMO-001')
        self.assertNotIn('project_no', assignments()[1])
        m['projects'].append({'row': 8, 'project_no': 'OTHER'})
        self.assertNotIn('project_no', assignments()[0])

    def test_empty(self):
        self.assertEqual(project_staff_data({}), {'months': {}, 'profiles': {}, 'amount_hidden': True})


if __name__ == '__main__':
    unittest.main()
