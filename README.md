# Assessing Requirement Alignment Across Design and Task Specifications in Kiro Bug Fixes

This repository contains the scripts, intermediate data, and results for the MSR Mining Challenge paper
*"Assessing Requirement Alignment Across Design and Task Specifications in Kiro Bug Fixes"*.

We study **989 Kiro bug-fixing features** (1,302 commits, 468 repositories) from the
[SpecMine](https://github.com/shyamagarwal13/specmine-official) dataset (Snapshot v1.0) and answer three research questions:

| RQ | Question | Folder |
|----|----------|--------|
| RQ1 | How are bug-fixing features distributed across specification files, and how do these files evolve? | [`RQ1_specification_evolution/`](RQ1_specification_evolution/) |
| RQ2 | To what extent are bug-fix requirements explicitly traced to design specifications and implementation tasks? | [`RQ2_explicit_traceability/`](RQ2_explicit_traceability/) |
| RQ3 | To what extent do implementation tasks semantically align with the design decisions associated with each bug-fix requirement? | [`RQ3_semantic_alignment/`](RQ3_semantic_alignment/) |

A Kiro bug-fixing feature is a folder `.kiro/specs/<feature>/` holding three artifacts:

- `bugfix.md` — defective, expected and unchanged behavior, as numbered requirements (`1.1`, `2.1`, …);
- `design.md` — root cause, proposed fix and correctness properties (`**Validates: Requirements X.Y**`);
- `tasks.md` — implementation and testing tasks (`_Requirements: X.Y_`).

## Key results

| | |
|---|---|
| Commits modifying `tasks.md` / `design.md` / `bugfix.md` | 94.5% / 68.1% / 67.1% |
| Requirements traced to tasks / design / both / neither (n = 18,102) | 75.7% / 53.5% / 48.6% / 19.4% |
| Requirements semantically ALIGNED / PARTIALLY_ALIGNED / NOT_IMPLEMENTED_IN_TASKS / DESIGN_TASK_MISMATCH (n = 17,945) | 72.2% / 16.4% / 6.8% / 4.2% |

## Repository structure

```
.
├── Kiro_Table.ipynb                     # Exploratory analysis of the SpecMine kiro_files table
├── RQ1_specification_evolution/
│   ├── select_bugfix_features.py        # Step 1: features holding bugfix.md + design.md + tasks.md
│   ├── fetch_all_pairs_commits.py       # Step 2: commits touching each feature folder (GitHub API)
│   ├── fix_pairs_commits.py             # Step 2: umbrella folders, fork duplicates, bulk/merge flags
│   ├── split_commits_by_feature.py      # Step 2-3: one row per (commit, feature), filtering, file classes
│   ├── fetch_commit_details.py          # Full GitHub record of each commit (dates, file status)
│   ├── classify_bugfix_nature.py        # File classification rules (prod/test/build/config/docs/other)
│   ├── commit_language.py               # Rule-based English detection (commit messages, feature names)
│   ├── make_rq1_statistics.py           # Spec-file modification counts + Table II
│   ├── make_timeline_figure.py          # Figure 1
│   ├── last_commit_per_feature.py       # Latest commit of each feature (input of RQ2/RQ3)
│   ├── drop_spec_deletions.py           # Drops features whose latest commit deletes their spec files
│   ├── csv_filtered/                    # Intermediate datasets (see below)
│   └── results/                         # RQ1 outputs (Table II, Figure 1)
├── RQ2_explicit_traceability/
│   ├── 1_Build_Profiles.py              # Requirement extraction + explicit trace links
│   ├── Bugfix_traceability_results.json # Per-requirement traceability profiles (914 features)
│   └── Bugfix_traceability_summary.csv  # Per-feature traceability summary
└── RQ3_semantic_alignment/
    ├── 2_Alignment.py                   # Hybrid retrieval (TF-IDF + embeddings, RRF, MMR) + LLM judgment
    └── rq3_label_summary.csv            # Table III: requirements per alignment label
```

### Main datasets (`RQ1_specification_evolution/csv_filtered/`)

| File | Content |
|------|---------|
| `kiro_pairs_bugfix_tasks_design.csv` | (repository, feature) pairs holding `bugfix.md`, `design.md` and `tasks.md` |
| `kiro_pairs_commits.csv` | Raw commits collected for each pair |
| `kiro_pairs_commits_clean.csv`, `kiro_pairs_clean.csv` | Commits and pairs after correction and flagging |
| `kiro_pairs_commits_by_feature.csv` | One row per (commit, feature), files split by feature |
| **`kiro_commits_feature_VF.csv`** | **Final RQ1 dataset**: 1,547 commit-feature records, 1,302 commits, 989 features, 468 repositories |
| `github_commit_details.jsonl` | Cache of the GitHub commit API responses, reduced to SHA, dates, parents and files (no names or emails); lets the offline steps run without API calls |
| `kiro_last_commit_per_feature.csv` | Latest commit of each feature, without the 37 features whose latest commit deletes or moves their specification files: 952 features, 449 repositories (input of RQ2 and RQ3) |

For privacy, author names are not shared: they are replaced by a boolean flag (`author_name_cjk`) used only for the language filter.

## Requirements

- Python ≥ 3.9
- Packages:

```bash
pip install pandas numpy matplotlib scikit-learn requests python-dotenv
# optional, for sentence embeddings in RQ3 (used in the paper)
pip install sentence-transformers torch
```

- **SpecMine data**: download the `kiro_files` table of SpecMine v1.0 and place it at `data/kiro_files.csv` (at the root of this repository).
- **GitHub token** (only to re-collect commits): copy `RQ1_specification_evolution/csv_filtered/.env.example` to `.env` in the same folder and set `GITHUB_TOKEN`.
- **OpenAI API key** (only for RQ3).

## Reproducing the results

All intermediate files are provided, so each RQ can be reproduced independently without re-collecting data.

### RQ1 — Specification evolution

To reproduce the statistics and the figure from the final dataset:

```bash
cd RQ1_specification_evolution
python make_rq1_statistics.py     # -> results/rq1_spec_files_commits.csv, results/rq1_files_per_commit.csv (Table II)
python make_timeline_figure.py    # -> results/fig_rq1_timeline.png (Figure 1)
```

To rebuild the dataset from SpecMine (steps 2 and the commit details call the GitHub REST API):

```bash
cd RQ1_specification_evolution
python select_bugfix_features.py      # Step 1: bug-fixing feature identification
python fetch_all_pairs_commits.py     # Step 2: commit collection (resumable)
python fix_pairs_commits.py           # Step 2: cleaning (umbrella folders, forks, bulk commits)
python split_commits_by_feature.py    # Steps 2-3: per-feature split, filters, file classification
python fetch_commit_details.py        # commit dates and file statuses (cached in github_commit_details.jsonl)
python last_commit_per_feature.py     # latest commit per feature
python drop_spec_deletions.py         # drops features whose latest commit deletes their spec files
                                      # (the provided kiro_last_commit_per_feature.csv is this filtered version)
```

The filters applied in `split_commits_by_feature.py` follow the paper: non-English commit messages and
feature names, fork duplicates, archived features (`archive/`, `_completed/`, `done-*`), archiving commits
(that only move specification folders), and commits for which GitHub returned no files are excluded.

### RQ2 — Explicit traceability

`1_Build_Profiles.py` downloads `bugfix.md`, `design.md` and `tasks.md` of a feature at a given commit,
extracts the numbered requirements and the `Validates: Requirements X.Y` / `_Requirements: X.Y_` references,
and classifies each requirement as traced to *both*, *design only*, *tasks only* or *neither*:

```bash
cd RQ2_explicit_traceability
python 1_Build_Profiles.py --repo <owner/name> --commit <sha> \
    --spec-dir .kiro/specs/<feature> --output profile.json
```

The provided results were obtained by running it on the latest commit of each feature
(`RQ1_specification_evolution/csv_filtered/kiro_last_commit_per_feature.csv`, 952 features; 914 with numbered requirements, 18,102 requirements):

- `Bugfix_traceability_results.json` — one traceability profile per requirement (see Listing 1 of the paper);
- `Bugfix_traceability_summary.csv` — per feature: number of requirements, traced to design, to tasks, to both, to neither.

### RQ3 — Semantic alignment

`2_Alignment.py` evaluates each bug-fix requirement through the six-step pipeline of the paper:

1. requirement extraction and segmentation of `design.md` / `tasks.md` into passages;
2. hybrid retrieval of design passages (word TF-IDF 1–2-grams, character TF-IDF 3–5-grams, `all-MiniLM-L6-v2` embeddings) fused with Reciprocal Rank Fusion (k = 60);
3. selection of 5 diverse passages with MMR (λ = 0.75) among the top-25;
4. retrieval of task passages using the requirement and the selected design passages;
5. classification by `gpt-4.1-mini` into `ALIGNED`, `PARTIALLY_ALIGNED`, `NOT_IMPLEMENTED_IN_TASKS`, `DESIGN_TASK_MISMATCH`, `INCOMPLETE_DESIGN` or `UNVERIFIABLE`, with evidence and explanation.

The script iterates over the 952 features of
`RQ1_specification_evolution/csv_filtered/kiro_last_commit_per_feature.csv` (`CSV_FILE`, top of the script).
Before running, set your OpenAI API key in the `Postdoc_API_KEY` environment variable
(or give `load_dotenv(...)` the path of a `.env` file that defines it).

```bash
cd RQ3_semantic_alignment
export Postdoc_API_KEY=<your OpenAI key>
python 2_Alignment.py                    # options: --top-k 5 --model gpt-4.1-mini --no-embeddings --limit N
```

Optional environment variables: `OPENAI_MODEL` (default `gpt-4.1-mini`), `OPENAI_BASE_URL` (default `https://api.openai.com/v1`).
Note that LLM outputs may vary slightly between runs.

`rq3_label_summary.csv` gives the number and share of requirements per label (Table III: 17,945 requirements,
913 features).

## License and data

The analysed specifications come from public GitHub repositories indexed by SpecMine; they remain under the
licenses of their respective repositories.
