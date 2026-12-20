"""Drop from kiro_last_commit_per_feature.csv the pairs whose last commit deletes
bugfix.md, design.md or tasks.md (the files are then absent at that commit).
File statuses come from the GitHub cache of fetch_commit_details.py."""
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from fetch_commit_details import load_cache  # noqa: E402

IN_CSV = ROOT / "csv_filtered" / "kiro_last_commit_per_feature.csv"
OUT_CSV = ROOT / "csv_filtered" / "kiro_last_commit_per_feature_D.csv"
SPEC = ("bugfix.md", "design.md", "tasks.md")


def main() -> None:
    df = pd.read_csv(IN_CSV)
    cache = load_cache()
    deletes = [any(f["status"] == "removed" and f["filename"] in {f"{d}/{s}" for s in SPEC}
                   for f in cache[(r, c)]["data"]["files"])
               for r, d, c in zip(df["repo_name"], df["feature_dir"], df["commit_sha"])]
    out = df[[not x for x in deletes]]
    out.to_csv(OUT_CSV, index=False)
    print(f"{OUT_CSV.name}: {len(out):,} rows (dropped {sum(deletes)}) | "
          f"{out['commit_sha'].nunique():,} commits | {out['repo_name'].nunique():,} repos")


if __name__ == "__main__":
    main()
