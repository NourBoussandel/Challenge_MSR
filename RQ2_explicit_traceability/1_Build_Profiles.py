
import argparse
import json
import re
import urllib.request
from pathlib import Path
from datetime import datetime, timezone
from collections import defaultdict


# ============================================================
# DEFAULT CONFIGURATION
# ============================================================

DEFAULT_REPO = "Digital-Defiance/BrightChain"

DEFAULT_COMMIT = (
    "1a1705b2bb664af07c5c50c32a425c137a032694"
)

DEFAULT_SPEC_DIR = (
    ".kiro/specs/brighthub-admin-post-count"
)

DEFAULT_OUTPUT = "traceability_results.json"


# ============================================================
# GITHUB FILE DOWNLOAD
# ============================================================

def download_github_file(repo, commit, file_path):

    url = (
        f"https://raw.githubusercontent.com/"
        f"{repo}/{commit}/{file_path}"
    )

    request = urllib.request.Request(
        url,
        headers={"User-Agent": "RequirementTraceabilityScript"}
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8")

    except Exception as error:
        raise RuntimeError(
            f"Could not download {file_path} from GitHub: {error}"
        )


# ============================================================
# REQUIREMENT EXTRACTION
# ============================================================

def extract_requirements(bugfix_content):

    requirements = []

    # Matches conditions such as:
    # 1.1 WHEN ...
    # 2.4 WHEN ...
    # 3.5 WHEN ...

    pattern = re.compile(
        r"^\s*(\d+\.\d+)\s+(.+?)\s*$"
    )

    for line_number, line in enumerate(
        bugfix_content.splitlines(), start=1
    ):

        match = pattern.match(line)

        if not match:
            continue

        requirement_id = match.group(1)
        requirement_text = match.group(2).strip()

        requirements.append({
            "requirement_id": requirement_id,
            "requirement_text": requirement_text,
            "bugfix_location": {
                "line": line_number,
                "text": line.strip()
            }
        })

    return requirements


# ============================================================
# EXPLICIT REFERENCE EXTRACTION
# ============================================================

def extract_references(document_content):

    references = defaultdict(list)

    # Matches references such as:
    #
    # **Validates: Requirements 2.1, 2.2, 2.3**
    # _Requirements: 1.1, 1.2, 1.3_
    # Requirements: 2.1, 2.2
    #
    # References are extracted from the same line.

    reference_pattern = re.compile(
        r"(?:Validates|_Requirements|Requirements)"
        r"\s*:\s*"
        r"(?:Requirements\s*)?"
        r"([0-9][0-9.,\s]*)",
        re.IGNORECASE
    )

    requirement_id_pattern = re.compile(
        r"\b\d+\.\d+\b"
    )

    for line_number, line in enumerate(
        document_content.splitlines(), start=1
    ):

        match = reference_pattern.search(line)

        if not match:
            continue

        referenced_ids = requirement_id_pattern.findall(
            match.group(1)
        )

        for requirement_id in referenced_ids:

            references[requirement_id].append({
                "line": line_number,
                "text": line.strip()
            })

    return references


# ============================================================
# TRACEABILITY ANALYSIS
# ============================================================

def analyze_traceability(
    requirements,
    design_content,
    tasks_content
):

    design_references = extract_references(
        design_content
    )

    task_references = extract_references(
        tasks_content
    )

    results = []

    for requirement in requirements:

        requirement_id = requirement["requirement_id"]

        design_matches = design_references.get(
            requirement_id, []
        )

        task_matches = task_references.get(
            requirement_id, []
        )

        results.append({

            "requirement_id": requirement_id,

            "requirement_text": requirement[
                "requirement_text"
            ],

            "bugfix_location": requirement[
                "bugfix_location"
            ],

            "design_traceability": {
                "explicit": len(design_matches) > 0,
                "number_of_references": len(design_matches),
                "locations": design_matches
            },

            "tasks_traceability": {
                "explicit": len(task_matches) > 0,
                "number_of_references": len(task_matches),
                "locations": task_matches
            }

        })

    return results


# ============================================================
# SUMMARY
# ============================================================

def generate_summary(results):

    total = len(results)

    design_traced = sum(
        item["design_traceability"]["explicit"]
        for item in results
    )

    tasks_traced = sum(
        item["tasks_traceability"]["explicit"]
        for item in results
    )

    both_traced = sum(
        item["design_traceability"]["explicit"]
        and item["tasks_traceability"]["explicit"]
        for item in results
    )

    neither_traced = sum(
        not item["design_traceability"]["explicit"]
        and not item["tasks_traceability"]["explicit"]
        for item in results
    )

    return {
        "total_requirements": total,

        "design": {
            "traced": design_traced,
            "not_traced": total - design_traced,
            "traceability_percentage": round(
                design_traced / total * 100, 2
            ) if total else 0
        },

        "tasks": {
            "traced": tasks_traced,
            "not_traced": total - tasks_traced,
            "traceability_percentage": round(
                tasks_traced / total * 100, 2
            ) if total else 0
        },

        "both_design_and_tasks_traced": both_traced,

        "neither_design_nor_tasks_traced": neither_traced
    }


# ============================================================
# MAIN
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Extract explicit traceability from bugfix.md "
            "to design.md and tasks.md."
        )
    )

    parser.add_argument(
        "--repo",
        default=DEFAULT_REPO
    )

    parser.add_argument(
        "--commit",
        default=DEFAULT_COMMIT
    )

    parser.add_argument(
        "--spec-dir",
        default=DEFAULT_SPEC_DIR
    )

    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT
    )

    args = parser.parse_args()

    print("=" * 65)
    print("BUGFIX REQUIREMENT TRACEABILITY")
    print("=" * 65)

    print(f"Repository : {args.repo}")
    print(f"Commit     : {args.commit}")
    print(f"Spec       : {args.spec_dir}")

    # --------------------------------------------------------
    # 1. Download the three documents
    # --------------------------------------------------------

    print("\n[1/4] Downloading Markdown files...")

    bugfix_content = download_github_file(
        args.repo,
        args.commit,
        f"{args.spec_dir}/bugfix.md"
    )

    design_content = download_github_file(
        args.repo,
        args.commit,
        f"{args.spec_dir}/design.md"
    )

    tasks_content = download_github_file(
        args.repo,
        args.commit,
        f"{args.spec_dir}/tasks.md"
    )

    print("  bugfix.md downloaded")
    print("  design.md downloaded")
    print("  tasks.md downloaded")

    # --------------------------------------------------------
    # 2. Extract requirements
    # --------------------------------------------------------

    print("\n[2/4] Extracting bug-fix requirements...")

    requirements = extract_requirements(
        bugfix_content
    )

    print(f"  Extracted {len(requirements)} requirements")

    if not requirements:
        raise RuntimeError(
            "No numbered X.X requirements were found "
            "in bugfix.md."
        )

    # --------------------------------------------------------
    # 3. Analyze explicit traceability
    # --------------------------------------------------------

    print("\n[3/4] Analyzing explicit references...")

    results = analyze_traceability(
        requirements,
        design_content,
        tasks_content
    )

    summary = generate_summary(results)

    # --------------------------------------------------------
    # 4. Build JSON output
    # --------------------------------------------------------

    print("\n[4/4] Creating JSON output...")

    output_data = {

        "metadata": {
            "repository": args.repo,
            "commit": args.commit,
            "spec_directory": args.spec_dir,
            "analysis_type": "explicit_traceability",
            "generated_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "source_files": [
                "bugfix.md",
                "design.md",
                "tasks.md"
            ]
        },

        "summary": summary,

        "requirements": results
    }

    output_path = Path(args.output)

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with output_path.open(
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            output_data,
            file,
            indent=4,
            ensure_ascii=False
        )

    # --------------------------------------------------------
    # Console summary
    # --------------------------------------------------------

    print("\n" + "=" * 65)
    print("TRACEABILITY SUMMARY")
    print("=" * 65)

    print(
        f"Total requirements: "
        f"{summary['total_requirements']}"
    )

    print(
        f"Design: "
        f"{summary['design']['traced']}/"
        f"{summary['total_requirements']} traced "
        f"({summary['design']['traceability_percentage']}%)"
    )

    print(
        f"Tasks: "
        f"{summary['tasks']['traced']}/"
        f"{summary['total_requirements']} traced "
        f"({summary['tasks']['traceability_percentage']}%)"
    )

    print(
        f"Both traced: "
        f"{summary['both_design_and_tasks_traced']}"
    )

    print(
        f"Neither traced: "
        f"{summary['neither_design_nor_tasks_traced']}"
    )

    print(f"\nJSON saved to: {output_path.resolve()}")

    print("=" * 65)


if __name__ == "__main__":
    main()
