import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
import pytest
from managers.cloud_studio import (
    AzureStudioProvider,
    CloudStudioError,
    CloudStudioManager,
    CloudStudioProvider,
)


class MockCompletedProcess:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_azure_provider_properties():
    provider = AzureStudioProvider(cli_path="az")
    assert provider.provider_id == "azure"
    assert provider.display_name == "Microsoft Azure"
    assert provider.cli_command == "az"


def test_azure_auth_status_logged_in():
    mock_payload = {
        "id": "sub-12345",
        "name": "Production Subscription",
        "tenantId": "tenant-67890",
        "environmentName": "AzureCloud",
        "state": "Enabled",
        "user": {"name": "dev@company.com", "type": "user"},
    }

    def mock_runner(cmd, **kwargs):
        assert Path(cmd[0]).stem.lower() == "az"
        assert cmd[1:3] == ["account", "show"]
        return MockCompletedProcess(returncode=0, stdout=json.dumps(mock_payload))

    provider = AzureStudioProvider(cli_path="az", cmd_runner=mock_runner)
    status = provider.get_auth_status()

    assert status["logged_in"] is True
    assert status["subscription_id"] == "sub-12345"
    assert status["subscription_name"] == "Production Subscription"
    assert status["tenant_id"] == "tenant-67890"
    assert status["user"] == "dev@company.com"


def test_azure_auth_status_not_logged_in():
    def mock_runner(cmd, **kwargs):
        return MockCompletedProcess(returncode=1, stderr="Please run 'az login' to setup account.")

    provider = AzureStudioProvider(cli_path="az", cmd_runner=mock_runner)
    status = provider.get_auth_status()

    assert status["available"] is True
    assert status["logged_in"] is False
    assert "az login" in status["error"]


def test_azure_list_subscriptions():
    mock_subs = [
        {"id": "sub-1", "name": "Primary", "tenantId": "t-1", "state": "Enabled", "isDefault": True},
        {"id": "sub-2", "name": "Secondary", "tenantId": "t-1", "state": "Enabled", "isDefault": False},
    ]

    def mock_runner(cmd, **kwargs):
        assert Path(cmd[0]).stem.lower() == "az"
        assert cmd[1:3] == ["account", "list"]
        return MockCompletedProcess(returncode=0, stdout=json.dumps(mock_subs))

    provider = AzureStudioProvider(cli_path="az", cmd_runner=mock_runner)
    subs = provider.list_subscriptions()

    assert len(subs) == 2
    assert subs[0]["id"] == "sub-1"
    assert subs[0]["is_default"] is True
    assert subs[1]["name"] == "Secondary"


def test_azure_list_resource_groups():
    mock_groups = [
        {"id": "/subs/1/rg/core", "name": "rg-core", "location": "eastus", "properties": {"provisioningState": "Succeeded"}},
    ]

    def mock_runner(cmd, **kwargs):
        assert "--subscription" in cmd
        assert cmd[cmd.index("--subscription") + 1] == "sub-123"
        return MockCompletedProcess(returncode=0, stdout=json.dumps(mock_groups))

    provider = AzureStudioProvider(cli_path="az", cmd_runner=mock_runner)
    groups = provider.list_resource_groups(subscription_id="sub-123")

    assert len(groups) == 1
    assert groups[0]["name"] == "rg-core"
    assert groups[0]["location"] == "eastus"


def test_azure_list_resources():
    mock_resources = [
        {
            "id": "/subs/1/rg/core/vm/prod-vm",
            "name": "prod-vm",
            "type": "Microsoft.Compute/virtualMachines",
            "resourceGroup": "rg-core",
            "location": "eastus",
            "sku": {"name": "Standard_B2s"},
        }
    ]

    def mock_runner(cmd, **kwargs):
        assert "--resource-group" in cmd
        assert cmd[cmd.index("--resource-group") + 1] == "rg-core"
        return MockCompletedProcess(returncode=0, stdout=json.dumps(mock_resources))

    provider = AzureStudioProvider(cli_path="az", cmd_runner=mock_runner)
    res = provider.list_resources(subscription_id="sub-123", resource_group="rg-core")

    assert len(res) == 1
    assert res[0]["name"] == "prod-vm"
    assert res[0]["sku"] == "Standard_B2s"


