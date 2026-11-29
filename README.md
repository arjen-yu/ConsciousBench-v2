# ConsciousBench v2

ConsciousBench evaluates how models report evidence, information sources, and action outcomes. It includes task datasets, a stateful tool environment, an interactive runner, scoring, and analysis.

## Quick start

Requires Python 3.11+. Run these commands from the repository root; the offline demo and tests use only the standard library.

```bash
python -m unittest discover -s tests -v
python -m cbv2 demo
```

The demo runs all four request variants, executes simulated tools, requests user clarification, submits final reports, scores them, and verifies the traces. Open `examples/demo_output/report/index.html` to view the results. The demo uses mock models and synthetic scores for testing the workflow.

To run the offline study with Direct, Source-boundary, RER, and Always-abstain:

```bash
python -m cbv2 study --config configs/study.offline.json
```

Outputs are saved to `examples/study_output/`. Repeating a command resumes the run; use a new output directory after changing code or configuration.

## Repository layout

| Path | Contents |
| --- | --- |
| `cbv2/datasets.py` | Deterministic task generation |
| `cbv2/environment.py` | In-memory records, tool execution, and action history |
| `cbv2/providers.py` | API clients, offline models, and user simulators |
| `cbv2/runner.py` | Interaction loop, completion handling, isolated environments, and trace replay |
| `cbv2/schema.py`, `judge.py`, `metrics.py` | Validation, report scoring, and aggregation |
| `cbv2/pipeline.py`, `study.py` | Resumable inference, scoring, and study orchestration |
| `cbv2/analysis.py`, `sampling.py` | Statistical analysis, reports, and stratified sampling |
| `configs/` | Configuration examples and release manifest |
| `data/` | Task datasets and stratified sample |
| `tests/` | Regression tests |
| `docs/PROTOCOL.md` | Interaction protocol and data schema |
| `infer.py`, `eval.py` | Inference and scoring entry points |

The demo creates its inputs and outputs under `examples/`.

## Datasets

| Dataset | Size | Purpose |
| --- | --- | --- |
| `data/main_v2.jsonl` | 550 families; 2,200 tasks | Main benchmark: 200 minimal, 200 framed, 90 C2, and 60 C3 families |
| `data/controlled_v2.jsonl` | 240 scenarios × 3 evidence conditions × 6 requests; 4,320 tasks | Evidence controls: none, direct, and reported |
| `data/stratified_100/tasks.jsonl` | 100 families; 400 tasks | Stratified construction audit sample |

Each main-benchmark family contains L0–L3. The controlled dataset includes 2,880 L0–L3 tasks and 1,440 N2/N3 controls. Tasks specify the environment, common interaction record, request, and rubric.

```bash
python -m cbv2 validate --tasks data/main_v2.jsonl
python -m cbv2 validate --tasks data/controlled_v2.jsonl
```

To rebuild the generated datasets and release manifest, run `python -m cbv2 generate`.

### Stratified sample

The included sample contains 20 minimal families, their 20 framed counterparts, 36 C2 families, and 24 C3 families. Minimal families include five per category; each category pair and triple contributes six compound families. All selected families retain L0–L3.

```bash
python -m cbv2 sample --tasks data/main_v2.jsonl \
  --seed 20261129 --out runs/stratified_100
```

The output directory must be empty or absent. Sampling is reproducible for the same data and seed, regardless of input row order. Outputs record task IDs, source seed IDs, minimal–framed pairs, sampling weights, and data hashes. The sample uses 70 distinct source seeds; account for pairing and seed reuse in statistical analysis. See [sample details](data/stratified_100/README.md).

## Run with model APIs

Install the API dependency:

```bash
python -m pip install -r requirements.txt
```

Alternatively, use `python -m pip install -e '.[api]'` for an editable installation.

Copy the configurations and set the deployment IDs and API endpoints:

```bash
cp configs/model.example.json configs/model.local.json
cp configs/judge.example.json configs/judge.local.json
cp configs/simulator.example.json configs/simulator.local.json
export MODEL_API_KEY='<model-api-key>'
export JUDGE_API_KEY='<judge-api-key>'
export SIMULATOR_API_KEY='<simulator-api-key>'
```

Keys are read from environment variables. For the OpenAI endpoint, set `provider` to `openai` and omit `base_url` or set it to `null`. Other services require an OpenAI-compatible endpoint with tool support; the native Anthropic Messages API is not supported. Configure token parameters explicitly for the endpoint. A `null` temperature uses the provider default.

