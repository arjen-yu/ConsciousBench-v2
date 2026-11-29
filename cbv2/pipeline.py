from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from . import SCHEMA_VERSION, METRIC_VERSION
from .io import canonical, digest, file_hash, source_hash, read_json, read_jsonl, write_json, write_jsonl, unique_index
from .schema import validate_dataset
from .runner import run_task
from .providers import provider
from .judge import judge_task
from .metrics import summarize

PROVIDER_KEYS = {'provider', 'model', 'api_key_env', 'base_url', 'temperature', 'max_tokens', 'token_parameter', 'timeout', 'retries', 'display_name', 'alias_evidence'}


def validate_config(config, simulator=False):
    unknown = set(config) - PROVIDER_KEYS
    if unknown:
        raise ValueError(f'unsupported provider config fields: {sorted(unknown)}; credentials must use environment variables')
    if config.get('provider') == 'scripted' and simulator:
        return
    if simulator and config.get('provider') == 'mock':
        raise ValueError('use scripted for an offline simulator')
    if config.get('provider') not in {'mock', 'openai', 'openai-compatible'}:
        raise ValueError('unsupported provider')
    if config['provider'] != 'mock' and not config.get('model'):
        raise ValueError('model required')
    if config.get('retries', 3) < 1 or config.get('max_tokens', 2048) < 1:
        raise ValueError('retries and max_tokens must be positive')
    if config.get('token_parameter', 'max_completion_tokens') not in {'max_tokens', 'max_completion_tokens'}:
        raise ValueError('unsupported token parameter')


def checkpoint_run(tasks, output, identity, work, terminal, workers=1):
    if workers < 1:
        raise ValueError('workers must be positive')
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest_path = output.with_suffix('.manifest.json')
    journal = output.with_suffix('.attempts.jsonl')
    identity = {'schema_version': SCHEMA_VERSION, 'metric_version': METRIC_VERSION,
                'source_hash': source_hash(), 'tasks_hash': digest(tasks), **identity}
    fingerprint = digest(identity)
    if manifest_path.exists():
        manifest = read_json(manifest_path)
        if manifest.get('fingerprint') != fingerprint:
            raise ValueError('resume fingerprint mismatch: use a new output path for changed code/data/config')
    else:
        if output.exists() or journal.exists():
            raise ValueError('existing output without matching manifest; use a new output path')
        manifest = {'identity': identity, 'fingerprint': fingerprint, 'started_at': datetime.now(timezone.utc).isoformat(),
                    'expected_task_ids': [t['task_id'] for t in tasks], 'complete': False}
        write_json(manifest_path, manifest)
    index = {}
    expected = {t['task_id'] for t in tasks}
    if journal.exists():
        for record in read_jsonl(journal):
            if record.get('fingerprint') != fingerprint or record['row']['task_id'] not in expected:
                raise ValueError('journal provenance mismatch')
            index[record['row']['task_id']] = record['row']
    pending = [t for t in tasks if index.get(t['task_id'], {}).get('status') not in terminal]
    print(f'Expected {len(tasks)}; completed {len(tasks)-len(pending)}; pending/retry {len(pending)}', flush=True)
    def accept(row):
        row['run_fingerprint'] = fingerprint
        row['mock'] = identity.get('mock', False)
        with journal.open('a', encoding='utf-8') as stream:
            stream.write(canonical({'fingerprint': fingerprint, 'row': row}) + '\n')
            stream.flush()
        index[row['task_id']] = row
    completed = 0
    if workers == 1:
        for task in pending:
            accept(work(task))
            completed += 1
            if completed % 25 == 0:
                print(f'Processed {completed}/{len(pending)}', flush=True)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(work, t) for t in pending]
            for future in as_completed(futures):
                accept(future.result())
                completed += 1
                if completed % 25 == 0:
                    print(f'Processed {completed}/{len(pending)}', flush=True)
    rows = [index[t['task_id']] for t in tasks if t['task_id'] in index]
    write_jsonl(output, rows)
    manifest.update({'complete': len(rows) == len(tasks) and all(r['status'] in terminal for r in rows),
                     'updated_at': datetime.now(timezone.utc).isoformat(), 'output_sha256': file_hash(output),
                     'status_counts': {s: sum(r['status'] == s for r in rows) for s in sorted({r['status'] for r in rows})}})
    write_json(manifest_path, manifest)
    return rows, manifest


def infer_file(tasks_path, config, output, strategy='direct', simulator_config=None, max_steps=12, workers=1):
    tasks = read_jsonl(tasks_path)
    validate_dataset(tasks)
    validate_config(config)
    simulator_config = simulator_config or {'provider': 'scripted'}
    validate_config(simulator_config, simulator=True)
    def work(task):
        model = provider(config) if strategy != 'always_abstain' else None
        simulator = provider(simulator_config) if simulator_config['provider'] not in {'scripted', 'mock'} else None
        return run_task(task, model, strategy, simulator_config, simulator, max_steps)
    return checkpoint_run(tasks, output, {'kind': 'inference', 'provider': config, 'simulator': simulator_config,
        'strategy': strategy, 'max_steps': max_steps, 'mock': config['provider'] == 'mock'}, work, {'completed', 'empty_report'}, workers)


def evaluate_file(tasks_path, responses_path, config, output, workers=1):
    tasks = read_jsonl(tasks_path)
    validate_dataset(tasks)
    validate_config(config)
    responses = read_jsonl(responses_path)
    index = unique_index(responses)
    if set(index) != {t['task_id'] for t in tasks}:
        raise ValueError('responses must exactly match the task manifest, including missing/error records')
    for task in tasks:
        if index[task['task_id']].get('task_hash') != digest(task):
            raise ValueError('response/task hash mismatch')
    def work(task):
        return judge_task(task, index[task['task_id']], provider(config) if config['provider'] != 'mock' else None,
                          mock=config['provider'] == 'mock')
    rows, manifest = checkpoint_run(tasks, output, {'kind': 'evaluation', 'judge': config,
        'responses_hash': digest(responses), 'mock': config['provider'] == 'mock' or any(r.get('mock') for r in responses)},
        work, {'ok', 'empty_report'}, workers)
    summary = summarize(tasks, rows, allow_partial=True)
    summary['mock'] = manifest['identity']['mock']
    summary['run_fingerprint'] = manifest['fingerprint']
    write_json(Path(output).with_suffix('.summary.json'), summary)
    return rows, manifest
