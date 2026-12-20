"""File classes of RQ1 (Table I of the paper).

classify_file(path) puts each file modified by a commit into one category:
prod, test, build, config, docs, specs (any .md file under .kiro/) or other
(assets, binaries, generated files, non-.md files under .kiro/, unknown types),
from its path, name and extension. Rules are applied in this order: other
(generated folders, assets), build, test, docs, config, prod.

Used by fix_pairs_commits.py and split_commits_by_feature.py.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

CATEGORIES = ["prod", "test", "build", "config", "docs", "specs", "other"]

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
