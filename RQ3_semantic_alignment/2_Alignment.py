#!/usr/bin/env python3
"""
Semantic alignment between bug-fix requirements, design.md, and tasks.md.

For each X.X condition in bugfix.md:
  1. Retrieve design evidence using word TF-IDF, character TF-IDF,
     and (optionally) sentence embeddings. By default, it is considered in our study.
  2. Fuse rankings with Reciprocal Rank Fusion (RRF).
  3. Select relevant, non-redundant passages with MMR. Passages means a chunk of lines in the document, which can be a paragraph or a code block.
  4. Retrieve task evidence using the requirement plus selected design evidence.
  5. Ask an LLM to classify alignment into depts.
  6. Save evidence, rankings, explanations, and labels in JSON.

Required environment variable:
  OPENAI_API_KEY

Optional environment variables:
  OPENAI_MODEL       default: gpt-4.1-mini
  OPENAI_BASE_URL    default: https://api.openai.com/v1

Dependencies:
  pip install requests numpy scikit-learn

Optional sentence embeddings:
  pip install sentence-transformers torch

Use --no-embeddings to disable sentence embeddings.
"""

import argparse
import json
import os
import re
import sys
import time
import hashlib
from pathlib import Path
from collections import defaultdict
from datetime import datetime, timezone
from dotenv import load_dotenv
load_dotenv(
    "/Users/narjes/Documents/Coding/VSCode/PostDoc/1_Mobile_reviews/Data/Scripts/tokens.env"
)
import requests
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import pandas as pd
# ============================================================
# DEFAULT CONFIGURATION
# ============================================================

#DEFAULT_REPO = "Digital-Defiance/BrightChain"
#DEFAULT_COMMIT = "1a1705b2bb664af07c5c50c32a425c137a032694"
#DEFAULT_SPEC_DIR = ".kiro/specs/brighthub-admin-post-count"
#DEFAULT_OUTPUT = "semantic_alignment_results.json"



DEFAULT_TOP_K = 5
RRF_K = 60
MMR_LAMBDA = 0.75
CANDIDATE_MULTIPLIER = 5
MAX_SENTENCES_PER_PASSAGE = 5

DEFAULT_MODEL = "gpt-4.1-mini"
DEFAULT_BASE_URL = "https://api.openai.com/v1"


LABELS = [
    "ALIGNED",
    "PARTIALLY_ALIGNED",
    "NOT_IMPLEMENTED_IN_TASKS",
    "DESIGN_TASK_MISMATCH",
    "INCOMPLETE_DESIGN",
    "UNVERIFIABLE",
]
CSV_FILE = "/Users/narjes/Documents/Coding/VSCode/Research/MSR_challenge_Skills_bundles/specs_noor/kiro_last_commit_per_feature_D.csv"
DEFAULT_OUTPUT = "RQ2_semantic_alignment_results_ALL.json"

df = pd.read_csv(CSV_FILE)

