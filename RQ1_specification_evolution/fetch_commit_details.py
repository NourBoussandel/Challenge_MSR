"""Step 2 (RQ1): fetch the GitHub record of every commit kept by fix_pairs_commits.py.

Input : csv_filtered/kiro_pairs_commits_clean.csv  (fix_pairs_commits.py)
Output: csv_filtered/github_commit_details.jsonl   one line per commit:
    {"repo_name": ..., "commit_sha": ..., "status": 200, "data": {...}}

For each distinct (repository, commit SHA), calls
    GET https://api.github.com/repos/{repo}/commits/{sha}
and keeps only what the analysis uses (reduce_record): the author and committer
dates, the parents, and the modified files with their status (added, modified,
removed, renamed) and previous name. Names, emails and patches are not stored.
Commits with more than 300 files are fetched page by page, so "files" is complete.

The file is a cache read by split_commits_by_feature.py (complete file lists,
commit dates) and last_commit_per_feature.py. Commits already in it are skipped,
so the script can be stopped and run again at any time.

    python fetch_commit_details.py            # fetch the missing commits
    python fetch_commit_details.py --limit 5  # try on 5 commits first

The GitHub token is read as in fetch_all_pairs_commits.py; without it the limit
is 60 requests per hour.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from fetch_all_pairs_commits import auth_headers, get_token, parse_next_link  # noqa: E402

IN_CSV = ROOT / "csv_filtered" / "kiro_pairs_commits_clean.csv"
CACHE_PATH = ROOT / "csv_filtered" / "github_commit_details.jsonl"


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
    return {"repo_name": repo, "commit_sha": sha, "status": status,
            "data": reduce_record(data) if status == 200 else data}


def reduce_record(data: dict) -> dict:
    """The fields of a GitHub commit record that the analysis uses."""
    commit = data.get("commit") or {}
    return {
        "sha": data.get("sha"),
        "commit": {"author": {"date": (commit.get("author") or {}).get("date")},
                   "committer": {"date": (commit.get("committer") or {}).get("date")}},
        "parents": [{"sha": p["sha"]} for p in data.get("parents") or []],
        "files": [{k: f[k] for k in ("filename", "status", "previous_filename") if k in f}
                  for f in data.get("files") or []],
    }


# --------------------------------------------------------------------------- CSV

def add_commit_details(df: pd.DataFrame, cache: dict | None = None) -> pd.DataFrame:
    """Add committed_at (commit date, from the cache) after commit_sha."""
    cache = load_cache() if cache is None else cache
    dates = []
    for repo, sha in zip(df["repo_name"], df["commit_sha"]):
        rec = cache.get((repo, sha))
        d = rec["data"] if rec and rec["status"] == 200 else {}
        dates.append(((d.get("commit") or {}).get("committer") or {}).get("date"))
    out = df.drop(columns=["committed_at"], errors="ignore")
    out.insert(out.columns.get_loc("commit_sha") + 1, "committed_at", dates)
    return out


# --------------------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="fetch at most N new commits")
    args = ap.parse_args()

    df = pd.read_csv(IN_CSV)
    commits = df.loc[df["status"] == "ok", ["repo_name", "commit_sha"]].drop_duplicates()
    cache = load_cache()
    todo = [(r, s) for r, s in zip(commits["repo_name"], commits["commit_sha"])
            if (r, s) not in cache]
    print(f"commits: {len(commits):,} | already cached: {len(commits) - len(todo):,} | "
          f"to fetch: {len(todo):,}")
    if not todo:
        return
    if not get_token():
        print("warning: no GitHub token found in csv_filtered/.env (60 requests/hour)")
    if args.limit:
        todo = todo[:args.limit]
    with CACHE_PATH.open("a", encoding="utf-8") as fh:
        for i, (repo, sha) in enumerate(todo, 1):
            fh.write(json.dumps(fetch_commit(repo, sha), ensure_ascii=False) + "\n")
            fh.flush()
            if i % 25 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)} fetched", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
