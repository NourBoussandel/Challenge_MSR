"""RQ1 statistics: specification files modified per commit, and Table II.

Input : csv_filtered/kiro_commits_feature_VF.csv   (split_commits_by_feature.py)
Output: results/rq1_spec_files_commits.csv  commits and features modifying each spec file
        results/rq1_files_per_commit.csv    Table II: files of each class modified per commit
        results/rq1_files_per_commit.tex

One row of the input is one (commit, feature) pair. Per commit:
  FeaturesTouched  number of spec folders the commit touches
  SpecFiles        files modified inside those spec folders (sum over the commit's features)
  <Class>Files     non-specification files of each class (identical on every row of a commit)

    python make_rq1_statistics.py
"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
IN_CSV = ROOT / "csv_filtered" / "kiro_commits_feature_VF.csv"
OUT_DIR = ROOT / "results"
COMMIT = ["repo_name", "commit_sha"]
FEATURE = ["repo_name", "feature_dir"]
SPEC_FILES = {"tasks.md": "T", "design.md": "D", "bugfix.md": "B"}
CLASSES = {"ProdFiles": "n_prod_files", "TestFiles": "n_test_files",
           "BuildFiles": "n_build_files", "ConfigFiles": "n_config_files",
           "DocsFiles": "n_docs_files", "OtherFiles": "n_other_files"}


def main() -> None:
    df = pd.read_csv(IN_CSV, low_memory=False)
    n_commits = len(df[COMMIT].drop_duplicates())
    n_features = len(df[FEATURE].drop_duplicates())
    print(f"{IN_CSV.name}: {len(df):,} commit-feature rows | {n_commits:,} commits | "
          f"{n_features:,} features | {df['repo_name'].nunique():,} repositories | "
          f"{df['committed_at'].min()} -> {df['committed_at'].max()}")

    # commits and features modifying each specification file
    letters = df["spec_files_pattern"].fillna("").str.split("+")
    rows = []
    for name, letter in SPEC_FILES.items():
        sub = df[letters.map(lambda x, l=letter: l in x)]
        c = len(sub[COMMIT].drop_duplicates())
        f = len(sub[FEATURE].drop_duplicates())
        rows.append({"file": name, "commits": c, "commits_pct": round(100 * c / n_commits, 1),
                     "features": f, "features_of": n_features})
    spec = pd.DataFrame(rows)
    spec.to_csv(OUT_DIR / "rq1_spec_files_commits.csv", index=False)
    print(spec.to_string(index=False))

    # Table II: files modified per commit
    g = df.groupby(COMMIT)
    per_commit = pd.DataFrame({"FeaturesTouched": g["n_features_touched"].first(),
                               "SpecFiles": g["n_spec_files_touched"].sum()})
    for label, col in CLASSES.items():
        per_commit[label] = g[col].first()
    stats = pd.DataFrame({
        "Min": per_commit.min(), "Q1": per_commit.quantile(0.25), "Median": per_commit.median(),
        "Mean": per_commit.mean().round(2), "Q3": per_commit.quantile(0.75), "Max": per_commit.max(),
    })
    stats.index.name = "Metric"
    stats.to_csv(OUT_DIR / "rq1_files_per_commit.csv")
    print(stats.to_string())

    fmt = lambda v: f"{v:,.2f}" if v != int(v) else f"{int(v):,}"
    lines = [r"\begin{tabular}{lrrrrrr}", r"\hline",
             r"Metric & Min & Q1 & Median & Mean & Q3 & Max \\", r"\hline"]
    lines += [f"{m} & " + " & ".join(fmt(v) for v in r) + r" \\" for m, r in stats.iterrows()]
    lines += [r"\hline", r"\end{tabular}"]
    (OUT_DIR / "rq1_files_per_commit.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