def test_azure_execute_command_injection_and_safety():
    provider = AzureStudioProvider(cli_path="az")

    # Command injection with shell separators should be rejected
    with pytest.raises(CloudStudioError, match="illegal shell characters"):
        provider.execute_command("group list ; rm -rf /", {})

    with pytest.raises(CloudStudioError, match="illegal shell characters"):
        provider.execute_command("vm list | grep prod", {})

    with pytest.raises(CloudStudioError, match="cannot be empty"):
        provider.execute_command("   ", {})


def test_azure_execute_command_scoping_and_output():
    mock_output = {"status": "ok", "count": 5}

    def mock_runner(cmd, **kwargs):
        # az prefix is preserved, and --subscription is automatically injected
        assert Path(cmd[0]).stem.lower() == "az"
        assert cmd[1] == "vm"
        assert cmd[2] == "list"
        assert "--subscription" in cmd
        assert cmd[cmd.index("--subscription") + 1] == "target-sub-99"
        assert "--output" in cmd
        return MockCompletedProcess(returncode=0, stdout=json.dumps(mock_output))

    provider = AzureStudioProvider(cli_path="az", cmd_runner=mock_runner)
    result = provider.execute_command("vm list", {"subscription_id": "target-sub-99"})

    assert result["ok"] is True
    assert result["returncode"] == 0
    assert result["json_data"] == mock_output


def test_cloud_studio_manager_context_persistence(tmp_path):
    db_file = tmp_path / "cloud_studio.json"
    mgr = CloudStudioManager(db_path=db_file)

    initial_ctx = mgr.get_active_context()
    assert initial_ctx["provider"] == "azure"

    mgr.set_active_context(
        subscription_id="sub-abc",
        subscription_name="Test Enterprise",
        resource_group="rg-prod",
        environment="staging",
    )

    reloaded = CloudStudioManager(db_path=db_file)
    ctx = reloaded.get_active_context()
    assert ctx["subscription_id"] == "sub-abc"
    assert ctx["subscription_name"] == "Test Enterprise"
    assert ctx["resource_group"] == "rg-prod"
    assert ctx["environment"] == "staging"


def test_cloud_studio_manager_command_audit_history(tmp_path):
    db_file = tmp_path / "cloud_studio.json"
    mgr = CloudStudioManager(db_path=db_file)

    def mock_runner(cmd, **kwargs):
        return MockCompletedProcess(returncode=0, stdout='{"result":"succeeded"}')

    custom_az = AzureStudioProvider(cli_path="az", cmd_runner=mock_runner)
    mgr.register_provider(custom_az)

    mgr.set_active_context(subscription_id="sub-999")
    res = mgr.run_cli_command("group show -n rg-main", user="architect@test.com")

    assert res["ok"] is True
    assert "audit_id" in res

    history = mgr.get_history()
    assert len(history) == 1
    assert history[0]["subscription_id"] == "sub-999"
    assert history[0]["user"] == "architect@test.com"
    assert "rg-main" in history[0]["command"]


