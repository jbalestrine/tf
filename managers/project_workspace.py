"""Persistence for local MasterChief project workspaces."""

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


WORKSPACE_STAGES = (
    'architecture',
    'build',
    'validate',
    'iac',
    'pipeline',
    'deploy',
    'observe',
)
STAGE_STATUSES = ('not_started', 'in_progress', 'blocked', 'done', 'skipped')
FRAMEWORKS = ('flask', 'fastapi', 'django', 'streamlit', 'node', 'other')
TARGETS = ('local', 'docker', 'azure', 'aws', 'gcp', 'other')
WORKSPACE_EVENT_TYPES = (
    'diagnostics_scan',
    'pipeline_run',
    'bundle_staged',
)
_SENSITIVE_METADATA_KEYS = ('secret', 'password', 'credential', 'token', 'private_key', 'output', 'log')


def _text(value, field, limit):
    if value is not None and not isinstance(value, str):
        raise ValueError(f'{field} must be text')
    cleaned = str(value or '').strip()
    if len(cleaned) > limit:
        raise ValueError(f'{field} must be {limit} characters or fewer')
    return cleaned


def _choice(value, field, allowed, default):
    if value is not None and not isinstance(value, str):
        raise ValueError(f'{field} must be text')
    cleaned = str(value or default).strip().lower()
    if cleaned not in allowed:
        raise ValueError(f'Unsupported {field}: {cleaned}')
    return cleaned


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def _event_now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


