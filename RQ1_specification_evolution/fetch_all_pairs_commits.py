"""Step 2 (RQ1): collect the commits of every bug-fixing feature with the GitHub REST API.

Input : csv_filtered/kiro_pairs_bugfix_tasks_design.csv  (select_bugfix_features.py)
Output: csv_filtered/kiro_pairs_commits.csv
        one row per (commit, feature): commits of the default branch that modify
        .kiro/specs/<feature>/, with the modified files in a single column.
        Author names and emails are not stored, only author_name_cjk (used by
        the language filter of split_commits_by_feature.py).

The run can be stopped and resumed. A GitHub token is required (GITHUB_TOKEN or
GH_TOKEN, in the environment or in csv_filtered/.env, see .env.example).

    python fetch_all_pairs_commits.py
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

from commit_language import is_cjk_name

ROOT = Path(__file__).resolve().parent
PAIRS_CSV = ROOT / "csv_filtered" / "kiro_pairs_bugfix_tasks_design.csv"
OUT_CSV = ROOT / "csv_filtered" / "kiro_pairs_commits.csv"
PROGRESS_CSV = ROOT / "csv_filtered" / "kiro_pairs_commits_progress.csv"
COMMIT_CACHE_JSON = ROOT / "csv_filtered" / "_commit_files_cache.json"
ENV_PATH = ROOT / "csv_filtered" / ".env"


def load_env_file(path: Path) -> None:
    """Load KEY=VALUE pairs into os.environ without printing secrets."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def get_token() -> str | None:
    load_env_file(ENV_PATH)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    return token.strip() if token else None


