from pathlib import Path
from types import SimpleNamespace
import zipfile

from flask import Flask

from blueprints import deploy_routes
from managers.project_workspace import ProjectWorkspaceStore


def _client(source_root, monkeypatch, *, is_admin=True):
    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.config["DEPLOY_SOURCE_ROOT"] = source_root
    app.register_blueprint(deploy_routes.deploy_bp)
    actor = SimpleNamespace(
        is_authenticated=is_admin,
        provider="rbac" if is_admin else None,
        role="admin" if is_admin else "user",
        permissions=["*"] if is_admin else [],
    )
    monkeypatch.setattr(deploy_routes, "current_user", actor)
    return app.test_client()


def test_deployment_center_and_apis_fail_closed_for_non_admin(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, is_admin=False)

    assert client.get("/deploy-center").status_code == 403
    assert client.get("/api/deployments/capabilities").status_code == 403
    assert client.post("/api/deployments/preview", json={}).status_code == 403
    assert client.post("/api/deployments/execute", json={}).status_code == 403


def test_bundle_requires_confirmation_and_excludes_runtime_and_secrets(tmp_path, monkeypatch):
    source_root = tmp_path / "source"
    destination = tmp_path / "new-bundles"
    (source_root / "blueprints").mkdir(parents=True)
    (source_root / "data").mkdir()
    (source_root / "config" / "environments").mkdir(parents=True)
    (source_root / "main.py").write_text("print('MasterChief')\n", encoding="utf-8")
    (source_root / "blueprints" / "routes.py").write_text("route = True\n", encoding="utf-8")
    (source_root / "main backup.py").write_text("password = 'old-secret'\n", encoding="utf-8")
    (source_root / ".env").write_text("API_TOKEN=not-for-bundle\n", encoding="utf-8")
    (source_root / "data" / "sessions.json").write_text('{"session": "private"}', encoding="utf-8")
    (source_root / "config" / "environments" / "prod.yaml").write_text(
        "database:\n  password: secret-value\n",
        encoding="utf-8",
    )
    client = _client(source_root, monkeypatch)

    preview = client.post(
        "/api/deployments/preview",
        json={"target": "local", "destination": str(destination)},
    )
    assert preview.status_code == 200
    plan = preview.get_json()["plan"]
    assert plan["file_count"] == 2
    assert not destination.exists()

    missing_confirmation = client.post(
        "/api/deployments/execute",
        json={"plan_id": plan["id"], "confirmed": False},
    )
    assert missing_confirmation.status_code == 400
    assert not destination.exists()

    staged = client.post(
        "/api/deployments/execute",
        json={"plan_id": plan["id"], "confirmed": True},
    )
    assert staged.status_code == 200
    bundle_path = Path(staged.get_json()["result"]["bundle"])
    assert bundle_path.is_file()
    with zipfile.ZipFile(bundle_path) as bundle:
        assert set(bundle.namelist()) == {"main.py", "blueprints/routes.py"}
    assert "staged only" in staged.get_json()["result"]["message"]


def test_staged_bundle_is_recorded_without_completing_deploy_stage(tmp_path, monkeypatch):
    source_root = tmp_path / "source"
    destination = tmp_path / "bundles"
    source_root.mkdir()
    (source_root / "main.py").write_text("print('MasterChief')\n", encoding="utf-8")
    client = _client(source_root, monkeypatch)
    client.application.config["PROJECT_WORKSPACE_DB"] = tmp_path / "workspaces.sqlite3"
    store = ProjectWorkspaceStore(client.application.config["PROJECT_WORKSPACE_DB"])
    project = store.create("alice", {"name": "Bundle project"})
    with client.session_transaction() as session:
        session["_user_id"] = "alice"

    plan = client.post(
        "/api/deployments/preview",
        json={"target": "local", "destination": str(destination)},
    ).get_json()["plan"]
    response = client.post(
        "/api/deployments/execute",
        json={
            "plan_id": plan["id"],
            "confirmed": True,
            "workspace_id": project["id"],
        },
    )

    assert response.status_code == 200
    result = response.get_json()["result"]
    assert "staged only" in result["message"]
    updated = store.get_for_owner("alice", project["id"])
    event = store.list_events("alice", project["id"])[0]
    assert updated["stages"]["deploy"] == "not_started"
    assert event["event_type"] == "bundle_staged"
    assert event["metadata"]["file_count"] == 1
    assert "not deployed" in event["summary"]


def test_deployment_preview_rejects_unsupported_or_relative_destination(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)

    unsupported = client.post(
        "/api/deployments/preview",
        json={"target": "docker", "destination": str(tmp_path / "bundle")},
    )
    relative = client.post(
        "/api/deployments/preview",
        json={"target": "usb", "destination": "relative/bundle"},
    )

    assert unsupported.status_code == 400
    assert relative.status_code == 400


def test_wpf_exe_and_pypi_targets_staging(tmp_path, monkeypatch):
    source_root = tmp_path / "source"
    destination = tmp_path / "dest"
    source_root.mkdir()
    (source_root / "main.py").write_text("print('MasterChief')\n", encoding="utf-8")

    client = _client(source_root, monkeypatch)

    # 1. Capabilities report WPF, EXE, PyPI as available
    caps = client.get("/api/deployments/capabilities").get_json()["targets"]
    cap_map = {t["id"]: t["available"] for t in caps}
    assert cap_map["wpf"] is True
    assert cap_map["exe"] is True
    assert cap_map["pypi"] is True

    # 2. Stage WPF bundle
    preview_wpf = client.post("/api/deployments/preview", json={"target": "wpf", "destination": str(destination)}).get_json()["plan"]
    staged_wpf = client.post("/api/deployments/execute", json={"plan_id": preview_wpf["id"], "confirmed": True})
    assert staged_wpf.status_code == 200
    bundle_path_wpf = Path(staged_wpf.get_json()["result"]["bundle"])
    with zipfile.ZipFile(bundle_path_wpf) as b:
        names = b.namelist()
        assert "main.py" in names
        assert "wpf/MasterChief.Wpf.csproj" in names
        assert "wpf/MainWindow.xaml" in names

    # 3. Stage EXE bundle
    preview_exe = client.post("/api/deployments/preview", json={"target": "exe", "destination": str(destination)}).get_json()["plan"]
    staged_exe = client.post("/api/deployments/execute", json={"plan_id": preview_exe["id"], "confirmed": True})
    assert staged_exe.status_code == 200
    bundle_path_exe = Path(staged_exe.get_json()["result"]["bundle"])
    with zipfile.ZipFile(bundle_path_exe) as b:
        names = b.namelist()
        assert "main.py" in names
        assert "exe/masterchief.spec" in names
        assert "exe/launcher.py" in names

    # 4. Stage PyPI bundle
    preview_pypi = client.post("/api/deployments/preview", json={"target": "pypi", "destination": str(destination)}).get_json()["plan"]
    staged_pypi = client.post("/api/deployments/execute", json={"plan_id": preview_pypi["id"], "confirmed": True})
    assert staged_pypi.status_code == 200
    bundle_path_pypi = Path(staged_pypi.get_json()["result"]["bundle"])
    with zipfile.ZipFile(bundle_path_pypi) as b:
        names = b.namelist()
        assert "main.py" in names
        assert "pypi/Build-PyPI.ps1" in names
