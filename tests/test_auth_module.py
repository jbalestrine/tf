from flask import Flask

from auth_module import init_auth


def test_roku_route_does_not_create_an_admin_session():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "test-session-key"
    init_auth(app)

    client = app.test_client()
    response = client.get("/roku")

    assert response.status_code == 302
    assert response.location.startswith("/login")
    assert client.get("/auth/status").get_json() == {"authenticated": False}


def test_rbac_manager_permissions_and_audit(tmp_path):
    from managers.rbac import RBACManager

    db = tmp_path / "rbac.json"
    mgr = RBACManager(db)

    # Check new permissions are registered
    assert "azure_studio" in RBACManager.ALL_PERMISSIONS
    assert "azure_cli_exec" in RBACManager.ALL_PERMISSIONS
    assert "deployments" in RBACManager.ALL_PERMISSIONS
    assert "archetypes" in RBACManager.ALL_PERMISSIONS
    assert "pipelines_execute" in RBACManager.ALL_PERMISSIONS
    assert "pipelines_approve" in RBACManager.ALL_PERMISSIONS

    # Test audit recording
    mgr.record_audit_event("alice", "pipeline_approval", "Approved release stage")
    logs = mgr.get_audit_log()
    assert len(logs) == 1
    assert logs[0]["user"] == "alice"
    assert logs[0]["action"] == "pipeline_approval"
