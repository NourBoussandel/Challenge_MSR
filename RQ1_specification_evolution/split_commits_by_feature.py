"""One row per (commit, feature), with the commit's files split by feature.

Input : csv_filtered/kiro_pairs_commits_clean.csv  (fix_pairs_commits.py; umbrella folders split)
Output: csv_filtered/kiro_pairs_commits_by_feature.csv

A commit that modifies several bug-fixing features already appears once per
feature, but its files_touched is the whole commit. Here each row gets:
  feature_files_touched  files under the row's own feature folder
  shared_files_touched   files outside .kiro/specs/ (code, tests, build, ...):
                         they belong to the commit as a whole and cannot be
                         attributed to one feature when the commit touches several
  other_specs_files      files under the spec folders of OTHER features
                         (bug-fixing or not), left out of this feature
n_spec_folders_in_commit tells whether the shared files are unambiguous (= 1)
or shared between features (> 1).
Only commit records with status "ok" are kept; no other filter is applied.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
IN_CSV = ROOT / "csv_filtered" / "kiro_pairs_commits_clean.csv"
OUT_CSV = ROOT / "csv_filtered" / "kiro_pairs_commits_by_feature.csv"
OUT_COMPACT = ROOT / "csv_filtered" / "kiro_commits_feature_VF.csv"
SPECS_ROOT = ".kiro/specs/"
# Han ideographs, hiragana, katakana (full and half width)
CJK_NAME = r"[぀-ヿ㐀-䶿一-鿿豈-﫿ｦ-ﾟ]"

sys.path.insert(0, str(ROOT))
from classify_bugfix_nature import CATEGORIES, classify_file  # noqa: E402
from commit_language import feature_language, language_of  # noqa: E402
from fetch_commit_details import add_commit_details, load_file_lists  # noqa: E402
from fix_pairs_commits import KIRO_FILES_CSV, spec_folders, umbrella_folders  # noqa: E402


def split_files(s: object) -> list[str]:
    return [f for f in s.split("; ") if f] if isinstance(s, str) else []


SPEC_LETTERS = {"bugfix.md": "B", "tasks.md": "T", "design.md": "D"}


def spec_pattern(files: list[str]) -> str:
    """Which spec files of the feature a commit touches, e.g. "B+T+D" or "T+O".

    B = bugfix.md, T = tasks.md, D = design.md, O = any other file of the
    feature folder (.config.kiro, requirements.md, notes...). Always in the
    order B, T, D, O; "none" when the commit touches no file of the folder.
    """
    found = {SPEC_LETTERS.get(f.rsplit("/", 1)[-1].lower(), "O") for f in files}
    return "+".join(x for x in "BTDO" if x in found) or "none"


# "archive completed specs", "reorganize specs into Common/", "move specs to _completed"
ARCHIVING_MSG = re.compile(
    r"\barchiv\w*\b[^\n]{0,60}\b(specs?|specifications?|tasks|completed|done)\b"
    r"|\b(specs?|specifications?)\b[^\n]{0,60}\barchiv\w*"
    r"|\b(re)?organi[sz]\w*\b[^\n]{0,40}\bspecs?\b"
    r"|\b(move[sd]?|moving|relocat\w*)\b[^\n]{0,40}\bspecs?\b[^\n]{0,40}\b(to|into)\b",
    re.I)


# Parent folders where finished specs are stored: archive/, _archived/,
# _completed/, done-april26/, BUGS solved/...
ARCHIVE_FOLDER = re.compile(
    r"^_?(archive|archived|archives|completed|done([-_ ].*)?|bugs solved)$", re.I)


def in_archive_folder(feature: str) -> bool:
    """True when one of the folders above the feature is an archive folder."""
    return any(ARCHIVE_FOLDER.match(part) for part in feature.split("/")[:-1])


def is_archiving(feature: str, message: object, other_spec_files: list[str]) -> bool:
    """True for a commit that archives or reorganizes specs rather than fixing a bug.

    Either its message says so, or it moves the feature: a folder with the same
    name as the feature, at another place under .kiro/specs/, is touched too.
    """
    if isinstance(message, str) and ARCHIVING_MSG.search(message):
        return True
    name = feature.rsplit("/", 1)[-1]
    dirs = {f[len(SPECS_ROOT):].rsplit("/", 1)[0] for f in other_spec_files
            if f.startswith(SPECS_ROOT)}
    return any(d != feature and d.rsplit("/", 1)[-1] == name for d in dirs)


def main() -> None:
    df = pd.read_csv(IN_CSV)
    df = df[df["status"] == "ok"].copy()

    # Complete file lists from the GitHub cache (fetch_commit_details.py) replace
    # the collected ones, which stop at 300 files. Previous paths of renamed files
    # also count when locating spec folders, so that moving a spec is visible.
    full = load_file_lists()
    umbrellas = umbrella_folders(pd.read_csv(KIRO_FILES_CSV, usecols=["repo_name", "file_path"]))
    lists, from_api, moved_out, n_folders = [], [], [], []
    for repo, sha, fdir, files, nf in zip(df["repo_name"], df["commit_sha"], df["feature_dir"],
                                          df["files_touched"], df["n_spec_folders_in_commit"]):
        if (repo, sha) in full:
            names, prev = full[(repo, sha)]
            in_dir = any(f.startswith(fdir + "/") for f in names)
            moved_out.append(not in_dir and any(p.startswith(fdir + "/") for p in prev))
            n_folders.append(len(spec_folders(repo, names + prev, umbrellas)))
            from_api.append(True)
        else:
            names = split_files(files)
            moved_out.append(False)
            n_folders.append(nf)
            from_api.append(False)
        lists.append(names)
    df["files_from_api"] = from_api
    df["spec_moved_out"] = moved_out  # the commit moves the feature's spec away
    df["n_spec_folders_in_commit"] = n_folders
    df["n_files"] = [len(n) for n in lists]
    df["no_files_returned"] = df["files_from_api"] & (df["n_files"] == 0)
    df["is_bulk"] = df["n_files"] >= 100
    df["is_truncated"] = ~df["files_from_api"] & (df["n_files"] >= 300)

    own, shared, other = [], [], []
    for feature_dir, files in zip(df["feature_dir"], lists):
        o, s, x = [], [], []
        for f in files:
            if f.startswith(feature_dir + "/"):
                o.append(f)
            elif f.startswith(SPECS_ROOT):
                x.append(f)
            else:
                s.append(f)
        own.append(o), shared.append(s), other.append(x)

    df["feature_files_touched"] = ["; ".join(o) for o in own]
    df["n_feature_files"] = [len(o) for o in own]
    df["shared_files_touched"] = ["; ".join(s) for s in shared]
    df["n_shared_files"] = [len(s) for s in shared]
    df["other_specs_files"] = ["; ".join(x) for x in other]
    df["n_other_specs_files"] = [len(x) for x in other]
    df = df.rename(columns={"n_files": "n_commit_files"})
    df["message_language"] = df["message"].map(language_of)

    cols = [
        "repo_name", "feature", "feature_dir", "html_url", "git_url", "commit_sha",
        "authored_at", "author_name_cjk", "message", "message_language",
        "n_commit_files", "n_spec_folders_in_commit",
        "feature_files_touched", "n_feature_files",
        "shared_files_touched", "n_shared_files",
        "other_specs_files", "n_other_specs_files",
        "is_bulk", "is_truncated", "is_fork_duplicate", "is_merge",
        "files_from_api", "no_files_returned", "spec_moved_out",
    ]
    df[cols].to_csv(OUT_CSV, index=False)

    # Compact view, one row per (commit, feature):
    #   spec_files_touched   files under the row's feature folder (specific to the feature)
    #   other_files_touched  files outside .kiro/specs/ (identical on every row of a
    #                        commit that touches several features)
    # Spec files of other features appear on those features' rows only.
    # Class counts break down other_files_touched only: n_prod, n_test, n_build,
    # n_config and n_docs files, and n_other_files for everything else (assets,
    # generated files, Markdown under .kiro/ outside the specs such as steering).
    # They add up to n_other_files_touched.
    # Only commits whose message is in English are kept (commit_language.py),
    per_class = [pd.Series([classify_file(f) for f in s], dtype=object).value_counts()
                 for s in shared]
    main_classes = ["prod", "test", "build", "config", "docs"]
    for cat in main_classes:
        df[f"n_{cat}_files"] = [int(vc.get(cat, 0)) for vc in per_class]
    df["n_other_files"] = [int(sum(v for k, v in vc.items() if k not in main_classes))
                           for vc in per_class]
    df["spec_files_pattern"] = [spec_pattern(o) for o in own]
    df["is_archiving_commit"] = [is_archiving(f, m, x) for f, m, x in
                                 zip(df["feature"], df["message"], other)]
    df["is_archiving_commit"] |= df["spec_moved_out"]
    compact = df.rename(columns={
        "feature_files_touched": "spec_files_touched",
        "n_feature_files": "n_spec_files_touched",
        "shared_files_touched": "other_files_touched",
        "n_shared_files": "n_other_files_touched",
        "n_spec_folders_in_commit": "n_features_touched"})
    compact_cols = [
        "repo_name", "feature", "feature_dir", "html_url", "git_url", "commit_sha",
        "message", "n_features_touched",
        "spec_files_touched", "n_spec_files_touched", "spec_files_pattern",
        "other_files_touched", "n_other_files_touched",
    ] + [f"n_{cat}_files" for cat in main_classes] + ["n_other_files"]
    # ... whose author name is not written in Chinese or Japanese characters,
    # and whose feature name is in English
    en_msg = compact["message_language"] == "en"
    # replication package: author names are replaced by author_name_cjk (True when the
    # name contains Chinese/Japanese characters), so no personal data is shared
    cjk_author = (compact["author_name_cjk"].astype(bool) if "author_name_cjk" in compact
                  else compact["author_name"].fillna("").str.contains(CJK_NAME))
    en_feature = compact["feature"].map(feature_language) == "en"
    # ... and that are not copies of a commit from the repository it was forked or
    # copied from (same SHA in an older repository; fix_pairs_commits.py, step 4)
    kept = en_msg & ~cjk_author & en_feature
    # ... that do not archive or reorganize specs (is_archiving_commit), and whose
    # feature is not stored in an archive folder (archive/, _completed/, done-*/...)
    archived = compact["feature"].map(in_archive_folder)
    # ... and for which GitHub returned the files (no_files_returned: diff too large)
    base = kept & ~compact["is_fork_duplicate"]
    english = compact[base & ~compact["is_archiving_commit"] & ~archived
                      & ~compact["no_files_returned"]]
    print(f"rows dropped as commits without files returned by GitHub: "
          f"{int((base & ~compact['is_archiving_commit'] & ~archived & compact['no_files_returned']).sum())}")
    print(f"rows dropped as archiving commits: "
          f"{int((base & compact['is_archiving_commit']).sum())} | "
          f"as features in an archive folder: "
          f"{int((base & ~compact['is_archiving_commit'] & archived).sum())}")
    print(f"rows dropped (English message) for a Chinese/Japanese author name: "
          f"{int((en_msg & cjk_author).sum())} | for a non-English feature name: "
          f"{int((en_msg & ~cjk_author & ~en_feature).sum())} "
          f"{sorted(compact.loc[en_msg & ~cjk_author & ~en_feature, 'feature'].unique())}")
    print(f"rows dropped as fork duplicates: {int((kept & compact['is_fork_duplicate']).sum())} "
          f"{sorted(compact.loc[kept & compact['is_fork_duplicate'], 'repo_name'].unique())}")
    # commit date and committer from the cache of fetch_commit_details.py
    out = add_commit_details(english[compact_cols],
                             columns=["committed_at"])
    out = out.sort_values(["repo_name", "feature", "committed_at"])
    out.to_csv(OUT_COMPACT, index=False)
    lang = df.drop_duplicates(["repo_name", "commit_sha"])["message_language"]
    print(f"commit messages: {len(lang):,} | English: {(lang == 'en').sum():,} | "
          f"other: {(lang != 'en').sum():,} {lang[lang != 'en'].value_counts().to_dict()}")
    print(f"{OUT_COMPACT.name}: {len(english):,} rows | "
          f"{english['commit_sha'].nunique():,} commits | "
          f"{english.groupby(['repo_name', 'feature']).ngroups:,} pairs | "
          f"{english['repo_name'].nunique():,} repos")

    multi = df["n_spec_folders_in_commit"] > 1
    print(f"rows (commit x feature): {len(df):,} | distinct SHAs: {df['commit_sha'].nunique():,} | "
          f"pairs: {df.groupby(['repo_name', 'feature']).ngroups:,}")
    print(f"rows whose commit touches one spec folder: {(~multi).sum():,} | several: {multi.sum():,}")
    total = df["n_feature_files"] + df["n_shared_files"] + df["n_other_specs_files"]
    print(f"own + shared + other specs == n_commit_files on every row: {(total == df['n_commit_files']).all()}")
    print(f"Written: {OUT_CSV.name}, {OUT_COMPACT.name}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
