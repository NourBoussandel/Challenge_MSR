"""Step 1 (RQ1): select the bug-fixing features of the SpecMine Kiro census.

Input : ../data/kiro_files.csv   (SpecMine v1.0, table kiro_files)
Output: csv_filtered/kiro_pairs_bugfix_tasks_design.csv
        one row per (repo_name, feature) whose folder holds bugfix.md, design.md
        and tasks.md.

Also prints the census figures used in the paper: number of files and
repositories, files per kind, and number of (repository, feature) pairs.

    python select_bugfix_features.py
"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
KIRO_FILES_CSV = ROOT.parent / "data" / "kiro_files.csv"
OUT_CSV = ROOT / "csv_filtered" / "kiro_pairs_bugfix_tasks_design.csv"
REQUIRED_FILES = ("bugfix.md", "design.md", "tasks.md")
KEYS = ["repo_name", "feature"]


def main() -> None:
    kiro = pd.read_csv(KIRO_FILES_CSV)
    print(f"Kiro census: {len(kiro):,} spec files | {kiro['repo_name'].nunique():,} repositories")
    kinds = kiro["kind"].value_counts()
    for kind, n in kinds.items():
        print(f"  {kind:<14} {n:>7,} ({100 * n / len(kiro):.2f}%)")
    print(f"(repository, feature) pairs: {len(kiro[KEYS].drop_duplicates()):,}")

    req = kiro[kiro["file_name"].isin(REQUIRED_FILES)]
    present = req.groupby(KEYS)["file_name"].nunique()
    keep = present[present == len(REQUIRED_FILES)].index
    bugfix = req[req["file_name"] == "bugfix.md"].set_index(KEYS).loc[keep].reset_index()

    out = pd.DataFrame({
        "repo_name": bugfix["repo_name"],
        "feature": bugfix["feature"],
        "github_url": "https://github.com/" + bugfix["repo_name"],
        # folder URL at the snapshot commit: .../blob/<sha>/<dir>/bugfix.md -> .../tree/<sha>/<dir>
        "html_url": bugfix["html_url"].str.replace("/blob/", "/tree/", n=1)
                                      .str.replace(r"/bugfix\.md$", "", regex=True),
        "git_url": bugfix["git_url"],
    }).drop_duplicates(KEYS).sort_values(KEYS)
    out.to_csv(OUT_CSV, index=False)
    print(f"{OUT_CSV.name}: {len(out):,} features with bugfix.md + design.md + tasks.md | "
          f"{out['repo_name'].nunique():,} repositories")


if __name__ == "__main__":
    main()
