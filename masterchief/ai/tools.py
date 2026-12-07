"""Validated local and browser-side tools exposed to Echo."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from .repo_rag import RepoRAG, get_repo_rag


TOOL_SCHEMAS = [
    {"name": "navigate_to", "parameters": {"route": "string"}},
    {"name": "read_page_dom", "parameters": {}},
    {"name": "interact_element", "parameters": {"action": "click|type|submit", "selector": "string", "value": "optional string"}},
    {"name": "query_repo", "parameters": {"search_term": "string"}},
    {"name": "write_or_edit_file", "parameters": {
        "path": "repository-relative path",
        "code": "full file content; omit when using edits",
        "edits": "for an existing file: list of {find: exact source text matching once, replace: replacement text}; omit when using code",
    }},
    {"name": "get_site_health", "parameters": {}},
]

_ALLOWED_ROUTES = {
    "/", "/echo-chat", "/azure-studio", "/pipelines", "/deploy-center",
    "/cloud", "/rbac", "/scripts", "/observability", "/sys/diagnostics",
    "/sys/scm", "/masterchief_code_ui", "/manager", "/marketplace",
}


class AITools:
    def __init__(self, root_dir: str | Path = ".", repo: RepoRAG | None = None):
        self.root_dir = Path(root_dir).resolve()
        self.repo = repo or get_repo_rag(self.root_dir)

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "navigate_to":
            route = str(arguments.get("route", ""))
            if not route.startswith("/") or route.startswith("//") or route not in _ALLOWED_ROUTES:
                raise ValueError("Navigation route is not in the allowed in-app route list.")
            return {"client_action": "navigate", "route": route}
        if name == "read_page_dom":
            return {"client_action": "read_page_dom"}
        if name == "interact_element":
            action = str(arguments.get("action", "")).casefold()
            selector = str(arguments.get("selector", ""))
            if action not in {"click", "type", "submit"} or not selector or len(selector) > 200:
                raise ValueError("Only click, type, and submit actions with a selector are supported.")
            return {
                "client_action": "interact_element",
                "action": action,
                "selector": selector,
                "value": str(arguments.get("value", ""))[:1000],
            }
        if name == "query_repo":
            results = self.repo.retrieve(str(arguments.get("search_term", "")))
            return {"results": results}
        if name == "write_or_edit_file":
            raise ValueError("File changes must be staged as an approval proposal by EchoAIEngine.")
        if name == "get_site_health":
            return self.site_health()
        raise ValueError(f"Unknown AI tool: {name}")

    def site_health(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "repository_exists": self.root_dir.is_dir(),
            "python": os.sys.version.split()[0],
        }
        try:
            proc = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=self.root_dir,
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            result["git_branch"] = proc.stdout.strip() if proc.returncode == 0 else "unavailable"
        except (OSError, subprocess.TimeoutExpired):
            result["git_branch"] = "unavailable"
        return result
