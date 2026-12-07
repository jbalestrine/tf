"""Admin-controlled Echo Chat permissions and tuning, stored in data/echo_permissions.json."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

PERMISSION_FIELDS: dict[str, dict[str, Any]] = {
    "admin_full_access": {
        "type": bool, "default": True,
        "label": "Admin full access",
        "help": "When you are signed in as the RBAC admin, Echo Chat, Chat01, and ChatServ obey every request: "
                "write and apply files without approval cards (any project path), run scripts, install modules, "
                "and fix scripts until they run. Other logins never get these powers.",
    },
    "chat_actions": {
        "type": bool, "default": False,
        "label": "Chat mode can act",
        "help": "Chat / Brainstorm mode may stage file changes (and run scripts when allowed) like Agent mode.",
    },
    "auto_apply_changes": {
        "type": bool, "default": False,
        "label": "Apply file changes without an approval card",
        "help": "Echo's file changes are written immediately (with backups) instead of waiting for Approve.",
    },
    "relaxed_file_targets": {
        "type": bool, "default": False,
        "label": "Allow file changes without naming the file",
        "help": "Echo may choose the target file; new unnamed scripts are saved under scripts/echo/.",
    },
    "run_scripts": {
        "type": bool, "default": False,
        "label": "Run scripts",
        "help": "Echo may run project scripts (.py, .ps1, .sh) when you ask, including scripts it just wrote.",
    },
    "background_reflections": {
        "type": bool, "default": False,
        "label": "Background reflections",
        "help": "Hourly Magi reflections. They share the CPU model and can delay chat replies.",
    },
    "chat_temperature": {
        "type": float, "default": 0.75, "min": 0.0, "max": 1.5,
        "label": "Chat temperature", "help": "Lower is more focused; higher is more creative.",
    },
    "agent_temperature": {
        "type": float, "default": 0.15, "min": 0.0, "max": 1.5,
        "label": "Agent / code temperature", "help": "Used in Agent mode and for code requests.",
    },
    "chat_max_tokens": {
        "type": int, "default": 1024, "min": 64, "max": 4096,
        "label": "Chat reply token cap", "help": "Upper limit only; replies stop earlier when finished.",
    },
    "agent_max_tokens": {
        "type": int, "default": 1536, "min": 64, "max": 4096,
        "label": "Agent reply token cap", "help": "Upper limit for Agent mode replies and file drafts.",
    },
    "max_tool_steps": {
        "type": int, "default": 4, "min": 1, "max": 8,
        "label": "Agent tool steps", "help": "Each step is a full model pass; fewer steps answer faster.",
    },
    "max_fix_attempts": {
        "type": int, "default": 3, "min": 0, "max": 8,
        "label": "Script fix attempts",
        "help": "When a script Echo runs fails, Echo rewrites and reruns it up to this many times.",
    },
}

_ADMIN_ACTIONS = ("chat_actions", "auto_apply_changes", "relaxed_file_targets", "run_scripts")


def effective_permissions(settings: dict[str, Any], is_admin: bool) -> dict[str, Any]:
    """Admin full access turns every action on; any other caller gets none of them."""
    effective = dict(settings)
    effective["unrestricted_paths"] = False
    if not is_admin:
        for name in _ADMIN_ACTIONS:
            effective[name] = False
        effective["max_fix_attempts"] = 0
    elif effective.get("admin_full_access"):
        for name in _ADMIN_ACTIONS:
            effective[name] = True
        effective["unrestricted_paths"] = True
    return effective

_lock = threading.Lock()
_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def default_permissions() -> dict[str, Any]:
    return {name: spec["default"] for name, spec in PERMISSION_FIELDS.items()}


def _settings_path(root_dir: str | Path) -> Path:
    return Path(root_dir).resolve() / "data" / "echo_permissions.json"


def _coerce(name: str, value: Any) -> Any:
    spec = PERMISSION_FIELDS[name]
    kind = spec["type"]
    if kind is bool:
        if not isinstance(value, bool):
            raise ValueError(f"{name} must be true or false.")
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number.")
    if kind is int:
        if float(value) != int(value):
            raise ValueError(f"{name} must be a whole number.")
        value = int(value)
    else:
        value = float(value)
    if not spec["min"] <= value <= spec["max"]:
        raise ValueError(f"{name} must be between {spec['min']} and {spec['max']}.")
    return value


def load_permissions(root_dir: str | Path) -> dict[str, Any]:
    path = _settings_path(root_dir)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return default_permissions()
    key = str(path)
    with _lock:
        cached = _cache.get(key)
        if cached and cached[0] == mtime:
            return dict(cached[1])
    settings = default_permissions()
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stored = {}
    if isinstance(stored, dict):
        for name in PERMISSION_FIELDS:
            if name in stored:
                try:
                    settings[name] = _coerce(name, stored[name])
                except ValueError:
                    pass
    with _lock:
        _cache[key] = (mtime, settings)
    return dict(settings)


def save_permissions(root_dir: str | Path, updates: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(updates, dict):
        raise ValueError("Permissions must be a JSON object.")
    unknown = set(updates) - set(PERMISSION_FIELDS)
    if unknown:
        raise ValueError("Unknown permission: " + ", ".join(sorted(unknown)))
    settings = load_permissions(root_dir)
    for name, value in updates.items():
        settings[name] = _coerce(name, value)
    path = _settings_path(root_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    temp.replace(path)
    with _lock:
        _cache.pop(str(path), None)
    return dict(settings)


def permission_schema() -> list[dict[str, Any]]:
    schema = []
    for name, spec in PERMISSION_FIELDS.items():
        item = {
            "name": name,
            "type": {bool: "boolean", int: "integer", float: "number"}[spec["type"]],
            "default": spec["default"],
            "label": spec["label"],
            "help": spec["help"],
        }
        if "min" in spec:
            item["min"] = spec["min"]
            item["max"] = spec["max"]
        schema.append(item)
    return schema
