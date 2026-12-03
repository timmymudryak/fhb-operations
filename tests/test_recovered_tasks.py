import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'outputs/FHB Operations Studio/engine'))
from prepare import reviewed_tasks
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from checkpoint_summary import render


class RecoveredTaskReviews(unittest.TestCase):
    def test_reopens_existing_reviews_and_prefers_the_later_timestamp(self):
        with tempfile.TemporaryDirectory() as temp:
            foundation = Path(temp)
            for name, timestamp, action in (
                ('task-reviews', '2026-12-01T15:00:00Z', 'Original action'),
                ('operations-task-updates', '2026-12-02T09:00:00-05:00', 'Reviewed action'),
            ):
                folder = foundation / 'evidence' / name
                folder.mkdir(parents=True)
                case = {'lead_id': 'demo', 'bucket': 'Reviewed', 'title': 'File review',
                        'action': action, 'tasks': [{'id': 'same-task'}]}
                (folder / 'review.json').write_text(json.dumps({'rechecked_at': timestamp, 'cases': [case]}))
            result = reviewed_tasks(foundation)
            self.assertEqual([case['action'] for case in result['cases']], ['Reviewed action'])

    def test_restores_old_and_current_native_owner_count_headings(self):
        tasks = '**4 open · 2 overdue at capture · 1 without a named owner · 0 without a due date.**\nThis snapshot has no dated case review.'
        for label in ('with a blank native dispositions or TC field', 'missing a dispositions or TC assignment'):
            signed = (f'**3 active transactions · 2 parked files · 1 {label}.**\n'
                      '1 active deals have only the generic reminder. 0 parked files have no task.')
            self.assertIn('| Transactions with a blank native dispositions or TC field | 1 |', render(tasks, signed))
