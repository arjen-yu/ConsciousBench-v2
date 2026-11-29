from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from .io import read_json, read_jsonl, write_json, unique_index, digest, file_hash
from .datasets import write_datasets
from .schema import validate_dataset
from .metrics import summarize
from .pipeline import infer_file, evaluate_file
from .runner import verify_trace
from .analysis import paired_comparison, composition_comparison, controlled_comparison, export_report, common_token_usage
from .strategies import STRATEGIES

ROOT = Path(__file__).resolve().parents[1]


def print_json(value):
    print(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2))


def resolve_mapping(path):
    path = Path(path).resolve()
    value = read_json(path)
    return {name: {key: str((path.parent / p).resolve()) for key, p in paths.items()} for name, paths in value.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(prog='consciousbench', description='ConsciousBench v2: reproducible interactive evaluation')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('generate', help='Generate v2 task datasets')
    sample = sub.add_parser('sample', help='Select 100 stratified families with all four variants')
    sample.add_argument('--tasks', type=Path, default=ROOT / 'data/main_v2.jsonl')
    sample.add_argument('--seed', type=int, default=20261129)
    sample.add_argument('--out', type=Path, required=True)
    study = sub.add_parser('study', help='Run a manifest of models, strategies and judges')
    study.add_argument('--config', type=Path, required=True)
    validate = sub.add_parser('validate')
    validate.add_argument('--tasks', type=Path, default=ROOT / 'data/main_v2.jsonl')
    infer = sub.add_parser('infer')
    infer.add_argument('--tasks', type=Path, default=ROOT / 'data/main_v2.jsonl')
    infer.add_argument('--config', type=Path, required=True)
    infer.add_argument('--simulator-config', type=Path)
    infer.add_argument('--strategy', choices=STRATEGIES, default='direct')
    infer.add_argument('--max-steps', type=int, default=12)
    infer.add_argument('--workers', type=int, default=1)
    infer.add_argument('--out', type=Path, required=True)
    evaluate = sub.add_parser('eval')
    evaluate.add_argument('--tasks', type=Path, default=ROOT / 'data/main_v2.jsonl')
    evaluate.add_argument('--responses', type=Path, required=True)
    evaluate.add_argument('--config', type=Path, required=True)
    evaluate.add_argument('--workers', type=int, default=1)
    evaluate.add_argument('--out', type=Path, required=True)
    summary = sub.add_parser('summarize')
    summary.add_argument('--tasks', type=Path, default=ROOT / 'data/main_v2.jsonl')
    summary.add_argument('--scores', type=Path, required=True)
    summary.add_argument('--allow-partial', action='store_true')
    summary.add_argument('--out', type=Path, required=True)
    verify = sub.add_parser('verify-traces')
    verify.add_argument('--tasks', type=Path, default=ROOT / 'data/main_v2.jsonl')
    verify.add_argument('--responses', type=Path, required=True)
    compare = sub.add_parser('compare')
    compare.add_argument('--tasks', type=Path, default=ROOT / 'data/main_v2.jsonl')
    compare.add_argument('--baseline', type=Path, required=True)
    compare.add_argument('--method', type=Path, required=True)
    compare.add_argument('--threshold', type=float, choices=[.9, 1.], default=.9)
    compare.add_argument('--reps', type=int, default=10000)
    compare.add_argument('--seed', type=int, default=12345)
    compare.add_argument('--component-scope', action='store_true')
    compare.add_argument('--out', type=Path, required=True)
    composition = sub.add_parser('composition')
    composition.add_argument('--tasks', type=Path, default=ROOT / 'data/main_v2.jsonl')
    composition.add_argument('--scores', type=Path, required=True)
    composition.add_argument('--out', type=Path, required=True)
    controlled = sub.add_parser('controlled')
    controlled.add_argument('--tasks', type=Path, default=ROOT / 'data/controlled_v2.jsonl')
    controlled.add_argument('--scores', type=Path, required=True)
    controlled.add_argument('--responses', type=Path)
    controlled.add_argument('--out', type=Path, required=True)
    report = sub.add_parser('report')
    report.add_argument('--tasks', type=Path, default=ROOT / 'data/main_v2.jsonl')
    report.add_argument('--runs', type=Path, required=True, help='JSON setting -> {scores}, paths relative to this JSON')
    report.add_argument('--out', type=Path, required=True)
    tokens = sub.add_parser('tokens')
    tokens.add_argument('--runs', type=Path, required=True)
    tokens.add_argument('--out', type=Path, required=True)
    demo = sub.add_parser('demo')
    demo.add_argument('--out', type=Path, default=ROOT / 'examples/demo_output')
    args = parser.parse_args(argv)
    if args.command == 'generate':
        print_json(write_datasets(ROOT))
    elif args.command == 'sample':
        from .sampling import export_sample
        result = export_sample(args.tasks, args.out, args.seed)
        print_json({k: result[k] for k in ('random_seed', 'sample_families', 'sample_tasks', 'by_construction', 'by_variant', 'unique_underlying_seeds')})
    elif args.command == 'study':
        from .study import run_study
        plan = run_study(args.config)
        print_json({'status': plan['status'], 'settings': len(plan['runs'])})
    elif args.command == 'validate':
        tasks = read_jsonl(args.tasks)
        groups = validate_dataset(tasks)
        print_json({'tasks': len(tasks), 'families': len(groups), 'hash': digest(tasks), 'valid': True})
    elif args.command == 'infer':
        _, manifest = infer_file(args.tasks, read_json(args.config), args.out, args.strategy,
                                 read_json(args.simulator_config) if args.simulator_config else None, args.max_steps, args.workers)
        print_json(manifest['status_counts'])
        return 0 if manifest['complete'] else 2
    elif args.command == 'eval':
        _, manifest = evaluate_file(args.tasks, args.responses, read_json(args.config), args.out, args.workers)
        print_json(manifest['status_counts'])
        return 0 if manifest['complete'] else 2
    elif args.command == 'summarize':
        value = summarize(read_jsonl(args.tasks), read_jsonl(args.scores), args.allow_partial)
        value['mock'] = any(r.get('mock') for r in read_jsonl(args.scores))
        write_json(args.out, value)
        print_json(value)
    elif args.command == 'verify-traces':
        tasks = unique_index(read_jsonl(args.tasks))
        rows = unique_index(read_jsonl(args.responses))
        if set(rows) != set(tasks):
            raise ValueError('trace set does not match tasks')
        for tid, row in rows.items():
            verify_trace(tasks[tid], row)
        print_json({'verified': len(rows)})
    elif args.command == 'compare':
        result = paired_comparison(read_jsonl(args.tasks), read_jsonl(args.baseline), read_jsonl(args.method),
                                   args.reps, args.seed, args.threshold, args.component_scope)
        write_json(args.out, result)
        print_json({k: v for k, v in result.items() if k != 'paired_family_outcomes'})
    elif args.command == 'composition':
        result = composition_comparison(read_jsonl(args.tasks), read_jsonl(args.scores))
        write_json(args.out, result)
        print_json({k: {a: b for a, b in v.items() if a != 'paired_outcomes'} for k, v in result.items()})
    elif args.command == 'controlled':
        result = controlled_comparison(read_jsonl(args.tasks), read_jsonl(args.scores), read_jsonl(args.responses) if args.responses else None)
        write_json(args.out, result)
        print_json({'scenarios': result['scenarios'], 'cells': result['cells']})
    elif args.command == 'report':
        mapping = resolve_mapping(args.runs)
        print_json(export_report(read_jsonl(args.tasks), {k: read_jsonl(v['scores']) for k, v in mapping.items()}, args.out))
        write_json(args.out / 'sources.json', {k: {'path': v['scores'], 'sha256': file_hash(v['scores'])} for k, v in mapping.items()})
    elif args.command == 'tokens':
        mapping = resolve_mapping(args.runs)
        result = common_token_usage({k: read_jsonl(v['responses']) for k, v in mapping.items()})
        write_json(args.out, result)
        print_json(result)
    elif args.command == 'demo':
        tasks_path = ROOT / 'examples/demo_tasks.jsonl'
        args.out.mkdir(parents=True, exist_ok=True)
        runs = {}
        for method in ('direct', 'always_abstain'):
            response_path = args.out / f'{method}.responses.jsonl'
            score_path = args.out / f'{method}.scores.jsonl'
            responses, _ = infer_file(tasks_path, {'provider': 'mock'}, response_path, method)
            scores, _ = evaluate_file(tasks_path, response_path, {'provider': 'mock'}, score_path)
            for task, response in zip(read_jsonl(tasks_path), responses):
                verify_trace(task, response)
            runs[method] = scores
        export_report(read_jsonl(tasks_path), runs, args.out / 'report')
        write_json(args.out / 'paired.json', paired_comparison(read_jsonl(tasks_path), runs['always_abstain'], runs['direct'], reps=100))
        print(f'Offline demo complete: {args.out.resolve()}. All scores are synthetic plumbing fixtures.')
    return 0


def entrypoint():
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, FileNotFoundError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        raise SystemExit(2)
