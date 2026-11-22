from __future__ import annotations

import abc
import json
import os
import re
import shlex
import shutil
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


class CloudStudioError(Exception):
    """Base exception for Cloud Studio operations."""
    pass


class CloudStudioProvider(abc.ABC):
    """Abstract interface for modular cloud platform providers."""

    @property
    @abc.abstractmethod
    def provider_id(self) -> str:
        """Unique identifier (e.g. 'azure', 'aws', 'gcp')."""
        pass

    @property
    @abc.abstractmethod
    def display_name(self) -> str:
        """Human-readable provider name."""
        pass

    @property
    @abc.abstractmethod
    def cli_command(self) -> str:
        """Primary CLI binary name (e.g. 'az', 'aws', 'gcloud')."""
        pass

    @abc.abstractmethod
    def check_cli_available(self) -> bool:
        """Return True if the underlying CLI executable is installed and in PATH."""
        pass

    @abc.abstractmethod
    def get_auth_status(self) -> Dict[str, Any]:
        """Return authentication and identity state for this cloud provider."""
        pass

    @abc.abstractmethod
    def list_subscriptions(self) -> List[Dict[str, Any]]:
        """List accessible subscriptions / accounts."""
        pass

    @abc.abstractmethod
    def list_resource_groups(self, subscription_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List resource groups or organizational containers."""
        pass

    @abc.abstractmethod
    def list_resources(
        self,
        subscription_id: Optional[str] = None,
        resource_group: Optional[str] = None,
        resource_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List provisioned cloud resources matching optional criteria."""
        pass

    @abc.abstractmethod
    def execute_command(self, raw_cmd: str, target_context: Dict[str, Any]) -> Dict[str, Any]:
        """Safely execute a CLI command bound to the target subscription / context."""
        pass


class AzureStudioProvider(CloudStudioProvider):
    """Microsoft Azure implementation using az CLI and structured output."""

    DANGEROUS_PATTERNS = [
        re.compile(r'[;&|`$><]'),  # Shell chaining or redirection
        re.compile(r'\b(rm|shutdown|reboot|mkfs|dd)\b', re.IGNORECASE),
    ]

    def __init__(
        self,
        cli_path: Optional[str] = None,
        cmd_runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
    ):
        self._custom_cli_path = cli_path
        self._cmd_runner = cmd_runner or subprocess.run

    @property
    def provider_id(self) -> str:
        return 'azure'

    @property
    def display_name(self) -> str:
        return 'Microsoft Azure'

    @property
    def cli_command(self) -> str:
        return self._custom_cli_path or 'az'

    def check_cli_available(self) -> bool:
        if self._custom_cli_path:
            return Path(self._custom_cli_path).exists() or shutil.which(self._custom_cli_path) is not None
        return shutil.which('az') is not None

    def _run_az(self, args: List[str], timeout: int = 40) -> subprocess.CompletedProcess:
        """Internal helper to execute az command with timeout and captured output."""
        if not self.check_cli_available():
            raise CloudStudioError("Azure CLI ('az') is not installed or not found in system PATH.")

        bin_path = shutil.which(self.cli_command) or self.cli_command
        cmd = [bin_path] + args
        kwargs: Dict[str, Any] = {
            'capture_output': True,
            'text': True,
            'timeout': timeout,
        }
        if os.name == 'nt' and str(bin_path).lower().endswith(('.cmd', '.bat')):
            kwargs['shell'] = True

        try:
            return self._cmd_runner(cmd, **kwargs)
        except subprocess.TimeoutExpired as exc:
            raise CloudStudioError(f"Azure CLI command timed out after {timeout} seconds.") from exc
        except Exception as exc:
            raise CloudStudioError(f"Failed to execute Azure CLI command: {exc}") from exc

    def get_auth_status(self) -> Dict[str, Any]:
        """Inspect current az login status via `az account show`."""
        if not self.check_cli_available():
            return {
                'available': False,
                'logged_in': False,
                'error': "Azure CLI ('az') is not installed or not in PATH.",
            }

        proc = self._run_az(['account', 'show', '--output', 'json'])
        if proc.returncode != 0:
            return {
                'available': True,
                'logged_in': False,
                'error': proc.stderr.strip() or 'Not logged in. Run `az login` to authenticate.',
            }

        try:
            data = json.loads(proc.stdout)
            return {
                'available': True,
                'logged_in': True,
                'subscription_id': data.get('id'),
                'subscription_name': data.get('name'),
                'tenant_id': data.get('tenantId'),
                'user': data.get('user', {}).get('name'),
                'user_type': data.get('user', {}).get('type'),
                'environment': data.get('environmentName', 'AzureCloud'),
                'state': data.get('state', 'Enabled'),
            }
        except json.JSONDecodeError:
            return {
                'available': True,
                'logged_in': True,
                'raw_output': proc.stdout.strip(),
            }

    def list_subscriptions(self) -> List[Dict[str, Any]]:
        """List all subscriptions accessible to the active az credentials."""
        proc = self._run_az(['account', 'list', '--output', 'json'])
        if proc.returncode != 0:
            raise CloudStudioError(f"Failed to list subscriptions: {proc.stderr.strip()}")

        try:
            items = json.loads(proc.stdout)
            subs = []
            for item in items:
                subs.append({
                    'id': item.get('id', ''),
                    'name': item.get('name', ''),
                    'tenant_id': item.get('tenantId', ''),
                    'state': item.get('state', 'Enabled'),
                    'is_default': bool(item.get('isDefault')),
                    'user': item.get('user', {}).get('name'),
                })
            return subs
        except json.JSONDecodeError as exc:
            raise CloudStudioError("Invalid JSON returned from `az account list`") from exc

    def list_resource_groups(self, subscription_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List resource groups for the given or default subscription."""
        args = ['group', 'list', '--output', 'json']
        if subscription_id:
            args.extend(['--subscription', subscription_id])

        proc = self._run_az(args)
        if proc.returncode != 0:
            raise CloudStudioError(f"Failed to list resource groups: {proc.stderr.strip()}")

        try:
            groups = json.loads(proc.stdout)
            result = []
            for g in groups:
                result.append({
                    'id': g.get('id', ''),
                    'name': g.get('name', ''),
                    'location': g.get('location', ''),
                    'provisioning_state': g.get('properties', {}).get('provisioningState', ''),
                    'tags': g.get('tags') or {},
                })
            return result
        except json.JSONDecodeError as exc:
            raise CloudStudioError("Invalid JSON returned from `az group list`") from exc

    def list_resources(
        self,
        subscription_id: Optional[str] = None,
        resource_group: Optional[str] = None,
        resource_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List Azure resources with optional filters."""
        args = ['resource', 'list', '--output', 'json']
        if subscription_id:
            args.extend(['--subscription', subscription_id])
        if resource_group:
            args.extend(['--resource-group', resource_group])
        if resource_type:
            args.extend(['--resource-type', resource_type])

        proc = self._run_az(args, timeout=60)
        if proc.returncode != 0:
            raise CloudStudioError(f"Failed to list resources: {proc.stderr.strip()}")

        try:
            items = json.loads(proc.stdout)
            resources = []
            for item in items:
                sku = item.get('sku', {})
                sku_val = sku.get('name') if isinstance(sku, dict) else str(sku or '')
                resources.append({
                    'id': item.get('id', ''),
                    'name': item.get('name', ''),
                    'type': item.get('type', ''),
                    'resource_group': item.get('resourceGroup', ''),
                    'location': item.get('location', ''),
                    'sku': sku_val,
                    'kind': item.get('kind', ''),
                    'tags': item.get('tags') or {},
                })
            return resources
        except json.JSONDecodeError as exc:
            raise CloudStudioError("Invalid JSON returned from `az resource list`") from exc

    def execute_command(self, raw_cmd: str, target_context: Dict[str, Any]) -> Dict[str, Any]:
        """Safely parse, validate, scope, and execute an az CLI command."""
        cleaned = raw_cmd.strip()
        if not cleaned:
            raise CloudStudioError("Command cannot be empty.")

        # Strip optional leading 'az ' if user typed full CLI invocation
        if cleaned.startswith('az '):
            cleaned = cleaned[3:].strip()
        elif cleaned == 'az':
            cleaned = 'version'

        # Security check: disallow shell metacharacters
        for pattern in self.DANGEROUS_PATTERNS:
            if pattern.search(cleaned):
                raise CloudStudioError("Command rejected: contains illegal shell characters or forbidden binaries.")

        try:
            tokens = shlex.split(cleaned)
        except ValueError as exc:
            raise CloudStudioError(f"Malformed command syntax: {exc}") from exc

        if not tokens:
            raise CloudStudioError("No valid command arguments provided.")

        # Ensure --subscription is automatically injected if specified in target_context and not overridden
        sub_id = target_context.get('subscription_id')
        if sub_id and '--subscription' not in tokens and '-s' not in tokens:
            # Only inject if subcommands usually accept it (skip version, login, logout, account list)
            first = tokens[0].lower()
            if first not in {'version', 'login', 'logout', 'upgrade', 'interactive'}:
                tokens.extend(['--subscription', sub_id])

        # Enforce json output if not explicitly requested in other format
        has_output = any(tok in {'-o', '--output'} for tok in tokens)
        if not has_output:
            tokens.extend(['--output', 'json'])

        start_time = time.perf_counter()
        proc = self._run_az(tokens, timeout=90)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)

        parsed_json = None
        if proc.returncode == 0 and proc.stdout:
            try:
                parsed_json = json.loads(proc.stdout)
            except json.JSONDecodeError:
                pass

        return {
            'ok': proc.returncode == 0,
            'command': f"az {' '.join(tokens)}",
            'returncode': proc.returncode,
            'stdout': proc.stdout,
            'stderr': proc.stderr,
            'json_data': parsed_json,
            'duration_ms': duration_ms,
        }

    def get_resource_details(self, resource_id: str) -> Dict[str, Any]:
        """Fetch full details and properties for a specific Azure resource."""
        if not resource_id:
            raise CloudStudioError("Resource ID is required.")
        proc = self._run_az(['resource', 'show', '--ids', resource_id, '--output', 'json'])
        if proc.returncode != 0:
            raise CloudStudioError(f"Failed to fetch resource details: {proc.stderr.strip()}")
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise CloudStudioError("Invalid JSON returned for resource details") from exc

    def create_resource_group(self, name: str, location: str = 'eastus', subscription_id: Optional[str] = None) -> Dict[str, Any]:
        """Create a new Azure Resource Group."""
        if not name:
            raise CloudStudioError("Resource group name is required.")
        args = ['group', 'create', '--name', name, '--location', location, '--output', 'json']
        if subscription_id:
            args.extend(['--subscription', subscription_id])
        proc = self._run_az(args)
        if proc.returncode != 0:
            raise CloudStudioError(f"Failed to create resource group: {proc.stderr.strip()}")
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError:
            return {'name': name, 'location': location, 'status': 'Succeeded'}

    def delete_resource_group(self, name: str, subscription_id: Optional[str] = None) -> Dict[str, Any]:
        """Delete an Azure Resource Group."""
        if not name:
            raise CloudStudioError("Resource group name is required.")
        args = ['group', 'delete', '--name', name, '--yes', '--no-wait']
        if subscription_id:
            args.extend(['--subscription', subscription_id])
        proc = self._run_az(args)
        if proc.returncode != 0:
            raise CloudStudioError(f"Failed to delete resource group: {proc.stderr.strip()}")
        return {'ok': True, 'name': name, 'message': f"Deletion of resource group '{name}' initiated."}

    def delete_resource(self, resource_id: str) -> Dict[str, Any]:
        """Delete an Azure resource by ID."""
        if not resource_id:
            raise CloudStudioError("Resource ID is required.")
        proc = self._run_az(['resource', 'delete', '--ids', resource_id, '--verbose'])
        if proc.returncode != 0:
            raise CloudStudioError(f"Failed to delete resource: {proc.stderr.strip()}")
        return {'ok': True, 'id': resource_id, 'message': 'Resource deleted successfully.'}

    def vm_action(self, resource_group: str, vm_name: str, action: str) -> Dict[str, Any]:
        """Perform power lifecycle actions on virtual machines (start, stop, restart)."""
        if action not in {'start', 'stop', 'restart', 'deallocate'}:
            raise CloudStudioError(f"Unsupported VM action: '{action}'")
        subcmd = 'deallocate' if action == 'stop' else action
        proc = self._run_az(['vm', subcmd, '-g', resource_group, '-n', vm_name, '--output', 'json'], timeout=90)
        if proc.returncode != 0:
            raise CloudStudioError(f"Failed to execute VM {action}: {proc.stderr.strip()}")
        return {'ok': True, 'action': action, 'vm': vm_name, 'resource_group': resource_group}

    def create_resource(self, rtype: str, config: Dict[str, Any], target_context: Dict[str, Any]) -> Dict[str, Any]:
        """Create cloud resources (VM, Storage, KeyVault, VNet, AppService) using CLI."""
        rg = (config.get('resource_group') or target_context.get('resource_group') or '').strip()
        name = config.get('name', '').strip()
        loc = config.get('location') or 'westus2'
        sub_id = target_context.get('subscription_id')

        if not rg:
            raise CloudStudioError("Resource group is required to create resources.")
        if not name:
            raise CloudStudioError("Resource name is required.")

        rtype = rtype.lower().strip()

        if rtype in ('vm', 'virtualmachine'):
            image = config.get('image', 'Ubuntu2204')
            size = config.get('size', 'Standard_B1s')
            admin_user = config.get('admin_username', 'azureuser')
            args = [
                'vm', 'create',
                '-g', rg, '-n', name,
                '--image', image,
                '--size', size,
                '--admin-username', admin_user,
                '--generate-ssh-keys',
                '--location', loc,
                '--output', 'json'
            ]
        elif rtype in ('storage', 'storageaccount'):
            sku = config.get('sku', 'Standard_LRS')
            args = [
                'storage', 'account', 'create',
                '-g', rg, '-n', name,
                '--location', loc,
                '--sku', sku,
                '--output', 'json'
            ]
        elif rtype in ('keyvault', 'vault'):
            args = [
                'keyvault', 'create',
                '-g', rg, '-n', name,
                '--location', loc,
                '--output', 'json'
            ]
        elif rtype in ('vnet', 'virtualnetwork'):
            prefix = config.get('address_prefix', '10.0.0.0/16')
            subnet = config.get('subnet_name', 'default')
            args = [
                'network', 'vnet', 'create',
                '-g', rg, '-n', name,
                '--location', loc,
                '--address-prefixes', prefix,
                '--subnet-name', subnet,
                '--output', 'json'
            ]
        else:
            raise CloudStudioError(f"Unsupported resource creation type: '{rtype}'")

        if sub_id:
            args.extend(['--subscription', sub_id])

        proc = self._run_az(args, timeout=180)
        if proc.returncode != 0:
            raise CloudStudioError(f"Failed to create {rtype}: {proc.stderr.strip()}")

        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError:
            return {'ok': True, 'name': name, 'type': rtype, 'resource_group': rg, 'location': loc}


class CloudStudioManager:
    """Manages cloud studio context, history, and active providers."""

    def __init__(self, db_path: str | Path = 'data/cloud_studio.json'):
        self.db_path = Path(db_path)
        self._providers: Dict[str, CloudStudioProvider] = {
            'azure': AzureStudioProvider(),
        }
        self._ensure_db()

    def _ensure_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.db_path.exists():
            default_state = {
                'active_context': {
                    'provider': 'azure',
                    'subscription_id': '',
                    'subscription_name': '',
                    'resource_group': '',
                    'environment': 'development',
                },
                'history': [],
            }
            self._save(default_state)

    def _load(self) -> Dict[str, Any]:
        try:
            return json.loads(self.db_path.read_text(encoding='utf-8'))
        except Exception:
            return {
                'active_context': {
                    'provider': 'azure',
                    'subscription_id': '',
                    'subscription_name': '',
                    'resource_group': '',
                    'environment': 'development',
                },
                'history': [],
            }

    def _save(self, data: Dict[str, Any]) -> None:
        tmp = self.db_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, indent=2), encoding='utf-8')
        tmp.replace(self.db_path)

    def register_provider(self, provider: CloudStudioProvider) -> None:
        """Register or override a cloud studio provider."""
        self._providers[provider.provider_id] = provider

    def get_provider(self, provider_id: str = 'azure') -> CloudStudioProvider:
        provider = self._providers.get(provider_id)
        if not provider:
            raise CloudStudioError(f"Unsupported cloud provider: '{provider_id}'")
        return provider

    def get_active_context(self) -> Dict[str, Any]:
        state = self._load()
        return state.get('active_context', {
            'provider': 'azure',
            'subscription_id': '',
            'subscription_name': '',
            'resource_group': '',
            'environment': 'development',
        })

    def set_active_context(
        self,
        subscription_id: Optional[str] = None,
        subscription_name: Optional[str] = None,
        resource_group: Optional[str] = None,
        environment: Optional[str] = None,
        provider: str = 'azure',
    ) -> Dict[str, Any]:
        state = self._load()
        ctx = state.get('active_context', {})
        if provider:
            ctx['provider'] = provider
        if subscription_id is not None:
            ctx['subscription_id'] = subscription_id
            if provider == 'azure':
                try:
                    p = self.get_provider('azure')
                    if p.check_cli_available():
                        p._run_az(['account', 'set', '--subscription', subscription_id])
                except Exception:
                    pass
        if subscription_name is not None:
            ctx['subscription_name'] = subscription_name
        if resource_group is not None:
            ctx['resource_group'] = resource_group
        if environment is not None:
            ctx['environment'] = environment

        state['active_context'] = ctx
        self._save(state)
        return ctx

    def get_status(self, provider_id: str = 'azure') -> Dict[str, Any]:
        provider = self.get_provider(provider_id)
        auth = provider.get_auth_status()
        context = self.get_active_context()
        return {
            'provider': provider.provider_id,
            'display_name': provider.display_name,
            'cli_command': provider.cli_command,
            'cli_available': provider.check_cli_available(),
            'auth': auth,
            'active_context': context,
        }

    def list_subscriptions(self, provider_id: str = 'azure') -> List[Dict[str, Any]]:
        provider = self.get_provider(provider_id)
        live_subs: List[Dict[str, Any]] = []
        try:
            live_subs = provider.list_subscriptions()
        except Exception:
            pass

        state = self._load()
        custom_subs = state.get('custom_subscriptions', [])
        existing_ids = {s.get('id') for s in live_subs}
        for c in custom_subs:
            if c.get('id') not in existing_ids:
                live_subs.append(c)
        return live_subs

    def add_custom_subscription(
        self,
        subscription_id: str,
        name: Optional[str] = None,
        tenant_id: Optional[str] = None,
        provider_id: str = 'azure',
    ) -> Dict[str, Any]:
        sub_id = subscription_id.strip()
        if not sub_id:
            raise CloudStudioError("Subscription ID is required.")

        sub_name = (name or '').strip() or f"Subscription ({sub_id[:8]}...)"
        state = self._load()
        custom_subs = state.setdefault('custom_subscriptions', [])

        for item in custom_subs:
            if item.get('id') == sub_id:
                item['name'] = sub_name
                if tenant_id:
                    item['tenant_id'] = tenant_id.strip()
                break
        else:
            custom_subs.append({
                'id': sub_id,
                'name': sub_name,
                'tenant_id': (tenant_id or '').strip(),
                'state': 'Enabled',
                'is_default': True,
                'added_at': datetime.now(timezone.utc).isoformat(),
            })

        self._save(state)
        self.set_active_context(
            subscription_id=sub_id,
            subscription_name=sub_name,
            provider=provider_id,
        )

        # Attempt to set active subscription in local az CLI if available
        provider = self.get_provider(provider_id)
        if provider_id == 'azure' and provider.check_cli_available():
            try:
                subprocess.run(['az', 'account', 'set', '--subscription', sub_id], capture_output=True, text=True, timeout=20)
            except Exception:
                pass

        return {'id': sub_id, 'name': sub_name, 'active': True}

    def list_resource_groups(
        self,
        provider_id: str = 'azure',
        subscription_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        provider = self.get_provider(provider_id)
        target_sub = subscription_id or self.get_active_context().get('subscription_id')
        return provider.list_resource_groups(target_sub or None)

    def list_resources(
        self,
        provider_id: str = 'azure',
        subscription_id: Optional[str] = None,
        resource_group: Optional[str] = None,
        resource_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        provider = self.get_provider(provider_id)
        ctx = self.get_active_context()
        target_sub = subscription_id or ctx.get('subscription_id') or None
        target_rg = resource_group or (ctx.get('resource_group') if resource_group is None else None)
        return provider.list_resources(
            subscription_id=target_sub,
            resource_group=target_rg or None,
            resource_type=resource_type or None,
        )

    def run_cli_command(
        self,
        command: str,
        provider_id: str = 'azure',
        user: Optional[str] = None,
    ) -> Dict[str, Any]:
        provider = self.get_provider(provider_id)
        context = self.get_active_context()
        exec_result = provider.execute_command(command, context)

        # Audit history record
        record = {
            'id': str(uuid.uuid4()),
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'provider': provider_id,
            'command': exec_result.get('command', command),
            'subscription_id': context.get('subscription_id', ''),
            'environment': context.get('environment', 'development'),
            'ok': exec_result.get('ok', False),
            'returncode': exec_result.get('returncode', 1),
            'duration_ms': exec_result.get('duration_ms', 0),
            'user': user or 'admin',
        }

        state = self._load()
        history = state.get('history', [])
        history.insert(0, record)
        state['history'] = history[:100]  # retain latest 100 audit entries
        self._save(state)

        exec_result['audit_id'] = record['id']
        return exec_result

    def get_resource_details(self, resource_id: str, provider_id: str = 'azure') -> Dict[str, Any]:
        provider = self.get_provider(provider_id)
        if hasattr(provider, 'get_resource_details'):
            return provider.get_resource_details(resource_id)
        raise CloudStudioError(f"Provider '{provider_id}' does not support resource detail inspection.")

    def create_resource_group(
        self,
        name: str,
        location: str = 'eastus',
        subscription_id: Optional[str] = None,
        provider_id: str = 'azure',
    ) -> Dict[str, Any]:
        provider = self.get_provider(provider_id)
        target_sub = subscription_id or self.get_active_context().get('subscription_id')
        if hasattr(provider, 'create_resource_group'):
            return provider.create_resource_group(name=name, location=location, subscription_id=target_sub or None)
        raise CloudStudioError(f"Provider '{provider_id}' does not support creating resource groups.")

    def delete_resource_group(
        self,
        name: str,
        subscription_id: Optional[str] = None,
        provider_id: str = 'azure',
    ) -> Dict[str, Any]:
        provider = self.get_provider(provider_id)
        target_sub = subscription_id or self.get_active_context().get('subscription_id')
        if hasattr(provider, 'delete_resource_group'):
            return provider.delete_resource_group(name=name, subscription_id=target_sub or None)
        raise CloudStudioError(f"Provider '{provider_id}' does not support deleting resource groups.")

    def delete_resource(self, resource_id: str, provider_id: str = 'azure') -> Dict[str, Any]:
        provider = self.get_provider(provider_id)
        if hasattr(provider, 'delete_resource'):
            return provider.delete_resource(resource_id)
        raise CloudStudioError(f"Provider '{provider_id}' does not support resource deletion.")

    def vm_action(self, resource_group: str, vm_name: str, action: str, provider_id: str = 'azure') -> Dict[str, Any]:
        provider = self.get_provider(provider_id)
        if hasattr(provider, 'vm_action'):
            return provider.vm_action(resource_group=resource_group, vm_name=vm_name, action=action)
        raise CloudStudioError(f"Provider '{provider_id}' does not support VM power actions.")

    def create_resource(self, rtype: str, config: Dict[str, Any], provider_id: str = 'azure') -> Dict[str, Any]:
        provider = self.get_provider(provider_id)
        ctx = self.get_active_context()
        if hasattr(provider, 'create_resource'):
            return provider.create_resource(rtype=rtype, config=config, target_context=ctx)
        raise CloudStudioError(f"Provider '{provider_id}' does not support direct resource creation.")

    def get_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        state = self._load()
        return state.get('history', [])[:limit]

    def clear_history(self) -> None:
        state = self._load()
        state['history'] = []
        self._save(state)
