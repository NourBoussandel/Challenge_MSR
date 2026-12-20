"""Classify the nature of bug fixes from the files touched by their commits.

Input : csv_filtered/kiro_pairs_commits_single_feature.csv  (fix_pairs_commits.py: clean,
        single-feature commits; one row per commit x (repo, feature) pair)
Output:
  csv_filtered/kiro_commit_files_classified.csv  one row per touched file, with its category
  csv_filtered/kiro_pairs_bugfix_nature.csv      one row per (repo, feature) pair, with its nature
  Summary tables printed to stdout.

Every touched file gets one category: prod, test, build, config, docs, specs
(any .md file under .kiro/) or other (everything else: assets, generated files,
non-.md files under .kiro/, unknown types).
Each pair then gets a single nature label, derived from the implementation
categories (prod, test, build, config, docs) its non-bulk commits touch
(see pair_nature).

Commits that touch at least BULK_THRESHOLD files (initial imports, merges,
mass reformatting) are left out of the pair-level analysis, because they say
nothing about the fix itself. GitHub's commit API also truncates the file list
at 300 files, so those commits are incomplete anyway.
"""

from __future__ import annotations

import re
import sys
from pathlib import PurePosixPath

import pandas as pd

from pathlib import Path

ROOT = Path(__file__).resolve().parent
COMMITS_CSV = ROOT / "csv_filtered" / "kiro_pairs_commits_single_feature.csv"
FILES_OUT = ROOT / "csv_filtered" / "kiro_commit_files_classified.csv"
PAIRS_OUT = ROOT / "csv_filtered" / "kiro_pairs_bugfix_nature.csv"

BULK_THRESHOLD = 100  # a commit touching >= this many files is a bulk commit

CATEGORIES = ["prod", "test", "build", "config", "docs", "specs", "other"]
IMPL_CATEGORIES = ["prod", "test", "build", "config", "docs"]

# --------------------------------------------------------------------------- rules

GENERATED_DIRS = {
    "node_modules", "dist", "build", "out", "target", "bin", "obj", "vendor",
    "__pycache__", ".next", ".nuxt", ".venv", "venv", "env", "coverage",
    ".gradle", ".dart_tool", "pods", ".pytest_cache", ".mypy_cache", "site-packages",
    ".hypothesis", "test-results", "playwright-report", "htmlcov", "xcuserdata",
}
ASSET_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".bmp", ".tiff",
    ".mp4", ".mp3", ".wav", ".ogg", ".webm", ".mov", ".ttf", ".otf", ".woff", ".woff2",
    ".pdf", ".zip", ".gz", ".tar", ".tgz", ".7z", ".rar", ".jar", ".war",
    ".dll", ".exe", ".so", ".dylib", ".a", ".lib", ".o", ".obj", ".class", ".pyc", ".pyo",
    ".pkl", ".pt", ".pth", ".npz", ".npy", ".h5", ".onnx", ".bin", ".map", ".meta",
    ".db", ".sqlite", ".sqlite3", ".lockb", ".apk", ".ipa", ".psd", ".blend", ".fbx",
}

BUILD_NAMES = {
    "dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
    ".dockerignore", "makefile", "cmakelists.txt", "procfile", "jenkinsfile", "vagrantfile",
    "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "pnpm-workspace.yaml",
    "npm-shrinkwrap.json", ".npmrc", ".nvmrc", "lerna.json", "turbo.json", "nx.json",
    "requirements.txt", "requirements-dev.txt", "pyproject.toml", "setup.py", "setup.cfg",
    "poetry.lock", "pipfile", "pipfile.lock", "uv.lock", "tox.ini", "manifest.in",
    "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts",
    "gradle.properties", "gradlew", "gradlew.bat", "mvnw", "mvnw.cmd",
    "cargo.toml", "cargo.lock", "go.mod", "go.sum", "gemfile", "gemfile.lock", "rakefile",
    "composer.json", "composer.lock", "pubspec.yaml", "pubspec.lock", "podfile", "podfile.lock",
    "package.swift", "package.resolved", "mix.exs", "mix.lock", "deno.json", "bun.lock",
    "global.json", "directory.build.props", "nuget.config", "packages.config",
    ".gitlab-ci.yml", ".travis.yml", "azure-pipelines.yml", "buildspec.yml", "cloudbuild.yaml",
    "vercel.json", "netlify.toml", "fly.toml", "render.yaml", "railway.json", "app.yaml",
    "serverless.yml", "template.yaml", "samconfig.toml", "firebase.json", "wrangler.toml",
}
BUILD_PREFIX = re.compile(r"^(dockerfile|docker-compose|requirements[-_.].*\.txt$)")
BUILD_CONFIG_STEM = re.compile(
    r"^(tsconfig|jsconfig|vite|webpack|rollup|esbuild|babel|next|nuxt|svelte|astro|"
    r"metro|tsup|turbo|angular|craco|postcss|tailwind|electron-builder|capacitor|"
    r"app\.config|expo)[.\w-]*\.(json|js|cjs|mjs|ts)$"
)
BUILD_EXT = {".csproj", ".sln", ".vbproj", ".fsproj", ".props", ".targets", ".gradle",
             ".tf", ".tfvars", ".hcl", ".bazel", ".bzl", ".cmake", ".mk", ".nix"}