for _, row in df.iterrows():

    DEFAULT_REPO = row["repo_name"]
    DEFAULT_COMMIT = row["commit_sha"]
    DEFAULT_SPEC_DIR = row["feature_dir"]

    print(f"\nProcessing: {DEFAULT_REPO}")
    print(f"Commit: {DEFAULT_COMMIT}")
    print(f"Spec directory: {DEFAULT_SPEC_DIR}")


    # ============================================================
    # GITHUB DOWNLOAD
    # ============================================================

    def download_github_file(repo, commit, file_path):
        url = (
            f"https://raw.githubusercontent.com/"
            f"{repo}/{commit}/{file_path}"
        )
        request = requests.get(
            url,
            headers={"User-Agent": "BugfixSemanticAlignment"},
            timeout=45,
        )
        request.raise_for_status()
        return request.text


    # ============================================================
    # REQUIREMENT EXTRACTION
    # ============================================================

    def extract_requirements(markdown):
        """
        Extract numbered X.X conditions.

        Supports common forms:
        2.1 WHEN ...
        **2.1** WHEN ...
        - 2.1 WHEN ...
        **2.1.** WHEN ...
        """
        requirements = []
        seen = set()

        pattern = re.compile(
            r"^\s*(?:[-*]\s*)?(?:\*\*)?(\d+\.\d+)(?:\.)?(?:\*\*)?"
            r"\s*[:.)-]?\s*(.*?)\s*$"
        )

        for line_number, line in enumerate(markdown.splitlines(), 1):
            match = pattern.match(line)
            if not match:
                continue

            req_id = match.group(1)
            text = match.group(2).strip()

            # Ignore empty headings or repeated IDs.
            if not text or req_id in seen:
                continue

            seen.add(req_id)
            requirements.append({
                "requirement_id": req_id,
                "requirement_text": text,
                "bugfix_location": {
                    "line": line_number,
                    "text": line.strip(),
                },
            })

        return requirements


    # ============================================================
    # EXPLICIT TRACEABILITY
    # ============================================================

    def extract_explicit_references(markdown):
        refs = defaultdict(list)
        id_pattern = re.compile(r"\b\d+\.\d+\b", re.IGNORECASE)

        for line_number, line in enumerate(markdown.splitlines(), 1):
            if not re.search(
                r"\bValidates\s*:|\bRequirements?\s*:",
                line,
                re.IGNORECASE,
            ):
                continue

            for req_id in id_pattern.findall(line):
                refs[req_id].append({
                    "line": line_number,
                    "text": line.strip(),
                })

        return refs


    # ============================================================
    # MARKDOWN PASSAGE SEGMENTATION
    # ============================================================

    HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
    SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9`\"'])")


    def split_sentences(text):
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            return []
        return [x.strip() for x in SENTENCE_SPLIT_RE.split(text) if x.strip()]


    def segment_markdown(markdown, document_name):
        """
        Build structure-aware passages while retaining heading path and
        original line numbers. Fenced code blocks remain intact.
        """
        lines = markdown.splitlines()
        passages = []
        heading_stack = []
        current_lines = []
        current_start = None
        in_fence = False
        fence_char = None

        def flush():
            nonlocal current_lines, current_start

            raw = "\n".join(current_lines).strip()
            if not raw:
                current_lines = []
                current_start = None
                return

            # Keep a fenced code block as one passage.
            if raw.startswith("```") or raw.startswith("~~~"):
                chunks = [raw]
            else:
                sentences = split_sentences(raw)
                if not sentences:
                    chunks = [raw]
                else:
                    chunks = [
                        " ".join(sentences[i:i + MAX_SENTENCES_PER_PASSAGE])
                        for i in range(0, len(sentences), MAX_SENTENCES_PER_PASSAGE)
                    ]

            for chunk_index, chunk in enumerate(chunks, 1):
                passage_id = f"{document_name}-P{len(passages) + 1:04d}"
                passages.append({
                    "passage_id": passage_id,
                    "document": document_name,
                    "heading_path": list(heading_stack),
                    "heading": " > ".join(heading_stack),
                    "start_line": current_start,
                    "end_line": current_start + len(current_lines) - 1,
                    "chunk_index": chunk_index,
                    "text": chunk,
                })

            current_lines = []
            current_start = None

        for line_number, line in enumerate(lines, 1):
            stripped = line.strip()

            if stripped.startswith("```") or stripped.startswith("~~~"):
                marker = stripped[:3]
                if not in_fence:
                    in_fence = True
                    fence_char = marker
                elif marker == fence_char:
                    in_fence = False
                    fence_char = None

                if current_start is None:
                    current_start = line_number
                current_lines.append(line)
                continue

            if not in_fence:
                heading_match = HEADING_RE.match(line)
                if heading_match:
                    flush()
                    level = len(re.match(r"^\s*(#+)", line).group(1))
                    heading_text = heading_match.group(1).strip()
                    heading_stack[:] = heading_stack[:level - 1]
                    heading_stack.append(heading_text)
                    continue

                # Blank lines and list boundaries separate passages.
                if not stripped:
                    flush()
                    continue

            if current_start is None:
                current_start = line_number
            current_lines.append(line)

        flush()
        return passages


    # ============================================================
    # TEXT RETRIEVAL: TF-IDF + EMBEDDINGS
    # ============================================================

    class HybridRetriever:
        def __init__(self, passages, use_embeddings=True):
            self.passages = passages
            self.texts = [p["text"] for p in passages]
            self.use_embeddings = use_embeddings
            self.word_vectorizer = None
            self.char_vectorizer = None
            self.word_matrix = None
            self.char_matrix = None
            self.embedding_model = None
            self.embedding_matrix = None

            if not self.texts:
                return

            self.word_vectorizer = TfidfVectorizer(
                ngram_range=(1, 2),
                sublinear_tf=True,
                stop_words="english",
                max_features=150000,
            )
            self.char_vectorizer = TfidfVectorizer(
                analyzer="char_wb",
                ngram_range=(3, 5),
                sublinear_tf=True,
                max_features=150000,
            )

            self.word_matrix = self._fit_transform(
                self.word_vectorizer, self.texts
            )
            self.char_matrix = self._fit_transform(
                self.char_vectorizer, self.texts
            )

            if use_embeddings:
                try:
                    from sentence_transformers import SentenceTransformer
                    self.embedding_model = SentenceTransformer(
                        "sentence-transformers/all-MiniLM-L6-v2"
                    )
                    self.embedding_matrix = self.embedding_model.encode(
                        self.texts,
                        normalize_embeddings=True,
                        convert_to_numpy=True,
                        show_progress_bar=False,
                    )
                except ImportError:
                    print(
                        "WARNING: sentence-transformers is not installed; "
                        "continuing with word and character TF-IDF.",
                        file=sys.stderr,
                    )
                    self.use_embeddings = False
                except Exception as error:
                    print(
                        f"WARNING: embeddings unavailable ({error}); "
                        "continuing with TF-IDF.",
                        file=sys.stderr,
                    )
                    self.use_embeddings = False

        @staticmethod
        def _fit_transform(vectorizer, texts):
            try:
                return vectorizer.fit_transform(texts)
            except ValueError:
                # For example, all passages may contain only stop words.
                return None

        def rank(self, query):
            if not self.passages:
                return []

            rankings = []

            if self.word_matrix is not None:
                q = self.word_vectorizer.transform([query])
                scores = cosine_similarity(q, self.word_matrix).ravel()
                rankings.append(self._rank_scores(scores))

            if self.char_matrix is not None:
                q = self.char_vectorizer.transform([query])
                scores = cosine_similarity(q, self.char_matrix).ravel()
                rankings.append(self._rank_scores(scores))

            if self.use_embeddings and self.embedding_model is not None:
                q = self.embedding_model.encode(
                    [query],
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                    show_progress_bar=False,
                )[0]
                scores = self.embedding_matrix @ q
                rankings.append(self._rank_scores(scores))

            if not rankings:
                return []

            # Reciprocal Rank Fusion.
            rrf_scores = defaultdict(float)
            for ranking in rankings:
                for rank, passage_index in enumerate(ranking, 1):
                    rrf_scores[passage_index] += 1.0 / (RRF_K + rank)

            ordered = sorted(
                rrf_scores,
                key=lambda idx: rrf_scores[idx],
                reverse=True,
            )

            return [
                {
                    "index": idx,
                    "rrf_score": float(rrf_scores[idx]),
                    "rrf_rank": rank,
                }
                for rank, idx in enumerate(ordered, 1)
            ]

        @staticmethod
        def _rank_scores(scores):
            return list(np.argsort(-scores))

        def select_mmr(self, query, top_k=DEFAULT_TOP_K):
            """
            RRF creates a candidate pool of top_k * 5 passages.
            MMR selects relevant but non-redundant passages from that pool.
            """
            ranked = self.rank(query)
            if not ranked:
                return []

            candidate_count = min(
                len(ranked),
                max(top_k * CANDIDATE_MULTIPLIER, top_k),
            )
            candidates = ranked[:candidate_count]

            max_rrf = max(x["rrf_score"] for x in candidates) or 1.0
            relevance = {
                x["index"]: x["rrf_score"] / max_rrf
                for x in candidates
            }

            selected = []
            remaining = [x["index"] for x in candidates]

            while remaining and len(selected) < top_k:
                best_idx = None
                best_score = float("-inf")

                for idx in remaining:
                    redundancy = 0.0

                    if selected:
                        similarities = []
                        for chosen_idx in selected:
                            sim_parts = []

                            if self.word_matrix is not None:
                                sim_parts.append(
                                    cosine_similarity(
                                        self.word_matrix[idx],
                                        self.word_matrix[chosen_idx],
                                    )[0, 0]
                                )

                            if self.char_matrix is not None:
                                sim_parts.append(
                                    cosine_similarity(
                                        self.char_matrix[idx],
                                        self.char_matrix[chosen_idx],
                                    )[0, 0]
                                )

                            if sim_parts:
                                similarities.append(float(np.mean(sim_parts)))

                        if similarities:
                            redundancy = max(similarities)

                    mmr_score = (
                        MMR_LAMBDA * relevance[idx]
                        - (1.0 - MMR_LAMBDA) * redundancy
                    )

                    if mmr_score > best_score:
                        best_score = mmr_score
                        best_idx = idx

                selected.append(best_idx)
                remaining.remove(best_idx)

            selected_evidence = []
            rank_lookup = {x["index"]: x for x in ranked}

            for idx in selected:
                item = dict(self.passages[idx])
                item["rrf_rank"] = rank_lookup[idx]["rrf_rank"]
                item["rrf_score"] = rank_lookup[idx]["rrf_score"]
                item["mmr_score"] = None
                selected_evidence.append(item)

            return selected_evidence


    # ============================================================
    # QUERY CONSTRUCTION
    # ============================================================

    def build_requirement_query(requirement):
        return (
            f"Bug-fix condition {requirement['requirement_id']}. "
            f"{requirement['requirement_text']}"
        )


    def build_task_query(requirement, design_evidence):
        parts = [
            build_requirement_query(requirement),
            "Implementation tasks corresponding to the following design decisions:",
        ]

        for passage in design_evidence:
            parts.append(passage["text"])

        return "\n".join(parts)


    # ============================================================
    # LLM SEMANTIC ASSESSMENT
    # ============================================================

    SYSTEM_PROMPT = """
    You are an expert software requirements and design reviewer.

    Assess whether the implementation tasks semantically align with the
    design for one specific bug-fix condition.

    Use only the supplied requirement and evidence passages. Do not assume
    that omitted information exists elsewhere in the repository.

    Classify the relationship using exactly one label:

    ALIGNED:
    The tasks correctly translate the relevant design decisions into
    implementation steps and cover the important aspects of the condition.

    PARTIALLY_ALIGNED:
    The tasks implement some, but not all, important aspects of the design
    or condition.

    NOT_IMPLEMENTED_IN_TASKS:
    The design adequately addresses the condition, but the retrieved task
    evidence contains no corresponding implementation task. Use this only
    when the evidence supports a genuine omission; otherwise use UNVERIFIABLE.

    DESIGN_TASK_MISMATCH:
    The tasks contradict the design or propose materially different
    implementation logic.

    INCOMPLETE_DESIGN:
    The design evidence does not adequately specify how the condition
    should be addressed. Do not use this merely because retrieval returned
    few passages.

    UNVERIFIABLE:
    The available evidence is insufficient to make a reliable judgment.

    Important rules:
    - Explicit references are traceability evidence, not proof of alignment.
    - A shared identifier or keyword is not sufficient to establish alignment.
    - Compare behaviour, data sources, conditions, constraints, filtering,
    error handling, and expected outcomes where relevant.
    - Do not penalize tasks for adding compatible implementation details.
    - Distinguish missing evidence from evidence of absence.
    - Explain which design decisions are preserved, omitted, or contradicted.
    - Return valid JSON only.
    """


    def call_llm(
        api_key,
        model,
        base_url,
        requirement,
        design_evidence,
        task_evidence,
        design_trace,
        task_trace,
        max_retries=3,
    ):
        url = base_url.rstrip("/") + "/chat/completions"

        payload = {
            "model": model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps({
                        "requirement": requirement,
                        "design_explicit_traceability": design_trace,
                        "tasks_explicit_traceability": task_trace,
                        "design_evidence": design_evidence,
                        "tasks_evidence": task_evidence,
                        "required_output_schema": {
                            "label": "one allowed label",
                            "explanation": "concise evidence-based explanation",
                            "design_assessment": "how design addresses condition",
                            "task_assessment": "how tasks implement the design",
                            "missing_aspects": ["list of omissions"],
                            "contradictions": ["list of contradictions"],
                            "preserved_design_decisions": ["list"],
                            "confidence": "number from 0 to 1",
                        },
                    }, ensure_ascii=False),
                },
            ],
        }

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        last_error = None

        for attempt in range(max_retries):
            try:
                response = requests.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=120,
                )

                if response.status_code >= 400:
                    raise RuntimeError(
                        f"LLM API error {response.status_code}: "
                        f"{response.text[:2000]}"
                    )

                data = response.json()
                content = data["choices"][0]["message"]["content"]
                result = json.loads(content)

                label = str(result.get("label", "")).upper().strip()
                if label not in LABELS:
                    raise ValueError(
                        f"Unexpected classification label: {label}"
                    )

                confidence = result.get("confidence")
                try:
                    confidence = float(confidence)
                    confidence = max(0.0, min(1.0, confidence))
                except (TypeError, ValueError):
                    confidence = None

                return {
                    "label": label,
                    "explanation": result.get("explanation", ""),
                    "design_assessment": result.get(
                        "design_assessment", ""
                    ),
                    "task_assessment": result.get(
                        "task_assessment", ""
                    ),
                    "missing_aspects": result.get(
                        "missing_aspects", []
                    ),
                    "contradictions": result.get(
                        "contradictions", []
                    ),
                    "preserved_design_decisions": result.get(
                        "preserved_design_decisions", []
                    ),
                    "confidence": confidence,
                    "model": model,
                }

            except Exception as error:
                last_error = error
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)

        raise RuntimeError(f"LLM assessment failed: {last_error}")


    # ============================================================
    # SERIALIZATION HELPERS
    # ============================================================

    def compact_evidence(passages):
        return [
            {
                "passage_id": p["passage_id"],
                "heading": p["heading"],
                "start_line": p["start_line"],
                "end_line": p["end_line"],
                "rrf_rank": p.get("rrf_rank"),
                "rrf_score": p.get("rrf_score"),
                "text": p["text"],
            }
            for p in passages
        ]


    # ============================================================
    # MAIN
    # ============================================================

    def main():
        parser = argparse.ArgumentParser(
            description=(
                "Assess semantic alignment between bugfix.md, "
                "design.md, and tasks.md."
            )
        )

        parser.add_argument("--repo", default=DEFAULT_REPO)
        parser.add_argument("--commit", default=DEFAULT_COMMIT)
        parser.add_argument("--spec-dir", default=DEFAULT_SPEC_DIR)
        parser.add_argument("--output", default=DEFAULT_OUTPUT)
        parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
        parser.add_argument(
            "--model",
            default=os.getenv("OPENAI_MODEL", DEFAULT_MODEL),
        )
        parser.add_argument(
            "--base-url",
            default=os.getenv("OPENAI_BASE_URL", DEFAULT_BASE_URL),
        )
        parser.add_argument(
            "--no-embeddings",
            action="store_true",
            help="Disable sentence-transformer embeddings.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Process only the first N requirements (0 = all).",
        )
        parser.add_argument(
            "--sleep",
            type=float,
            default=0.5,
            help="Pause between LLM requests.",
        )

        args = parser.parse_args()

        api_key = os.getenv("Postdoc_API_KEY")
        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is not set. Set it as an environment "
                "variable before running this script."
            )

        if args.top_k < 1:
            raise ValueError("--top-k must be at least 1")

        print("=" * 70)
        print("BUGFIX DESIGN-TASK SEMANTIC ALIGNMENT")
        print("=" * 70)
        print(f"Repository : {args.repo}")
        print(f"Commit     : {args.commit}")
        print(f"Spec       : {args.spec_dir}")
        print(f"LLM model  : {args.model}")
        print(f"Top-k      : {args.top_k}")

        # Download source documents.
        print("\n[1/6] Downloading source documents...")

        bugfix = download_github_file(
            args.repo, args.commit, f"{args.spec_dir}/bugfix.md"
        )
        design = download_github_file(
            args.repo, args.commit, f"{args.spec_dir}/design.md"
        )
        tasks = download_github_file(
            args.repo, args.commit, f"{args.spec_dir}/tasks.md"
        )

        # Extract requirements.
        print("[2/6] Extracting X.X conditions...")
        requirements = extract_requirements(bugfix)

        if not requirements:
            raise RuntimeError(
                "No X.X conditions found in bugfix.md. "
                "Check the document's numbering format."
            )

        if args.limit > 0:
            requirements = requirements[:args.limit]

        print(f"  Requirements: {len(requirements)}")

        # Segment design and tasks.
        print("[3/6] Segmenting design.md and tasks.md...")
        design_passages = segment_markdown(design, "design")
        task_passages = segment_markdown(tasks, "tasks")

        print(f"  Design passages: {len(design_passages)}")
        print(f"  Task passages  : {len(task_passages)}")

        if not design_passages or not task_passages:
            raise RuntimeError(
                "No passages extracted from design.md or tasks.md."
            )

        # Build retrievers.
        print("[4/6] Building hybrid retrieval indexes...")
        use_embeddings = not args.no_embeddings

        design_retriever = HybridRetriever(
            design_passages,
            use_embeddings=use_embeddings,
        )
        task_retriever = HybridRetriever(
            task_passages,
            use_embeddings=use_embeddings,
        )

        # Explicit references, retained separately from semantics.
        design_refs = extract_explicit_references(design)
        task_refs = extract_explicit_references(tasks)

        # Per-condition retrieval and LLM assessment.
        print("[5/6] Retrieving evidence and assessing alignment...")

        results = []

        for index, requirement in enumerate(requirements, 1):
            req_id = requirement["requirement_id"]

            print(
                f"\n  [{index}/{len(requirements)}] "
                f"Requirement {req_id}"
            )

            # Retrieve design passages from the condition.
            design_query = build_requirement_query(requirement)
            selected_design = design_retriever.select_mmr(
                design_query,
                top_k=args.top_k,
            )

            # Retrieve tasks using both condition and design evidence.
            task_query = build_task_query(
                requirement,
                selected_design,
            )
            selected_tasks = task_retriever.select_mmr(
                task_query,
                top_k=args.top_k,
            )

            design_trace = design_refs.get(req_id, [])
            task_trace = task_refs.get(req_id, [])

            print(
                f"    Design evidence: {len(selected_design)} passages; "
                f"task evidence: {len(selected_tasks)} passages"
            )

            try:
                assessment = call_llm(
                    api_key=api_key,
                    model=args.model,
                    base_url=args.base_url,
                    requirement=requirement,
                    design_evidence=compact_evidence(selected_design),
                    task_evidence=compact_evidence(selected_tasks),
                    design_trace=design_trace,
                    task_trace=task_trace,
                )

            except Exception as error:
                assessment = {
                    "label": "UNVERIFIABLE",
                    "explanation": (
                        "The LLM assessment could not be completed: "
                        + str(error)
                    ),
                    "design_assessment": "",
                    "task_assessment": "",
                    "missing_aspects": [],
                    "contradictions": [],
                    "preserved_design_decisions": [],
                    "confidence": None,
                    "model": args.model,
                    "assessment_error": str(error),
                }

            results.append({
                "requirement_id": req_id,
                "requirement_text": requirement["requirement_text"],
                "bugfix_location": requirement["bugfix_location"],

                "explicit_traceability": {
                    "design": {
                        "explicit": len(design_trace) > 0,
                        "locations": design_trace,
                    },
                    "tasks": {
                        "explicit": len(task_trace) > 0,
                        "locations": task_trace,
                    },
                },

                "design_evidence": compact_evidence(selected_design),
                "tasks_evidence": compact_evidence(selected_tasks),
                "semantic_alignment": assessment,
            })

            print(f"    Result: {assessment['label']}")

            if args.sleep > 0 and index < len(requirements):
                time.sleep(args.sleep)

        # Summary.
        print("\n[6/6] Saving results...")

        counts = {label: 0 for label in LABELS}
        for item in results:
            label = item["semantic_alignment"]["label"]
            counts[label] = counts.get(label, 0) + 1

        output_data = {
            "metadata": {
                "repository": args.repo,
                "commit": args.commit,
                "spec_directory": args.spec_dir,
                "analysis_type": "design_task_semantic_alignment",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "llm_model": args.model,
                "retrieval": {
                    "word_tfidf": {
                        "ngram_range": [1, 2],
                        "sublinear_tf": True,
                        "max_features": 150000,
                    },
                    "character_tfidf": {
                        "analyzer": "char_wb",
                        "ngram_range": [3, 5],
                        "max_features": 150000,
                    },
                    "sentence_embeddings": (
                        "sentence-transformers/all-MiniLM-L6-v2"
                        if use_embeddings
                        else "disabled"
                    ),
                    "rrf_k": RRF_K,
                    "candidate_pool_multiplier": CANDIDATE_MULTIPLIER,
                    "mmr_lambda": MMR_LAMBDA,
                    "top_k": args.top_k,
                    "max_sentences_per_passage": MAX_SENTENCES_PER_PASSAGE,
                },
                "source_files": [
                    "bugfix.md",
                    "design.md",
                    "tasks.md",
                ],
            },
            "summary": {
                "total_requirements": len(results),
                "label_counts": counts,
            },
            "requirements": results,
        }

        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with output_path.open("w", encoding="utf-8") as file:
            json.dump(output_data, file, indent=2, ensure_ascii=False)

        print("\n" + "=" * 70)
        print("SEMANTIC ALIGNMENT SUMMARY")
        print("=" * 70)
        print(f"Requirements assessed: {len(results)}")

        for label in LABELS:
            print(f"{label:28s}: {counts[label]}")

        print(f"\nSaved JSON: {output_path.resolve()}")
        print("=" * 70)


    if __name__ == "__main__":
        main()
