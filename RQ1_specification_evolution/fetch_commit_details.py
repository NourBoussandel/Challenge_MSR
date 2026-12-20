"""Fetch the full GitHub record of every commit in kiro_commits_feature_VF.csv.

For each distinct (repository, commit SHA) of the CSV, calls
    GET https://api.github.com/repos/{repo}/commits/{sha}
and stores the complete JSON response, unchanged, as one line of
csv_filtered/github_commit_details.jsonl:
    {"repo_name": ..., "commit_sha": ..., "fetched_at": ..., "status": 200, "data": {...}}
"data" is everything GitHub returns: author and committer (name, email, date,
login), message, parents, verification, stats (additions/deletions) and the
files with their status (added/modified/removed/renamed), changes and patch.
Commits with more than 300 files are fetched page by page, so "files" is complete.

Already fetched commits are skipped, so the script can be stopped and run
again at any time, and nothing is ever requested twice.

Afterwards, the commit dates are added to the CSV (see add_commit_details):
committed_at, committer_name, committer_email, n_parents.

Usage (from the kiroDataAnalysis folder):
    python fetch_commit_details.py            # fetch what is missing, then update the CSV
    python fetch_commit_details.py --limit 5  # try on 5 commits first
    python fetch_commit_details.py --no-fetch # only update the CSV from the cache
The GitHub token is read from csv_filtered/.env (GITHUB_TOKEN or GH_TOKEN), as
fetch_all_pairs_commits.py does; without it the limit is 60 requests per hour.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from fetch_all_pairs_commits import auth_headers, get_token, parse_next_link  # noqa: E402

CSV_PATH = ROOT / "csv_filtered" / "kiro_commits_feature_VF.csv"
CACHE_PATH = ROOT / "csv_filtered" / "github_commit_details.jsonl"
DETAIL_COLUMNS = ["committed_at", "committer_name", "committer_email", "n_parents"]


# --------------------------------------------------------------------------- cache

def load_cache() -> dict[tuple[str, str], dict]:
    """(repo_name, commit_sha) -> cached record. Reads the JSONL file if present."""
    cache = {}
    if CACHE_PATH.exists():
        with CACHE_PATH.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    rec = json.loads(line)
                    cache[(rec["repo_name"], rec["commit_sha"])] = rec
    return cache


def load_file_lists() -> dict[tuple[str, str], tuple[list[str], list[str]]]:
    """(repo_name, commit_sha) -> (paths of the modified files, previous paths of the
    renamed ones), for the commits GitHub returned. Lighter than load_cache: the
    patches and other fields are not kept in memory."""
    lists = {}
    if CACHE_PATH.exists():
        with CACHE_PATH.open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                rec = json.loads(line)
                if rec["status"] != 200:
                    continue
                files = rec["data"].get("files") or []
                lists[(rec["repo_name"], rec["commit_sha"])] = (
                    [f["filename"] for f in files],
                    [f["previous_filename"] for f in files if f.get("previous_filename")])
    return lists


# --------------------------------------------------------------------------- GitHub

def get(url: str) -> tuple[int, object, str]:
    """(HTTP status, JSON body or None, Link header); waits when rate limited."""
    for attempt in range(8):
        req = urllib.request.Request(url, headers=auth_headers())
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, json.load(resp), resp.headers.get("Link", "")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "ignore")
            if exc.code in (403, 429) and ("rate limit" in body.lower()
                                           or exc.headers.get("X-RateLimit-Remaining") == "0"):
                reset = exc.headers.get("X-RateLimit-Reset")
                wait = max(int(reset) - int(time.time()) + 2, 5) if reset else 60
                print(f"  rate limited, waiting {wait}s", flush=True)
                time.sleep(wait)
                continue
            if exc.code in (500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            # 404 (repository deleted or private), 409, 422...: recorded as is
            try:
                return exc.code, json.loads(body), ""
            except json.JSONDecodeError:
                return exc.code, {"message": body[:500]}, ""
        except urllib.error.URLError:
            time.sleep(2 ** attempt)
    raise RuntimeError(f"failed after retries: {url}")


def fetch_commit(repo: str, sha: str) -> dict:
    """Full commit record; the file list is followed over all its pages."""
    url = f"https://api.github.com/repos/{repo}/commits/{sha}"
    status, data, link = get(url)
    if status == 200:
        next_url = parse_next_link(link)
        while next_url:  # commits with more than 300 files
            st, page, link = get(next_url)
            if st != 200:
                break
            data["files"].extend(page.get("files", []))
            next_url = parse_next_link(link)
    return {"repo_name": repo, "commit_sha": sha,
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "status": status, "data": data}


# --------------------------------------------------------------------------- CSV

def add_commit_details(df: pd.DataFrame, cache: dict | None = None,
                       columns: list[str] | None = None) -> pd.DataFrame:
    """Add commit details from the cache: by default committed_at, committer_name,
    committer_email and n_parents; `columns` selects a subset. They are placed
    after authored_at, or after commit_sha when authored_at is absent."""
    cache = load_cache() if cache is None else cache
    columns = DETAIL_COLUMNS if columns is None else columns
    rows = []
    for repo, sha in zip(df["repo_name"], df["commit_sha"]):
        rec = cache.get((repo, sha))
        d = rec["data"] if rec and rec["status"] == 200 else None
        committer = (d or {}).get("commit", {}).get("committer") or {}
        rows.append({
            "committed_at": committer.get("date"),
            "committer_name": committer.get("name"),
            "committer_email": committer.get("email"),
            "n_parents": len(d["parents"]) if d else None,
        })
    out = df.drop(columns=[c for c in DETAIL_COLUMNS if c in df.columns])
    extra = pd.DataFrame(rows, index=df.index).astype({"n_parents": "Int64"})
    anchor = "authored_at" if "authored_at" in out.columns else "commit_sha"
    pos = out.columns.get_loc(anchor) + 1
    for i, col in enumerate(columns):
        out.insert(pos + i, col, extra[col])
    return out


# --------------------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="fetch at most N new commits")
    ap.add_argument("--no-fetch", action="store_true", help="only update the CSV from the cache")
    args = ap.parse_args()

    df = pd.read_csv(CSV_PATH)
    commits = df[["repo_name", "commit_sha"]].drop_duplicates()
    cache = load_cache()
    todo = [(r, s) for r, s in zip(commits["repo_name"], commits["commit_sha"])
            if (r, s) not in cache]
    print(f"commits in CSV: {len(commits):,} | already cached: {len(commits) - len(todo):,} | "
          f"to fetch: {len(todo):,}")

    if not args.no_fetch and todo:
        if not get_token():
            print("warning: no GitHub token found in csv_filtered/.env (60 requests/hour)")
        if args.limit:
            todo = todo[:args.limit]
        with CACHE_PATH.open("a", encoding="utf-8") as fh:
            for i, (repo, sha) in enumerate(todo, 1):
                rec = fetch_commit(repo, sha)
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                cache[(repo, sha)] = rec
                if i % 25 == 0 or i == len(todo):
                    print(f"  {i}/{len(todo)} fetched", flush=True)

    # keep the CSV's own selection of detail columns, or add them all the first time
    present = [c for c in DETAIL_COLUMNS if c in df.columns]
    out = add_commit_details(df, cache, present or None)
    out.to_csv(CSV_PATH, index=False)
    errors = sum(1 for k in zip(commits["repo_name"], commits["commit_sha"])
                 if k in cache and cache[k]["status"] != 200)
    done = out["committed_at"].notna()
    print(f"CSV updated: {done.sum():,}/{len(out):,} rows with committed_at | "
          f"commits not available on GitHub: {errors}")
    if done.any() and "authored_at" in out.columns:
        same = (pd.to_datetime(out.loc[done, "authored_at"])
                == pd.to_datetime(out.loc[done, "committed_at"])).mean()
        print(f"rows where committed_at == authored_at: {same:.1%}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
