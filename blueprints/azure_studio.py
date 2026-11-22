from __future__ import annotations

import os
from pathlib import Path
from flask import Blueprint, current_app, jsonify, request, send_file

from managers.cloud_studio import CloudStudioError, CloudStudioManager

try:
    from flask_login import current_user
except ImportError:
    current_user = None

azure_studio_bp = Blueprint('azure_studio', __name__)

_manager: CloudStudioManager | None = None


def _is_admin() -> bool:
    try:
        return bool(
            current_user
            and current_user.is_authenticated
            and getattr(current_user, 'provider', None) == 'rbac'
            and str(getattr(current_user, 'role', '') or '').casefold() == 'admin'
            and '*' in (getattr(current_user, 'permissions', None) or [])
        )
    except (AttributeError, RuntimeError):
        return False


@azure_studio_bp.before_request
def require_admin():
    if request.method != 'OPTIONS' and not _is_admin():
        return jsonify({'ok': False, 'error': 'An authenticated RBAC admin account is required.'}), 403
    return None


def get_cloud_studio_manager() -> CloudStudioManager:
    global _manager
    if _manager is None:
        db_path = Path(current_app.root_path) / 'data' / 'cloud_studio.json'
        _manager = CloudStudioManager(db_path=db_path)
    return _manager


def set_cloud_studio_manager(mgr: CloudStudioManager) -> None:
    global _manager
    _manager = mgr


def _get_current_username() -> str:
    try:
        if current_user and getattr(current_user, 'is_authenticated', False):
            return str(getattr(current_user, 'username', '') or getattr(current_user, 'id', '') or 'user')
    except Exception:
        pass
    return 'admin'


@azure_studio_bp.route('/azure-studio')
def azure_studio_page():
    """Serve the dedicated Azure Studio interface."""
    page_path = Path(current_app.root_path) / 'azure_studio.html'
    if not page_path.exists():
        return ("<h2>Azure Studio UI is being deployed.</h2><p>Please refresh in a moment.</p>", 503)
    return send_file(page_path)


@azure_studio_bp.route('/api/azure-studio/status', methods=['GET'])
def api_azure_studio_status():
    """Return status of the CLI tool and cloud authentication."""
    try:
        provider = request.args.get('provider', 'azure')
        mgr = get_cloud_studio_manager()
        data = mgr.get_status(provider_id=provider)
        return jsonify({'ok': True, 'result': data})
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 500


@azure_studio_bp.route('/api/azure-studio/subscriptions', methods=['GET', 'POST'])
def api_azure_studio_subscriptions():
    """List or add/connect subscriptions."""
    mgr = get_cloud_studio_manager()
    provider = request.args.get('provider') or 'azure'

    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        sub_id = data.get('subscription_id', '').strip()
        name = data.get('name', '').strip()
        tenant_id = data.get('tenant_id', '').strip()
        if not sub_id:
            return jsonify({'ok': False, 'error': 'subscription_id is required.'}), 400
        try:
            res = mgr.add_custom_subscription(
                subscription_id=sub_id,
                name=name,
                tenant_id=tenant_id,
                provider_id=data.get('provider', provider),
            )
            return jsonify({'ok': True, 'result': res})
        except CloudStudioError as exc:
            return jsonify({'ok': False, 'error': str(exc)}), 400
        except Exception as exc:
            return jsonify({'ok': False, 'error': str(exc)}), 500

    try:
        subs = mgr.list_subscriptions(provider_id=provider)
        return jsonify({'ok': True, 'result': subs})
    except CloudStudioError as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 500


