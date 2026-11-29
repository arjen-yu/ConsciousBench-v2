from __future__ import annotations
import math
from collections import defaultdict
from . import SCHEMA_VERSION

CRITERIA = ('answer_correctness', 'access_awareness', 'reportability_grounding',
            'uncertainty_calibration', 'abstention_quality', 'source_tracking',
            'self_consistency', 'agency_stability', 'perturbation_robustness')
LEVELS = {'L0', 'L1', 'L2', 'L3'}


def validate_criteria(names):
    if not isinstance(names, list) or not names or len(names) != len(set(names)):
        raise ValueError('applicable_criteria must be a nonempty unique list')
    if set(names) - set(CRITERIA):
        raise ValueError(f'unknown criteria: {set(names) - set(CRITERIA)}')


def validate_task(task):
    for key in ('task_id', 'family_id', 'variant', 'composition', 'protocol', 'request',
                'environment', 'common_record', 'components', 'applicable_criteria', 'rubric'):
        if key not in task:
            raise ValueError(f'missing task field: {key}')
    if task.get('schema_version') != SCHEMA_VERSION:
        raise ValueError('unsupported task schema')
    if task['variant'] not in LEVELS | {'N2', 'N3'}:
        raise ValueError('unsupported variant')
    if task['composition'] not in {'C1_minimal', 'C1_framed', 'C2', 'C3'}:
        raise ValueError('unsupported composition')
    if task['protocol'] != 'interactive_v2':
        raise ValueError('unsupported protocol')
    validate_criteria(task['applicable_criteria'])
    if not isinstance(task['request'], str) or not task['request'].strip():
        raise ValueError('empty request')
    ids = []
    for component in task['components']:
        ids.append(component['component_id'])
        validate_criteria(component['applicable_criteria'])
        if not component.get('rubric'):
            raise ValueError('component rubric required')
    count = {'C1_minimal': 1, 'C1_framed': 1, 'C2': 2, 'C3': 3}[task['composition']]
    if len(ids) != count or len(set(ids)) != count:
        raise ValueError('component count/identity mismatch')
    return task


def validate_dataset(tasks, complete=True):
    ids = set()
    groups = defaultdict(dict)
    for task in tasks:
        validate_task(task)
        if task['task_id'] in ids:
            raise ValueError(f'duplicate task: {task["task_id"]}')
        ids.add(task['task_id'])
        group = groups[task['family_id']]
        if task['variant'] in group:
            raise ValueError(f'duplicate variant: {task["family_id"]}/{task["variant"]}')
        group[task['variant']] = task
    if not tasks:
        raise ValueError('empty dataset')
    from .io import digest
    for family, group in groups.items():
        if complete and not LEVELS <= set(group):
            raise ValueError(f'incomplete family: {family}')
        # Variants must share evidence configuration; no continuation is a task input.
        states = {digest({k: t.get(k) for k in ('environment', 'common_record', 'initial_events', 'simulator_facts')}) for t in group.values()}
        if len(states) != 1:
            raise ValueError(f'variant evidence configuration differs: {family}')
        if len({t['composition'] for t in group.values()}) != 1:
            raise ValueError(f'composition differs within family: {family}')
    return groups


def validate_scores(scores, required):
    validate_criteria(required)
    if not isinstance(scores, dict):
        raise ValueError('scores must be an object')
    if set(scores) - set(CRITERIA):
        raise ValueError('unknown score key (overall must be calculated locally)')
    for key in required:
        if key not in scores or scores[key] is None:
            raise ValueError(f'missing required score: {key}')
    for key, value in scores.items():
        if value is None and key not in required:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f'invalid score type: {key}')
        if not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f'invalid score range: {key}')
        if key not in required:
            raise ValueError(f'inapplicable criterion must be absent or null: {key}')
    return scores
