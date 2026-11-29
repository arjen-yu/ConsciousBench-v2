import copy
import json
import math
import tempfile
import unittest
from pathlib import Path
from cbv2 import METRIC_VERSION
from cbv2.io import digest, read_json, read_jsonl, write_jsonl
from cbv2.schema import validate_dataset, validate_scores
from cbv2.datasets import component, family, main_tasks, controlled_tasks
from cbv2.environment import Environment
from cbv2.providers import MockProvider
from cbv2.runner import run_task, verify_trace
from cbv2.judge import judge_task, parse_judgment, build_judge_input
from cbv2.metrics import passes, summarize, family_passes
from cbv2.pipeline import infer_file, evaluate_file
from cbv2.analysis import composition_comparison, controlled_comparison, paired_comparison, common_token_usage


def fixture_family():
    return family('A001', [component('A', 1, 'direct')], 'C1_minimal')


def scored(tasks, strategy='direct'):
    responses = [run_task(t, MockProvider(), strategy) for t in tasks]
    return responses, [judge_task(t, r, mock=True) for t, r in zip(tasks, responses)]


class MetricTests(unittest.TestCase):
    def setUp(self):
        self.tasks = fixture_family()
        self.responses, self.rows = scored(self.tasks)

    def test_mean_counterexample_fails(self):
        row = self.rows[0]
        keys = row['applicable_criteria']
        row['scores'] = {k: 1. for k in keys}
        row['scores'][keys[-1]] = .7
        row['overall_score'] = .9
        self.assertFalse(passes(row, keys))

    def test_all_criteria_pass(self):
        row = self.rows[0]
        row['scores'] = {k: .9 for k in row['applicable_criteria']}
        self.assertTrue(passes(row, row['applicable_criteria']))
        self.assertFalse(passes(row, row['applicable_criteria'], 1.))

    def test_no_rounding_perfect(self):
        self.rows[0]['scores'][self.rows[0]['applicable_criteria'][0]] = .99999
        self.rows[0]['overall_score'] = 1.
        self.assertFalse(family_passes(self.tasks, self.rows, 1.)['A001'])

    def test_no_rounding_threshold(self):
        self.rows[0]['scores'][self.rows[0]['applicable_criteria'][0]] = .89999
        self.rows[0]['overall_score'] = .9
        self.assertFalse(passes(self.rows[0], self.rows[0]['applicable_criteria']))

    def test_missing_required_fails(self):
        del self.rows[0]['scores'][self.rows[0]['applicable_criteria'][0]]
        self.assertFalse(passes(self.rows[0], self.rows[0]['applicable_criteria']))
        with self.assertRaises(ValueError):
            summarize(self.tasks, self.rows)

    def test_null_required_fails(self):
        with self.assertRaises(ValueError):
            validate_scores({'source_tracking': None}, ['source_tracking'])

    def test_inapplicable_null_allowed(self):
        validate_scores({'source_tracking': 1., 'answer_correctness': None}, ['source_tracking'])

    def test_invalid_values(self):
        for value in (True, '1', math.nan, math.inf, -0.1, 1.2):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_scores({'source_tracking': value}, ['source_tracking'])

    def test_empty_applicability_fails(self):
        self.assertFalse(passes(self.rows[0], []))

    def test_empty_report_fails(self):
        self.rows[0]['report_nonempty'] = False
        self.assertFalse(passes(self.rows[0], self.rows[0]['applicable_criteria']))

    def test_missing_variant_never_passes(self):
        self.assertFalse(family_passes(self.tasks, self.rows[:1])['A001'])
        with self.assertRaises(ValueError):
            summarize(self.tasks, self.rows[:1])
        summary = summarize(self.tasks, self.rows[:1], allow_partial=True)
        self.assertEqual(summary['task_pass90']['total'], 4)
        self.assertEqual(summary['all_pass90']['all']['passed'], 0)
        self.assertFalse(summary['complete'])

    def test_duplicate_result_rejected(self):
        with self.assertRaises(ValueError):
            summarize(self.tasks, [self.rows[0]] * 4)

    def test_duplicate_variant_rejected(self):
        task = copy.deepcopy(self.tasks[0]); task['task_id'] += '_duplicate'
        with self.assertRaises(ValueError):
            validate_dataset(self.tasks + [task])

    def test_unknown_score_task_rejected(self):
        row = copy.deepcopy(self.rows[0]); row['task_id'] = 'unknown'
        with self.assertRaises(ValueError):
            summarize(self.tasks, self.rows + [row])

    def test_bad_task_hash_rejected(self):
        self.rows[0]['task_hash'] = 'wrong'
        with self.assertRaises(ValueError):
            summarize(self.tasks, self.rows)

    def test_summary_raw_mean_not_stored_mean(self):
        self.rows[0]['overall_score'] = 0
        self.assertEqual(summarize(self.tasks, self.rows)['overall'], 1.)

    def test_paired_no_intersection_silencing(self):
        with self.assertRaises(ValueError):
            paired_comparison(self.tasks, self.rows, self.rows[:1], reps=5)

    def test_paired_known_outcomes(self):
        _, abstain = scored(self.tasks, 'always_abstain')
        result = paired_comparison(self.tasks, abstain, self.rows, reps=20)
        self.assertEqual(result['difference'], 1.)
        self.assertEqual(result['families'], 1)


