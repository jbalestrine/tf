"""
MasterChief Dynamic SysAdmin Bot Engine (Eggdrop / IRC Inspired)
A modular, extensible bot architecture with dynamic command binding,
MasterChief platform integration (Azure, Pipelines, Git, Scripts),
and crash-proof execution boundaries.
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

from managers.echo_tools import EchoToolRegistry


class EchoEggdropBot:
    """Dynamic, extensible SysAdmin bot with Eggdrop-style command binding."""

    def __init__(self, root_dir: str | Path = "."):
        self.root_dir = Path(root_dir).resolve()
        self.data_dir = self.root_dir / "data"
        self.binds_file = self.data_dir / "echo_binds.json"
        self.scripts_dir = self.data_dir / "scripts"
        self._ensure_dirs()
        self.tools = EchoToolRegistry(self.root_dir)
        self._system_binds: Dict[str, Callable[[List[str], str], Union[str, Dict[str, Any]]]] = {}
        self._register_core_binds()

    def _ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.scripts_dir.mkdir(parents=True, exist_ok=True)
        if not self.binds_file.exists():
            default_binds = {
                "custom": {
                    "!hello": "echo Hello! MasterChief SysAdmin Bot is online and ready.",
                    "!time": "time",
                    "!vms": "az vm list -d",
                }
            }
            self.binds_file.write_text(json.dumps(default_binds, indent=2), encoding="utf-8")

    def _load_custom_binds(self) -> Dict[str, str]:
        try:
            return json.loads(self.binds_file.read_text(encoding="utf-8")).get("custom", {})
        except Exception:
            return {}

    def _save_custom_binds(self, custom: Dict[str, str]) -> None:
        data = {"custom": custom}
        self.binds_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def register_command(self, cmd_name: str, handler: Callable[[List[str], str], str]) -> None:
        """Register a Python-level system command handler."""
        clean = cmd_name.strip().casefold()
        if not clean.startswith("!"):
            clean = "!" + clean
        self._system_binds[clean] = handler

    # -------------------------------------------------------------
    # Core Eggdrop System Binds
    # -------------------------------------------------------------
    def _register_core_binds(self) -> None:
        self.register_command("!help", self._cmd_help)
        self.register_command("!status", self._cmd_status)
        self.register_command("!az", self._cmd_azure)
        self.register_command("!azure", self._cmd_azure)
        self.register_command("!pipeline", self._cmd_pipeline)
        self.register_command("!pipe", self._cmd_pipeline)
        self.register_command("!git", self._cmd_git)
        self.register_command("!run", self._cmd_run)
        self.register_command("!write", self._cmd_write)
        self.register_command("!bind", self._cmd_bind)
        self.register_command("!reindex", self._cmd_reindex)
        self.register_command("!rag", self._cmd_reindex)
        self.register_command("!memories", self._cmd_memories)
        self.register_command("!memory", self._cmd_memories)
        self.register_command("!time", lambda args, raw: f"Current server time is **{datetime.now().strftime('%I:%M:%S %p (%A, %B %d, %Y)')}**.")

    def _cmd_reindex(self, args: List[str], raw: str) -> str:
        try:
            from masterchief.ai.repo_rag import get_repo_rag
            eng = get_repo_rag(self.root_dir)
            t = threading.Thread(target=eng.reindex, daemon=True)
            t.start()
            return "✦ **Repository source library refresh started** in the background."
        except Exception as exc:
            return f"⚠️ Reindexing failed: {exc}"

    def _cmd_memories(self, args: List[str], raw: str, user: str = "web_user") -> str:
        try:
            from masterchief.ai.memory import get_memory
            mems = get_memory(self.root_dir).list_memories(user_id=user, limit=10)
            if not mems:
                return "No persistent memories saved yet. Echo automatically learns rules, preferences, and facts as you chat."
            lines = [f"### 🧠 Persistent Memories & Learned Rules ({len(mems)})"]
            for m in mems:
                lines.append(f"- `[{m.get('category')}]` {m.get('fact')}")
            return "\n".join(lines)
        except Exception as exc:
            return f"⚠️ Could not load memories: {exc}"

    def _cmd_help(self, args: List[str], raw: str) -> str:
        lines = [
            "ECHO CHAT HELP AND CAPABILITIES",
            "",
            "CHAT AND WORKSPACE",
            "- Chat / Brainstorm: discuss tasks, search source references, and inspect the current page; no model-driven file writes or page actions.",
            "- Agent / Site-Builder: propose source changes and request same-origin page navigation, clicks, typing, or form submission.",
            "- Personas: Echo Starlite, MasterChief, and Magi share your private session and AI memory.",
            "- Google models: select an optional Google model after installing the SDK and configuring an API key. A signed-in admin is required.",
            "- Google Standard uses the SDK's default chat behavior; MasterChief companion adds persona instructions. Their saved conversations are separate from local Echo.",
            "- Google receives your message and bounded recent Google history, not automatic repository excerpts or page context. Review Google's terms and quotas; never send secrets or private code.",
            "- Sessions: create, select, and revisit conversations using the session controls.",
            "- Enterprise view: alternate workspace layout; Hide tools gives more conversation space.",
            "- Code Workspace: focused source/feedback view with links to Code UI, Add-ons, and Modules. Editor handoffs open it automatically; Conversation view restores your layout. Permissions do not change.",
            "- Auto-continue: optional response continuation; it is not an autonomous development loop.",
            "- Chat progress: elapsed time and observed preparation, model, and tool stages are shown while a request runs. Processing/generation is combined; a model timeout is reported explicitly.",
            "",
            "SOURCE SEARCH AND FILE CHANGES",
            "- !library find <words>: find paths in the local source library.",
            "- Ask naturally to inspect code; Echo searches indexed excerpts rather than reading the entire repository into context.",
            "- !reindex (alias !rag): refresh the local source library in Agent mode.",
            "- !write <language> <file name and task>: draft a file in Agent mode.",
            "- Code Wizard: guided script request under scripts/.",
            "- Code UI: Develop with Echo opens an embedded chat workspace and imports selected source (or the current buffer) as a visible, unsent draft.",
            "- Development choices: review/explain, modification planning, script development, feature planning, add-on planning, separate UI-prototype drafting, and discussion of test feedback.",
            "- Review imported source for secrets before sharing. Large buffers require a smaller selection. Unsaved editor content is reference material, not the current on-disk source.",
            "- Iterate in the same conversation: clarify goals and acceptance criteria, discuss a proposal, provide observed results, and request the next bounded change.",
            "- Prototype drafting does not automatically preview, test, or integrate the result. Use a separate candidate path and approve integration separately.",
            "- Preview UI in Code UI/module editing, or Preview candidate UI on an HTML proposal: static, unsaved browser preview. Scripts, external resources, navigation links, and form submissions are disabled.",
            "- Code UI Run records a source fingerprint, output, exit code, and completion time. Discuss test results or errors in Develop with Echo includes the last run and reports whether the current buffer still matches.",
            "- Code UI Async results can also be shared, but their source fingerprint is not verified.",
            "- Module editor Develop with Echo can stage one complete fenced draft into the current file or selected fragment. Explicit confirmation is required; it does not save, load, start, or pin the module.",
            "- Check status for Echo captures module runtime status, not proof of functional behavior. Add observed test/UI results to your development request.",
            "- Precise existing-file edits: name the file and requested change. Echo can propose exact find/replace edits without rewriting unrelated source.",
            "- Example: Edit feature.py to change the greeting text; preserve unrelated code and show a proposal.",
            "- Each exact find must match once. Missing or ambiguous matches are rejected.",
            "- Review the proposal, then Approve and save or Reject proposal. Authorized approval is required; proposals do not execute code.",
            "- Existing protections include blocked storage paths, supported file types, Python/JSON syntax validation, backups, and stale-file checks.",
            "- A complete single fenced draft can become a proposal only for an explicit new-file request, not an existing-file replacement.",
            "",
            "PLATFORM COMMANDS",
            "- help or !help: this reference, also available from the Help button.",
            "- !commands: current command catalog and configured script add-ons.",
            "- !status: platform/server status and configured Azure context.",
            "- !time: server date and time.",
            "- !az [resources|groups|show] (alias !azure): inspect Azure resources/context; requires configured access.",
            "- !pipe [list|runs] (alias !pipeline): inspect pipelines and runs. Trigger runs in Pipeline Studio, not through Echo.",
            "- !git [status|branch]: inspect repository status and branch.",
            "- !memories (alias !memory): list up to ten of your AI memories.",
            "",
            "EXPLICIT ADMIN COMMANDS - NOT MODEL TOOLS",
            "- !run <project-relative-script> [arguments]: run a script immediately as the server account; signed-in RBAC admin and same-origin request required.",
            "- Enabled script add-ons from !commands have the same immediate-execution boundary.",
            "- These explicit commands can run in Chat or Agent mode; they have no proposal preview and may change files or external systems.",
            "- !deploy (alias !github_deploy): push already committed changes to the configured Git upstream; not a commit, app update, or website deployment.",
            "- !OP / !masterchief: legacy temporary operator mode; !deop turns it off. Ordinary web script commands do not require this mode.",
            "- !bind and legacy custom Eggdrop shell binds are unavailable from Echo Chat.",
            "",
            "OTHER WORKSPACE CONTROLS",
            "- Generate Image: request an image using the configured image backend; availability depends on its setup.",
            "- Microphone and reply speech: browser voice controls; availability depends on browser support and permissions.",
            "- Commands panel: configurable voice actions; Command Center: script-backed commands and settings.",
            "- Memory search and Approvals shortcuts open their respective workspace tools.",
            "- ChatServ is a separate collaborative-room interface; room conversations do not have private Echo Chat source context or model-driven platform tools.",
            "",
            "LIMITATIONS AND SAFE USE",
            "- Echo does not have a model-facing automated test tool or a verified autonomous implement/test/fix loop.",
            "- Installation, Build, Load, Register Features, Start/Stop, and Pin remain the existing Add-ons/Modules controls; Echo does not silently invoke them.",
            "- Approving a saved proposal no longer automatically executes generated test files. Run tests explicitly with existing controls; Docker and the Ubuntu VM are not required.",
            "- Syntax validation is not a functional test. Review and verify app changes before relying on them.",
            "- Local model quality is separate from the editing mechanism; generated code can be incorrect.",
            "- Source indexing and stored feedback do not train model weights. The web training job is not integrated end to end.",
            "- AI memory, the older Echo Memory page, and feedback data are separate stores.",
            "- Never paste credentials into chat or source. Source filtering is not a guarantee that every secret is detected.",
            "",
            "This reference describes implemented abilities, not a guarantee that every optional integration is configured.",
        ]
        return "\n".join(lines)

    def _cmd_status(self, args: List[str], raw: str) -> str:
        lines = [
            "### 🛡️ MasterChief SysAdmin Status",
            f"- **Server Timestamp:** `{datetime.now().isoformat()}`",
            f"- **Repository Root:** `{self.root_dir}`",
        ]
        try:
            from managers.cloud_studio import CloudStudioManager
            csm = CloudStudioManager(self.root_dir / "data" / "cloud_studio.json")
            ctx = csm.get_active_context()
            lines.append(f"- **Active Azure Subscription:** `{ctx.get('subscription_name', 'Azure')} ({ctx.get('subscription_id')})`")
            lines.append(f"- **Target Environment:** `{ctx.get('environment', 'dev')}`")
        except Exception:
            lines.append("- **Azure Context:** `Offline / Local`")
        return "\n".join(lines)

    def _cmd_azure(self, args: List[str], raw: str) -> str:
        subcmd = args[0].casefold() if args else "resources"
        try:
            from managers.cloud_studio import CloudStudioManager
            csm = CloudStudioManager(self.root_dir / "data" / "cloud_studio.json")
            if subcmd in ("group", "groups", "rg"):
                groups = csm.list_resource_groups()
                lines = [f"### ☁️ Resource Groups ({len(groups)})"]
                for g in groups:
                    lines.append(f"- **{g.get('name')}** (`{g.get('location', 'westus2')}`)")
                return "\n".join(lines)

            resources = csm.list_resources()
            lines = [
                f"### ☁️ Active Subscription Resources ({len(resources)})",
                "| Resource Name | Type | Resource Group | Location |",
                "|---|---|---|---|",
            ]
            for r in resources:
                lines.append(f"| **{r.get('name')}** | `{r.get('type')}` | {r.get('resource_group')} | {r.get('location')} |")
            return "\n".join(lines)
        except Exception as exc:
            return f"☁️ Azure command failed: {exc}"

    def _cmd_pipeline(self, args: List[str], raw: str) -> str:
        subcmd = args[0].casefold() if args else "list"
        try:
            from managers.pipeline import PipelineManager
            pm = PipelineManager(self.root_dir / "data" / "pipelines.json", self.root_dir / "data" / "pipeline_runs.json")
            if subcmd == "runs":
                runs = pm.get_runs(limit=8)
                lines = [
                    f"### 🚀 Recent Pipeline Runs ({len(runs)})",
                    "| Run ID | Pipeline | Status | Started |",
                    "|---|---|---|---|",
                ]
                for r in runs:
                    lines.append(f"| `{r.get('id', '')[:8]}` | {r.get('pipeline_name', 'Pipeline')} | **{r.get('status')}** | {r.get('started', '')[:19]} |")
                return "\n".join(lines)

            if subcmd == "run" and len(args) > 1:
                pid = args[1]
                run = pm.execute_pipeline(pid, user="echo-bot")
                return f"🚀 Pipeline execution triggered! Run ID: `{run.get('id')[:8]}`"

            pipelines = pm.list_pipelines()
            lines = [f"### 🚀 Configured Pipelines ({len(pipelines)})"]
            for p in pipelines:
                lines.append(f"- **{p.get('name')}** (ID: `{p.get('id')[:8]}`, Stages: {len(p.get('stages', []))})")
            return "\n".join(lines)
        except Exception as exc:
            return f"🚀 Pipeline command failed: {exc}"

    def _cmd_git(self, args: List[str], raw: str) -> str:
        try:
            b_res = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=5, cwd=self.root_dir)
            branch = b_res.stdout.strip() or "unknown"
            s_res = subprocess.run(["git", "status", "--short"], capture_output=True, text=True, timeout=5, cwd=self.root_dir)
            lines = [
                "### 🗂️ Git Repository Status",
                f"- **Active Branch:** `{branch}`",
            ]
            changes = s_res.stdout.strip().splitlines() if s_res.stdout.strip() else []
            lines.append(f"- **Worktree Changes ({len(changes)}):**")
            for c in changes[:8]:
                lines.append(f"  `{c}`")
            if len(changes) > 8:
                lines.append(f"  *...and {len(changes) - 8} more files.*")
            return "\n".join(lines)
        except Exception as exc:
            return f"🗂️ Git command failed: {exc}"

    def _cmd_run(self, args: List[str], raw: str) -> str:
        if not args:
            scripts = sorted(p.name for p in self.scripts_dir.glob("*.*"))
            if not scripts:
                return "No scripts found in `data/scripts/`. Use `!write <lang> <task>` to draft one."
            return "Usage: `!run <script_name>`.\nAvailable scripts in `data/scripts/`:\n" + "\n".join(f"- `{s}`" for s in scripts)

        script_name = Path(args[0]).name
        script_file = self.scripts_dir / script_name
        if not script_file.exists():
            return f"Script not found: `data/scripts/{script_name}`."

        ext = script_file.suffix.lower()
        if ext == ".ps1":
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_file)]
        elif ext == ".py":
            cmd = [sys.executable, str(script_file)]
        elif ext in (".sh", ".bash"):
            cmd = ["bash", str(script_file)]
        elif ext == ".bat":
            cmd = ["cmd.exe", "/c", str(script_file)]
        else:
            return f"Unsupported script extension: `{ext}`"

        try:
            start_t = time.perf_counter()
            proc = subprocess.run(cmd + args[1:], capture_output=True, text=True, timeout=60, cwd=self.root_dir)
            dur = round((time.perf_counter() - start_t) * 1000, 1)
            output = (proc.stdout or "") + (proc.stderr or "")
            return f"### ⚡ Script Executed: `{script_name}` ({dur}ms, exit code {proc.returncode})\n```\n{output.strip() or '(no output)'}\n```"
        except subprocess.TimeoutExpired:
            return f"⚠️ Execution of `{script_name}` timed out after 60 seconds."
        except Exception as exc:
            return f"⚠️ Failed to execute `{script_name}`: {exc}"

    def _cmd_write(self, args: List[str], raw: str) -> str:
        return "Use Agent / Site-Builder mode to draft a file. Echo will show an approval card and will not save it until you approve."

    def _cmd_bind(self, args: List[str], raw: str) -> str:
        if not args or args[0].casefold() == "list":
            custom = self._load_custom_binds()
            if not custom:
                return "No custom binds active. Add one with `!bind add <trigger> <action>`."
            lines = ["### ⚡ Active Custom Binds"]
            for trig, act in custom.items():
                lines.append(f"- `{trig}` → `{act}`")
            return "\n".join(lines)

        action = args[0].casefold()
        if action == "add" and len(args) >= 3:
            trig = args[1].casefold()
            if not trig.startswith("!"):
                trig = "!" + trig
            cmd_body = " ".join(args[2:])
            custom = self._load_custom_binds()
            custom[trig] = cmd_body
            self._save_custom_binds(custom)
            return f"✅ Bound `{trig}` → `{cmd_body}`. Type `{trig}` anytime to run it."

        if action in ("del", "remove", "delete") and len(args) >= 2:
            trig = args[1].casefold()
            if not trig.startswith("!"):
                trig = "!" + trig
            custom = self._load_custom_binds()
            if trig in custom:
                custom.pop(trig)
                self._save_custom_binds(custom)
                return f"✅ Unbound `{trig}`."
            return f"Bind `{trig}` not found."

        return "Usage: `!bind add <trigger> <action>` or `!bind del <trigger>` or `!bind list`"

    # -------------------------------------------------------------
    # Main Message Dispatcher (Eggdrop Binds + Natural Intent)
    # -------------------------------------------------------------
    def execute(
        self,
        message: str,
        user: str = "admin",
        session_id: str = "default",
        page_summary: Any = None,
        mode: str = "chat",
        approval_user_id: str | None = None,
        persona: str = "echo",
        provider: str = "local",
        google_style: str = "standard",
        *,
        script_drafts: bool = False,
    ) -> Dict[str, Any]:
        if not isinstance(mode, str) or mode not in {"chat", "agent"}:
            return {"ok": False, "response": "Mode must be chat or agent.", "session_id": session_id}
        if not isinstance(persona, str) or persona not in {"echo", "masterchief", "magi"}:
            return {
                "ok": False,
                "response": "Persona must be echo, masterchief, or magi.",
                "session_id": session_id,
            }
        text = (message or "").strip()
        if not text:
            return {"ok": False, "response": "Empty message.", "session_id": session_id}

        start_time = time.perf_counter()
        full_access = False
        if approval_user_id and provider == "local":
            from masterchief.ai.permissions import load_permissions

            full_access = bool(load_permissions(self.root_dir)["admin_full_access"])
        gate_mode = "agent" if full_access else mode

        # 1. Check System Binds (!az, !pipe, !git, !run, !write, !bind, etc.)
        if text.startswith("!"):
            parts = text.split()
            cmd_token = parts[0].casefold()
            args = parts[1:]

            if cmd_token == "!write":
                if gate_mode != "agent":
                    return {
                        "ok": True,
                        "response": "File drafting is disabled in Chat / Brainstorm mode. Switch to Agent / Site-Builder mode to create a proposal.",
                        "session_id": session_id,
                    }
                if not args:
                    return {
                        "ok": True,
                        "response": "Usage: `!write [python|powershell|bash|terraform] <file name and task>`. The result will need approval before saving.",
                        "session_id": session_id,
                    }
                language = args[0].casefold()
                text = (
                    f"Create and write a {language} file for this request: "
                    + " ".join(args[1:])
                )
                cmd_token = ""
            elif cmd_token in {"!run", "!bind"}:
                return {
                    "ok": True,
                    "response": f"`{cmd_token}` is not available from Echo chat. Review and run scripts or manage command binds directly in the appropriate MasterChief tool.",
                    "session_id": session_id,
                }
            elif cmd_token in {"!reindex", "!rag"} and gate_mode == "chat":
                return {
                    "ok": True,
                    "response": "Repository reindexing changes local index data and is disabled in Chat / Brainstorm mode.",
                    "session_id": session_id,
                }
            elif cmd_token in {"!pipe", "!pipeline"} and args and args[0].casefold() == "run":
                return {
                    "ok": True,
                    "response": "Pipeline execution is not available through Echo chat. Review and trigger it in Pipeline Studio.",
                    "session_id": session_id,
                }

            if cmd_token in self._system_binds:
                if gate_mode == "chat" and cmd_token not in {
                    "!help", "!status", "!az", "!azure", "!pipeline", "!pipe",
                    "!git", "!time", "!memories", "!memory",
                }:
                    return {
                        "ok": True,
                        "response": f"`{cmd_token}` is disabled in read-only Chat / Brainstorm mode.",
                        "session_id": session_id,
                    }
                if cmd_token in {"!memories", "!memory"}:
                    res = self._cmd_memories(args, text, user)
                else:
                    res = self._system_binds[cmd_token](args, text)
                dur = round((time.perf_counter() - start_time) * 1000, 1)
                reply = res.get("text", res) if isinstance(res, dict) else res
                payload = {
                    "ok": True,
                    "response": reply,
                    "session_id": session_id,
                    "command": cmd_token,
                    "execution_ms": dur,
                    "timestamp": time.time(),
                }
                if isinstance(res, dict) and "action_card" in res:
                    payload["action_card"] = res["action_card"]
                return payload

            # 2. Check User-Defined Custom Binds
            custom = self._load_custom_binds()
            if cmd_token in custom:
                return {
                    "ok": True,
                    "response": "Custom command binds can run local shell commands and are not executable from Echo chat.",
                    "session_id": session_id,
                }
            if cmd_token:
                return {
                    "ok": False,
                    "response": f"Unknown Echo command: `{cmd_token}`. Send `!commands` to see available commands.",
                    "session_id": session_id,
                }

        if provider != "local":
            from masterchief.ai.engine import get_ai_engine

            return get_ai_engine(self.root_dir).respond(
                text, user_id=user, session_id=session_id, mode=mode,
                approval_user_id=approval_user_id, persona=persona, provider=provider,
                google_style=google_style,
            )

        # 2.5 Check Context Mentions (@azure, @pipeline, @git, @file)
        mention_headers = []
        low = text.lower()

        # Check multi-page navigation intent
        from managers.app_tools import get_app_bridge
        nav_intent = get_app_bridge(self.root_dir).detect_navigation_intent(text)
        if nav_intent:
            if gate_mode == "chat":
                return {
                    "ok": True,
                    "response": "Page navigation is disabled in Chat / Brainstorm mode. Switch to Agent / Site-Builder mode to navigate.",
                    "session_id": session_id,
                }
            dur = round((time.perf_counter() - start_time) * 1000, 1)
            route = nav_intent["arguments"]["route"]
            reason = nav_intent["arguments"]["reason"]
            reply = f"🚀 Navigating to **{route}** ({reason})..."
            return {
                "ok": True,
                "response": reply,
                "session_id": session_id,
                "execution_ms": dur,
                "timestamp": time.time(),
                "tool_calls": [
                    {
                        **nav_intent,
                        "client_action": "navigate",
                        "route": route,
                    }
                ],
            }

        if "@azure" in low:
            az_tool = self.tools.execute_tool("azure_get_resources", {})
            if az_tool.get("ok"):
                r_data = az_tool["result"]
                mention_headers.append(f"**[@azure Context]** Subscription: `{r_data.get('subscription_id')}`, {r_data.get('resource_count')} active resources.")

        if "@pipeline" in low:
            p_tool = self.tools.execute_tool("pipeline_get_status", {})
            if p_tool.get("ok"):
                p_data = p_tool["result"]
                mention_headers.append(f"**[@pipeline Context]** {p_data.get('pipeline_count')} pipelines configured.")

        if "@git" in low:
            g_tool = self.tools.execute_tool("git_get_status", {})
            if g_tool.get("ok"):
                g_data = g_tool["result"]
                mention_headers.append(f"**[@git Context]** Active branch: `{g_data.get('branch')}`, {g_data.get('modified_count')} modified file(s).")

        file_match = re.search(r"@file\s+([A-Za-z0-9_./\-]+)", text)
        if file_match:
            fpath = file_match.group(1).strip()
            f_tool = self.tools.execute_tool("read_file", {"path": fpath})
            if f_tool.get("ok"):
                preview = f_tool["result"]["content"][:240].replace("\n", " ")
                mention_headers.append(f"**[@file {fpath}]** ({f_tool['result']['size_bytes']} bytes): `{preview}...`")

        # 3. Natural Language Intent Routing (Maps to Binds)
        if any(k in low for k in ["what time", "current time", "what date", "today's date"]):
            return self.execute("!time", user=user, session_id=session_id, mode=mode, approval_user_id=approval_user_id)
        if any(k in low for k in ["azure resource", "my azure", "list resources", "azure assets"]):
            return self.execute("!az resources", user=user, session_id=session_id, mode=mode, approval_user_id=approval_user_id)
        if any(k in low for k in ["resource group", "resource groups"]):
            return self.execute("!az groups", user=user, session_id=session_id, mode=mode, approval_user_id=approval_user_id)
        if any(k in low for k in ["pipeline status", "my pipelines", "list pipelines"]):
            return self.execute("!pipe list", user=user, session_id=session_id, mode=mode, approval_user_id=approval_user_id)
        if any(k in low for k in ["recent runs", "pipeline runs"]):
            return self.execute("!pipe runs", user=user, session_id=session_id, mode=mode, approval_user_id=approval_user_id)
        if any(k in low for k in ["what branch", "current branch", "git status", "git branch"]):
            return self.execute("!git status", user=user, session_id=session_id, mode=mode, approval_user_id=approval_user_id)

        # 4. Media Playback
        m = re.search(r"\b(?:play|listen to)\s+(.+)", text, re.IGNORECASE)
        if m:
            song = m.group(1).strip(" .!?")
            return {
                "ok": True,
                "response": f"🎵 Playing **{song}**...",
                "session_id": session_id,
                "play_youtube": True,
                "youtube_query": song,
                "timestamp": time.time(),
            }

        # 5. Ordinary messages are full conversations with the local AI core.
        from masterchief.ai.engine import get_ai_engine

        result = get_ai_engine(self.root_dir).respond(
            text,
            user_id=user,
            session_id=session_id,
            page_summary=page_summary,
            mode=mode,
            approval_user_id=approval_user_id,
            persona=persona,
            script_drafts=script_drafts,
        )
        if mention_headers:
            result["response"] = "\n\n".join(mention_headers) + "\n\n" + result["response"]
        result["execution_ms"] = round((time.perf_counter() - start_time) * 1000, 1)
        return result