def auth_headers() -> dict[str, str]:
    headers = {
        "User-Agent": "specmine-kiro-analysis",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = get_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def github_json(url: str, max_retries: int = 8):
    for attempt in range(max_retries):
        request = urllib.request.Request(url, headers=auth_headers())
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = json.load(response)
                link = response.headers.get("Link", "")
                remaining = response.headers.get("X-RateLimit-Remaining")
                reset = response.headers.get("X-RateLimit-Reset")
                return body, link, remaining, reset
        except urllib.error.HTTPError as exc:
            if exc.code == 403 and "rate limit" in str(exc.read().decode("utf-8", "ignore")).lower():
                reset_hdr = exc.headers.get("X-RateLimit-Reset")
                wait_s = 60
                if reset_hdr:
                    wait_s = max(int(reset_hdr) - int(time.time()) + 2, 5)
                print(f"rate limited; sleeping {wait_s}s")
                time.sleep(wait_s)
                continue
            if exc.code in {502, 503, 504}:
                time.sleep(2 ** attempt)
                continue
            raise
    raise RuntimeError(f"Failed after retries: {url}")


def parse_next_link(link_header: str) -> str | None:
    if not link_header:
        return None
    for part in link_header.split(","):
        section = part.strip()
        if 'rel="next"' in section:
            return section[section.find("<") + 1 : section.find(">")]
    return None


def list_commits_for_path(repo: str, path: str) -> list[dict]:
    encoded_path = urllib.parse.quote(path)
    url = (
        f"https://api.github.com/repos/{repo}/commits"
        f"?per_page=100&path={encoded_path}"
    )
    commits: list[dict] = []
    while url:
        page, link, remaining, _ = github_json(url)
        commits.extend(page)
        url = parse_next_link(link)
        if remaining is not None and int(remaining) < 5:
            time.sleep(2)
    return commits


def load_cache() -> dict:
    if COMMIT_CACHE_JSON.exists():
        return json.loads(COMMIT_CACHE_JSON.read_text(encoding="utf-8"))
    return {}


def save_cache(cache: dict) -> None:
    COMMIT_CACHE_JSON.write_text(json.dumps(cache), encoding="utf-8")


def files_for_commit(repo: str, sha: str, cache: dict) -> list[str]:
    key = f"{repo}@{sha}"
    if key in cache:
        return cache[key]
    detail, _, _, _ = github_json(f"https://api.github.com/repos/{repo}/commits/{sha}")
    names = [f.get("filename", "") for f in (detail.get("files") or []) if f.get("filename")]
    cache[key] = names
    return names


def main() -> None:
    pairs = pd.read_csv(PAIRS_CSV)
    token = get_token()
    print(f"pairs={len(pairs)} auth={'yes' if token else 'no (60 req/h limit)'}")
    print(f"output={OUT_CSV}")
    if not token:
        raise SystemExit(f"Missing GITHUB_TOKEN / GH_TOKEN (expected in env or {ENV_PATH})")

    done_keys: set[tuple[str, str]] = set()
    rows: list[dict] = []
    if OUT_CSV.exists():
        existing = pd.read_csv(OUT_CSV)
        rows = existing.to_dict(orient="records")
        if PROGRESS_CSV.exists():
            prog = pd.read_csv(PROGRESS_CSV)
            done_keys = set(zip(prog["repo_name"].astype(str), prog["feature"].astype(str)))
        else:
            done_keys = set(
                zip(existing["repo_name"].astype(str), existing["feature"].astype(str))
            )
        print(f"resume: {len(done_keys)} pairs already done, {len(rows)} commit rows")

    cache = load_cache()
    progress_rows = [{"repo_name": r, "feature": f} for r, f in done_keys]

    for i, pair in pairs.iterrows():
        repo = str(pair["repo_name"])
        feature = str(pair["feature"])
        key = (repo, feature)
        if key in done_keys:
            continue

        feature_dir = f".kiro/specs/{feature}"
        base = {"repo_name": repo, "feature": feature, "feature_dir": feature_dir,
                "html_url": pair["html_url"], "git_url": pair["git_url"]}
        print(f"[{i + 1}/{len(pairs)}] {repo} :: {feature}")

        try:
            commits = list_commits_for_path(repo, feature_dir)
        except urllib.error.HTTPError as exc:
            print(f"  list error HTTP {exc.code}; recording empty")
            commits = []
        except Exception as exc:  # noqa: BLE001
            print(f"  list error {type(exc).__name__}: {exc}; recording empty")
            commits = []

        if not commits:
            # Keep an explicit marker row so resume knows this pair was attempted.
            rows.append({**base, "commit_sha": "", "authored_at": "", "author_name_cjk": False,
                         "message": "", "files_touched": "", "n_files": 0, "n_spec_files": 0,
                         "status": "no_commits_or_error"})
        else:
            for commit in commits:
                sha = commit["sha"]
                authored_at = commit["commit"]["author"]["date"]
                message = (commit["commit"].get("message") or "").split("\n", 1)[0]
                try:
                    file_names = files_for_commit(repo, sha, cache)
                    status = "ok"
                except Exception as exc:  # noqa: BLE001
                    file_names = []
                    status = f"files_error:{type(exc).__name__}"
                    print(f"  files error on {sha[:12]}: {exc}")

                rows.append({
                    **base, "commit_sha": sha, "authored_at": authored_at,
                    "author_name_cjk": is_cjk_name(commit["commit"]["author"].get("name")),
                    "message": message, "files_touched": "; ".join(file_names),
                    "n_files": len(file_names),
                    # recomputed by fix_pairs_commits.py
                    "n_spec_files": sum(f.startswith(feature_dir + "/") for f in file_names),
                    "status": status})

        done_keys.add(key)
        progress_rows.append({"repo_name": repo, "feature": feature})

        # Checkpoint after each pair
        pd.DataFrame(rows).to_csv(OUT_CSV, index=False)
        pd.DataFrame(progress_rows).drop_duplicates().to_csv(PROGRESS_CSV, index=False)
        if len(cache) % 20 == 0:
            save_cache(cache)

        print(f"  commits={len(commits)} total_rows={len(rows)}")

    save_cache(cache)
    out = pd.DataFrame(rows)
    # pairs without commits keep a marker row (status no_commits_or_error)
    out.to_csv(OUT_CSV, index=False)
    print(f"done rows={len(out)} unique_commits={out['commit_sha'].replace('', pd.NA).nunique()}")
    print(f"wrote {OUT_CSV}")


if __name__ == "__main__":
    main()
