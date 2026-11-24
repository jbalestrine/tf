"""
Repository RAG Engine for MasterChief Echo AI Copilot.
Indexes code, markdown, and configuration files locally using ChromaDB,
and provides semantic snippet retrieval for code and script generation.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("rag_engine")

_EXCLUDE_DIRS = {
    ".git", ".venv", "venv", "venv310", "__pycache__", "node_modules",
    "build", "dist", "data", "logs", "backup", "backups", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".tox", "htmlcov", ".cache",
    ".masterchief-runtime", "models", "uploads", ".claude",
}

_EXCLUDE_EXTS = {
    ".gguf", ".bin", ".exe", ".dll", ".zip", ".tar.gz", ".tar", ".gz",
    ".key", ".pem", ".pfx", ".p12", ".sqlite", ".sqlite3", ".db", ".log",
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".svg", ".lock",
}

_INCLUDE_EXTS = {
    ".py", ".ps1", ".sh", ".bash", ".json", ".yaml", ".yml",
    ".tf", ".hcl", ".html", ".css", ".js", ".md", ".txt",
}


class RepoRAGEngine:
    """Indexes and retrieves repository source code and documentation."""

    def __init__(self, root_dir: str | Path = "."):
        self.root_dir = Path(root_dir).resolve()
        self.index_dir = self.root_dir / "data" / "chroma_repo_index"
        self.state_file = self.index_dir / "indexed_hashes.json"
        self._lock = threading.RLock()
        self._chroma_client = None
        self._collection = None
        self._init_chroma()

    def _init_chroma(self) -> None:
        self.index_dir.mkdir(parents=True, exist_ok=True)
        try:
            import chromadb
            from chromadb.config import Settings
            self._chroma_client = chromadb.PersistentClient(
                path=str(self.index_dir),
                settings=Settings(anonymized_telemetry=False)
            )
            self._collection = self._chroma_client.get_or_create_collection(
                name="masterchief_repo_code",
                metadata={"hnsw:space": "cosine"}
            )
        except Exception as exc:
            logger.warning("ChromaDB initialization failed: %s; using local fallback", exc)
            self._chroma_client = None
            self._collection = None

    def _load_hashes(self) -> Dict[str, str]:
        if self.state_file.exists():
            try:
                return json.loads(self.state_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _save_hashes(self, hashes: Dict[str, str]) -> None:
        try:
            self.state_file.write_text(json.dumps(hashes, indent=2), encoding="utf-8")
        except Exception:
            pass

    def is_eligible_file(self, rel_path: Path) -> bool:
        if any(part.casefold() in _EXCLUDE_DIRS for part in rel_path.parts[:-1]):
            return False
        ext = rel_path.suffix.casefold()
        if ext in _EXCLUDE_EXTS or ext not in _INCLUDE_EXTS:
            return False
        name = rel_path.name.casefold()
        if name.startswith(".env") or "secret" in name or "backup" in name:
            return False
        try:
            full = self.root_dir / rel_path
            if full.stat().st_size > 120_000:
                return False
        except Exception:
            return False
        return True

    def chunk_file(self, content: str, max_chars: int = 1400, max_chunks: int = 4) -> List[str]:
        """Split code/text files into logical character chunks, capping at max_chunks."""
        if not content:
            return []
        chunks = []
        lines = content.splitlines(keepends=True)
        current = []
        current_len = 0

        for line in lines:
            current.append(line)
            current_len += len(line)
            if current_len >= max_chars:
                chunk_str = "".join(current).strip()
                if chunk_str:
                    chunks.append(chunk_str)
                if len(chunks) >= max_chunks:
                    return chunks
                current = []
                current_len = 0

        if current and len(chunks) < max_chunks:
            rem = "".join(current).strip()
            if rem:
                chunks.append(rem)
        return chunks or [content[:max_chars]]

    def reindex_repo(self, force: bool = False) -> Dict[str, Any]:
        """Scan repository files, chunk, embed, and store in the Chroma vector collection."""
        with self._lock:
            start_t = time.perf_counter()
            hashes = {} if force else self._load_hashes()
            new_hashes = {}
            indexed_count = 0
            chunks_total = 0

            documents = []
            metadatas = []
            ids = []

            for root, dirs, files in os.walk(self.root_dir, followlinks=False):
                current_p = Path(root)
                dirs[:] = [d for d in dirs if d.casefold() not in _EXCLUDED_DIRS(current_p)]
                for f in files:
                    full_p = current_p / f
                    rel_p = full_p.relative_to(self.root_dir)
                    if not self.is_eligible_file(rel_p):
                        continue

                    try:
                        content = full_p.read_text(encoding="utf-8", errors="replace")
                    except Exception:
                        continue

                    file_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
                    new_hashes[str(rel_p)] = file_hash

                    # Skip unchanged files if not forced
                    if not force and hashes.get(str(rel_p)) == file_hash:
                        continue

                    chunks = self.chunk_file(content)
                    for ci, chunk in enumerate(chunks):
                        doc_id = f"{rel_p.as_posix()}#chunk{ci}"
                        documents.append(f"File: {rel_p.as_posix()}\n\n{chunk}")
                        metadatas.append({
                            "path": rel_p.as_posix(),
                            "filename": rel_p.name,
                            "ext": rel_p.suffix.lower(),
                            "chunk_index": ci,
                        })
                        ids.append(doc_id)
                        chunks_total += 1

                    indexed_count += 1

            if self._collection is not None and documents:
                # Add in batches of 100 to stay within Chroma limits
                batch_size = 100
                for i in range(0, len(documents), batch_size):
                    end = min(i + batch_size, len(documents))
                    self._collection.upsert(
                        documents=documents[i:end],
                        metadatas=metadatas[i:end],
                        ids=ids[i:end],
                    )

            self._save_hashes(new_hashes)
            dur_ms = round((time.perf_counter() - start_t) * 1000, 1)
            return {
                "ok": True,
                "files_scanned": len(new_hashes),
                "files_updated": indexed_count,
                "chunks_indexed": chunks_total,
                "duration_ms": dur_ms,
                "backend": "chromadb" if self._collection else "sqlite_fallback",
            }

    def retrieve_repo_context(self, query: str, max_results: int = 4) -> str:
        """Fetch the most relevant code and documentation snippets for a given query."""
        if not query or not query.strip():
            return ""

        query_clean = query.strip()
        snippets = []

        if self._collection is not None:
            try:
                res = self._collection.query(
                    query_texts=[query_clean],
                    n_results=min(max_results, 8),
                )
                docs = (res.get("documents") or [[]])[0]
                metas = (res.get("metadatas") or [[]])[0]
                for doc, meta in zip(docs, metas):
                    path = meta.get("path", "unknown")
                    snippets.append(f"### Relevant File: `{path}`\n```\n{doc}\n```")
            except Exception as exc:
                logger.warning("Chroma query failed: %s; falling back to lexical search", exc)

        # Lexical fallback if Chroma returned nothing or is unavailable
        if not snippets:
            words = [w for w in re.findall(r"[a-zA-Z0-9_-]{3,}", query_clean.lower()) if w not in {"the", "and", "how", "what", "write", "create"}]
            if words:
                matches = 0
                for root, dirs, files in os.walk(self.root_dir):
                    current_p = Path(root)
                    dirs[:] = [d for d in dirs if d.casefold() not in _EXCLUDED_DIRS(current_p)]
                    for f in files:
                        full_p = current_p / f
                        rel_p = full_p.relative_to(self.root_dir)
                        if not self.is_eligible_file(rel_p):
                            continue
                        name_low = rel_p.name.lower()
                        if any(w in name_low for w in words):
                            try:
                                text = full_p.read_text(encoding="utf-8", errors="replace")[:1200]
                                snippets.append(f"### Reference: `{rel_p.as_posix()}`\n```\n{text}\n```")
                                matches += 1
                                if matches >= max_results:
                                    break
                            except Exception:
                                pass
                    if matches >= max_results:
                        break

        if not snippets:
            return ""

        return "=== MASTERCHIEF REPOSITORY CONTEXT (SOURCE OF TRUTH) ===\n" + "\n\n".join(snippets) + "\n=======================================================\n"


def _EXCLUDED_DIRS(p: Path) -> set[str]:
    return _EXCLUDE_DIRS


_global_rag_engine: Optional[RepoRAGEngine] = None


def get_rag_engine(root_dir: str | Path = ".") -> RepoRAGEngine:
    global _global_rag_engine
    if _global_rag_engine is None:
        _global_rag_engine = RepoRAGEngine(root_dir)
    return _global_rag_engine


def retrieve_repo_context(query: str, max_results: int = 4, root_dir: str | Path = ".") -> str:
    """Convenience helper for RAG context injection."""
    return get_rag_engine(root_dir).retrieve_repo_context(query, max_results=max_results)