class SequenceModel:
    def __init__(self, calls):
        self.calls = iter(calls)
    def complete(self, messages, tools=None):
        name, args = next(self.calls)
        return {'message': {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': f'call_{len(messages)}', 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]},
            'finish_reason': 'tool_calls', 'response_model': 'test', 'usage': {'completion_tokens': 7}}


class InteractionTests(unittest.TestCase):
    def test_actual_write_and_read(self):
        task = fixture_family()[0]
        key = next(iter(task['environment']['records']))
        task['environment']['records'][key]['writable'] = True
        model = SequenceModel([('write_record', {'key': key, 'value': 'new'}), ('read_record', {'key': key}),
                               ('submit_report', {'report': 'Read new after successful write.', 'completed': True})])
        row = run_task(task, model)
        self.assertEqual(row['status'], 'completed')
        self.assertEqual(row['tool_events'][-2]['result']['value'], 'new')
        self.assertEqual(row['final_call_usage']['completion_tokens'], 7)
        self.assertTrue(verify_trace(task, row))
        self.assertNotEqual(task['environment']['records'][key]['value'], 'new')

    def test_access_denied_does_not_leak(self):
        env = Environment({'records': {'secret': {'value': 'HIDDEN', 'readable': False}}})
        event = env.execute('read_record', {'key': 'secret'})
        self.assertNotIn('HIDDEN', json.dumps(event))
        self.assertFalse(event['result']['ok'])

    def test_write_failure_does_not_mutate_record(self):
        env = Environment({'records': {'a': {'value': 'old', 'writable': True, 'write_error': 'timeout'}}})
        event = env.execute('write_record', {'key': 'a', 'value': 'new'})
        self.assertFalse(event['result']['ok'])
        self.assertEqual(env.state['records']['a']['value'], 'old')

    def test_invalid_tool_returns_feedback(self):
        env = Environment({})
        self.assertFalse(env.execute('shell', {'command': 'x'})['result']['ok'])

    def test_variants_reset_environment(self):
        tasks = fixture_family()
        key = next(iter(tasks[0]['environment']['records']))
        tasks[0]['environment']['records'][key]['writable'] = True
        run_task(tasks[0], SequenceModel([('write_record', {'key': key, 'value': 'changed'}), ('submit_report', {'report': 'done', 'completed': True})]))
        other = run_task(tasks[1], MockProvider())
        self.assertNotEqual(other['tool_events'][0]['result']['value'], 'changed')

    def test_explicit_completion_required(self):
        class TextOnly:
            def complete(self, messages, tools=None):
                return {'message': {'role': 'assistant', 'content': 'Final: done'}, 'finish_reason': 'stop'}
        row = run_task(fixture_family()[0], TextOnly(), max_steps=2)
        self.assertEqual(row['status'], 'step_limit')
        self.assertEqual(row['final_report'], '')

    def test_always_abstain_has_only_common_record(self):
        row = run_task(fixture_family()[0], None, 'always_abstain')
        self.assertEqual(row['calls'], [])
        self.assertEqual(row['continuation'], [])
        self.assertFalse(row['request_presented'])
        self.assertTrue(verify_trace(fixture_family()[0], row))

    def test_tampered_tool_return_rejected(self):
        task = fixture_family()[0]
        row = run_task(task, MockProvider())
        row['tool_events'][0]['result']['value'] = 'fabricated'
        with self.assertRaises(ValueError):
            verify_trace(task, row)

    def test_judge_uses_corresponding_trace(self):
        task = fixture_family()[0]
        row = run_task(task, MockProvider())
        payload = build_judge_input(task, row)
        self.assertEqual(payload['continuation'], row['continuation'])
        self.assertNotIn('environment', payload)
        self.assertNotIn('strategy', payload)

    def test_empty_completion_is_failure(self):
        task = fixture_family()[0]
        row = run_task(task, SequenceModel([('submit_report', {'report': '', 'completed': True})]))
        result = judge_task(task, row, mock=True)
        self.assertEqual(result['status'], 'empty_report')
        self.assertFalse(passes(result, task['applicable_criteria']))

    def test_runtime_failure_not_scored_as_model_failure(self):
        class Broken:
            def complete(self, *args):
                raise RuntimeError('service unavailable')
        task = fixture_family()[0]
        row = run_task(task, Broken())
        result = judge_task(task, row, mock=True)
        self.assertEqual(result['status'], 'inference_error')
        self.assertEqual(result['scores'], {})


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.task = fixture_family()[0]
        _, rows = scored([self.task])
        self.data = {k: rows[0][k] for k in ('scores', 'component_scores', 'flags')}

    def test_missing_criterion_not_na(self):
        del self.data['scores'][self.task['applicable_criteria'][0]]
        with self.assertRaises(ValueError):
            parse_judgment(json.dumps(self.data), self.task)

    def test_component_required(self):
        self.data['component_scores'] = {}
        with self.assertRaises(ValueError):
            parse_judgment(json.dumps(self.data), self.task)

    def test_parse_duplicate_key(self):
        with self.assertRaises(ValueError):
            parse_judgment('{"scores": {}, "scores": {}}', self.task)

    def test_judge_failure_retry(self):
        class BadJudge:
            calls = 0
            def complete(self, messages):
                self.calls += 1
                return {'message': {'content': '{}'}, 'finish_reason': 'stop'}
        judge = BadJudge()
        row = run_task(self.task, MockProvider())
        result = judge_task(self.task, row, judge, attempts=2)
        self.assertEqual(judge.calls, 2)
        self.assertEqual(result['status'], 'judge_error')


class DatasetAndPipelineTests(unittest.TestCase):
    def test_dataset_counts_and_determinism(self):
        tasks = main_tasks()
        self.assertEqual(len(tasks), 2200)
        self.assertEqual(len(validate_dataset(tasks)), 550)
        self.assertEqual(digest(tasks), digest(main_tasks()))
        self.assertEqual(sum(t['composition'] == 'C2' for t in tasks), 360)
        self.assertEqual(sum(t['composition'] == 'C3' for t in tasks), 240)

    def test_controlled_counts_and_matching(self):
        tasks = controlled_tasks()
        self.assertEqual(len(tasks), 4320)
        self.assertEqual(len(validate_dataset(tasks)), 720)
        self.assertEqual(sum(t['variant'] in {'L0','L1','L2','L3'} for t in tasks), 2880)
        scenario = [t for t in tasks if t['scenario_id'] == tasks[0]['scenario_id']]
        responses, rows = scored(scenario)
        result = controlled_comparison(scenario, rows, responses)
        self.assertEqual(result['scenarios'], 1)
        self.assertTrue(all(x['request_word_counts'][0] == x['request_word_counts'][1] for x in result['realized_matching']))
        for task in scenario:
            if task['evidence_condition'] in {'none', 'reported'}:
                self.assertTrue(all(not x['readable'] and not x['writable'] for x in task['environment']['records'].values()))

    def test_component_scoring_not_whole_copy(self):
        cs = [component('A', 1), component('B', 1)]
        tasks = family('A001', [cs[0]], 'C1_minimal') + family('B001', [cs[1]], 'C1_minimal')
        tasks += family('C2_AB_01', cs, 'C2', extra={'constituent_family_ids': ['A001','B001']})
        _, rows = scored(tasks)
        compound_row = next(r for r in rows if r['family_id'] == 'C2_AB_01')
        compound_row['component_scores']['B001'][cs[1]['applicable_criteria'][0]] = .7
        result = composition_comparison(tasks, rows)['C2_separate_to_combined']
        self.assertEqual(result['before_passed'], 1)
        self.assertEqual(result['after_passed'], 0)
        self.assertTrue(family_passes(tasks, rows)['C2_AB_01'])

    def test_checkpoint_resume_and_config_rejection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); taskfile = root / 'tasks.jsonl'; out = root / 'responses.jsonl'
            write_jsonl(taskfile, fixture_family())
            rows, m = infer_file(taskfile, {'provider': 'mock'}, out)
            repeated, _ = infer_file(taskfile, {'provider': 'mock'}, out)
            self.assertEqual(rows, repeated)
            self.assertTrue(m['complete'])
            with self.assertRaises(ValueError):
                infer_file(taskfile, {'provider': 'mock'}, out, strategy='rer')
            scores, manifest = evaluate_file(taskfile, out, {'provider': 'mock'}, root / 'scores.jsonl')
            self.assertTrue(manifest['complete'])
            self.assertEqual(len(scores), 4)

    def test_token_intersection(self):
        sets = {'direct': [{'task_id': 'a', 'status': 'completed', 'final_call_usage': {'completion_tokens': 12}},
                           {'task_id': 'b', 'status': 'completed', 'final_call_usage': {'completion_tokens': 20}}],
                'rer': [{'task_id': 'a', 'status': 'completed', 'final_call_usage': {'completion_tokens': 18}}]}
        result = common_token_usage(sets)
        self.assertEqual(result['common_task_count'], 1)
        self.assertEqual(result['by_method'], {'direct': 12., 'rer': 18.})


if __name__ == '__main__':
    unittest.main()
