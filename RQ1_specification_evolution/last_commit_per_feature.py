"""Input of RQ2 and RQ3: the latest commit of each bug-fixing feature.

Input : csv_filtered/kiro_commits_feature_VF.csv   (split_commits_by_feature.py)
        csv_filtered/github_commit_details.jsonl   (fetch_commit_details.py)
Output: csv_filtered/kiro_last_commit_per_feature.csv
        one row per feature (repo_name, feature_dir, commit_sha): 952 features,
        449 repositories

The latest commit is the one with the latest committed_at. When two commits
share that date (rebased history), a commit made on top of the other (parent
link) comes last; otherwise the latest author date decides.
Features whose latest commit deletes or moves bugfix.md, design.md or tasks.md
are dropped (37 features), as their files no longer exist at that commit.
Everything comes from the cache of fetch_commit_details.py: no API call is made.

    python last_commit_per_feature.py
"""
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from fetch_commit_details import load_cache  # noqa: E402

IN_CSV = ROOT / "csv_filtered" / "kiro_commits_feature_VF.csv"
OUT_CSV = ROOT / "csv_filtered" / "kiro_last_commit_per_feature.csv"
KEYS = ["repo_name", "feature_dir"]
SPEC = ("bugfix.md", "design.md", "tasks.md")


def main() -> None:
    df = pd.read_csv(IN_CSV)
    cache = load_cache()
    data = {k: v["data"] for k, v in cache.items() if v.get("status") == 200}
    df["committed"] = pd.to_datetime(df["committed_at"], utc=True)
    df["authored"] = pd.to_datetime(
        [data[(r, s)]["commit"]["author"]["date"] for r, s in zip(df["repo_name"], df["commit_sha"])],
        utc=True)
    parents = {(r, s): {p["sha"] for p in data[(r, s)]["parents"]}
               for r, s in zip(df["repo_name"], df["commit_sha"])}

    rows, ties = [], 0
    for _, g in df.groupby(KEYS, sort=True):
        top = g[g["committed"] == g["committed"].max()]
        if len(top) > 1:
            ties += 1
            shas = set(top["commit_sha"])
            # a commit that is the parent of another tied commit is not the last one
            top = top[[not any(s in parents[(r, o)] for o in shas)
                       for r, s in zip(top["repo_name"], top["commit_sha"])]]
            top = top.sort_values("authored")
        rows.append(top.iloc[-1])
    last = pd.DataFrame(rows)[KEYS + ["commit_sha"]]

    # drop the features whose latest commit deletes their spec files
    deletes = [any(f["status"] == "removed" and f["filename"] in {f"{d}/{s}" for s in SPEC}
                   for f in data[(r, c)]["files"])
               for r, d, c in zip(last["repo_name"], last["feature_dir"], last["commit_sha"])]
    out = last[[not x for x in deletes]]
    out.to_csv(OUT_CSV, index=False)
    print(f"latest commit of {len(last):,} features (tied commit dates: {ties}) | "
          f"spec files deleted at that commit: {sum(deletes)}")
    print(f"{OUT_CSV.name}: {len(out):,} features | {out['commit_sha'].nunique():,} commits | "
          f"{out['repo_name'].nunique():,} repositories")


if __name__ == "__main__":
    main()
