"""Local episodic memory and conversation history for Echo."""

from __future__ import annotations

import math
import logging
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]{1,}", re.IGNORECASE)
_USER_NAME_RE = re.compile(
    r"\bmy\s+name\s+is\s+([A-Za-z][A-Za-z'-]*(?:\s+(?!and\b|but\b|i\b)[A-Za-z][A-Za-z'-]*){0,3})",
    re.IGNORECASE,
)
logger = logging.getLogger(__name__)


def extract_explicit_user_name(text: str) -> str | None:
    match = _USER_NAME_RE.search(text or "")
    return " ".join(match.group(1).split()) if match else None


class _ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


class AIMemory:
    """SQLite-backed memory with optional local Chroma semantic retrieval."""

    def __init__(self, root_dir: str | Path = ".", use_chroma: bool = True):
        self.root_dir = Path(root_dir).resolve()
        self.db_path = self.root_dir / "data" / "echo_ai_memory.sqlite3"
        self.chroma_path = self.root_dir / "data" / "chroma_ai_memory"
        self._lock = threading.RLock()
        self._collection = None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()
        if use_chroma:
            self._initialize_chroma()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10, factory=_ClosingConnection)
        conn.row_factory = sqlite3.Row
        return conn

    def _initialize(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS ai_memories (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    fact TEXT NOT NULL,
                    normalized_fact TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(user_id, normalized_fact)
                );
                CREATE INDEX IF NOT EXISTS idx_ai_memories_user_time
                    ON ai_memories(user_id, created_at);
                CREATE TABLE IF NOT EXISTS ai_turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ai_turns_session
                    ON ai_turns(user_id, session_id, id);
                CREATE TRIGGER IF NOT EXISTS trg_ai_turns_valid_role_insert
                BEFORE INSERT ON ai_turns
                WHEN NEW.role NOT IN ('user', 'assistant')
                BEGIN
                    SELECT RAISE(ABORT, 'ai_turns.role must be user or assistant');
                END;
                CREATE TRIGGER IF NOT EXISTS trg_ai_turns_valid_role_update
                BEFORE UPDATE OF role ON ai_turns
                WHEN NEW.role NOT IN ('user', 'assistant')
                BEGIN
                    SELECT RAISE(ABORT, 'ai_turns.role must be user or assistant');
                END;
                CREATE TABLE IF NOT EXISTS ai_reflections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'new'
                );
                """
            )

    def _initialize_chroma(self) -> None:
        try:
            import chromadb

            self.chroma_path.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=str(self.chroma_path))
            self._collection = client.get_or_create_collection(
                "echo_episodic_memory", metadata={"hnsw:space": "cosine"}
            )
        except ImportError:
            self._collection = None
        except Exception as exc:
            logger.warning("Chroma memory initialization failed; using SQLite retrieval: %s", exc)
            self._collection = None

    def add_memory(self, user_id: str, fact: str, category: str = "lesson") -> bool:
        clean = " ".join((fact or "").split()).strip()
        if not clean:
            return False
        normalized = clean.casefold()
        memory_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{user_id}:{normalized}").hex
        created_at = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO ai_memories(id,user_id,category,fact,normalized_fact,created_at)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(user_id,normalized_fact) DO UPDATE SET
                     category=excluded.category, fact=excluded.fact, created_at=excluded.created_at""",
                (memory_id, user_id, category, clean, normalized, created_at),
            )
        if self._collection is not None:
            try:
                self._collection.upsert(
                    ids=[memory_id],
                    documents=[clean],
                    metadatas=[{"user_id": user_id, "category": category}],
                )
            except Exception as exc:
                logger.warning("Chroma memory upsert failed; SQLite copy remains available: %s", exc)
        return True

    def remember_turn(self, user_id: str, session_id: str, user_text: str, assistant_text: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.executemany(
                "INSERT INTO ai_turns(user_id,session_id,role,content,created_at) VALUES(?,?,?,?,?)",
                [
                    (user_id, session_id, "user", user_text, now),
                    (user_id, session_id, "assistant", assistant_text, now),
                ],
            )
        self._learn_explicit_fact(user_id, user_text)

    def remember_assistant_turn(self, user_id: str, session_id: str, assistant_text: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO ai_turns(user_id,session_id,role,content,created_at) VALUES(?,?,?,?,?)",
                (user_id, session_id, "assistant", assistant_text, datetime.now(timezone.utc).isoformat()),
            )

    def recent_turns(self, user_id: str, session_id: str, limit: int = 12) -> list[dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT role,content FROM ai_turns
                   WHERE user_id=? AND session_id=?
                     AND role IN ('user', 'assistant')
                   ORDER BY id DESC LIMIT ?""",
                (user_id, session_id, max(1, limit)),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def google_sessions(self, user_id: str) -> list[dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT session_id, MAX(created_at) AS updated_at,
                          (SELECT content FROM ai_turns AS first_turn
                           WHERE first_turn.user_id = ai_turns.user_id
                             AND first_turn.session_id = ai_turns.session_id
                             AND first_turn.role = 'user' ORDER BY id LIMIT 1) AS title
                   FROM ai_turns WHERE user_id = ? AND session_id LIKE 'google:%'
                   GROUP BY session_id ORDER BY MAX(id) DESC LIMIT 100""",
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def relevant_memories(
        self, user_id: str, query: str, limit: int = 6, *, include_default: bool = True
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id,category,fact,created_at FROM ai_memories
                   WHERE user_id = ? OR (user_id = 'default' AND ?)
                   ORDER BY created_at DESC LIMIT 500""",
                (user_id, include_default),
            ).fetchall()

        query_tokens = set(_TOKEN_RE.findall(query.casefold()))
        ranked: list[tuple[float, dict[str, Any]]] = []
        now = datetime.now(timezone.utc)
        for row in rows:
            item = dict(row)
            fact_tokens = set(_TOKEN_RE.findall(item["fact"].casefold()))
            overlap = len(query_tokens & fact_tokens) / max(1, len(query_tokens))
            try:
                age_days = max(
                    0.0,
                    (now - datetime.fromisoformat(item["created_at"])).total_seconds() / 86400,
                )
            except (TypeError, ValueError):
                age_days = 365.0
            recency = math.exp(-age_days / 90)
            score = overlap + 0.08 * recency
            ranked.append((score, item))

        if self._collection is not None and query_tokens:
            try:
                result = self._collection.query(
                    query_texts=[query],
                    n_results=min(limit, max(1, len(rows))),
                    where={"user_id": user_id},
                )
                vector_ids = (result.get("ids") or [[]])[0]
                vector_rank = {memory_id: rank for rank, memory_id in enumerate(vector_ids)}
                ranked = [
                    (score + 1 / (1 + vector_rank[item["id"]]), item)
                    if item["id"] in vector_rank else (score, item)
                    for score, item in ranked
                ]
            except Exception as exc:
                logger.warning("Chroma memory query failed; using recency and keyword ranking: %s", exc)

        ranked.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in ranked[:limit]]

    def memory_prompt(self, user_id: str, query: str, *, include_default: bool = True) -> str:
        with self._connect() as conn:
            profile_rows = conn.execute(
                """SELECT category,fact FROM ai_memories
                   WHERE (user_id = ? OR (user_id = 'default' AND ?)) AND category='profile'
                   ORDER BY created_at DESC LIMIT 10""",
                (user_id, include_default),
            ).fetchall()
        memories = [dict(row) for row in profile_rows]
        known_facts = {item["fact"].casefold() for item in memories}
        memories.extend(
            item for item in self.relevant_memories(user_id, query, include_default=include_default)
            if item["fact"].casefold() not in known_facts
        )
        lines = [
            "USER PROFILE (Facts about the human user, NOT Echo):",
            *(
                f"- [{item['category']}] {item['fact']}"
                for item in memories[:12]
            ),
        ]
        if not memories:
            lines.append("- No confirmed user profile or memory facts are stored.")
        return "\n".join(lines)

    def remember_explicit_facts(self, user_id: str, text: str) -> None:
        self._learn_explicit_fact(user_id, text)

    def _learn_explicit_fact(self, user_id: str, text: str) -> None:
        name = extract_explicit_user_name(text)
        if name:
            self.add_memory(user_id, f"My name is {name}", "profile")
            return
        patterns = (
            (r"\b(?:always|never|please remember|remember that|my preference is)\b", "preference"),
            (r"\b(?:that's wrong|that is wrong|correction:|instead,|don't do that|not just|"
             r"canned response|not responding|you keep)\b", "correction"),
            (r"\b(?:our architecture|we use|the project uses|the app uses)\b", "architecture"),
        )
        for pattern, category in patterns:
            if re.search(pattern, text, re.IGNORECASE):
                self.add_memory(user_id, text[:1000], category)
                return

    def add_reflection(self, content: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO ai_reflections(content,created_at) VALUES(?,?)",
                (content[:6000], datetime.now(timezone.utc).isoformat()),
            )

    def recent_reflections(self, limit: int = 5) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id,content,created_at,status FROM ai_reflections ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def recent_memories(self, limit: int = 5) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT user_id,category,fact,created_at FROM ai_memories ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_memories(self, user_id: str = "web_user", limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id,user_id,category,fact,created_at FROM ai_memories
                   WHERE user_id IN (?, 'default') ORDER BY created_at DESC LIMIT ?""",
                (user_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def clear_memories(self, user_id: str) -> int:
        with self._lock, self._connect() as conn:
            cursor = conn.execute("DELETE FROM ai_memories WHERE user_id=?", (user_id,))
            deleted = cursor.rowcount
        if self._collection is not None:
            try:
                self._collection.delete(where={"user_id": user_id})
            except Exception as exc:
                logger.warning("Chroma memory cleanup failed: %s", exc)
        return deleted


_instances: dict[str, AIMemory] = {}
_instances_lock = threading.Lock()


def get_memory(root_dir: str | Path = ".") -> AIMemory:
    key = str(Path(root_dir).resolve())
    with _instances_lock:
        if key not in _instances:
            _instances[key] = AIMemory(key)
        return _instances[key]
