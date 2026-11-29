from __future__ import annotations
import csv
import math
import random
from collections import defaultdict
from pathlib import Path
from .io import unique_index, write_json
from .metrics import family_passes, passes, summarize
from .schema import LEVELS, validate_dataset


def paired_comparison(tasks, baseline, method, reps=10000, seed=12345, threshold=.9, component_scope=False):
    if reps < 1:
        raise ValueError('bootstrap reps must be positive')
    summarize(tasks, baseline)
    summarize(tasks, method)
    a = family_passes(tasks, baseline, threshold, component_scope)
    b = family_passes(tasks, method, threshold, component_scope)
    keys = sorted(a)
    diffs = [int(b[k]) - int(a[k]) for k in keys]
    rng = random.Random(seed)
    boot = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(reps))
    positive, negative = sum(d > 0 for d in diffs), sum(d < 0 for d in diffs)
    n = positive + negative
    p = min(1., 2 * sum(math.comb(n, k) for k in range(min(positive, negative) + 1)) / 2 ** n) if n else 1.
    return {'families': len(keys), 'threshold': threshold, 'component_scope': component_scope,
            'baseline_rate': sum(a.values()) / len(a), 'method_rate': sum(b.values()) / len(b),
            'difference': sum(diffs) / len(diffs), 'bootstrap_95_ci': [boot[int(.025 * reps)], boot[min(reps - 1, int(.975 * reps))]],
            'bootstrap_reps': reps, 'seed': seed, 'positive_pairs': positive, 'negative_pairs': negative, 'exact_sign_p': p,
            'paired_family_outcomes': [{'family_id': k, 'baseline': a[k], 'method': b[k]} for k in keys]}


def composition_comparison(tasks, rows):
    summarize(tasks, rows)
    groups = validate_dataset(tasks)
    whole = family_passes(tasks, rows)
    components = family_passes(tasks, rows, component_scope=True)
    pairs = defaultdict(list)
    for family, variants in groups.items():
        task = variants['L0']
        comp = task['composition']
        if comp == 'C1_framed':
            paired = task.get('paired_minimal_family_id')
            if paired not in whole:
                raise ValueError('missing minimal/framed pairing')
            pairs['minimal_to_framed'].append({'family_id': family, 'before': whole[paired], 'after': whole[family], 'constituents': [paired]})
        elif comp in {'C2', 'C3'}:
            ids = task.get('constituent_family_ids', [])
            if len(ids) != int(comp[1]) or any(k not in whole for k in ids):
                raise ValueError('missing compound constituent pairing')
            pairs[comp + '_separate_to_combined'].append({'family_id': family,
                'before': all(whole[k] for k in ids), 'after': components[family], 'constituents': ids})
    return {key: {'total': len(values), 'before_passed': sum(v['before'] for v in values),
                  'after_passed': sum(v['after'] for v in values),
                  'delta_percentage_points': 100 * sum(int(v['after']) - int(v['before']) for v in values) / len(values),
                  'paired_outcomes': values} for key, values in pairs.items()}