class ProjectWorkspaceStore:
    """Stores project metadata and stage progress in a local SQLite database."""

    def __init__(self, database_path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS project_workspaces (
                        id TEXT PRIMARY KEY,
                        owner_id TEXT NOT NULL,
                        name TEXT NOT NULL,
                        description TEXT NOT NULL,
                        repo_path TEXT NOT NULL,
                        framework TEXT NOT NULL,
                        target TEXT NOT NULL,
                        stages_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_project_workspaces_owner "
                    "ON project_workspaces(owner_id, updated_at DESC)"
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS project_workspace_events (
                        id TEXT PRIMARY KEY,
                        workspace_id TEXT NOT NULL,
                        owner_id TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        artifact_url TEXT NOT NULL,
                        metadata_json TEXT NOT NULL,
                        event_key TEXT,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (workspace_id) REFERENCES project_workspaces(id)
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_project_workspace_events_timeline "
                    "ON project_workspace_events(owner_id, workspace_id, created_at DESC)"
                )
                connection.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_project_workspace_events_key "
                    "ON project_workspace_events(owner_id, workspace_id, event_key) "
                    "WHERE event_key IS NOT NULL"
                )

    def _connect(self):
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _workspace(row):
        if row is None:
            return None
        return {
            'id': row['id'],
            'name': row['name'],
            'description': row['description'],
            'repo_path': row['repo_path'],
            'framework': row['framework'],
            'target': row['target'],
            'stages': json.loads(row['stages_json']),
            'created_at': row['created_at'],
            'updated_at': row['updated_at'],
        }

    def list_for_owner(self, owner_id):
        with closing(self._connect()) as connection:
            rows = connection.execute(
                'SELECT * FROM project_workspaces WHERE owner_id = ? '
                'ORDER BY updated_at DESC, name COLLATE NOCASE',
                (str(owner_id),),
            ).fetchall()
        return [self._workspace(row) for row in rows]

    def get_for_owner(self, owner_id, workspace_id):
        with closing(self._connect()) as connection:
            row = connection.execute(
                'SELECT * FROM project_workspaces WHERE id = ? AND owner_id = ?',
                (workspace_id, str(owner_id)),
            ).fetchone()
        return self._workspace(row)

    @staticmethod
    def _event(row):
        if row is None:
            return None
        return {
            'id': row['id'],
            'workspace_id': row['workspace_id'],
            'event_type': row['event_type'],
            'summary': row['summary'],
            'artifact_url': row['artifact_url'],
            'metadata': json.loads(row['metadata_json']),
            'created_at': row['created_at'],
        }

    def list_events(self, owner_id, workspace_id):
        with closing(self._connect()) as connection:
            workspace = connection.execute(
                'SELECT id FROM project_workspaces WHERE id = ? AND owner_id = ?',
                (workspace_id, str(owner_id)),
            ).fetchone()
            if workspace is None:
                return None
            rows = connection.execute(
                'SELECT * FROM project_workspace_events '
                'WHERE workspace_id = ? AND owner_id = ? '
                'ORDER BY created_at DESC, id DESC LIMIT 100',
                (workspace_id, str(owner_id)),
            ).fetchall()
        return [self._event(row) for row in rows]

    def record_event(
        self, owner_id, workspace_id, event_type, summary, artifact_url,
        metadata=None, event_key=None,
    ):
        workspace_id = _text(workspace_id, 'Workspace ID', 100)
        if not workspace_id:
            raise ValueError('Workspace ID is required')
        if not isinstance(event_type, str) or not event_type:
            raise ValueError('Event type is required')
        event_type = _choice(
            event_type, 'event type', WORKSPACE_EVENT_TYPES, WORKSPACE_EVENT_TYPES[0]
        )
        summary = _text(summary, 'Event summary', 300)
        if not summary:
            raise ValueError('Event summary is required')
        artifact_url = _text(artifact_url, 'Artifact URL', 500)
        if artifact_url and (
            not artifact_url.startswith('/')
            or artifact_url.startswith('//')
            or '\\' in artifact_url
        ):
            raise ValueError('Artifact URL must be a relative application path')

        if metadata is None:
            metadata = {}
        if not isinstance(metadata, dict):
            raise ValueError('Event metadata must be an object')
        for key, value in metadata.items():
            if not isinstance(key, str) or any(
                sensitive_key in key.casefold() for sensitive_key in _SENSITIVE_METADATA_KEYS
            ):
                raise ValueError('Event metadata contains a sensitive or invalid field')
            if not isinstance(value, (str, int, float, bool, type(None))):
                raise ValueError('Event metadata values must be simple values')
        try:
            metadata_json = json.dumps(metadata, ensure_ascii=False, separators=(',', ':'))
        except (TypeError, ValueError) as exc:
            raise ValueError('Event metadata must be JSON serializable') from exc
        if len(metadata_json.encode('utf-8')) > 4096:
            raise ValueError('Event metadata must be 4096 bytes or fewer')

        if event_key is not None:
            event_key = _text(event_key, 'Event key', 200)
            if not event_key:
                event_key = None

        now = _event_now()
        event_id = uuid.uuid4().hex
        with closing(self._connect()) as connection:
            with connection:
                workspace = connection.execute(
                    'SELECT id FROM project_workspaces WHERE id = ? AND owner_id = ?',
                    (workspace_id, str(owner_id)),
                ).fetchone()
                if workspace is None:
                    return None
                if event_key:
                    existing = connection.execute(
                        'SELECT * FROM project_workspace_events '
                        'WHERE owner_id = ? AND workspace_id = ? AND event_key = ?',
                        (str(owner_id), workspace_id, event_key),
                    ).fetchone()
                    if existing is not None:
                        return self._event(existing)
                connection.execute(
                    """
                    INSERT INTO project_workspace_events
                        (id, workspace_id, owner_id, event_type, summary, artifact_url,
                         metadata_json, event_key, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event_id, workspace_id, str(owner_id), event_type, summary,
                        artifact_url, metadata_json, event_key, now,
                    ),
                )
                connection.execute(
                    'UPDATE project_workspaces SET updated_at = ? WHERE id = ? AND owner_id = ?',
                    (_now(), workspace_id, str(owner_id)),
                )
                row = connection.execute(
                    'SELECT * FROM project_workspace_events WHERE id = ?',
                    (event_id,),
                ).fetchone()
        return self._event(row)

    def create(self, owner_id, values):
        unknown = set(values) - {
            'name', 'description', 'repo_path', 'framework', 'target',
        }
        if unknown:
            raise ValueError(f'Unsupported project fields: {", ".join(sorted(unknown))}')
        name = _text(values.get('name'), 'Project name', 100)
        if not name:
            raise ValueError('Project name is required')
        description = _text(values.get('description'), 'Description', 500)
        repo_path = _text(values.get('repo_path'), 'Repository path', 500)
        framework = _choice(values.get('framework'), 'framework', FRAMEWORKS, 'flask')
        target = _choice(values.get('target'), 'target', TARGETS, 'local')
        workspace_id = uuid.uuid4().hex
        now = _now()
        stages = {stage: 'not_started' for stage in WORKSPACE_STAGES}
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO project_workspaces
                        (id, owner_id, name, description, repo_path, framework, target,
                         stages_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (workspace_id, str(owner_id), name, description, repo_path,
                     framework, target, json.dumps(stages), now, now),
                )
                row = connection.execute(
                    'SELECT * FROM project_workspaces WHERE id = ? AND owner_id = ?',
                    (workspace_id, str(owner_id)),
                ).fetchone()
        return self._workspace(row)

    def update(self, owner_id, workspace_id, values):
        unknown = set(values) - {
            'name', 'description', 'repo_path', 'framework', 'target',
            'stage_id', 'stage_status',
        }
        if unknown:
            raise ValueError(f'Unsupported project fields: {", ".join(sorted(unknown))}')
        fields = {}
        if 'name' in values:
            name = _text(values['name'], 'Project name', 100)
            if not name:
                raise ValueError('Project name is required')
            fields['name'] = name
        if 'description' in values:
            fields['description'] = _text(values['description'], 'Description', 500)
        if 'repo_path' in values:
            fields['repo_path'] = _text(values['repo_path'], 'Repository path', 500)
        if 'framework' in values:
            fields['framework'] = _choice(values['framework'], 'framework', FRAMEWORKS, 'flask')
        if 'target' in values:
            fields['target'] = _choice(values['target'], 'target', TARGETS, 'local')

        stage_id = values.get('stage_id')
        stage_status = values.get('stage_status')
        if (stage_id is None) != (stage_status is None):
            raise ValueError('stage_id and stage_status must be provided together')
        if stage_id is not None:
            if stage_id not in WORKSPACE_STAGES:
                raise ValueError(f'Unsupported workflow stage: {stage_id}')
            if stage_status not in STAGE_STATUSES:
                raise ValueError(f'Unsupported stage status: {stage_status}')
        if not fields and stage_id is None:
            raise ValueError('No workspace updates provided')

        with closing(self._connect()) as connection:
            with connection:
                row = connection.execute(
                    'SELECT * FROM project_workspaces WHERE id = ? AND owner_id = ?',
                    (workspace_id, str(owner_id)),
                ).fetchone()
                if row is None:
                    return None

                if stage_id is not None:
                    stages = json.loads(row['stages_json'])
                    stages[stage_id] = stage_status
                    fields['stages_json'] = json.dumps(stages)
                fields['updated_at'] = _now()
                assignments = ', '.join(f'{column} = ?' for column in fields)
                connection.execute(
                    f'UPDATE project_workspaces SET {assignments} WHERE id = ? AND owner_id = ?',
                    (*fields.values(), workspace_id, str(owner_id)),
                )
                updated = connection.execute(
                    'SELECT * FROM project_workspaces WHERE id = ? AND owner_id = ?',
                    (workspace_id, str(owner_id)),
                ).fetchone()
        return self._workspace(updated)
