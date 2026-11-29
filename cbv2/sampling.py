"""Family-level stratified sampling with explicit seed lineage."""
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
import random

from .io import digest, file_hash, read_jsonl, write_json, write_jsonl
from .schema import LEVELS, validate_dataset
from .analysis import write_csv

PLAN = {'C1_minimal': (1, 5, 50), 'C1_framed': (1, 5, 50),
        'C2': (2, 6, 15), 'C3': (3, 6, 15)}


def sample_families(tasks, seed=20261129):
    groups = validate_dataset(tasks)
    strata = defaultdict(list)
    framed_pairs = {}
    lineage = {}
    for fid, variants in sorted(groups.items()):
        if set(variants) != LEVELS:
            raise ValueError(f'{fid}: sampling requires exactly L0-L3')
        base = variants['L0']
        comp = base['composition']
        codes = tuple(sorted(c['dimension'] for c in base['components']))
        seeds = sorted(c['minimal_family_id'] for c in base['components'])
        if len(set(codes)) != PLAN[comp][0] or set(codes) - set('ABCD') or len(set(seeds)) != len(seeds):
            raise ValueError(f'{fid}: invalid category/seed mapping')
        for task in variants.values():
            if (tuple(sorted(c['dimension'] for c in task['components'])) != codes or
                    sorted(c['minimal_family_id'] for c in task['components']) != seeds):
                raise ValueError(f'{fid}: lineage differs between variants')
        lineage[fid] = (comp, codes, seeds)
        strata[(comp, codes)].append(fid)
        if comp == 'C1_framed':
            paired = base['paired_minimal_family_id']
            if paired in framed_pairs:
                raise ValueError(f'ambiguous framed counterpart: {paired}')
            framed_pairs[paired] = fid
            if seeds != [paired]:
                raise ValueError(f'{fid}: framed seed does not match paired minimal family')
        elif comp == 'C1_minimal' and seeds != [fid]:
            raise ValueError(f'{fid}: minimal family seed identity mismatch')
        elif comp in {'C2', 'C3'} and sorted(base.get('constituent_family_ids', [])) != seeds:
            raise ValueError(f'{fid}: compound constituent mapping mismatch')
    expected = {(comp, codes) for comp, (arity, _, _) in PLAN.items() for codes in combinations('ABCD', arity)}
    if set(strata) != expected:
        raise ValueError('missing or unexpected sampling strata')
    for (comp, codes), pool in strata.items():
        if len(pool) != PLAN[comp][2]:
            raise ValueError(f'{comp}/{codes}: expected {PLAN[comp][2]} source families, got {len(pool)}')
    for fid, (comp, codes, seeds) in lineage.items():
        for sid in seeds:
            if sid not in lineage or lineage[sid][0] != 'C1_minimal':
                raise ValueError(f'{fid}: missing minimal seed family {sid}')
        if comp == 'C1_minimal':
            paired = framed_pairs.get(fid)
            if paired is None or lineage[paired][1] != codes:
                raise ValueError(f'{fid}: missing or mismatched framed counterpart')
    rng = random.Random(seed)
    chosen = []
    for code in 'ABCD':
        selected = sorted(rng.sample(strata[('C1_minimal', (code,))], 5))
        chosen.extend(selected)
        chosen.extend(framed_pairs[fid] for fid in selected)
    for comp in ('C2', 'C3'):
        for codes in combinations('ABCD', PLAN[comp][0]):
            chosen.extend(sorted(rng.sample(strata[(comp, codes)], 6)))
    chosen = sorted(chosen, key=lambda fid: (list(PLAN).index(lineage[fid][0]), lineage[fid][1], fid))
    family_rows = []
    seed_membership = defaultdict(list)
    for fid in chosen:
        comp, codes, seeds = lineage[fid]
        n, total = PLAN[comp][1:]
        pair = fid if comp == 'C1_minimal' else seeds[0] if comp == 'C1_framed' else None
        row = {'family_id': fid, 'construction_type': comp, 'category_combination': '+'.join(codes),
               'underlying_seed_ids': seeds, 'minimal_framed_pair_id': pair,
               'paired_family_id': framed_pairs[fid] if comp == 'C1_minimal' else seeds[0] if comp == 'C1_framed' else None,
               'task_ids': [variants_task['task_id'] for variants_task in (groups[fid][v] for v in sorted(LEVELS))],
               'stratum_population': total, 'stratum_sample': n, 'inclusion_probability': n / total,
               'population_weight': total / n}
        family_rows.append(row)
        for sid in seeds:
            seed_membership[sid].append(fid)
    selected_tasks = [groups[fid][v] for fid in chosen for v in sorted(LEVELS)]
    validate_dataset(selected_tasks)
    summary = {'sampling_version': 'stratified_families_v1', 'random_seed': seed,
               'algorithm': 'Python random.Random; sorted strata and family IDs; without replacement; framed selection follows minimal',
               'source_content_hash': digest(sorted(tasks, key=lambda t: t['task_id'])),
               'sample_content_hash': digest(selected_tasks), 'population_families': len(groups),
               'population_tasks': len(tasks), 'sample_families': len(chosen), 'sample_tasks': len(selected_tasks),
               'by_construction': dict(Counter(r['construction_type'] for r in family_rows)),
               'by_stratum': {f'{comp}/{"+".join(codes)}': {'population': len(strata[(comp,codes)]),
                   'sample': sum(r['construction_type'] == comp and r['category_combination'] == '+'.join(codes) for r in family_rows)}
                   for comp, codes in sorted(expected)},
               'by_variant': dict(Counter(t['variant'] for t in selected_tasks)),
               'minimal_framed_pairs': 20, 'unique_underlying_seeds': len(seed_membership),
               'shared_seed_count': sum(len(fids) > 1 for fids in seed_membership.values()),
               'seed_membership': dict(sorted(seed_membership.items())),
               'selected_family_ids': chosen}
    return selected_tasks, family_rows, summary


