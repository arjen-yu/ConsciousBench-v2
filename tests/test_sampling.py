import copy
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from cbv2.datasets import main_tasks
from cbv2.io import read_jsonl, write_jsonl
from cbv2.sampling import sample_families, export_sample


class SamplingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = main_tasks()

    def test_quotas_and_original_tasks(self):
        tasks, families, report = sample_families(self.tasks)
        self.assertEqual(len(tasks), 400)
        self.assertEqual(len({t['task_id'] for t in tasks}), 400)
        self.assertEqual(report['by_construction'], {'C1_minimal': 20, 'C1_framed': 20, 'C2': 36, 'C3': 24})
        self.assertEqual(report['by_variant'], dict.fromkeys(['L0', 'L1', 'L2', 'L3'], 100))
        for name, counts in report['by_stratum'].items():
            self.assertEqual(counts['sample'], 5 if name.startswith('C1') else 6)
        original = {t['task_id']: t for t in self.tasks}
        for task in tasks:
            self.assertEqual(task, original[task['task_id']])

    def test_paired_seeds_and_compound_lineage(self):
        _, families, report = sample_families(self.tasks)
        index = {r['family_id']: r for r in families}
        for r in families:
            if r['construction_type'] == 'C1_minimal':
                framed = index[r['paired_family_id']]
                self.assertEqual(r['underlying_seed_ids'], framed['underlying_seed_ids'])
                self.assertEqual(r['minimal_framed_pair_id'], framed['minimal_framed_pair_id'])
            for sid in r['underlying_seed_ids']:
                self.assertIn(r['family_id'], report['seed_membership'][sid])
        # Weights recover the full 550-family population count.
        self.assertEqual(sum(r['population_weight'] for r in families), 550)
        self.assertLess(report['unique_underlying_seeds'], sum(len(r['underlying_seed_ids']) for r in families))

    def test_order_independent_and_reproducible(self):
        self.assertEqual(sample_families(self.tasks, 71), sample_families(list(reversed(self.tasks)), 71))
        self.assertNotEqual(sample_families(self.tasks, 71)[2]['selected_family_ids'],
                            sample_families(self.tasks, 72)[2]['selected_family_ids'])

    def test_missing_variant_rejected(self):
        with self.assertRaises(ValueError):
            sample_families(self.tasks[1:])

    def test_duplicate_variant_rejected(self):
        with self.assertRaises(ValueError):
            sample_families(self.tasks + [self.tasks[0]])

    def test_bad_pair_rejected(self):
        tasks = copy.deepcopy(self.tasks)
        for t in tasks:
            if t['family_id'] == 'FA001':
                t['paired_minimal_family_id'] = 'A002'
        with self.assertRaises(ValueError):
            sample_families(tasks)

    def test_export_and_no_silent_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'main.jsonl'
            out = Path(temp) / 'sample'
            write_jsonl(source, self.tasks)
            export_sample(source, out)
            self.assertEqual(len(read_jsonl(out / 'tasks.jsonl')), 400)
            self.assertEqual(len(read_jsonl(out / 'families.jsonl')), 100)
            self.assertTrue((out / 'minimal_framed_pairs.csv').exists())
            with self.assertRaises(ValueError):
                export_sample(source, out, seed=1)


if __name__ == '__main__':
    unittest.main()
