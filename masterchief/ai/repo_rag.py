"""Codebase retrieval with function/class-aware chunks and a local lexical index."""

from __future__ import annotations

import os
import logging
import re
import threading
from collections import Counter
from pathlib import Path
from typing import Any


_IGNORED_DIRS = {
    ".git", ".venv", "venv", "venv310", "__pycache__", "dist", "build",
    "node_modules", ".pytest_cache", ".mypy_cache", ".tox", ".masterchief-runtime",
    "models", "uploads", "data", "logs", "backups",
}
_ALLOWED_SUFFIXES = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".css", ".json", ".yaml",
    ".yml", ".toml", ".ini", ".cfg", ".md", ".txt", ".tf", ".hcl", ".ps1", ".sh",
}
_SYMBOL = re.compile(r"(?m)^(?=(?:async\s+)?def\s+|class\s+|(?:export\s+)?(?:function|class)\s+)")
_WORDS = re.compile(r"[a-z0-9_./-]{2,}", re.IGNORECASE)
logger = logging.getLogger(__name__)


class RepoRAG:
    def __init__(self, root_dir: str | Path = ".", use_vector: bool = True):
        self.root_dir = Path(root_dir).resolve()
        self._lock = threading.RLock()
        self._chunks: list[dict[str, str]] = []
        self._indexed_at = 0.0
        self._vector_engine = None
        if use_vector:
            try:
                from managers.rag_engine import get_rag_engine

                self._vector_engine = get_rag_engine(self.root_dir)
            except Exception as exc:
                logger.warning("Vector repository index is unavailable; using local lexical retrieval: %s", exc)
                self._vector_engine = None

    @staticmethod
    def _chunk(text: str, max_chars: int = 2400) -> list[str]:
        if len(text) <= max_chars:
            return [text] if text.strip() else []
        starts = [match.start() for match in _SYMBOL.finditer(text)]
        if not starts:
            return [text[i:i + max_chars] for i in range(0, len(text), max_chars)]
        boundaries = [0] + starts + [len(text)]
        chunks: list[str] = []
        current = ""
        for left, right in zip(boundaries, boundaries[1:]):
            piece = text[left:right]
            if current and len(current) + len(piece) > max_chars:
                chunks.append(current)
                current = ""
            if len(piece) > max_chars:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.extend(piece[i:i + max_chars] for i in range(0, len(piece), max_chars))
            else:
                current += piece
        if current.strip():
            chunks.append(current)
        return chunks

    def reindex(self, use_embeddings: bool = False) -> dict[str, int]:
        chunks: list[dict[str, str]] = []
        files_count = 0
        for current, dirs, files in os.walk(self.root_dir, followlinks=False):
            current_path = Path(current)
            dirs[:] = [name for name in dirs if name.casefold() not in _IGNORED_DIRS]
            for name in files:
                path = current_path / name
                if path.suffix.casefold() == ".gguf" or path.suffix.casefold() not in _ALLOWED_SUFFIXES:
                    continue
                if name.casefold().startswith(".env") or "secret" in name.casefold():
                    continue
                try:
                    if path.stat().st_size > 250_000:
                        continue
                    content = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                files_count += 1
                rel_path = path.relative_to(self.root_dir).as_posix()
                chunks.extend(
                    {"path": rel_path, "content": part}
                    for part in self._chunk(content)
                )
        with self._lock:
            self._chunks = chunks
            self._indexed_at = __import__("time").time()
        vector_stats = None
        if use_embeddings and self._vector_engine is not None:
            try:
                vector_stats = self._vector_engine.reindex_repo()
            except Exception as exc:
                logger.warning("Vector repository reindex failed; lexical index is still usable: %s", exc)
                vector_stats = None
        return {
            "files_indexed": files_count,
            "chunks_indexed": len(chunks),
            "vector_indexed": bool(vector_stats and vector_stats.get("ok")),
        }

    def retrieve(self, query: str, top_k: int = 5) -> list[dict[str, str]]:
        if not query.strip():
            return []
        with self._lock:
            needs_index = not self._chunks
        if needs_index:
            self.reindex()
        query_words = set(_WORDS.findall(query.casefold()))
        scored: list[tuple[float, dict[str, str]]] = []
        if self._vector_engine is not None:
            try:
                collection = getattr(self._vector_engine, "_collection", None)
                if collection is not None and collection.count():
                    result = collection.query(
                        query_texts=[query],
                        n_results=min(max(1, top_k), collection.count()),
                    )
                    docs = (result.get("documents") or [[]])[0]
                    metadata = (result.get("metadatas") or [[]])[0]
                    for doc, meta in zip(docs, metadata):
                        path = meta.get("path", "unknown")
                        scored.append((1.0, {"path": path, "content": doc}))
            except Exception as exc:
                logger.warning("Vector repository query failed; falling back to lexical retrieval: %s", exc)
        with self._lock:
            chunks = list(self._chunks)
        for item in chunks:
            content_words = Counter(_WORDS.findall((item["path"] + " " + item["content"]).casefold()))
            overlap = sum(content_words[word] for word in query_words)
            if overlap:
                score = overlap / max(1, len(query_words))
                scored.append((score, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        unique = []
        seen = set()
        for _, item in scored:
            key = (item["path"], item["content"])
            if key not in seen:
                seen.add(key)
                unique.append(dict(item))
            if len(unique) >= max(1, top_k):
                break
        return unique

    def retrieve_context(self, query: str, top_k: int = 5) -> str:
        results = self.retrieve(query, top_k)
        if not results:
            return ""
        sections = ["Repository references (local source of truth):"]
        sections.extend(f"--- {item['path']} ---\n{item['content']}" for item in results)
        return "\n\n".join(sections)

    def safe_apply_edit(self, filepath: str, content: str) -> dict[str, Any]:
        target = (self.root_dir / filepath).resolve()
        if not target.is_relative_to(self.root_dir):
            raise ValueError("File path must remain inside the repository.")
        if target.suffix.casefold() == ".gguf":
            raise ValueError("Model files cannot be edited.")
        rel_parts = {part.casefold() for part in target.relative_to(self.root_dir).parts}
        if rel_parts & {".git", ".env", "venv", ".venv", "models"} or any(
            word in target.name.casefold() for word in ("secret", "credential", "private_key")
        ):
            raise ValueError("Protected configuration, credentials, and runtime paths cannot be edited.")
        backup_path = None
        if target.exists():
            backup_dir = self.root_dir / ".masterchief-runtime" / "ai-backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            rel = target.relative_to(self.root_dir)
            backup_path = backup_dir / f"{rel.as_posix().replace('/', '__')}.{__import__('time').time_ns()}.bak"
            backup_path.write_bytes(target.read_bytes())
        target.parent.mkdir(parents=True, exist_ok=True)
        temp_path = target.with_name(target.name + ".ai-tmp")
        try:
            temp_path.write_text(content, encoding="utf-8")
            os.replace(temp_path, target)
        finally:
            if temp_path.exists():
                temp_path.unlink()
        return {
            "path": target.relative_to(self.root_dir).as_posix(),
            "backup_path": backup_path.relative_to(self.root_dir).as_posix() if backup_path else None,
            "created": backup_path is None,
        }


_instances: dict[str, RepoRAG] = {}
_instances_lock = threading.Lock()


def get_repo_rag(root_dir: str | Path = ".") -> RepoRAG:
    key = str(Path(root_dir).resolve())
    with _instances_lock:
        if key not in _instances:
            _instances[key] = RepoRAG(key)
        return _instances[key]
