from __future__ import annotations
import re
from pathlib import Path
from .io import read_json, write_json, read_jsonl, digest
from .pipeline import infer_file, evaluate_file
from .analysis import export_report, common_token_usage
from .strategies import STRATEGIES


def run_study(config_path):
    config_path = Path(config_path).resolve()
    study = read_json(config_path)
    def resolve(path):
        return (config_path.parent / path).resolve()
    tasks_path = resolve(study['tasks'])
    tasks = read_jsonl(tasks_path)
    output = resolve(study['output_dir'])
    simulator = read_json(resolve(study['simulator_config'])) if study.get('simulator_config') else {'provider': 'scripted'}
    methods = study['strategies']
    if not methods or len(set(methods)) != len(methods) or set(methods) - set(STRATEGIES):
        raise ValueError('invalid study strategies')
    for mapping in (study['models'], study['judges']):
        if not mapping or any(not re.fullmatch(r'[A-Za-z0-9_-]+', key) for key in mapping):
            raise ValueError('model/judge labels must be nonempty safe identifiers')
    plan_path = output / 'study_manifest.json'
    plan = {'study_config': study, 'tasks_hash': digest(tasks), 'status': 'planned', 'runs': {}}
    if plan_path.exists():
        old = read_json(plan_path)
        if old['study_config'] != study or old['tasks_hash'] != plan['tasks_hash']:
            raise ValueError('study configuration changed; choose a new output_dir')
    write_json(plan_path, plan)
    all_scores = {judge: {} for judge in study['judges']}
    for model_name, config in study['models'].items():
        model_config = read_json(resolve(config))
        response_sets = {}
        for method in methods:
            setting = model_name + '__' + method
            response_path = output / 'responses' / f'{setting}.jsonl'
            responses, manifest = infer_file(tasks_path, model_config, response_path, method, simulator,
                                            study.get('max_steps', 12), study.get('workers', 1))
            if not manifest['complete']:
                raise ValueError(f'incomplete inference: {setting}; rerun study to retry errors')
            plan['runs'][setting] = {'responses': str(response_path), 'judges': {}}
            if method != 'always_abstain':
                response_sets[method] = responses
            for judge_label, judge_config in study['judges'].items():
                scores_path = output / 'scores' / judge_label / f'{setting}.jsonl'
                scores, judge_manifest = evaluate_file(tasks_path, response_path, read_json(resolve(judge_config)), scores_path, study.get('workers', 1))
                if not judge_manifest['complete']:
                    raise ValueError(f'incomplete judging: {setting}/{judge_label}; rerun study to retry errors')
                all_scores[judge_label][setting] = scores
                plan['runs'][setting]['judges'][judge_label] = str(scores_path)
                write_json(plan_path, plan)
        write_json(output / 'analysis' / f'{model_name}.tokens.json', common_token_usage(response_sets))
    for judge_label, scores in all_scores.items():
        export_report(tasks, scores, output / 'reports' / judge_label)
    plan['status'] = 'completed_new_v2_run'
    write_json(plan_path, plan)
    return plan