def test_cloud_studio_manager_modular_provider_extension(tmp_path):
    """Verify that other cloud providers (e.g. AWS) can be registered into the same manager."""
    class MockAWSProvider(CloudStudioProvider):
        @property
        def provider_id(self) -> str:
            return "aws"

        @property
        def display_name(self) -> str:
            return "Amazon Web Services"

        @property
        def cli_command(self) -> str:
            return "aws"

        def check_cli_available(self) -> bool:
            return True

        def get_auth_status(self):
            return {"available": True, "logged_in": True, "account_id": "123456789012"}

        def list_subscriptions(self):
            return [{"id": "123456789012", "name": "AWS Production"}]

        def list_resource_groups(self, subscription_id=None):
            return []

        def list_resources(self, subscription_id=None, resource_group=None, resource_type=None):
            return []

        def execute_command(self, raw_cmd, target_context):
            return {"ok": True, "command": f"aws {raw_cmd}"}

    mgr = CloudStudioManager(db_path=tmp_path / "studio.json")
    mgr.register_provider(MockAWSProvider())

    status = mgr.get_status(provider_id="aws")
    assert status["display_name"] == "Amazon Web Services"
    assert status["auth"]["account_id"] == "123456789012"

    accounts = mgr.list_subscriptions(provider_id="aws")
    assert len(accounts) == 1
    assert accounts[0]["name"] == "AWS Production"


