#!/usr/bin/env python3
"""Audit MasterChief background hooks, storage sizes, and engine.py overhead."""

import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] if Path(__file__).parent.name == "scripts" else Path.cwd()
ENGINE_FILE = ROOT / "masterchief" / "ai" / "engine.py"


def check_file_sizes() -> None:
    print("=== 1. BACKGROUND DATA & MEMORY STORES ===")
    targets = [
        "data/echo_conversations.db",
        "data/echo_memories.jsonl",
        "data/echo_memory_index.json",
        "data/training_dataset.jsonl",
        "data/echo_training/training_examples.jsonl",
        "data/echo_training/learned_patterns.json",
    ]
    for rel in targets:
        p = ROOT / rel
        if p.exists():
            kb = p.stat().st_size / 1024
            print(f"  [ACTIVE]  {rel:<45} ({kb:,.1f} KB)")
        else:
            print(f"  [MISSING] {rel}")


def audit_engine_hooks() -> None:
    print("\n=== 2. ENGINE.PY BACKGROUND CALLS & BUDGETS ===")
    if not ENGINE_FILE.exists():
        print(f"  Could not find {ENGINE_FILE}")
        return

    code = ENGINE_FILE.read_text(encoding="utf-8", errors="replace")

    # Check token budgets
    for match in re.finditer(r"^(_[A-Z_]+TOKEN_BUDGET\s*=\s*\d+)", code, re.M):
        print(f"  Budget: {match.group(1)}")

    # Scan for background subsystem calls inside engine.py
    hooks = {
        "Repo RAG Indexing/Search": r"get_repo_rag\(\)",
        "Memory Recall/Storage": r"get_memory\(\)",
        "Tool Schema Injection": r"TOOL_SCHEMAS",
        "JSON Grammar Enforcement": r"require_json_grammar",
        "Browser DOM Inspection": r"read_page_dom",
    }
    print("\n  Active Subsystem Hooks in engine.py:")
    for label, pattern in hooks.items():
        count = len(re.findall(pattern, code))
        status = f"{count} reference(s)" if count else "None"
        print(f"  - {label:<28}: {status}")


def benchmark_repo_rag_scan() -> None:
    print("\n=== 3. REPO RAG SCAN SPEED TEST ===")
    sys.path.insert(0, str(ROOT))
    try:
        t0 = time.perf_counter()
        from masterchief.ai.repo_rag import get_repo_rag
        rag = get_repo_rag()
        t_init = time.perf_counter() - t0

        t1 = time.perf_counter()
        _ = rag.search("engine.py max_tokens")
        t_search = time.perf_counter() - t1

        print(f"  Repo RAG init time  : {t_init:.3f}s")
        print(f"  Repo RAG search time: {t_search:.3f}s")
    except Exception as exc:
        print(f"  Skipped live RAG benchmark ({exc})")


def main() -> None:
    print(f"MasterChief Background Audit | Root: {ROOT}\n")
    check_file_sizes()
    audit_engine_hooks()
    benchmark_repo_rag_scan()
    print("\nAudit complete.")


if __name__ == "__main__":
    main()
