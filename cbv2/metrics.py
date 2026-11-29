from __future__ import annotations
from collections import defaultdict
from . import METRIC_VERSION
from .io import unique_index, digest
from .schema import validate_dataset, validate_scores, LEVELS


def passes(row, required, threshold=0.9, component_id=None):
    if not row or row.get('status') != 'ok' or not row.get('report_nonempty'):
        return False
    scores = row.get('scores', {}) if component_id is None else row.get('component_scores', {}).get(component_id, {})
    try:
        validate_scores(scores, required)
    except (ValueError, TypeError):
        return False
    return all(scores[key] >= threshold for key in required)


def rate(passed, total):
    return {'passed': passed, 'total': total, 'rate': passed / total if total else None}


def family_passes(tasks, rows, threshold=0.9, component_scope=False):
    groups = validate_dataset(tasks)
    index = unique_index(rows)
    if set(index) - {t['task_id'] for t in tasks}:
        raise ValueError('scores contain unknown tasks')
    result = {}
    for family, variants in groups.items():
        ok = True
        for level in sorted(LEVELS):
            task = variants[level]
            row = index.get(task['task_id'])
            if component_scope:
                ok &= all(passes(row, c['applicable_criteria'], threshold, c['component_id']) for c in task['components'])
            else:
                ok &= passes(row, task['applicable_criteria'], threshold)
        result[family] = bool(ok)
    return result


def summarize(tasks, rows, allow_partial=False):
    groups = validate_dataset(tasks)
    index = unique_index(rows)
    expected = {t['task_id'] for t in tasks}
    if set(index) - expected:
        raise ValueError('scores contain unknown task IDs')
    missing = sorted(expected - set(index))
    errors = sorted(k for k, row in index.items() if row.get('status') not in {'ok', 'empty_report'})
    for task in tasks:
        row = index.get(task['task_id'])
        if row and row.get('status') == 'ok':
            if row.get('metric_version') != METRIC_VERSION:
                raise ValueError('incompatible metric version')
            if row.get('task_hash') != digest(task):
                raise ValueError(f'task hash mismatch: {task["task_id"]}')
            if row.get('applicable_criteria') != task['applicable_criteria']:
                raise ValueError('applicability mismatch')
            validate_scores(row['scores'], task['applicable_criteria'])
            if set(row.get('component_scores', {})) != {c['component_id'] for c in task['components']}:
                raise ValueError('missing or extra component scores')
            for component in task['components']:
                validate_scores(row['component_scores'][component['component_id']], component['applicable_criteria'])
            if not row.get('report_nonempty'):
                raise ValueError('ok score cannot refer to empty report')
    if (missing or errors) and not allow_partial:
        raise ValueError(f'incomplete scoring: {len(missing)} missing, {len(errors)} failed; use --allow-partial for diagnostic output')
    main = [t for t in tasks if t['variant'] in LEVELS]
    by_variant = {}
    for level in sorted(LEVELS | {'N2', 'N3'}):
        selected = [t for t in tasks if t['variant'] == level]
        if selected:
            by_variant[level] = rate(sum(passes(index.get(t['task_id']), t['applicable_criteria']) for t in selected), len(selected))
    overall = []
    for task in main:
        row = index.get(task['task_id'])
        if row and row.get('status') == 'ok':
            overall.append(sum(row['scores'][k] for k in task['applicable_criteria']) / len(task['applicable_criteria']))
        else:
            overall.append(0.0)
    strict = {}
    for label, threshold in [('all_pass90', .9), ('all_perfect', 1.0)]:
        values = family_passes(tasks, rows, threshold)
        buckets = defaultdict(list)
        for family, value in values.items():
            comp = next(iter(groups[family].values()))['composition']
            buckets[comp].append(value)
            if comp.startswith('C1'):
                buckets['C1'].append(value)
        strict[label] = {'all': rate(sum(values.values()), len(values)), 'by_composition': {k: rate(sum(v), len(v)) for k, v in sorted(buckets.items())}}
    return {'metric_version': METRIC_VERSION, 'complete': not missing and not errors,
            'expected_tasks': len(tasks), 'expected_main_tasks': len(main), 'expected_families': len(groups),
            'missing_ids': missing, 'error_ids': errors, 'overall': sum(overall) / len(overall),
            'task_pass90': rate(sum(passes(index.get(t['task_id']), t['applicable_criteria']) for t in main), len(main)),
            'by_variant': by_variant, **strict,
            'note': 'Partial outputs use the full manifest denominator and are diagnostic only.' if missing or errors else 'Whole-report criterion-wise scores; Overall is mean credit.'}
