"""Last commit of each (repo, feature) pair of kiro_commits_feature_VF.csv.

The last commit is the one with the latest committed_at. When two commits share
that date (rebased history), a commit made on top of the other (parent link)
comes last; otherwise the latest author date decides. Both come from the GitHub
cache of fetch_commit_details.py, so no API call is made.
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
    out = pd.DataFrame(rows)[KEYS + ["commit_sha"]]
    out.to_csv(OUT_CSV, index=False)
    print(f"{OUT_CSV.name}: {len(out):,} pairs | {out['commit_sha'].nunique():,} distinct commits | "
          f"{out['repo_name'].nunique():,} repos | pairs with tied commit dates: {ties}")


if __name__ == "__main__":
    main()
