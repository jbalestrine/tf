from pathlib import Path

import pytest
from flask import Flask

from blueprints.ui_pages import ui_pages_bp
from blueprints.diagnostics_routes import diagnostics_bp
from managers.project_workspace import ProjectWorkspaceStore, WORKSPACE_STAGES


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def test_workspace_store_persists_context_and_stage_progress(tmp_path):
    store = ProjectWorkspaceStore(tmp_path / 'workspaces.sqlite3')
    project = store.create('alice', {
        'name': 'Customer Portal',
        'description': 'Internal portal',
        'repo_path': 'C:\\work\\portal',
        'framework': 'fastapi',
        'target': 'docker',
    })

    assert project['name'] == 'Customer Portal'
    assert project['framework'] == 'fastapi'
    assert project['target'] == 'docker'
    assert set(project['stages']) == set(WORKSPACE_STAGES)
    assert set(project['stages'].values()) == {'not_started'}

    updated = store.update('alice', project['id'], {
        'stage_id': 'build',
        'stage_status': 'done',
        'description': 'Portal API',
    })
    assert updated['description'] == 'Portal API'
    assert updated['stages']['build'] == 'done'
    assert store.list_for_owner('alice') == [updated]
    assert store.list_for_owner('bob') == []


@pytest.mark.parametrize(
    ('values', 'message'),
    [
        ({'name': '  '}, 'Project name is required'),
        ({'name': 'Portal', 'framework': 'unsupported'}, 'Unsupported framework'),
        ({'name': 'Portal', 'target': 'unsupported'}, 'Unsupported target'),
    ],
)
def test_workspace_store_rejects_invalid_project_context(tmp_path, values, message):
    store = ProjectWorkspaceStore(tmp_path / 'workspaces.sqlite3')
    with pytest.raises(ValueError, match=message):
        store.create('alice', values)


def test_workspace_activity_is_owner_scoped_and_deduplicated(tmp_path):
    store = ProjectWorkspaceStore(tmp_path / 'workspaces.sqlite3')
    project = store.create('alice', {'name': 'Customer Portal'})

    first = store.record_event(
        'alice',
        project['id'],
        'pipeline_run',
        'Pipeline run completed.',
        '/pipelines?workspace_id=' + project['id'],
        {'status': 'completed', 'run_id': 'run-1'},
        event_key='pipeline:run-1',
    )
    duplicate = store.record_event(
        'alice',
        project['id'],
        'pipeline_run',
        'Duplicate pipeline event.',
        '/pipelines',
        {'status': 'failed'},
        event_key='pipeline:run-1',
    )

    assert first['id'] == duplicate['id']
    assert store.list_events('alice', project['id']) == [first]
    assert store.list_events('bob', project['id']) is None
    assert store.get_for_owner('bob', project['id']) is None
    with pytest.raises(ValueError, match='sensitive'):
        store.record_event(
            'alice', project['id'], 'diagnostics_scan', 'Scan done.',
            '/sys/diagnostics', {'access_token': 'do-not-store'},
        )
    with pytest.raises(ValueError, match='relative application path'):
        store.record_event(
            'alice', project['id'], 'diagnostics_scan', 'Scan done.',
            'https://example.com/result',
        )


def test_project_workspace_page_and_api(tmp_path):
    app = Flask('project_workspace_test', root_path=str(REPOSITORY_ROOT))
    app.secret_key = 'test-secret'
    app.config['PROJECT_WORKSPACE_DB'] = tmp_path / 'workspaces.sqlite3'
    app.register_blueprint(ui_pages_bp)
    client = app.test_client()

    page = client.get('/project-workspace')
    assert page.status_code == 200
    assert b'Project Landing Zone' in page.data
    assert b'Recent project activity' in page.data
    assert client.get('/static/project_workspace_context.js').status_code == 200
    enterprise_hub = client.get('/enterprise-layout')
    assert enterprise_hub.status_code == 200
    assert b'/project-workspace' in enterprise_hub.data

    created = client.post('/api/project-workspaces', json={
        'name': 'Diagnostics Refresh',
        'framework': 'flask',
        'target': 'local',
    })
    assert created.status_code == 201
    project = created.get_json()['project']

    fetched = client.get(f"/api/project-workspaces/{project['id']}")
    assert fetched.status_code == 200
    assert fetched.get_json()['project']['id'] == project['id']
    assert client.get(f"/api/project-workspaces/{project['id']}/events").get_json() == {
        'events': []
    }

    updated = client.patch(f"/api/project-workspaces/{project['id']}", json={
        'stage_id': 'architecture',
        'stage_status': 'in_progress',
    })
    assert updated.status_code == 200
    assert updated.get_json()['project']['stages']['architecture'] == 'in_progress'

    invalid = client.patch(f"/api/project-workspaces/{project['id']}", json={
        'stage_id': 'unknown',
        'stage_status': 'done',
    })
    assert invalid.status_code == 400

    with client.session_transaction() as session:
        session['_user_id'] = 'another-user'
    assert client.get('/api/project-workspaces').get_json()['projects'] == []
    assert client.get(f"/api/project-workspaces/{project['id']}").status_code == 404
    assert client.get(f"/api/project-workspaces/{project['id']}/events").status_code == 404


def test_diagnostics_scan_records_summary_in_active_workspace(tmp_path, monkeypatch):
    import sys_diagnostics

    app = Flask('project_workspace_diagnostics_test', root_path=str(REPOSITORY_ROOT))
    app.secret_key = 'test-secret'
    app.config['PROJECT_WORKSPACE_DB'] = tmp_path / 'workspaces.sqlite3'
    app.register_blueprint(ui_pages_bp)
    app.register_blueprint(diagnostics_bp)
    client = app.test_client()
    project = client.post(
        '/api/project-workspaces',
        json={'name': 'Diagnostics project'},
    ).get_json()['project']
    monkeypatch.setattr(sys_diagnostics, 'get_cached_scan', lambda _force: {
        'summary': {
            'total_files': 12,
            'errors': 1,
            'warnings': 2,
            'issues': 3,
        },
        'scan_time': 0.1,
    })

    response = client.get(f"/sys/api/scan?workspace_id={project['id']}")

    assert response.status_code == 200
    event = ProjectWorkspaceStore(app.config['PROJECT_WORKSPACE_DB']).list_events(
        'local', project['id']
    )[0]
    assert event['event_type'] == 'diagnostics_scan'
    assert event['metadata'] == {
        'total_files': 12,
        'errors': 1,
        'warnings': 2,
        'issues': 3,
    }
    assert '1 errors, 2 warnings' in event['summary']