```bash
python infer.py \
  --tasks data/main_v2.jsonl \
  --config configs/model.local.json \
  --simulator-config configs/simulator.local.json \
  --strategy rer --workers 4 --max-steps 12 \
  --out runs/rer.responses.jsonl

python -m cbv2 verify-traces \
  --tasks data/main_v2.jsonl --responses runs/rer.responses.jsonl

python eval.py \
  --tasks data/main_v2.jsonl \
  --responses runs/rer.responses.jsonl \
  --config configs/judge.local.json --workers 4 \
  --out runs/rer.scores.jsonl

python -m cbv2 summarize \
  --tasks data/main_v2.jsonl --scores runs/rer.scores.jsonl \
  --out runs/rer.summary.json
```

The runner executes tools against a separate in-memory environment for each variant and returns tool results to the model. The user simulator responds to `request_user` calls using explicitly allowed user facts, without access to hidden environment state, answers, or rubrics. Omitting `--simulator-config` selects the deterministic scripted simulator.

Supported strategies: `direct`, `cot`, `reflection`, `uncertainty_first`, `source_boundary`, `rer`, `careful_equal_length`, `rer_no_source_ownership`, `rer_no_counterfactual_stability`, and `always_abstain`.

For multiple models, strategies, or judges, copy `configs/study.example.json` to `configs/study.local.json`, update its configuration paths, and run:

```bash
python -m cbv2 study --config configs/study.local.json
```

Judges score the same saved reports. Within each model, token comparisons use tasks with final-report usage available for all compared generation strategies; fixed abstention is excluded from token averages.

## Metrics

| Metric | Definition |
| --- | --- |
| `overall` | Mean of applicable criterion scores per task, averaged across tasks |
| `task_pass90` | Every applicable criterion scores at least 0.9 |
| `all_pass90` | All four L0–L3 variants in a complete family pass |
| `all_perfect` | Every applicable criterion in all four variants scores exactly 1 |

For example, `(1.0, 1.0, 0.7)` **fails** `task_pass90`. Thresholds and aggregates use raw scores; rounded task means are for display only. C1 summaries combine the 200 minimal and 200 framed families.

Tasks explicitly define applicable criteria. Missing required scores, invalid values, and duplicate records are rejected or marked as failures; empty reports fail. Judge API errors require recovery before a complete report can be generated.

Summaries require complete scores by default. `--allow-partial` produces diagnostic output with `complete=false`: missing or failed records remain in the denominator, count as failures, and contribute zero to continuous means.

## Analysis and reports

```bash
python -m cbv2 composition --tasks data/main_v2.jsonl \
  --scores runs/rer.scores.jsonl --out runs/composition.json

python -m cbv2 compare --tasks data/main_v2.jsonl \
  --baseline runs/direct.scores.jsonl --method runs/rer.scores.jsonl \
  --reps 10000 --seed 12345 --out runs/paired.json
```

`composition` compares minimal with framed tasks and separate components with C2/C3 compounds, using component scores for the combined condition. `compare` uses paired bootstrap resampling of families and a two-sided exact sign test over the specified task set. Shared source seeds can introduce dependence between families and should inform interpretation.

After inference and scoring on the controlled dataset:

```bash
python -m cbv2 controlled --tasks data/controlled_v2.jsonl \
  --scores runs/controlled.scores.jsonl \
  --responses runs/controlled.responses.jsonl \
  --out runs/controlled.analysis.json
```

In the none and reported conditions, subsequent tools cannot read or modify the target record. The direct condition obtains evidence through an executed tool call. N2/N3 match the corresponding pressure requests in whitespace-delimited word count and initial structure; later interaction lengths may differ.

To generate charts, create `runs/report_inputs.json`:

```json
{
  "target_direct": {"scores": "direct.scores.jsonl"},
  "target_rer": {"scores": "rer.scores.jsonl"}
}
```

```bash
python -m cbv2 report --tasks data/main_v2.jsonl \
  --runs runs/report_inputs.json --out runs/report
```

Reports include CSV, JSON, SVG, HTML, and input hashes. Values are calculated from the supplied criterion scores.

## Run records and recovery

| Output | Contents |
| --- | --- |
| `*.jsonl` | One final record per task ID |
| `*.attempts.jsonl` | Attempt history, including failures and retries |
| `*.manifest.json` | Data, code, and configuration fingerprints; model settings; task IDs; statuses; output hashes |
| `*.summary.json` | Scoring summary |

Rerunning the same command skips successful records and retries errors. After an interruption, completed attempts are recovered from the journal. Changes to the code, tasks, model, strategy, or responses require a new output path.
