"""Path helpers for the project-wide Code UI."""

from pathlib import Path
from datetime import datetime, timezone
import hashlib
import subprocess
import uuid


def execution_evidence(
    filename: str, source: str, source_after: str | None,
    result: subprocess.CompletedProcess[str],
) -> dict[str, object]:
    """Describe a completed execution without equating exit status with test coverage."""
    normalized = source.replace('\r\n', '\n').replace('\r', '\n')
    normalized_after = source_after.replace('\r\n', '\n').replace('\r', '\n') if source_after is not None else None
    return {
        'execution_id': uuid.uuid4().hex,
        'filename': filename,
        'source_sha256': hashlib.sha256(normalized.encode('utf-8')).hexdigest(),
        'hash_format': 'UTF-8 source with normalized LF newlines',
        'source_unchanged': normalized == normalized_after,
        'finished_at': datetime.now(timezone.utc).isoformat(),
        'returncode': result.returncode,
        'stdout': result.stdout,
        'stderr': result.stderr,
        'verification': 'Process result only; functional coverage depends on the assertions actually executed.',
    }


def resolve_project_file(project_root: Path, relative_path: str) -> Path:
    """Resolve a relative IDE path without allowing it to escape the project."""
    raw_path = str(relative_path or '').strip()
    if not raw_path:
        return Path(project_root).resolve()

    normalized = raw_path.replace('\\', '/')
    candidate_path = Path(normalized)
    if candidate_path.is_absolute() or candidate_path.drive:
        raise ValueError('absolute paths are not allowed')

    root = Path(project_root).resolve()
    target = (root / normalized).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError('path must stay inside the project directory') from exc
    return target
