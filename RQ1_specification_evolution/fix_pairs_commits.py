"""Fix the attribution of commits to (repo, feature) pairs, offline.

Input : csv_filtered/kiro_pairs_commits.csv   (fetch_all_pairs_commits.py)
        ../data/kiro_files.csv
Output: csv_filtered/kiro_pairs_commits_clean.csv  one row per commit x corrected pair, with flags
        csv_filtered/kiro_pairs_clean.csv          one row per corrected pair

Nothing is deleted: problems are corrected (step 1) or flagged (steps 2-5),
so that each analysis picks its own filter and each exclusion can be counted.

1. Umbrella folders. SpecMine takes the first folder under .kiro/specs/ as the
   feature. Some repos nest specs one level deeper (.kiro/specs/Common/<x>/),
   so the "feature" is a container. For those pairs the feature becomes the
   folder that directly holds the spec files, the bugfix + design + tasks
   filter is applied again at that level (file names compared case-insensitively),
   and each commit is re-attributed to the sub-features it touches, using
   files_touched. No GitHub call is needed: the commits of the parent folder
   include those of all its sub-folders.
2. n_features_in_commit: how many corrected features of the same repo a
   commit is attributed to. Code changed by a commit shared by several
   features cannot be assigned to one of them.
3. is_bulk (>= 100 files) and is_truncated (>= 300 files: GitHub's commit
   endpoint returns at most 300 files, so the list is incomplete).
4. is_fork_duplicate: the same SHA appears in several repositories. The copy
   in the repository with the smallest GitHub id (created first) is kept as
   the original; the others are flagged.
5. touches_feature_dir (the file list contains a file under feature_dir) and
   is_merge (merge commit message).
6. n_spec_folders_in_commit: how many spec folders, of ANY kind (bug-fix or
   not), the commit touches, read from the paths in files_touched. Step 2 only
   sees the bug-fix pairs that were queried; this one also sees regular
   (requirements-based) features. A folder is the first level under
   .kiro/specs/, or, inside an umbrella folder, the folder holding the file.
   is_single_feature is true when that count is 1 and the folder is the row's
   own feature. The single-feature commits that are also not bulk, not fork
   duplicates and not merges are written to a separate file: in them,
   files_touched belongs to one feature only.
"""

from __future__ import annotations

import posixpath
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from classify_bugfix_nature import CATEGORIES, classify_file  # noqa: E402

ROOT = Path(__file__).resolve().parent
COMMITS_CSV = ROOT / "csv_filtered" / "kiro_pairs_commits.csv"
KIRO_FILES_CSV = ROOT.parent / "data" / "kiro_files.csv"
OUT_COMMITS = ROOT / "csv_filtered" / "kiro_pairs_commits_clean.csv"
OUT_PAIRS = ROOT / "csv_filtered" / "kiro_pairs_clean.csv"
OUT_SINGLE = ROOT / "csv_filtered" / "kiro_pairs_commits_single_feature.csv"

SPECS_ROOT = ".kiro/specs/"
REQUIRED = {"bugfix.md", "design.md", "tasks.md"}
BULK_THRESHOLD = 100
TRUNCATION_LIMIT = 300


def split_files(s: object) -> list[str]:
    return [f for f in str(s).split("; ") if f] if isinstance(s, str) else []


def find_umbrellas(kiro: pd.DataFrame, pairs: pd.DataFrame) -> pd.DataFrame:
    """Sub-features of umbrella pairs that hold all three spec files.

    Returns one row per (repo_name, umbrella feature, sub-feature dir).
    """
    k = kiro.merge(pairs, on=["repo_name", "feature"])
    k["depth"] = k["file_path"].str.count("/")
    umbrella_keys = k.loc[k["depth"] > 3, ["repo_name", "feature"]].drop_duplicates()
    k = k.merge(umbrella_keys, on=["repo_name", "feature"])
    k["spec_dir"] = k["file_path"].map(posixpath.dirname)
    k["fname"] = k["file_path"].map(posixpath.basename).str.lower()
    have = k.groupby(["repo_name", "feature", "spec_dir"])["fname"].agg(set)
    keep = have[have.map(REQUIRED.issubset)].reset_index()[["repo_name", "feature", "spec_dir"]]
    keep["new_feature"] = keep["spec_dir"].str.removeprefix(SPECS_ROOT)
    return keep, umbrella_keys


def umbrella_folders(kiro: pd.DataFrame) -> set[tuple[str, str]]:
    """(repo, first-level folder) pairs that nest spec folders one level deeper."""
    deep = kiro[kiro["file_path"].str.count("/") > 3]
    return set(zip(deep["repo_name"], deep["file_path"].str.split("/").str[2]))


def spec_folders(repo: str, files: list[str], umbrellas: set[tuple[str, str]]) -> set[str]:
    """Spec folders (relative to .kiro/specs/) that a commit's files fall in."""
    out = set()
    for f in files:
        if not f.startswith(SPECS_ROOT):
            continue
        parts = f[len(SPECS_ROOT):].split("/")
        if len(parts) < 2:
            continue  # a file directly in .kiro/specs/
        if (repo, parts[0]) in umbrellas and len(parts) >= 3:
            out.add("/".join(parts[:-1]))
        else:
            out.add(parts[0])
    return out