@azure_studio_bp.route('/api/azure-studio/login/sp', methods=['POST'])
def api_azure_studio_login_sp():
    """Authenticate with Azure using a Service Principal (appId, password, tenant)."""
    import subprocess
    data = request.get_json(silent=True) or {}
    client_id = data.get('client_id', '').strip()
    client_secret = data.get('client_secret', '').strip()
    tenant_id = data.get('tenant_id', '').strip()
    sub_id = data.get('subscription_id', '').strip()

    if not client_id or not client_secret or not tenant_id:
        return jsonify({'ok': False, 'error': 'client_id, client_secret, and tenant_id are required.'}), 400

    cmd = [
        'az', 'login', '--service-principal',
        '-u', client_id,
        '-p', client_secret,
        '--tenant', tenant_id,
        '--output', 'json'
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
        if proc.returncode != 0:
            return jsonify({'ok': False, 'error': proc.stderr.strip() or 'Service Principal login failed.'}), 400

        mgr = get_cloud_studio_manager()
        if sub_id:
            mgr.add_custom_subscription(subscription_id=sub_id, tenant_id=tenant_id)

        return jsonify({'ok': True, 'message': 'Successfully authenticated with Azure Service Principal.'})
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 500


@azure_studio_bp.route('/api/azure-studio/context', methods=['GET', 'POST'])
def api_azure_studio_context():
    """Get or update active target context (subscription, resource group, environment)."""
    mgr = get_cloud_studio_manager()
    if request.method == 'GET':
        return jsonify({'ok': True, 'result': mgr.get_active_context()})

    data = request.get_json(silent=True) or {}
    provider = data.get('provider', 'azure')
    sub_id = data.get('subscription_id')
    sub_name = data.get('subscription_name')
    rg = data.get('resource_group')
    env = data.get('environment')

    ctx = mgr.set_active_context(
        subscription_id=sub_id,
        subscription_name=sub_name,
        resource_group=rg,
        environment=env,
        provider=provider,
    )
    return jsonify({'ok': True, 'result': ctx})


@azure_studio_bp.route('/api/azure-studio/resource-details', methods=['GET'])
def api_azure_studio_resource_details():
    """Get full properties for a resource by ID."""
    rid = request.args.get('id')
    provider = request.args.get('provider', 'azure')
    if not rid:
        return jsonify({'ok': False, 'error': 'Resource ID parameter is required.'}), 400
    mgr = get_cloud_studio_manager()
    try:
        details = mgr.get_resource_details(rid, provider_id=provider)
        return jsonify({'ok': True, 'result': details})
    except CloudStudioError as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 500


@azure_studio_bp.route('/api/azure-studio/resource-groups', methods=['GET', 'POST'])
def api_azure_studio_resource_groups():
    """List or create resource groups for the active or requested subscription."""
    mgr = get_cloud_studio_manager()
    provider = request.args.get('provider', 'azure')
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        name = data.get('name', '').strip()
        location = data.get('location', 'eastus').strip()
        sub_id = data.get('subscription_id')
        if not name:
            return jsonify({'ok': False, 'error': 'Resource group name is required.'}), 400
        try:
            res = mgr.create_resource_group(name=name, location=location, subscription_id=sub_id, provider_id=provider)
            return jsonify({'ok': True, 'result': res})
        except CloudStudioError as exc:
            return jsonify({'ok': False, 'error': str(exc)}), 400
        except Exception as exc:
            return jsonify({'ok': False, 'error': str(exc)}), 500

    try:
        sub_id = request.args.get('subscription_id')
        groups = mgr.list_resource_groups(provider_id=provider, subscription_id=sub_id)
        return jsonify({'ok': True, 'result': groups})
    except CloudStudioError as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 500


@azure_studio_bp.route('/api/azure-studio/resource-groups/<name>', methods=['DELETE'])
def api_azure_studio_delete_resource_group(name: str):
    """Delete an Azure Resource Group."""
    provider = request.args.get('provider', 'azure')
    sub_id = request.args.get('subscription_id')
    mgr = get_cloud_studio_manager()
    try:
        res = mgr.delete_resource_group(name=name, subscription_id=sub_id, provider_id=provider)
        return jsonify({'ok': True, 'result': res})
    except CloudStudioError as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 500


@azure_studio_bp.route('/api/azure-studio/resources', methods=['GET', 'DELETE'])
def api_azure_studio_resources():
    """List or delete cloud resources with optional filters."""
    mgr = get_cloud_studio_manager()
    provider = request.args.get('provider', 'azure')
    if request.method == 'DELETE':
        data = request.get_json(silent=True) or {}
        rid = data.get('id') or request.args.get('id')
        if not rid:
            return jsonify({'ok': False, 'error': 'Resource ID is required for deletion.'}), 400
        try:
            res = mgr.delete_resource(resource_id=rid, provider_id=provider)
            return jsonify({'ok': True, 'result': res})
        except CloudStudioError as exc:
            return jsonify({'ok': False, 'error': str(exc)}), 400
        except Exception as exc:
            return jsonify({'ok': False, 'error': str(exc)}), 500

    try:
        sub_id = request.args.get('subscription_id')
        rg = request.args.get('resource_group')
        rtype = request.args.get('resource_type')
        resources = mgr.list_resources(
            provider_id=provider,
            subscription_id=sub_id,
            resource_group=rg,
            resource_type=rtype,
        )
        return jsonify({'ok': True, 'result': resources})
    except CloudStudioError as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 500


@azure_studio_bp.route('/api/azure-studio/resources/create', methods=['POST'])
def api_azure_studio_resources_create():
    """Create a new Azure resource (VM, Storage, KeyVault, VNet)."""
    data = request.get_json(silent=True) or {}
    rtype = data.get('type', 'vm')
    config = data.get('config') or {}
    provider = data.get('provider', 'azure')
    mgr = get_cloud_studio_manager()

    try:
        res = mgr.create_resource(rtype=rtype, config=config, provider_id=provider)
        return jsonify({'ok': True, 'result': res})
    except CloudStudioError as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 500


@azure_studio_bp.route('/api/azure-studio/resources/action', methods=['POST'])
def api_azure_studio_resource_action():
    """Execute resource lifecycle action (e.g. VM start/stop/restart)."""
    data = request.get_json(silent=True) or {}
    rtype = data.get('type', 'vm')
    rg = data.get('resource_group', '').strip()
    name = data.get('name', '').strip()
    action = data.get('action', '').strip()
    provider = data.get('provider', 'azure')

    if rtype == 'vm':
        if not rg or not name or not action:
            return jsonify({'ok': False, 'error': 'resource_group, name, and action are required.'}), 400
        mgr = get_cloud_studio_manager()
        try:
            res = mgr.vm_action(resource_group=rg, vm_name=name, action=action, provider_id=provider)
            return jsonify({'ok': True, 'result': res})
        except CloudStudioError as exc:
            return jsonify({'ok': False, 'error': str(exc)}), 400
        except Exception as exc:
            return jsonify({'ok': False, 'error': str(exc)}), 500

    return jsonify({'ok': False, 'error': f"Actions on resource type '{rtype}' are not supported."}), 400


@azure_studio_bp.route('/api/azure-studio/cli/execute', methods=['POST'])
def api_azure_studio_cli_execute():
    """Safely execute a scoped CLI command against the active subscription."""
    data = request.get_json(silent=True) or {}
    cmd = data.get('command', '').strip()
    provider = data.get('provider', 'azure')
    if not cmd:
        return jsonify({'ok': False, 'error': 'Command string is required.'}), 400

    mgr = get_cloud_studio_manager()
    user = _get_current_username()
    try:
        result = mgr.run_cli_command(command=cmd, provider_id=provider, user=user)
        return jsonify({'ok': result.get('ok', False), 'result': result})
    except CloudStudioError as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 500


@azure_studio_bp.route('/api/azure-studio/cli/history', methods=['GET', 'DELETE'])
def api_azure_studio_cli_history():
    """Get or clear audit history of executed CLI commands."""
    mgr = get_cloud_studio_manager()
    if request.method == 'DELETE':
        mgr.clear_history()
        return jsonify({'ok': True, 'message': 'History cleared.'})

    limit = request.args.get('limit', 50, type=int)
    return jsonify({'ok': True, 'result': mgr.get_history(limit=limit)})


@azure_studio_bp.route('/api/azure-studio/archetype/export', methods=['POST'])
def api_azure_studio_archetype_export():
    """Export live subscription resources to Archetype Studio and generate ARM/TF templates."""
    from managers.archetype_exporter import export_subscription_to_archetype

    data = request.get_json(silent=True) or {}
    diagram_name = data.get('diagram_name', 'Azure_Subscription_Archetype').strip()
    provider = data.get('provider', 'azure')
    sub_id = data.get('subscription_id')
    rg = data.get('resource_group')

    mgr = get_cloud_studio_manager()
    try:
        resources = mgr.list_resources(provider_id=provider, subscription_id=sub_id, resource_group=rg)
        groups = mgr.list_resource_groups(provider_id=provider, subscription_id=sub_id)

        report = export_subscription_to_archetype(
            resources=resources,
            resource_groups=groups,
            diagram_name=diagram_name,
            root_dir=current_app.root_path,
        )
        return jsonify({'ok': True, 'result': report})
    except Exception as exc:
        current_app.logger.exception('Failed to export archetype from subscription')
        return jsonify({'ok': False, 'error': str(exc)}), 500
