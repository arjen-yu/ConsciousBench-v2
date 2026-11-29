# Stratified sample

Source: `data/main_v2.jsonl`. Random seed: `20261129`. Families are sampled without replacement, retaining all four L0–L3 variants.

| Construction | Families | Tasks | Allocation |
| --- | ---: | ---: | --- |
| C1 minimal | 20 | 80 | Five each from A, B, C, and D |
| C1 framed | 20 | 80 | Paired with the selected minimal families |
| C2 | 36 | 144 | Six each from AB, AC, AD, BC, BD, and CD |
| C3 | 24 | 96 | Six each from ABC, ABD, ACD, and BCD |
| Total | 100 | 400 | 100 tasks per variant |

## Files

| File | Contents |
| --- | --- |
| `tasks.jsonl` | 400 unmodified source tasks for inference and scoring via `--tasks` |
| `families.csv`, `families.jsonl` | Categories, source seed IDs, pairs, task IDs, and sampling weights for 100 families |
| `minimal_framed_pairs.csv` | 20 minimal–framed pairs and their shared seeds |
| `seed_membership.csv` | Selected families associated with each seed, including compound reuse |
| `manifest.json` | Data hashes, sampling seed, coverage counts, and selected family IDs |

## Analysis

The sample uses 70 distinct source seeds, 56 of which occur in multiple selected families. Preserve minimal–framed pairing and account for shared seeds when estimating uncertainty or testing significance.

Sampling fractions differ by construction type. To estimate means or pass rates for the full set of 550 families, use `population_weight` from the family table: 10 for C1 and 2.5 for C2/C3. Equivalently, weight strata by their population sizes of 200, 200, 90, and 60. These weights do not account for dependence caused by seed reuse.

Some compounds reference minimal families outside the sample. Retrieve those tasks by seed ID from the full source dataset when reviewing component requirements; they are reference material and do not add to the 400 sampled tasks.