def main() -> None:
    commits = pd.read_csv(COMMITS_CSV)
    pairs = commits[["repo_name", "feature"]].drop_duplicates()
    kiro = pd.read_csv(KIRO_FILES_CSV, usecols=["repo_name", "feature", "file_path", "git_url"])
    # git_url of each bugfix.md, so that a nested feature points to its own spec
    # (as the pairs file does for regular features)
    bugfix_blob = {(r, p.rsplit("/", 1)[0]): g for r, p, g in
                   zip(kiro["repo_name"], kiro["file_path"], kiro["git_url"])
                   if p.lower().endswith("/bugfix.md")}

    commits["repo_id"] = commits["git_url"].str.extract(r"/repositories/(\d+)/")[0].astype("Int64")
    commits["original_feature"] = commits["feature"]
    commits["is_umbrella_subfeature"] = False

    # ---------------------------------------------------------------- step 1
    subfeatures, umbrella_keys = find_umbrellas(kiro, pairs)
    is_umb = commits.set_index(["repo_name", "feature"]).index.isin(
        umbrella_keys.set_index(["repo_name", "feature"]).index)
    regular = commits[~is_umb]
    umbrella = commits[is_umb]

    rows, unattributed = [], 0
    for _, c in umbrella.iterrows():
        subs = subfeatures[(subfeatures["repo_name"] == c["repo_name"])
                           & (subfeatures["feature"] == c["feature"])]
        files = split_files(c["files_touched"])
        hit = [s for s in subs.itertuples()
               if any(f.startswith(s.spec_dir + "/") for f in files)]
        if c["status"] != "ok" or not hit:
            unattributed += c["status"] == "ok"
            continue
        for s in hit:
            r = c.copy()
            r["feature"], r["feature_dir"] = s.new_feature, s.spec_dir
            r["html_url"] = c["html_url"].split("/" + SPECS_ROOT)[0] + "/" + s.spec_dir
            r["git_url"] = bugfix_blob.get((c["repo_name"], s.spec_dir), c["git_url"])
            r["is_umbrella_subfeature"] = True
            rows.append(r)
    fixed = pd.concat([regular, pd.DataFrame(rows)], ignore_index=True)

    # recount spec files per row against the (possibly corrected) feature_dir
    fixed["n_spec_files"] = [
        sum(f.startswith(d + "/") for f in split_files(ft))
        for d, ft in zip(fixed["feature_dir"], fixed["files_touched"])]

    ok = fixed["status"] == "ok"

    # ---------------------------------------------------------------- step 2
    fixed["n_features_in_commit"] = (
        fixed[ok].groupby(["repo_name", "commit_sha"])["feature"].transform("nunique"))
    fixed["n_features_in_commit"] = fixed["n_features_in_commit"].astype("Int64")

    # ---------------------------------------------------------------- step 3
    fixed["is_bulk"] = ok & (fixed["n_files"] >= BULK_THRESHOLD)
    fixed["is_truncated"] = ok & (fixed["n_files"] >= TRUNCATION_LIMIT)

    # ---------------------------------------------------------------- step 4
    origin = fixed[ok].groupby("commit_sha")["repo_id"].min()
    n_repos = fixed[ok].groupby("commit_sha")["repo_name"].nunique()
    shared = fixed["commit_sha"].map(n_repos).fillna(1) > 1
    fixed["is_fork_duplicate"] = ok & shared & (fixed["repo_id"] != fixed["commit_sha"].map(origin))

    # ---------------------------------------------------------------- step 5
    fixed["touches_feature_dir"] = ok & (fixed["n_spec_files"] > 0)
    fixed["is_merge"] = ok & fixed["message"].fillna("").str.match(
        r"(?i)merge (pull request|branch|remote|tag)")

    # ---------------------------------------------------------------- step 6
    umbrellas = umbrella_folders(kiro)
    folders = [spec_folders(r, split_files(ft), umbrellas) if st == "ok" else set()
               for r, ft, st in zip(fixed["repo_name"], fixed["files_touched"], fixed["status"])]
    fixed["n_spec_folders_in_commit"] = [len(f) for f in folders]
    fixed["is_single_feature"] = [st == "ok" and fs == {feat}
                                  for st, fs, feat in zip(fixed["status"], folders, fixed["feature"])]

    fixed = fixed.sort_values(["repo_name", "feature", "authored_at"], na_position="last")
    fixed = fixed.reset_index(drop=True)
    fixed.to_csv(OUT_COMMITS, index=False)
    ok = fixed["status"] == "ok"

    # ---------------------------------------------------------------- pairs
    okf = fixed[ok]
    pair_tbl = okf.groupby(["repo_name", "feature"]).agg(
        original_feature=("original_feature", "first"),
        is_umbrella_subfeature=("is_umbrella_subfeature", "first"),
        n_commits=("commit_sha", "nunique"),
        n_commits_clean=("commit_sha", lambda s: s[
            ~okf.loc[s.index, "is_bulk"] & ~okf.loc[s.index, "is_fork_duplicate"]
            & ~okf.loc[s.index, "is_merge"]].nunique()),
        n_commits_single_feature=("commit_sha", lambda s: s[
            (okf.loc[s.index, "n_features_in_commit"] == 1) & ~okf.loc[s.index, "is_bulk"]
            & ~okf.loc[s.index, "is_fork_duplicate"] & ~okf.loc[s.index, "is_merge"]].nunique()),
    ).reset_index()
    no_commit = fixed.loc[~ok, ["repo_name", "feature"]].assign(
        original_feature=lambda d: d["feature"], is_umbrella_subfeature=False,
        n_commits=0, n_commits_clean=0, n_commits_single_feature=0)
    pair_tbl = pd.concat([pair_tbl, no_commit], ignore_index=True)
    pair_tbl.to_csv(OUT_PAIRS, index=False)

    # ---------------------------------------------------------------- report
    n_sub_total = len(subfeatures)
    n_sub_with = pair_tbl["is_umbrella_subfeature"].sum()
    print("Step 1 - umbrella folders")
    print(f"  umbrella pairs: {len(umbrella_keys)} in {umbrella_keys['repo_name'].nunique()} repos, "
          f"{int(umbrella['status'].eq('ok').sum())} commit records")
    print(f"  sub-features holding bugfix + design + tasks: {n_sub_total} "
          f"({n_sub_with} with commits)")
    print(f"  umbrella commits touching none of those sub-features (dropped): {unattributed}")
    print(f"  re-attributed commit records: {len(rows)}\n")

    print("Steps 2-5 - flags on commit records (status ok)")
    flags = ["is_bulk", "is_truncated", "is_fork_duplicate", "is_merge"]
    for f in flags:
        print(f"  {f:<22} {int(okf[f].sum()):>5}")
    print(f"  {'shared by >1 feature':<22} {int((okf['n_features_in_commit'] > 1).sum()):>5}"
          f"  (distinct SHAs: {okf.loc[okf['n_features_in_commit'] > 1, 'commit_sha'].nunique()})")
    print(f"  {'not touching feature_dir':<22} {int((~okf['touches_feature_dir']).sum()):>5}"
          f"  (of which truncated: {int((~okf['touches_feature_dir'] & okf['is_truncated']).sum())})\n")

    print("Totals")
    before = commits[commits["status"] == "ok"]
    print(f"  {'':<34}{'before':>8}{'after':>8}")
    for label, b, a in [
        ("commit records", len(before), len(okf)),
        ("distinct SHAs", before["commit_sha"].nunique(), okf["commit_sha"].nunique()),
        ("pairs with commits", before.groupby(["repo_name", "feature"]).ngroups,
         okf.groupby(["repo_name", "feature"]).ngroups),
        ("repos with commits", before["repo_name"].nunique(), okf["repo_name"].nunique()),
    ]:
        print(f"  {label:<34}{b:>8,}{a:>8,}")
    clean = okf[~okf["is_bulk"] & ~okf["is_fork_duplicate"] & ~okf["is_merge"]]
    single = clean[clean["n_features_in_commit"] == 1]
    print(f"\n  clean records (no bulk / fork dup / merge): {len(clean):,} "
          f"-> {clean.groupby(['repo_name', 'feature']).ngroups:,} pairs")
    print(f"  ... and single-feature commits only:     {len(single):,} "
          f"-> {single.groupby(['repo_name', 'feature']).ngroups:,} pairs")
    print(f"\n  single spec folder (step 6): {int(okf['is_single_feature'].sum()):,} records "
          f"(step 2 alone said {int((okf['n_features_in_commit'] == 1).sum()):,})")

    final = clean[clean["is_single_feature"]].copy()
    # files touched by the commit in each class (same rules as classify_bugfix_nature.py)
    per_class = [pd.Series([classify_file(f) for f in split_files(ft)], dtype=object).value_counts()
                 for ft in final["files_touched"]]
    for cat in CATEGORIES:
        final[f"n_{cat}_files"] = [int(vc.get(cat, 0)) for vc in per_class]
    final["specs_files_touched"] = [
        "; ".join(f for f in split_files(ft) if classify_file(f) == "specs")
        for ft in final["files_touched"]]
    single_cols = [
        "repo_name", "feature", "feature_dir", "html_url", "git_url", "commit_sha",
        "authored_at", "author_name_cjk", "message", "files_touched",
        "n_files", "status", "repo_id", "n_features_in_commit",
    ] + [f"n_{cat}_files" for cat in CATEGORIES] + ["specs_files_touched"]
    final[single_cols].to_csv(OUT_SINGLE, index=False)
    print(f"\nSingle-feature dataset ({OUT_SINGLE.name}): clean AND single spec folder")
    print(f"  commit records {len(final):,} | distinct SHAs {final['commit_sha'].nunique():,} | "
          f"pairs {final.groupby(['repo_name', 'feature']).ngroups:,} | "
          f"repos {final['repo_name'].nunique():,}")
    print(f"\nWritten: {OUT_COMMITS.name}, {OUT_PAIRS.name}, {OUT_SINGLE.name}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
