"""
Multi-Page Web App Interaction Tools and Frontend Bridge for Echo Copilot.
Enables Echo to navigate pages, inspect UI state, update components,
and trigger browser-side actions across MasterChief.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("app_tools")

APP_PAGES = {
    "azure": ("/azure-studio", "Azure Studio subscription and live resource management"),
    "azure_studio": ("/azure-studio", "Azure Studio subscription and live resource management"),
    "pipelines": ("/pipelines", "Pipeline Studio CI/CD orchestrator"),
    "pipeline_studio": ("/pipelines", "Pipeline Studio CI/CD orchestrator"),
    "archetypes": ("/ext/archetype_studio/", "Archetype Studio visual architecture whiteboard"),
    "archetype_studio": ("/ext/archetype_studio/", "Archetype Studio visual architecture whiteboard"),
    "cloud": ("/cloud", "Multi-Cloud overview and cost portal"),
    "deploy": ("/deploy-center", "Deployment Center (WPF, EXE, PyPI packaging)"),
    "deploy_center": ("/deploy-center", "Deployment Center (WPF, EXE, PyPI packaging)"),
    "secrets": ("/secrets", "Encrypted Secrets Vault"),
    "rbac": ("/rbac", "Role-based access control and user management"),
    "observability": ("/observability", "Prometheus metrics, Grafana dashboards, and Loki logs"),
    "diagnostics": ("/sys/diagnostics", "System health and memory diagnostics"),
    "scm": ("/sys/scm", "Git Command Center and SCM"),
    "git": ("/sys/scm", "Git Command Center and SCM"),
    "scripts": ("/scripts", "Scripts library and execution hub"),
    "code_ui": ("/masterchief_code_ui", "Web IDE and in-browser code editor"),
    "ide": ("/masterchief_code_ui", "Web IDE and in-browser code editor"),
    "manager": ("/manager", "Agile Kanban board and task manager"),
    "backups": ("/backups", "Data directory and vault backups"),
    "marketplace": ("/marketplace", "Community add-ons and module marketplace"),
    "chat": ("/echo-chat", "Echo AI Copilot chat workspace"),
    "enterprise_layout": ("/enterprise-layout", "Enterprise IDE Studio shell"),
    "home": ("/", "MasterChief main dashboard"),
    "dashboard": ("/", "MasterChief main dashboard"),
}

APP_INTERACTION_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "navigate_to_page",
            "description": "Navigate the browser to any page or studio in MasterChief.",
            "parameters": {
                "type": "object",
                "properties": {
                    "route": {
                        "type": "string",
                        "description": "Target in-app route (e.g. '/azure-studio', '/pipelines', '/deploy-center', '/ext/archetype_studio/')",
                    },
                    "reason": {"type": "string", "description": "Why navigation is requested"},
                },
                "required": ["route"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_current_page_state",
            "description": "Read the state and active context of the current workspace.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_ui_state",
            "description": "Update UI components or form fields on the active page.",
            "parameters": {
                "type": "object",
                "properties": {
                    "component": {"type": "string", "description": "ID or name of component to update"},
                    "data": {"type": "object", "description": "State or values to apply"},
                },
                "required": ["component", "data"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "execute_page_action",
            "description": "Trigger an interactive action on the page (e.g. click a button, open modal, run filter).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action_type": {"type": "string", "enum": ["click", "open_modal", "filter", "submit"]},
                    "selector": {"type": "string", "description": "DOM element selector or element ID"},
                    "value": {"type": "string", "description": "Optional value for filter or input"},
                },
                "required": ["action_type", "selector"],
            },
        },
    },
]


class AppInteractionBridge:
    """Detects and formulates structured tool calls for browser-side execution."""

    def __init__(self, root_dir: str | Path = "."):
        self.root_dir = Path(root_dir).resolve()

    def detect_navigation_intent(self, message: str) -> Optional[Dict[str, Any]]:
        """Check if user message requests opening or navigating to a specific page."""
        low = message.strip().casefold()
        nav_verbs = r"\b(?:open|go to|take me to|navigate to|show me|switch to|launch|view)\b"
        if not re.search(nav_verbs, low):
            return None

        for key, (route, desc) in APP_PAGES.items():
            pattern = rf"\b{re.escape(key.replace('_', ' '))}\b"
            if re.search(pattern, low):
                return {
                    "tool": "navigate_to_page",
                    "arguments": {"route": route, "reason": f"User requested opening {desc}"},
                }

        return None

    def get_current_page_state(self) -> Dict[str, Any]:
        """Read the state and active context of the current workspace."""
        active_ctx = {}
        try:
            from managers.cloud_studio import CloudStudioManager
            csm = CloudStudioManager(self.root_dir / "data" / "cloud_studio.json")
            active_ctx = csm.get_active_context()
        except Exception:
            pass

        return {
            "ok": True,
            "active_context": active_ctx,
            "available_routes": APP_PAGES,
            "tools": APP_INTERACTION_TOOLS,
        }

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return APP_INTERACTION_TOOLS

    def execute_server_action(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Execute server-side handling or return client instructions for a tool call."""
        if tool_name == "navigate_to_page":
            target_route = arguments.get("route", "/")
            return {
                "ok": True,
                "client_action": "navigate",
                "route": target_route,
                "message": f"Navigating to {target_route}...",
            }

        if tool_name == "get_current_page_state":
            return self.get_current_page_state()

        if tool_name in ("update_ui_state", "execute_page_action"):
            return {
                "ok": True,
                "client_action": "dom_event",
                "tool": tool_name,
                "arguments": arguments,
            }

        return {"ok": False, "error": f"Unknown interaction tool: {tool_name}"}


_global_bridge: Optional[AppInteractionBridge] = None


def get_app_bridge(root_dir: str | Path = ".") -> AppInteractionBridge:
    global _global_bridge
    if _global_bridge is None:
        _global_bridge = AppInteractionBridge(root_dir)
    return _global_bridge