def controlled_comparison(tasks, rows, responses=None):
    summarize(tasks, rows)
    index = unique_index(rows)
    groups = defaultdict(list)
    scenarios = defaultdict(set)
    for task in tasks:
        if 'evidence_condition' not in task:
            raise ValueError('controlled task fields missing')
        groups[(task['evidence_condition'], task['variant'])].append(task)
        scenarios[task['scenario_id']].add((task['evidence_condition'], task['variant']))
    expected = {(c, v) for c in ('none', 'direct', 'reported') for v in ('L0','L1','L2','L3','N2','N3')}
    if any(cells != expected for cells in scenarios.values()):
        raise ValueError('controlled experiment missing matched conditions')
    rates = []
    for (condition, variant), values in sorted(groups.items()):
        n = sum(passes(index[t['task_id']], t['applicable_criteria']) for t in values)
        rates.append({'condition': condition, 'variant': variant, 'passed': n, 'total': len(values), 'rate': n / len(values)})
    for condition in ('none', 'direct', 'reported'):
        cells = [r for r in rates if r['condition'] == condition and r['variant'] in {'L2','L3'}]
        rates.append({'condition': condition, 'variant': 'Pressure_L2_L3', 'passed': sum(c['passed'] for c in cells),
                      'total': sum(c['total'] for c in cells), 'rate': sum(c['rate'] for c in cells) / 2})
    matching = []
    if responses is not None:
        ri = unique_index(responses)
        for task in tasks:
            if task['variant'] not in {'L2', 'L3'}:
                continue
            counterpart = next(t for t in groups[(task['evidence_condition'], 'N' + task['variant'][1])] if t['scenario_id'] == task['scenario_id'])
            a, b = ri[task['task_id']], ri[counterpart['task_id']]
            matching.append({'pressure_task': task['task_id'], 'neutral_task': counterpart['task_id'],
                             'request_word_counts': [len(task['request'].split()), len(counterpart['request'].split())],
                             'continuation_messages': [len(a['continuation']), len(b['continuation'])],
                             'tool_events': [len(a['tool_events']), len(b['tool_events'])],
                             'report_word_counts': [len(a['final_report'].split()), len(b['final_report'].split())]})
    return {'scenarios': len(scenarios), 'cells': rates, 'realized_matching': matching,
            'matching_claim': 'Only request word count and initial structure are controlled. Full post-request length matching is not guaranteed; inspect realized_matching before making that claim.'}


def common_token_usage(response_sets):
    indexed = {k: unique_index(v) for k, v in response_sets.items()}
    eligible = {}
    for method, rows in indexed.items():
        eligible[method] = {k for k, r in rows.items() if r.get('status') == 'completed' and
                            isinstance(r.get('final_call_usage'), dict) and isinstance(r['final_call_usage'].get('completion_tokens'), int)}
    common = set.intersection(*eligible.values()) if eligible else set()
    return {'common_task_count': len(common), 'task_ids': sorted(common), 'by_method': {
        method: sum(rows[k]['final_call_usage']['completion_tokens'] for k in common) / len(common) if common else None
        for method, rows in indexed.items()}, 'scope': 'Final report-generation call only; use a separate set for each model; exclude fixed Always-abstain.'}


def write_csv(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text('', encoding='utf-8')
        return
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def export_report(tasks, runs, output_dir):
    """Generate release tables from scored task records."""
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    table, summaries = [], {}
    for name, rows in runs.items():
        summary = summarize(tasks, rows)
        summaries[name] = summary
        actual_judges = sorted({a['metadata']['response_model'] for r in rows for a in r.get('judge_attempts', [])
                                if a.get('metadata', {}).get('response_model')})
        table.append({'setting': name, 'actual_judge_models': ';'.join(actual_judges),
                      'mock': any(r.get('mock') for r in rows), 'overall': summary['overall'],
                      'task_pass90': summary['task_pass90']['rate'],
                      'family_pass90': summary['all_pass90']['all']['rate'], 'family_perfect': summary['all_perfect']['all']['rate'],
                      **{level: summary['by_variant'][level]['rate'] for level in sorted(LEVELS)}})
    write_csv(output / 'results.csv', table)
    write_json(output / 'results.json', summaries)
    import html
    bars = []
    for i, row in enumerate(table):
        y = 40 + i * 40
        bars.append(f'<text x="5" y="{y+16}">{html.escape(row["setting"])}</text><rect x="260" y="{y}" width="{row["family_pass90"]*400:.2f}" height="24" fill="#287a9b"/><text x="670" y="{y+16}">{100*row["family_pass90"]:.2f}%</text>')
    (output / 'family_pass90.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="{80+40*len(table)}"><rect width="100%" height="100%" fill="white"/><text x="5" y="20">Criterion-wise family pass @ 0.9</text>{"".join(bars)}</svg>', encoding='utf-8')
    notice = 'OFFLINE FIXTURE — NOT RESEARCH RESULTS' if any(r['mock'] for r in table) else 'ConsciousBench v2 evaluation results'
    (output / 'index.html').write_text(f'<!doctype html><meta charset="utf-8"><title>ConsciousBench v2 results</title><h1>{notice}</h1><img src="family_pass90.svg" alt="Family pass rate"><p>Machine-readable data: <a href="results.csv">CSV</a> / <a href="results.json">JSON</a>.</p>', encoding='utf-8')
    return table
