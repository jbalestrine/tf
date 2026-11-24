"""
Echo AI Copilot Tool Registry & Agent Execution Dispatcher.
Defines formal tool schemas and execution handlers for platform operations.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


class EchoToolRegistry:
    """Registry of formal, callable tools for Echo Copilot."""

    def __init__(self, root_dir: str | Path = "."):
        self.root_dir = Path(root_dir).resolve()
        self.scripts_dir = self.root_dir / "data" / "scripts"
        self.scripts_dir.mkdir(parents=True, exist_ok=True)
        self._tools: Dict[str, Dict[str, Any]] = {}
        self._register_default_tools()

    def register(
        self,
        name: str,
        description: str,
        parameters: Dict[str, Any],
        handler: Callable[..., Any],
    ) -> None:
        """Register a tool with its JSON schema and execution handler."""
        self._tools[name] = {
            "name": name,
            "description": description,
            "parameters": parameters,
            "handler": handler,
        }

    def list_schemas(self) -> List[Dict[str, Any]]:
        """Return OpenAI / Copilot compatible tool definition schemas."""
        return [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["parameters"],
                },
            }
            for t in self._tools.values()
        ]

    def execute_tool(self, name: str, arguments: Dict[str, Any], user: str = "admin") -> Dict[str, Any]:
        """Execute a registered tool safely and capture execution metrics."""
        tool = self._tools.get(name)
        if not tool:
            return {"ok": False, "error": f"Tool '{name}' is not registered."}

        start_t = time.perf_counter()
        try:
            result = tool["handler"](**arguments)
            dur = round((time.perf_counter() - start_t) * 1000, 1)
            return {"ok": True, "tool": name, "result": result, "duration_ms": dur}
        except Exception as exc:
            dur = round((time.perf_counter() - start_t) * 1000, 1)
            return {"ok": False, "tool": name, "error": str(exc), "duration_ms": dur}

    # -------------------------------------------------------------
    # Built-In Tool Implementations
    # -------------------------------------------------------------
    def _register_default_tools(self) -> None:
        self.register(
            name="azure_get_resources",
            description="Query live Azure resources and resource groups in the active subscription.",
            parameters={"type": "object", "properties": {"resource_group": {"type": "string"}}},
            handler=self._tool_azure_get_resources,
        )
        self.register(
            name="azure_execute_cli",
            description="Execute a scoped Azure CLI (az) command against the active subscription.",
            parameters={
                "type": "object",
                "properties": {"command": {"type": "string", "description": "CLI command without leading az"}},
                "required": ["command"],
            },
            handler=self._tool_azure_execute_cli,
        )
        self.register(
            name="pipeline_get_status",
            description="List configured CI/CD pipelines and recent execution run statuses.",
            parameters={"type": "object", "properties": {"limit": {"type": "integer", "default": 5}}},
            handler=self._tool_pipeline_get_status,
        )
        self.register(
            name="pipeline_trigger_run",
            description="Trigger a CI/CD pipeline execution by pipeline ID.",
            parameters={
                "type": "object",
                "properties": {
                    "pipeline_id": {"type": "string"},
                    "force": {"type": "boolean", "default": False},
                },
                "required": ["pipeline_id"],
            },
            handler=self._tool_pipeline_trigger_run,
        )
        self.register(
            name="git_get_status",
            description="Inspect active Git branch, commit status, and modified worktree files.",
            parameters={"type": "object", "properties": {}},
            handler=self._tool_git_get_status,
        )
        self.register(
            name="read_file",
            description="Read file contents from the MasterChief workspace.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Relative file path"}},
                "required": ["path"],
            },
            handler=self._tool_read_file,
        )
        self.register(
            name="save_script",
            description="Save an automation script (Python, PowerShell, Bash, Terraform) into data/scripts/.",
            parameters={
                "type": "object",
                "properties": {
                    "filename": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["filename", "content"],
            },
            handler=self._tool_save_script,
        )
        self.register(
            name="run_script",
            description="Execute a script in data/scripts/ and return its output.",
            parameters={
                "type": "object",
                "properties": {
                    "filename": {"type": "string"},
                    "args": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["filename"],
            },
            handler=self._tool_run_script,
        )

    def _tool_azure_get_resources(self, resource_group: Optional[str] = None) -> Dict[str, Any]:
        from managers.cloud_studio import CloudStudioManager
        csm = CloudStudioManager(self.root_dir / "data" / "cloud_studio.json")
        ctx = csm.get_active_context()
        resources = csm.list_resources(resource_group=resource_group)
        groups = csm.list_resource_groups()
        return {
            "subscription_id": ctx.get("subscription_id"),
            "subscription_name": ctx.get("subscription_name"),
            "resource_group_count": len(groups),
            "resource_groups": [g.get("name") for g in groups],
            "resource_count": len(resources),
            "resources": [
                {"name": r.get("name"), "type": r.get("type"), "group": r.get("resource_group"), "location": r.get("location")}
                for r in resources
            ],
        }

    def _tool_azure_execute_cli(self, command: str) -> Dict[str, Any]:
        from managers.cloud_studio import CloudStudioManager
        csm = CloudStudioManager(self.root_dir / "data" / "cloud_studio.json")
        return csm.run_cli_command(command, provider_id="azure", user="echo-copilot")

    def _tool_pipeline_get_status(self, limit: int = 5) -> Dict[str, Any]:
        from managers.pipeline import PipelineManager
        pm = PipelineManager(self.root_dir / "data" / "pipelines.json", self.root_dir / "data" / "pipeline_runs.json")
        pipelines = pm.list_pipelines()
        runs = pm.get_runs(limit=limit)
        return {
            "pipeline_count": len(pipelines),
            "pipelines": [{"id": p.get("id"), "name": p.get("name"), "stages": len(p.get("stages", []))} for p in pipelines],
            "recent_runs": [{"id": r.get("id"), "pipeline": r.get("pipeline_name"), "status": r.get("status"), "started": r.get("started")} for r in runs],
        }

    def _tool_pipeline_trigger_run(self, pipeline_id: str, force: bool = False) -> Dict[str, Any]:
        from managers.pipeline import PipelineManager
        pm = PipelineManager(self.root_dir / "data" / "pipelines.json", self.root_dir / "data" / "pipeline_runs.json")
        run = pm.execute_pipeline(pipeline_id, user="echo-copilot", force=force)
        return {"run_id": run.get("id"), "pipeline_name": run.get("pipeline_name"), "status": run.get("status")}

    def _tool_git_get_status(self) -> Dict[str, Any]:
        b_res = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=5, cwd=self.root_dir)
        branch = b_res.stdout.strip() or "unknown"
        s_res = subprocess.run(["git", "status", "--short"], capture_output=True, text=True, timeout=5, cwd=self.root_dir)
        changes = s_res.stdout.strip().splitlines() if s_res.stdout.strip() else []
        return {"branch": branch, "modified_count": len(changes), "modified_files": changes[:20]}

    def _tool_read_file(self, path: str) -> Dict[str, Any]:
        safe_path = (self.root_dir / path).resolve()
        try:
            safe_path.relative_to(self.root_dir)
        except ValueError:
            raise ValueError("File access outside project root is blocked.")
        if not safe_path.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        content = safe_path.read_text(encoding="utf-8", errors="replace")
        return {"path": path, "size_bytes": len(content), "content": content[:8000]}

    def _tool_save_script(self, filename: str, content: str) -> Dict[str, Any]:
        clean_name = Path(filename).name
        target = self.scripts_dir / clean_name
        target.write_text(content, encoding="utf-8")
        return {"filename": clean_name, "path": str(target.relative_to(self.root_dir)), "size_bytes": len(content)}

    def _tool_run_script(self, filename: str, args: Optional[List[str]] = None) -> Dict[str, Any]:
        clean_name = Path(filename).name
        target = self.scripts_dir / clean_name
        if not target.is_file():
            raise FileNotFoundError(f"Script not found: data/scripts/{clean_name}")
        ext = target.suffix.lower()
        if ext == ".ps1":
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(target)]
        elif ext == ".py":
            cmd = [sys.executable, str(target)]
        elif ext in (".sh", ".bash"):
            cmd = ["bash", str(target)]
        elif ext == ".bat":
            cmd = ["cmd.exe", "/c", str(target)]
        else:
            raise ValueError(f"Unsupported script extension: {ext}")

        proc = subprocess.run(cmd + (args or []), capture_output=True, text=True, timeout=60, cwd=self.root_dir)
        return {
            "filename": clean_name,
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
        }