CI_DIRS = (".github/workflows/", ".github/actions/", ".circleci/", ".buildkite/",
           ".gitlab/", "k8s/", "kubernetes/", "helm/", "terraform/", "infra/",
           "infrastructure/", "deploy/", "deployment/", ".devcontainer/")

TEST_DIRS = {"test", "tests", "__tests__", "__test__", "spec", "specs", "e2e", "cypress",
             "playwright", "testing", "test-utils", "testutils", "__mocks__", "fixtures",
             "integration-tests", "unittests", "androidtest"}
TEST_FILE = re.compile(
    r"(^test_.*\.py$|_test\.(py|go|rb|exs|dart|cpp|cc|c)$|"
    r"\.(test|spec|e2e|cy|integration|unit|property)\.[cm]?[jt]sx?$|"
    r"(test|tests|spec|it)\.(java|kt|cs|swift|scala|php)$|"
    r"^conftest\.py$|^pytest\.ini$|^(jest|vitest|playwright|cypress|karma|"
    r"mocha|ava)\.config\.[\w.]+$|^\.mocharc|^phpunit\.xml)"
)

DOC_EXT = {".md", ".mdx", ".rst", ".adoc", ".txt", ".org", ".tex", ".docx"}
DOC_NAMES = {"license", "licence", "changelog", "authors", "contributors", "notice",
             "readme", "copying", "codeowners"}
DOC_DIRS = {"docs", "doc", "documentation", "wiki"}

CONFIG_EXT = {".json", ".jsonc", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
              ".properties", ".env", ".example", ".xml", ".plist", ".editorconfig", ".lock"}
CONFIG_DIRS = (".vscode/", ".idea/", ".claude/", ".cursor/", ".github/", ".husky/",
               ".windsurf/", ".clinerules/", ".codacy/", ".amazonq/", ".gemini/")

SOURCE_EXT = {
    ".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", ".astro",
    ".java", ".kt", ".kts", ".scala", ".groovy", ".cs", ".fs", ".vb", ".go", ".rs",
    ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".m", ".mm", ".swift", ".dart",
    ".php", ".rb", ".ex", ".exs", ".erl", ".hs", ".lua", ".r", ".jl", ".pl", ".clj",
    ".html", ".htm", ".css", ".scss", ".sass", ".less", ".cshtml", ".razor", ".jsp",
    ".ejs", ".hbs", ".pug", ".twig", ".blade", ".xaml", ".fxml", ".axaml",
    ".sql", ".prisma", ".graphql", ".gql", ".proto", ".sol", ".move", ".zig", ".nim",
    ".sh", ".bash", ".zsh", ".ps1", ".psm1", ".bat", ".cmd", ".gd", ".shader", ".glsl",
    ".ipynb", ".tscn", ".unity", ".prefab", ".asmdef",
}


def classify_file(path: str) -> str:
    """Return the category of one touched file path."""
    p = path.strip()
    low = p.lower()
    if low.startswith(".kiro/"):
        return "specs" if low.endswith(".md") else "other"
    pp = PurePosixPath(low)
    name, ext = pp.name, pp.suffix
    parts = set(pp.parts[:-1])

    if parts & GENERATED_DIRS or ext in ASSET_EXT:
        return "other"
    if (name in BUILD_NAMES or BUILD_PREFIX.match(name) or BUILD_CONFIG_STEM.match(name)
            or ext in BUILD_EXT or low.startswith(CI_DIRS) or any(f"/{d}" in f"/{low}" for d in CI_DIRS)):
        return "build"
    if parts & TEST_DIRS or TEST_FILE.search(name):
        return "test"
    if parts & DOC_DIRS or ext in DOC_EXT or PurePosixPath(name).stem in DOC_NAMES:
        return "docs"
    if (ext in CONFIG_EXT or name.startswith((".env", ".git", ".eslint", ".prettier", ".stylelint"))
            or low.startswith(CONFIG_DIRS)):
        return "config"
    if ext in SOURCE_EXT:
        return "prod"
    return "other"


