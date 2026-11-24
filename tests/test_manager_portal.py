from pathlib import Path

from flask import Flask

import blueprints.manager as manager_module
from blueprints.manager import manager_bp


def _client(tmp_path):
    app = Flask(
        __name__,
        root_path=str(tmp_path),
        template_folder=str(Path(__file__).resolve().parents[1] / "templates"),
    )
    app.config["TESTING"] = True
    app.register_blueprint(manager_bp)
    return app.test_client()


def _create(client, **work_item):
    response = client.post("/api/manager/tasks", json=work_item)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def test_legacy_flat_tasks_remain_visible_as_tasks(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "manager_tasks.json").write_text(
        '[{"id":"legacy-1","title":"Existing work","status":"todo"}]',
        encoding="utf-8",
    )
    client = _client(tmp_path)

    response = client.get("/api/manager/tasks")

    assert response.status_code == 200
    assert response.get_json() == [{
        "id": "legacy-1",
        "title": "Existing work",
        "status": "todo",
        "description": "",
        "assignee": "",
        "module": "",
        "feature": "",
        "workflow_item": "",
        "tags": [],
        "type": "task",
        "priority": "medium",
        "parent_id": None,
        "depends_on": [],
        "progress": 0,
        "blocked_reason": "",
        "progress_derived": False,
        "child_count": 0,
        "dependency_items": [],
        "dependency_blocked": False,
        "effectively_blocked": False,
    }]


def test_manager_dashboard_renders_work_planning_and_existing_tools(tmp_path):
    response = _client(tmp_path).get("/manager")

    assert response.status_code == 200
    assert b"Backlog hierarchy" in response.data
    assert b"Delivery board" in response.data
    assert b"Model Manager" in response.data
    assert b"Test Runner" in response.data


def test_epic_story_progress_is_derived_from_child_tasks(tmp_path):
    client = _client(tmp_path)
    epic = _create(client, title="Release readiness", type="epic")
    story = _create(
        client,
        title="Pipeline wizard",
        type="story",
        parent_id=epic["id"],
    )
    completed_task = _create(
        client,
        title="Add language templates",
        type="task",
        parent_id=story["id"],
        status="done",
    )
    active_task = _create(
        client,
        title="Validate workspace path",
        type="task",
        parent_id=story["id"],
        status="inprogress",
        progress=40,
        depends_on=[completed_task["id"]],
    )

    items = {
        item["id"]: item
        for item in client.get("/api/manager/tasks").get_json()
    }

    assert items[story["id"]]["progress"] == 70
    assert items[story["id"]]["progress_derived"] is True
    assert items[story["id"]]["child_count"] == 2
    assert items[epic["id"]]["progress"] == 70
    assert items[active_task["id"]]["dependency_blocked"] is False
    assert items[active_task["id"]]["dependency_items"][0]["status"] == "done"


def test_blockers_and_dependencies_are_explicit_and_protected(tmp_path):
    client = _client(tmp_path)
    missing_reason = client.post(
        "/api/manager/tasks",
        json={"title": "Blocked task", "status": "blocked"},
    )
    assert missing_reason.status_code == 400
    assert "blocker reason" in missing_reason.get_json()["error"]

    impediment = _create(
        client,
        title="Waiting for environment access",
        type="impediment",
        status="blocked",
        blocked_reason="Access approval is pending.",
    )
    dependent = _create(
        client,
        title="Run deployment validation",
        type="task",
        depends_on=[impediment["id"]],
    )
    views = {
        item["id"]: item
        for item in client.get("/api/manager/tasks").get_json()
    }

    assert views[dependent["id"]]["dependency_blocked"] is True
    assert views[dependent["id"]]["effectively_blocked"] is True
    assert client.delete(
        f"/api/manager/tasks?id={impediment['id']}"
    ).status_code == 409


def test_dependency_cycles_and_incomplete_story_completion_are_rejected(tmp_path):
    client = _client(tmp_path)
    first = _create(client, title="First task", type="task")
    second = _create(
        client,
        title="Second task",
        type="task",
        depends_on=[first["id"]],
    )

    cycle = client.put(
        "/api/manager/tasks",
        json={"id": first["id"], "depends_on": [second["id"]]},
    )
    assert cycle.status_code == 400
    assert "cycle" in cycle.get_json()["error"]

    story = _create(client, title="Story with child", type="story")
    child = _create(
        client,
        title="Incomplete child",
        type="task",
        parent_id=story["id"],
    )
    mark_story_done = client.put(
        "/api/manager/tasks",
        json={"id": story["id"], "status": "done"},
    )
    assert mark_story_done.status_code == 400

    mark_child_done = client.put(
        "/api/manager/tasks",
        json={"id": child["id"], "status": "done"},
    )
    assert mark_child_done.status_code == 200
    mark_story_done = client.put(
        "/api/manager/tasks",
        json={"id": story["id"], "status": "done"},
    )
    assert mark_story_done.status_code == 200
    assert mark_story_done.get_json()["result"]["progress"] == 100


def test_invalid_hierarchy_and_fractional_progress_are_rejected(tmp_path):
    client = _client(tmp_path)
    task = _create(client, title="Parent task", type="task")

    invalid_story = client.post(
        "/api/manager/tasks",
        json={"title": "Invalid story", "type": "story", "parent_id": task["id"]},
    )
    fractional_progress = client.post(
        "/api/manager/tasks",
        json={"title": "Fractional task", "type": "task", "progress": 25.5},
    )

    assert invalid_story.status_code == 400
    assert "Stories belong under epics" in invalid_story.get_json()["error"]
    assert fractional_progress.status_code == 400
    assert "whole number" in fractional_progress.get_json()["error"]


def test_persistence_errors_are_reported_without_success_response(tmp_path, monkeypatch):
    client = _client(tmp_path)

    def fail_to_save(tasks):
        raise RuntimeError("disk unavailable")

    monkeypatch.setattr(manager_module, "_save_manager_tasks", fail_to_save)
    response = client.post(
        "/api/manager/tasks",
        json={"title": "Must not report success", "type": "task"},
    )

    assert response.status_code == 500
    assert response.get_json()["error"] == "disk unavailable"
