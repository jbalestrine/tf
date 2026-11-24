import json
import time

from flask import Flask
import pytest
import yaml

from managers.pipeline import PipelineManager, register_pipeline_module
from managers.project_workspace import ProjectWorkspaceStore


def _build_pipeline_app(tmp_path):
    app = Flask(__name__)
    manager = register_pipeline_module(
        app,
        db_path=tmp_path / "pipelines.json",
        runs_path=tmp_path / "pipeline_runs.json",
    )
    return app.test_client(), manager


def _wait_for_status(manager, run_id, expected_status, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = manager.get_run(run_id)
        if run["status"] == expected_status:
            return run
        time.sleep(0.01)
    raise AssertionError(f"Run {run_id} did not reach status {expected_status!r}.")


def test_pipeline_without_stages_is_rejected(tmp_path):
    _client, manager = _build_pipeline_app(tmp_path)
    pipeline = manager.create_pipeline("Empty pipeline")

    with pytest.raises(ValueError, match="has no stages"):
        manager.execute_pipeline(pipeline["id"])

    assert manager.get_runs() == []


def test_terraform_apply_waits_for_explicit_approval(tmp_path):
    client, manager = _build_pipeline_app(tmp_path)
    pipeline = manager.create_pipeline("Protected deployment")
    manager.update_pipeline(pipeline["id"], {
        "stages": [{
            "name": "Deploy",
            "steps": [{
                "name": "Apply infrastructure",
                "type": "terraform_apply",
                "config": {"working_dir": str(tmp_path)},
            }],
        }],
    })

    run = manager.execute_pipeline(pipeline["id"])
    waiting = _wait_for_status(manager, run["id"], "waiting_for_approval")
    assert waiting["stages"][0]["status"] == "waiting_for_approval"
    assert waiting["stages"][0]["steps"] == []

    response = client.post(
        f"/api/pipelines/runs/{run['id']}/approval",
        json={"decision": "rejected", "comment": "Do not deploy in this test."},
    )

    assert response.status_code == 200
    failed = _wait_for_status(manager, run["id"], "failed")
    assert failed["approval"]["decision"] == "rejected"
    assert failed["stages"][0]["steps"] == []


def test_waiting_approval_resumes_after_manager_restart(tmp_path):
    _client, manager = _build_pipeline_app(tmp_path)
    pipeline = manager.create_pipeline("Restart-safe approval")
    stage = {
        "id": "approval-stage",
        "name": "Deploy",
        "order": 0,
        "approval_required": True,
        "steps": [],
    }
    pipeline = manager.update_pipeline(pipeline["id"], {"stages": [stage]})
    run = {
        "id": "persisted-run",
        "pipeline_id": pipeline["id"],
        "pipeline_name": pipeline["name"],
        "status": "waiting_for_approval",
        "started": "2026-01-01T00:00:00",
        "finished": None,
        "stages": [{
            "stage_id": stage["id"],
            "name": stage["name"],
            "status": "waiting_for_approval",
            "started": None,
            "finished": None,
            "steps": [],
        }],
        "approval": {
            "stage_id": stage["id"],
            "stage_name": stage["name"],
            "stage_order": 0,
            "decision": None,
            "requested_at": "2026-01-01T00:00:00",
        },
        "log": ["Approval required before stage: Deploy"],
        "pipeline_fingerprint": manager._pipeline_fingerprint(pipeline),
    }
    manager._persist_run(run)

    restarted_app = Flask(__name__)
    restarted = register_pipeline_module(
        restarted_app,
        db_path=manager.db_path,
        runs_path=manager.runs_path,
    )
    restarted_client = restarted_app.test_client()
    waiting = _wait_for_status(restarted, run["id"], "waiting_for_approval")
    assert waiting["approval"]["decision"] is None

    response = restarted_client.post(
        f"/api/pipelines/runs/{run['id']}/approval",
        json={"decision": "approved", "comment": "Reviewed after restart."},
    )
    assert response.status_code == 200
    completed = _wait_for_status(restarted, run["id"], "completed")

    assert completed["approval"]["decision"] == "approved"
    assert completed["approval"]["comment"] == "Reviewed after restart."
    assert len(completed["stages"]) == 1
    deadline = time.monotonic() + 2
    persisted = json.loads(manager.runs_path.read_text(encoding="utf-8"))
    while persisted["runs"][0]["status"] != "completed" and time.monotonic() < deadline:
        time.sleep(0.01)
        persisted = json.loads(manager.runs_path.read_text(encoding="utf-8"))
    assert persisted["runs"][0]["status"] == "completed"
    assert persisted["runs"][0]["approval"]["decision"] == "approved"


def test_running_run_is_marked_interrupted_after_manager_restart(tmp_path):
    _client, manager = _build_pipeline_app(tmp_path)
    run = {
        "id": "in-flight-run",
        "pipeline_id": "deleted-pipeline",
        "status": "running",
        "started": "2026-01-01T00:00:00",
        "finished": None,
        "stages": [{
            "stage_id": "stage-1",
            "name": "Build",
            "status": "running",
            "started": "2026-01-01T00:00:01",
            "finished": None,
            "steps": [{
                "step_id": "step-1",
                "name": "Build",
                "status": "running",
                "started": "2026-01-01T00:00:02",
                "finished": None,
            }],
        }],
        "log": [],
    }
    manager._persist_run(run)

    restarted = PipelineManager(manager.db_path, manager.runs_path)
    interrupted = restarted.get_run(run["id"])

    assert interrupted["status"] == "interrupted"
    assert interrupted["finished"]
    assert interrupted["stages"][0]["status"] == "interrupted"
    assert interrupted["stages"][0]["steps"][0]["status"] == "interrupted"
    assert "application restarted" in interrupted["log"][-1]


def test_waiting_approval_is_not_resumed_if_pipeline_changed(tmp_path):
    _client, manager = _build_pipeline_app(tmp_path)
    pipeline = manager.create_pipeline("Changed approval")
    stage = {
        "id": "approval-stage",
        "name": "Deploy",
        "order": 0,
        "approval_required": True,
        "steps": [],
    }
    pipeline = manager.update_pipeline(pipeline["id"], {"stages": [stage]})
    run = {
        "id": "stale-approval",
        "pipeline_id": pipeline["id"],
        "pipeline_name": pipeline["name"],
        "status": "waiting_for_approval",
        "started": "2026-01-01T00:00:00",
        "finished": None,
        "stages": [{
            "stage_id": stage["id"],
            "name": stage["name"],
            "status": "waiting_for_approval",
            "started": None,
            "finished": None,
            "steps": [],
        }],
        "approval": {
            "stage_id": stage["id"],
            "stage_name": stage["name"],
            "stage_order": 0,
            "decision": None,
            "requested_at": "2026-01-01T00:00:00",
        },
        "log": [],
        "pipeline_fingerprint": manager._pipeline_fingerprint(pipeline),
    }
    manager._persist_run(run)
    manager.update_pipeline(pipeline["id"], {"description": "Changed after approval was requested."})

    restarted = PipelineManager(manager.db_path, manager.runs_path)

    assert restarted.get_run(run["id"])["status"] == "interrupted"


def test_corrupt_run_history_is_reported_without_replacing_it(tmp_path):
    _client, manager = _build_pipeline_app(tmp_path)
    manager.runs_path.write_text("{broken", encoding="utf-8")

    with pytest.raises(RuntimeError, match="invalid JSON"):
        PipelineManager(manager.db_path, manager.runs_path)

    assert manager.runs_path.read_text(encoding="utf-8") == "{broken"


def test_pipeline_terminal_outcomes_update_project_activity_and_stage(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.config["PROJECT_WORKSPACE_DB"] = tmp_path / "workspaces.sqlite3"
    store = ProjectWorkspaceStore(app.config["PROJECT_WORKSPACE_DB"])
    project = store.create(
        "alice", {"name": "Pipeline project", "repo_path": str(tmp_path)}
    )
    manager = register_pipeline_module(
        app,
        db_path=tmp_path / "pipelines.json",
        runs_path=tmp_path / "pipeline_runs.json",
    )
    client = app.test_client()
    with client.session_transaction() as session:
        session["_user_id"] = "alice"

    successful_pipeline = manager.create_pipeline("Successful workspace run")
    manager.update_pipeline(successful_pipeline["id"], {
        "stages": [{
            "name": "Build",
            "order": 0,
            "steps": [{
                "name": "Run a real command",
                "type": "custom_command",
                "config": {
                    "command": 'python -c "import os; print(os.getcwd())"',
                    "working_dir": ".",
                },
            }],
        }],
    })
    started = client.post(
        f"/api/pipelines/{successful_pipeline['id']}/execute?workspace_id={project['id']}",
        json={},
    )
    assert started.status_code == 200
    completed = _wait_for_status(manager, started.get_json()["result"]["id"], "completed")

    failed_pipeline = manager.create_pipeline("Failed workspace run")
    manager.update_pipeline(failed_pipeline["id"], {
        "stages": [{
            "name": "Build",
            "order": 0,
            "steps": [{"name": "Fail in test", "type": "custom_command", "config": {}}],
        }],
    })
    monkeypatch.setattr(manager, "_execute_step", lambda step, _run: {
        "status": "failed",
        "name": step["name"],
    })
    failed_started = client.post(
        f"/api/pipelines/{failed_pipeline['id']}/execute?workspace_id={project['id']}",
        json={},
    )
    assert failed_started.status_code == 200
    failed = _wait_for_status(manager, failed_started.get_json()["result"]["id"], "failed")

    deadline = time.monotonic() + 5
    updated_project = store.get_for_owner("alice", project["id"])
    while updated_project["stages"]["pipeline"] != "blocked" and time.monotonic() < deadline:
        time.sleep(0.01)
        updated_project = store.get_for_owner("alice", project["id"])
    events = store.list_events("alice", project["id"])
    assert completed["status"] == "completed"
    assert str(tmp_path.resolve()).lower() in (
        completed["stages"][0]["steps"][0]["output"].lower()
    )
    assert failed["status"] == "failed"
    assert updated_project["stages"]["pipeline"] == "blocked"
    assert {event["metadata"]["status"] for event in events} == {"completed", "failed"}


def test_yaml_pipeline_import_export_round_trip(tmp_path):
    client, _manager = _build_pipeline_app(tmp_path)
    imported = client.post(
        "/api/pipelines/import-yaml",
        json={
            "yaml": """
name: Build and test
description: Validate the application before release.
stages:
  - name: Build
    parallel: false
    steps:
      - name: Unit tests
        type: test_run
        config:
          test_command: pytest -q
          working_dir: .
""",
        },
    )

    assert imported.status_code == 200
    pipeline = imported.get_json()["result"]
    exported = client.get(f"/api/pipelines/{pipeline['id']}/export.yaml")

    assert exported.status_code == 200
    definition = yaml.safe_load(exported.get_data(as_text=True))
    assert definition["name"] == "Build and test"
    assert definition["stages"][0]["steps"][0]["config"]["test_command"] == "pytest -q"


def test_yaml_import_rejects_unsupported_step_types(tmp_path):
    client, _manager = _build_pipeline_app(tmp_path)

    response = client.post(
        "/api/pipelines/import-yaml",
        json={
            "yaml": """
name: Invalid
stages:
  - name: Build
    steps:
      - name: Unknown task
        type: arbitrary_shell
""",
        },
    )

    assert response.status_code == 400
    assert "Unsupported step type" in response.get_json()["error"]


def test_pipeline_conditional_execution_and_operators(tmp_path):
    _client, manager = _build_pipeline_app(tmp_path)

    # Helper method checks
    assert manager._should_execute("on_success", has_failed=False, environment="dev") is True
    assert manager._should_execute("on_success", has_failed=True, environment="dev") is False
    assert manager._should_execute("on_failure", has_failed=True, environment="dev") is True
    assert manager._should_execute("on_failure", has_failed=False, environment="dev") is False
    assert manager._should_execute("always", has_failed=True, environment="dev") is True
    assert manager._should_execute("if_env_prod", has_failed=False, environment="production") is True
    assert manager._should_execute("if_env_prod", has_failed=False, environment="dev") is False

    # Variable interpolation check
    interpolated = manager._interpolate_variables(
        "az vm start -g $(rg) -n $(vm)",
        {"rg": "rg-prod", "vm": "web-01"},
    )
    assert interpolated == "az vm start -g rg-prod -n web-01"


def test_pipeline_azure_step_types_and_variables(tmp_path):
    _client, manager = _build_pipeline_app(tmp_path)

    run = {
        "id": "test-run-azure",
        "log": [],
        "context": {"environment": "development", "resource_group": "rg-test"},
        "variables": {"rg": "rg-test", "target_env": "dev"},
    }

    # Custom az_cli step
    step = {
        "id": "step-az-1",
        "name": "Check Azure CLI Version",
        "type": "custom_command",
        "config": {"command": "echo Azure target is $(target_env)"},
    }

    res = manager._execute_step(step, run)
    assert res["status"] == "completed"
    assert "Azure target is dev" in res["output"]


def test_pipeline_prevent_concurrent_runs(tmp_path):
    _client, manager = _build_pipeline_app(tmp_path)
    p = manager.create_pipeline("Unique Run Test")
    manager.update_pipeline(p["id"], {
        "stages": [{
            "name": "Build",
            "order": 0,
            "steps": [{
                "name": "Run a real command",
                "type": "custom_command",
                "config": {"command": 'python -c "print(1)"'},
            }],
        }],
    })

    # Simulate an active run
    manager._active_runs["run-active-1"] = {
        "id": "run-active-1",
        "pipeline_id": p["id"],
        "status": "running",
    }

    # Attempting to start another run without force should be blocked
    with pytest.raises(RuntimeError, match="already has an active run"):
        manager.execute_pipeline(p["id"])

    # Force should allow starting
    run = manager.execute_pipeline(p["id"], force=True)
    assert run["id"] != "run-active-1"


def test_step_retry_resilience(tmp_path):
    _client, manager = _build_pipeline_app(tmp_path)

    run = {
        "id": "test-retry",
        "log": [],
        "context": {},
        "variables": {},
    }

    # Step that succeeds on custom command
    step = {
        "id": "step-retry-1",
        "name": "Retry Step Test",
        "type": "custom_command",
        "config": {"command": "echo retry-success", "retries": 2},
    }

    res = manager._execute_step(step, run)
    assert res["status"] == "completed"
    assert "retry-success" in res["output"]
    assert res["exit_code"] == 0