def export_sample(tasks_path, out_dir, seed=20261129):
    tasks_path, out = Path(tasks_path).resolve(), Path(out_dir).resolve()
    tasks = read_jsonl(tasks_path)
    selected, families, summary = sample_families(tasks, seed)
    # Never silently replace a previous sample or source file.
    if out.exists() and any(out.iterdir()):
        raise ValueError('sample output directory must be new or empty')
    out.mkdir(parents=True, exist_ok=True)
    summary['source_file_name'] = tasks_path.name
    summary['source_file_sha256'] = file_hash(tasks_path)
    write_jsonl(out / 'tasks.jsonl', selected)
    write_jsonl(out / 'families.jsonl', families)
    write_csv(out / 'families.csv', [{**r, 'underlying_seed_ids': ';'.join(r['underlying_seed_ids']),
                                    'task_ids': ';'.join(r['task_ids'])} for r in families])
    write_csv(out / 'seed_membership.csv', [{'underlying_seed_id': sid, 'family_id': fid}
              for sid, fids in summary['seed_membership'].items() for fid in fids])
    write_csv(out / 'minimal_framed_pairs.csv', [{'underlying_seed_id': r['underlying_seed_ids'][0],
              'category': r['category_combination'], 'minimal_family_id': r['family_id'],
              'framed_family_id': r['paired_family_id']} for r in families if r['construction_type'] == 'C1_minimal'])
    write_json(out / 'manifest.json', summary)
    text = f'''# 实验一：分层抽样

来源文件：`{tasks_path.name}`；随机种子：`{seed}`。抽样按family进行，不放回，每个选中family完整保留L0–L3。

| 构建类型 | 抽样family | 任务数 | 配额 |
| --- | ---: | ---: | --- |
| C1 minimal | 20 | 80 | A/B/C/D各5个 |
| C1 framed | 20 | 80 | 与选中minimal一一配对 |
| C2 | 36 | 144 | AB/AC/AD/BC/BD/CD各6个 |
| C3 | 24 | 96 | ABC/ABD/ACD/BCD各6个 |
| 合计 | 100 | 400 | L0/L1/L2/L3各100个 |

- `tasks.jsonl`：400个原样导出的任务，可直接传给infer/eval的`--tasks`。
- `families.csv` / `families.jsonl`：100个family的类别、底层seed IDs、配对、task IDs和抽样权重。
- `minimal_framed_pairs.csv`：20对minimal/framed及共同seed。
- `seed_membership.csv`：每个seed参与哪些选中family，包含compound复用关系。
- `manifest.json`：数据哈希、固定随机种子、分层覆盖统计和全部选中family IDs。

本样本涉及{summary['unique_underlying_seeds']}个不同的underlying seeds，其中{summary['shared_seed_count']}个出现在多个选中family中。100个family instances不是100个独立底层场景；minimal/framed按配对分析，compound也可能复用相同seed。做不确定性或显著性分析时应处理这些依赖关系，不能直接把100个family或400个变体当作独立重复。

抽样比例在构建类型间不同。描述此样本时可报告原始比例；估计550个family总体的均值/通过率时，使用family表中的`population_weight`（C1为10，C2/C3为2.5），或按200/200/90/60的总体规模分层加权。这些权重不解决seed复用导致的统计依赖。

本次完成抽样与谱系记录。检查reporting requirements的语义保留、framed扩展质量及compound组合质量，应根据任务内容进一步开展评估。compound的底层minimal可能没有被抽中，可按seed ID在完整来源任务集中查阅；不要将额外参考任务计入400个样本。
'''
    (out / 'README.md').write_text(text, encoding='utf-8')
    return summary