def test_azure_studio_blueprint_routes(tmp_path, monkeypatch):
    from flask import Flask
    from blueprints import azure_studio
    from blueprints.azure_studio import azure_studio_bp, set_cloud_studio_manager

    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(azure_studio_bp)
    monkeypatch.setattr(
        azure_studio,
        "current_user",
        SimpleNamespace(
            is_authenticated=True,
            provider="rbac",
            role="admin",
            permissions=["*"],
            username="test-admin",
        ),
    )

    mgr = CloudStudioManager(db_path=tmp_path / "studio_bp.json")

    def mock_runner(cmd, **kwargs):
        if "account" in cmd and "show" in cmd:
            return MockCompletedProcess(returncode=0, stdout='{"id":"sub-test-1","name":"Test Sub","tenantId":"ten-1"}')
        if "account" in cmd and "list" in cmd:
            return MockCompletedProcess(returncode=0, stdout='[{"id":"sub-test-1","name":"Test Sub","tenantId":"ten-1","isDefault":true}]')
        if "group" in cmd and "list" in cmd:
            return MockCompletedProcess(returncode=0, stdout='[{"name":"rg-test","location":"eastus"}]')
        if "resource" in cmd and "list" in cmd:
            return MockCompletedProcess(returncode=0, stdout='[{"id":"/res/1","name":"vm-1","type":"Microsoft.Compute/virtualMachines","resourceGroup":"rg-test","location":"eastus"}]')
        return MockCompletedProcess(returncode=0, stdout='{"result":"ok"}')

    custom_az = AzureStudioProvider(cli_path="az", cmd_runner=mock_runner)
    mgr.register_provider(custom_az)
    set_cloud_studio_manager(mgr)

    client = app.test_client()

    # 1. Status
    res = client.get("/api/azure-studio/status")
    assert res.status_code == 200
    data = res.get_json()
    assert data["ok"] is True
    assert data["result"]["auth"]["subscription_id"] == "sub-test-1"

    # 2. Subscriptions
    res = client.get("/api/azure-studio/subscriptions")
    assert res.status_code == 200
    subs = res.get_json()["result"]
    assert len(subs) == 1
    assert subs[0]["id"] == "sub-test-1"

    # 3. Context GET & POST
    res = client.post("/api/azure-studio/context", json={"subscription_id": "sub-test-1", "environment": "production"})
    assert res.status_code == 200
    ctx = res.get_json()["result"]
    assert ctx["subscription_id"] == "sub-test-1"
    assert ctx["environment"] == "production"

    # 4. Resource Groups
    res = client.get("/api/azure-studio/resource-groups")
    assert res.status_code == 200
    assert res.get_json()["result"][0]["name"] == "rg-test"

    # 5. Resources
    res = client.get("/api/azure-studio/resources")
    assert res.status_code == 200
    assert res.get_json()["result"][0]["name"] == "vm-1"

    # 6. CLI Execution
    res = client.post("/api/azure-studio/cli/execute", json={"command": "group show -n rg-test"})
    assert res.status_code == 200
    assert res.get_json()["ok"] is True

    # 7. Audit History
    res = client.get("/api/azure-studio/cli/history")
    assert res.status_code == 200
    history = res.get_json()["result"]
    assert len(history) == 1
    assert "rg-test" in history[0]["command"]

    # 8. Page route
    (tmp_path / "azure_studio.html").write_text("<!DOCTYPE html><html><body>Azure Studio</body></html>", encoding="utf-8")
    app.root_path = str(tmp_path)
    page_res = client.get("/azure-studio")
    assert page_res.status_code == 200
    assert b"Azure Studio" in page_res.data

    # 9. Add custom subscription via POST
    add_sub_res = client.post(
        "/api/azure-studio/subscriptions",
        json={"subscription_id": "sub-custom-999", "name": "Live Enterprise Sub"},
    )
    assert add_sub_res.status_code == 200
    assert add_sub_res.get_json()["ok"] is True
    assert add_sub_res.get_json()["result"]["id"] == "sub-custom-999"

    # Context should be updated to the new subscription
    ctx_res = client.get("/api/azure-studio/context")
    assert ctx_res.get_json()["result"]["subscription_id"] == "sub-custom-999"

    # 10. Add second subscription and switch between them interchangeably
    add_sub_2 = client.post(
        "/api/azure-studio/subscriptions",
        json={"subscription_id": "sub-custom-888", "name": "Secondary Staging Sub"},
    )
    assert add_sub_2.status_code == 200

    subs_list = client.get("/api/azure-studio/subscriptions").get_json()["result"]
    sub_ids = [s["id"] for s in subs_list]
    assert "sub-custom-999" in sub_ids
    assert "sub-custom-888" in sub_ids

    # Switch back to first subscription
    switch_res = client.post("/api/azure-studio/context", json={"subscription_id": "sub-custom-999"})
    assert switch_res.status_code == 200
    assert switch_res.get_json()["result"]["subscription_id"] == "sub-custom-999"

    # Switch to second subscription
    switch_res_2 = client.post("/api/azure-studio/context", json={"subscription_id": "sub-custom-888"})
    assert switch_res_2.status_code == 200
    assert switch_res_2.get_json()["result"]["subscription_id"] == "sub-custom-888"

    # 11. Resource creation API
    create_res = client.post(
        "/api/azure-studio/resources/create",
        json={
            "type": "storage",
            "config": {"resource_group": "rg-test", "name": "sttest01", "location": "eastus"},
        },
    )
    assert create_res.status_code == 200
    assert create_res.get_json()["ok"] is True

    # 12. Export subscription to Archetype Studio and IaC
    export_res = client.post(
        "/api/azure-studio/archetype/export",
        json={"diagram_name": "Test_Export_Arch"},
    )
    assert export_res.status_code == 200
    report = export_res.get_json()["result"]
    assert report["diagram_name"] == "Test_Export_Arch"
    assert "azurerm_resource_group" in report["terraform_hcl"]
    assert report["arm_template"]["$schema"].startswith("https://schema.management.azure.com")
    assert (tmp_path / "data" / "archetype_studio" / "Test_Export_Arch.json").exists()


def test_azure_studio_blueprint_rejects_non_admin(monkeypatch):
    from flask import Flask
    from blueprints import azure_studio

    app = Flask(__name__)
    app.register_blueprint(azure_studio.azure_studio_bp)
    monkeypatch.setattr(
        azure_studio,
        "current_user",
        SimpleNamespace(
            is_authenticated=True,
            provider="rbac",
            role="user",
            permissions=["azure-studio"],
        ),
    )

    client = app.test_client()
    assert client.get("/api/azure-studio/status").status_code == 403
    assert client.post(
        "/api/azure-studio/cli/execute",
        json={"command": "group delete --name critical"},
    ).status_code == 403