def pair_nature(cats: set[str]) -> str:
    """Single nature label for a (repo, feature) pair from the categories it touched."""
    impl = cats & set(IMPL_CATEGORIES)
    if not impl:
        return "other only" if "other" in cats else "specs only"
    if "prod" in impl:
        return "prod + test" if "test" in impl else "prod only"
    if len(impl) == 1:
        return f"{next(iter(impl))} only"
    return "mixed non-prod (" + " + ".join(sorted(impl)) + ")"


def nature_group(nature: str) -> str:
    """Coarser label for the paper table: folds the mixed non-source variants together."""
    return "mixed non-prod" if nature.startswith("mixed non-prod") else nature


# --------------------------------------------------------------------------- main

def pct(s: pd.Series, total: int) -> pd.DataFrame:
    return pd.DataFrame({"n": s, "pct": (s / total * 100).round(1)})


def main() -> None:
    commits = pd.read_csv(COMMITS_CSV)
    commits = commits[commits["status"] == "ok"].copy()
    commits["bulk"] = commits["n_files"] >= BULK_THRESHOLD

    files = commits[["repo_name", "feature", "commit_sha", "bulk", "files_touched"]].copy()
    files["file"] = files.pop("files_touched").fillna("").str.split("; ")
    files = files.explode("file")
    files = files[files["file"].str.len() > 0]
    files["category"] = files["file"].map(classify_file)
    files.to_csv(FILES_OUT, index=False)

    # Pair level: categories touched by the pair's non-bulk commits
    focus = files[~files["bulk"]]
    counts = (focus.groupby(["repo_name", "feature", "category"]).size()
              .unstack(fill_value=0).reindex(columns=CATEGORIES, fill_value=0))

    pairs = commits.groupby(["repo_name", "feature"]).agg(
        n_commits=("commit_sha", "nunique"), n_bulk_commits=("bulk", "sum"))
    pairs = pairs.join(counts.add_prefix("files_"), how="left").fillna(0)
    file_cols = [f"files_{c}" for c in CATEGORIES]
    pairs[file_cols] = pairs[file_cols].astype(int)
    pairs["categories"] = pairs[file_cols].gt(0).apply(
        lambda r: {c for c, v in zip(CATEGORIES, r) if v}, axis=1)
    only_bulk = pairs["n_commits"] == pairs["n_bulk_commits"]
    pairs["nature"] = pairs["categories"].map(pair_nature)
    pairs.loc[only_bulk, "nature"] = "only bulk commits (excluded)"
    pairs["nature_group"] = pairs["nature"].map(nature_group)
    # Dominant category: where most of the fix lands, so spec files are left out
    dom_cols = [f"files_{c}" for c in CATEGORIES if c != "specs"]
    pairs["dominant_category"] = pairs[dom_cols].idxmax(axis=1).str.removeprefix("files_")
    pairs.loc[pairs[dom_cols].sum(axis=1) == 0, "dominant_category"] = "none (specs only)"
    pairs.drop(columns="categories").to_csv(PAIRS_OUT)

    # ------------------------------------------------------------------ report
    n_all = len(pairs)
    analysed = pairs[~only_bulk]
    n = len(analysed)
    print(f"Commit records: {len(commits):,}  |  bulk commits (>= {BULK_THRESHOLD} files): "
          f"{commits['bulk'].sum():,}")
    print(f"Pairs with commits: {n_all:,}  |  only bulk commits: {only_bulk.sum():,}  |  "
          f"analysed: {n:,}\n")

    print("1) File-level distribution (non-bulk commits)")
    print(pct(focus["category"].value_counts().reindex(CATEGORIES, fill_value=0), len(focus)), "\n")

    print("2) Share of pairs whose fix touches each category (one pair can count several times)")
    touched = analysed[file_cols].gt(0).sum().rename(lambda c: c.removeprefix("files_"))
    print(pct(touched, n), "\n")

    print("3) Nature of the bug fix (one label per pair)")
    print(pct(analysed["nature_group"].value_counts(), n), "\n")
    print("   Detail of mixed non-prod:")
    mixed = analysed.loc[analysed["nature_group"] == "mixed non-prod", "nature"]
    print(pct(mixed.value_counts(), n), "\n")

    print("3b) Same, counting each repository once (its most frequent nature)")
    per_repo = analysed.groupby(level="repo_name")["nature_group"].agg(lambda s: s.mode().iloc[0])
    print(pct(per_repo.value_counts(), len(per_repo)), "\n")

    print("4) Dominant category (most files touched, specs excluded)")
    print(pct(analysed["dominant_category"].value_counts(), n), "\n")

    print(f"Written: {FILES_OUT.name}, {PAIRS_OUT.name}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
