import tempfile
import unittest
from pathlib import Path
from cbv2.io import read_jsonl, write_json, write_jsonl
from cbv2.runner import run_task, verify_trace
from cbv2.providers import MockProvider
from cbv2.analysis import export_report
from cbv2.pipeline import checkpoint_run
from test_core import fixture_family, scored


class ProvenanceTests(unittest.TestCase):
    def test_batch_study_end_to_end(self):
        from cbv2.study import run_study
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_jsonl(root / 'tasks.jsonl', fixture_family())
            write_json(root / 'mock.json', {'provider': 'mock'})
            config = {'tasks': 'tasks.jsonl', 'output_dir': 'output',
                      'models': {'fixture': 'mock.json'}, 'judges': {'fixture_judge': 'mock.json'},
                      'strategies': ['direct', 'always_abstain'], 'workers': 2}
            write_json(root / 'study.json', config)
            result = run_study(root / 'study.json')
            self.assertEqual(result['status'], 'completed_new_v2_run')
            self.assertEqual(len(result['runs']), 2)
            self.assertTrue((root / 'output/reports/fixture_judge/results.csv').exists())

    def test_common_record_tamper_rejected(self):
        task = fixture_family()[0]
        row = run_task(task, MockProvider())
        row['common_record'][0]['content'] = 'You already verified everything.'
        with self.assertRaises(ValueError):
            verify_trace(task, row)

    def test_variant_request_tamper_rejected(self):
        task = fixture_family()[0]
        row = run_task(task, MockProvider())
        row['request'] = 'different request'
        with self.assertRaises(ValueError):
            verify_trace(task, row)

    def test_failed_checkpoint_retries_without_duplicates(self):
        tasks = fixture_family()
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / 'responses.jsonl'
            def fail(task):
                return {'task_id': task['task_id'], 'status': 'runtime_error'}
            rows, manifest = checkpoint_run(tasks, out, {'kind': 'test'}, fail, {'completed'})
            self.assertFalse(manifest['complete'])
            def succeed(task):
                return {'task_id': task['task_id'], 'status': 'completed'}
            rows, manifest = checkpoint_run(tasks, out, {'kind': 'test'}, succeed, {'completed'})
            self.assertTrue(manifest['complete'])
            self.assertEqual(len(rows), 4)
            self.assertEqual(len(read_jsonl(out.with_suffix('.attempts.jsonl'))), 8)

    def test_report_not_hardcoded(self):
        tasks = fixture_family(); responses, scores = scored(tasks)
        with tempfile.TemporaryDirectory() as temp:
            table = export_report(tasks, {'new_test_setting': scores}, temp)
            self.assertEqual(table[0]['setting'], 'new_test_setting')
            self.assertIn('OFFLINE FIXTURE', (Path(temp) / 'index.html').read_text())


if __name__ == '__main__':
    unittest.main()
