"""Idle-only reflection scheduler for the local Echo engine."""

from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable


_SECRET = re.compile(
    r"(?i)(api[_-]?key|token|password|secret|authorization)\s*[:=]\s*[^\s,;]+"
)


class ReflectionHeartbeat:
    def __init__(
        self,
        root_dir: str | Path,
        memory: Any,
        inference_lock: threading.Lock,
        generate: Callable[[str], str | None],
        interval_seconds: int = 3600,
        enabled: Callable[[], bool] | None = None,
    ):
        self.root_dir = Path(root_dir).resolve()
        self.memory = memory
        self.inference_lock = inference_lock
        self.generate = generate
        self.enabled = enabled
        self.interval_seconds = max(60, interval_seconds)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="echo-ai-heartbeat", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            self.reflect_if_idle()

    def reflect_if_idle(self) -> bool:
        if self.enabled is not None and not self.enabled():
            return False
        if not self.inference_lock.acquire(blocking=False):
            return False
        try:
            context = self._collect_context()
            if not context:
                return False
            reflection = self.generate(
                "You are Magi, the analytical and reflection subsystem of Echo Starlite for the "
                "MasterChief platform. Review this recent, sanitized MasterChief activity and "
                "learned memory; these AI/platform names never identify the human user. "
                "Write at most three concise, evidence-based observations, optimization ideas, or "
                "clearly labeled draft bug-fix suggestions. Do not execute actions or claim work was completed.\n\n"
                + context
            )
            if reflection and reflection.strip():
                self.memory.add_reflection(reflection.strip())
                return True
            return False
        finally:
            self.inference_lock.release()

    def _collect_context(self) -> str:
        lines: list[str] = []
        for path in sorted((self.root_dir / "logs").glob("*.log"))[:8]:
            try:
                tail = path.read_text(encoding="utf-8", errors="replace")[-3000:]
                tail = _SECRET.sub(r"\1=[REDACTED]", tail)
                error_lines = [line for line in tail.splitlines() if re.search(r"error|exception|warning|failed", line, re.I)]
                if error_lines:
                    lines.append(f"{path.name}:\n" + "\n".join(error_lines[-12:]))
            except OSError:
                continue
        for item in self.memory.recent_reflections(limit=1):
            lines.append("Previous reflection: " + item["content"][:1000])
        for item in self.memory.recent_memories(limit=5):
            lines.append(f"Recent learned memory ({item['category']}): {item['fact'][:500]}")
        return "\n\n".join(lines)[:2500]
