"""
Persistent Memory and Continuous Learning Manager for Echo AI Copilot.
Combines persistent SQLite storage and ChromaDB vector search to remember
user preferences, facts, rules, and corrections across sessions.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("memory_manager")


class EchoMemoryManager:
    """Manages persistent facts, rules, and continuous learning for Echo."""

    def __init__(self, db_path: str | Path = "data/echo_persistent_memory.sqlite3", chroma_path: str | Path = "data/chroma_memory"):
        self.db_path = ":memory:" if str(db_path) == ":memory:" else Path(db_path).resolve()
        self.chroma_path = None if str(db_path) == ":memory:" else Path(chroma_path).resolve()
        self._memory_conn = None
        self._lock = threading.RLock()
        self._init_sqlite()
        self._collection = None
        if self.chroma_path is not None:
            self._init_chroma()

    def _connect(self) -> sqlite3.Connection:
        if self._memory_conn is not None:
            return self._memory_conn
        return sqlite3.connect(self.db_path)

    def _init_sqlite(self) -> None:
        if self.db_path == ":memory:":
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS echo_memories (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    fact TEXT NOT NULL,
                    source TEXT,
                    created_at TEXT NOT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_mem_user ON echo_memories(user_id)")
            conn.commit()

    def _init_chroma(self) -> None:
        self.chroma_path.mkdir(parents=True, exist_ok=True)
        try:
            import chromadb
            from chromadb.config import Settings
            client = chromadb.PersistentClient(path=str(self.chroma_path), settings=Settings(anonymized_telemetry=False))
            self._collection = client.get_or_create_collection(
                name="echo_user_memories",
                metadata={"hnsw:space": "cosine"}
            )
        except Exception as exc:
            logger.warning("ChromaDB memory store failed: %s; using SQLite only", exc)
            self._collection = None

    def add_memory(
        self,
        user_id: str,
        fact: str,
        category: str = "general",
        session_id: str = "default",
        source: str = "conversation",
    ) -> Dict[str, Any]:
        """Save a new persistent memory entry."""
        clean_fact = fact.strip()
        if not clean_fact:
            raise ValueError("Fact cannot be empty.")

        mem_id = f"mem_{uuid.uuid4().hex[:12]}"
        created_at = datetime.now(timezone.utc).isoformat()

        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO echo_memories (id, user_id, session_id, category, fact, source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (mem_id, user_id, session_id, category, clean_fact, source, created_at),
            )
            conn.commit()

        if self._collection is not None:
            try:
                self._collection.upsert(
                    ids=[mem_id],
                    documents=[clean_fact],
                    metadatas=[{"user_id": user_id, "session_id": session_id, "category": category}],
                )
            except Exception as exc:
                logger.warning("Failed to store memory in Chroma: %s", exc)

        return {
            "id": mem_id,
            "user_id": user_id,
            "session_id": session_id,
            "category": category,
            "fact": clean_fact,
            "created_at": created_at,
        }

    def save_memory(self, user: str = "default", session_id: str = "default", fact: str = "", category: str = "general", **kwargs) -> Dict[str, Any]:
        """Convenience alias for add_memory."""
        user_id = kwargs.get("user_id", user)
        return self.add_memory(user_id=user_id, fact=fact, category=category, session_id=session_id)

    def recall_relevant(self, query: str, user: str = "default", limit: int = 5, **kwargs) -> List[Dict[str, Any]]:
        """Convenience alias for retrieve_relevant_memories."""
        user_id = kwargs.get("user_id", user)
        return self.retrieve_relevant_memories(user_id=user_id, query=query, limit=limit)

    def retrieve_relevant_memories(self, user_id: str, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        """Retrieve the most relevant past memories and preferences for a user."""
        if not query or not query.strip():
            return self.list_memories(user_id=user_id, limit=limit)

        memories = []
        # Try semantic search via ChromaDB
        if self._collection is not None:
            try:
                results = self._collection.query(
                    query_texts=[query.strip()],
                    n_results=limit,
                    where={"user_id": user_id} if user_id != "all" else None,
                )
                ids = (results.get("ids") or [[]])[0]
                docs = (results.get("documents") or [[]])[0]
                metas = (results.get("metadatas") or [[]])[0]
                for mid, doc, meta in zip(ids, docs, metas):
                    memories.append({
                        "id": mid,
                        "fact": doc,
                        "category": meta.get("category", "general"),
                        "session_id": meta.get("session_id", "default"),
                    })
            except Exception as exc:
                logger.warning("Chroma memory query failed: %s; falling back to SQLite", exc)

        # SQLite fallback if vector search returned nothing
        if not memories:
            with self._lock, self._connect() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, user_id, session_id, category, fact, created_at FROM echo_memories WHERE user_id = ? OR user_id = 'default' ORDER BY created_at DESC LIMIT ?",
                    (user_id, limit),
                )
                for row in cursor.fetchall():
                    memories.append(dict(row))

        return memories

    def format_memory_prompt(self, user_id: str, query: str, limit: int = 5) -> str:
        """Format retrieved memories into a clean system instruction block."""
        mems = self.retrieve_relevant_memories(user_id, query, limit=limit)
        if not mems:
            return ""
        lines = ["=== RECALLED MEMORIES & USER PREFERENCES ==="]
        for m in mems:
            lines.append(f"• [{m.get('category', 'fact')}] {m.get('fact')}")
        lines.append("============================================\n")
        return "\n".join(lines)

    def extract_and_learn(
        self,
        user_id: str = "default",
        session_id: str = "default",
        user_message: str = "",
        assistant_response: str = "",
        **kwargs
    ) -> List[Dict[str, Any]]:
        """Continuous learning: inspect conversation turn and extract rules/preferences."""
        user_id = kwargs.get("user", user_id)
        text = user_message.strip()
        learned = []

        # Pattern 1: User name preference ("my name is ...", "call me ...")
        m = re.search(r"\b(?:my name is|call me|i am called)\s+([A-Za-z0-9_-]+)", text, re.IGNORECASE)
        if m:
            fact = f"User preference: User's name is {m.group(1).strip()}."
            learned.append(self.add_memory(user_id, fact, category="identity", session_id=session_id))

        # Pattern 2: Explicit rules ("always use...", "never do...", "make sure to...")
        m = re.search(r"\b(always\s+use|never\s+use|always\s+generate|make\s+sure\s+to|i\s+prefer)\s+([^.!?\n]+)", text, re.IGNORECASE)
        if m:
            fact = f"Rule: {m.group(0).strip()}."
            learned.append(self.add_memory(user_id, fact, category="preference", session_id=session_id))

        # Pattern 3: Cloud / Infra preferences ("our subscription is...", "use resource group...")
        m = re.search(r"\b(?:our\s+subscription|default\s+subscription|target\s+subscription|use\s+rg|resource\s+group)\s*[:=]?\s*([^.!?\n]+)", text, re.IGNORECASE)
        if m:
            fact = f"Infrastructure configuration: {m.group(0).strip()}."
            learned.append(self.add_memory(user_id, fact, category="cloud", session_id=session_id))

        # Pattern 4: Corrections ("don't do that", "that's wrong", "instead of X do Y")
        if any(c in text.lower() for c in ["that's wrong", "incorrect", "instead of", "do not use", "don't use"]):
            fact = f"Correction given by user: {text[:160]}."
            learned.append(self.add_memory(user_id, fact, category="correction", session_id=session_id))

        return learned

    def list_memories(self, user_id: str = "admin", limit: int = 50, **kwargs) -> List[Dict[str, Any]]:
        user_id = kwargs.get("user", user_id)
        with self._lock, self._connect() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, user_id, session_id, category, fact, created_at FROM echo_memories WHERE user_id = ? OR user_id = 'default' ORDER BY created_at DESC LIMIT ?",
                (user_id, limit),
            )
            return [dict(row) for row in cursor.fetchall()]

    def delete_memory(self, memory_id: str) -> bool:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM echo_memories WHERE id = ?", (memory_id,))
            conn.commit()
        if self._collection is not None:
            try:
                self._collection.delete(ids=[memory_id])
            except Exception:
                pass
        return True


_global_memory_mgr: Optional[EchoMemoryManager] = None


def get_memory_manager(db_path: str = "data/echo_persistent_memory.sqlite3") -> EchoMemoryManager:
    global _global_memory_mgr
    if _global_memory_mgr is None:
        _global_memory_mgr = EchoMemoryManager(db_path)
    return _global_memory_mgr
