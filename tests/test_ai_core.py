from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import queue
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from masterchief.ai.engine import (
    EchoAIEngine,
    _PROMPT_CONTEXT_TOKEN_BUDGET,
    _JsonGrammarUnavailable,
    _PersistentLlamaWorker,
    _estimate_prompt_tokens,
    _llm_worker_timeout,
    start_echo_ai_worker_warmup,
)
from masterchief.ai.memory import AIMemory
from masterchief.ai.permissions import default_permissions, effective_permissions, load_permissions, save_permissions
from masterchief.ai.google_provider import GoogleProviderError, generate_google_text, google_session_id, google_user_id
from masterchief.ai.progress import (
    report_model_attempt, report_model_result, report_progress, request_stage, track_request,
)
from masterchief.ai.repo_rag import RepoRAG
from masterchief.ai.trainer import TrainingDataset
from masterchief.ai.tools import AITools
from echo import llm_worker
from managers.echo_change_approvals import EchoChangeApprovalManager
from managers.echo_eggdrop import EchoEggdropBot


class EchoAICoreTests(unittest.TestCase):
    def test_google_conversations_are_isolated_bounded_and_restorable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            memory = AIMemory(temp_dir, use_chroma=False)
            memory.remember_turn("alice", "shared", "LOCAL_ONLY", "LOCAL_REPLY")
            memory.add_memory("alice", "PRIVATE_PROFILE")
            root = Path(temp_dir)
            (root / "private_example.py").write_text("PRIVATE_REPOSITORY = True\n", encoding="utf-8")
            engine = EchoAIEngine(
                root, start_heartbeat=False, memory=memory, repo=RepoRAG(root, use_vector=False),
            )
            calls = []

            def google(model, message, history, instruction):
                calls.append((model, message, history, instruction))
                return "Hello from Google."

            with patch("masterchief.ai.google_provider.generate_google_text", side_effect=google):
                first = engine.respond("Hi Google", "shared", "alice", page_summary={"secret": "PRIVATE_PAGE"},
                                       provider="google:gemini-4-hydrogen")
                second = engine.respond("Remember our chat?", "shared", "alice",
                                        provider="google:gemini-4-hydrogen")
                engine.respond("New style", "shared", "alice", provider="google:gemini-4-hydrogen",
                               google_style="enhanced", persona="magi")
                engine.respond("New user", "shared", "bob", provider="google:gemini-4-hydrogen")
                engine.respond("New session", "another", "alice", provider="google:gemini-4-hydrogen")
            self.assertTrue(first["ok"] and second["ok"])
            self.assertIsNone(calls[0][3])
            self.assertEqual(calls[1][2], [
                {"role": "user", "content": "Hi Google"},
                {"role": "assistant", "content": "Hello from Google."},
            ])
            self.assertEqual(calls[2][2], [])
            self.assertIn("Magi", calls[2][3])
            self.assertEqual(calls[3][2], [])
            self.assertEqual(calls[4][2], [])
            self.assertNotIn("PRIVATE_", repr(calls))
            self.assertNotIn("LOCAL_", repr(calls))
            sessions = AIMemory(root, use_chroma=False).google_sessions(google_user_id("alice"))
            self.assertEqual(len(sessions), 3)
            self.assertEqual(
                AIMemory(root, use_chroma=False).recent_turns(
                    google_user_id("alice"), google_session_id("shared", "standard"), limit=100,
                )[0]["content"], "Hi Google",
            )
            cloud_user = google_user_id("alice")
            cloud_session = google_session_id("bounded", "standard")
            for i in range(25):
                memory.remember_turn(cloud_user, cloud_session, f"turn{i}:" + "a" * 1000, "b" * 1000)
            with patch("masterchief.ai.google_provider.generate_google_text", side_effect=google):
                engine.respond("Next", "bounded", "alice", provider="google:gemini-4-hydrogen")
            retained = calls[-1][2]
            self.assertLessEqual(len(retained), 40)
            self.assertLessEqual(sum(len(turn["content"]) for turn in retained), 24000)
            self.assertIn("turn24:", retained[-2]["content"])
            self.assertNotIn("turn0:", repr(retained))

    def test_google_failures_and_editor_handoffs_do_not_send_or_save(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            memory = AIMemory(temp_dir, use_chroma=False)
            engine = EchoAIEngine(
                temp_dir, start_heartbeat=False, memory=memory, repo=RepoRAG(temp_dir, use_vector=False),
            )
            with patch("masterchief.ai.google_provider.generate_google_text",
                       side_effect=GoogleProviderError("Google quota or rate limit reached.")) as google:
                rejected = engine.respond("--- BEGIN EDITOR EXCERPT ---\nprivate", "s", "alice",
                                          provider="google:gemini-4-hydrogen")
                self.assertFalse(rejected["ok"])
                google.assert_not_called()
                failed = engine.respond("Hi", "s", "alice", provider="google:gemini-4-hydrogen")
                self.assertFalse(failed["ok"])
                self.assertIn("quota", failed["error"])
            self.assertEqual(memory.google_sessions(google_user_id("alice")), [])

    def test_google_file_drafts_require_explicit_request_agent_and_approval(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            root.joinpath("scripts").mkdir()
            engine = EchoAIEngine(
                root, start_heartbeat=False, memory=AIMemory(root, use_chroma=False),
                repo=RepoRAG(root, use_vector=False),
            )
            generated = json.dumps({"tool_calls": [{"name": "write_or_edit_file", "arguments": {
                "path": "scripts/demo.py", "code": "print('hello')\n",
            }}]})
            with patch("masterchief.ai.google_provider.generate_google_text", return_value=generated):
                params = {"provider": "google:gemini-4-hydrogen", "google_style": "enhanced"}
                denied = engine.respond("Create scripts/demo.py", "s", "alice", mode="chat",
                                        approval_user_id="admin", **params)
                self.assertNotIn("action_card", denied)
                denied = engine.respond("Create scripts/demo.py", "s", "alice", mode="agent", **params)
                self.assertNotIn("action_card", denied)
                accepted = engine.respond("Create scripts/demo.py", "s", "alice", mode="agent",
                                          approval_user_id="admin", **params)
                self.assertEqual(accepted["action_card"]["type"], "file_change_proposal")
                self.assertFalse((root / "scripts" / "demo.py").exists())
                existing = root / "scripts" / "demo.py"
                existing.write_text("original = True\n", encoding="utf-8")
                denied = engine.respond("Edit scripts/demo.py", "other", "alice", mode="agent",
                                        approval_user_id="admin", **params)
                self.assertNotIn("action_card", denied)
                self.assertEqual(existing.read_text(encoding="utf-8"), "original = True\n")
            edit = json.dumps({"tool_calls": [{"name": "write_or_edit_file", "arguments": {
                "path": "scripts/demo.py", "edits": [{"find": "original = True", "replace": "original = False"}],
            }}]})
            with patch("masterchief.ai.google_provider.generate_google_text", return_value=edit):
                denied = engine.respond("Edit scripts/demo.py", "no-source", "alice", mode="agent",
                                        approval_user_id="admin", **params)
                self.assertIn("explicitly supplied", denied["response"])
                accepted = engine.respond("Edit scripts/demo.py: replace original = True with original = False",
                                          "with-source", "alice", mode="agent", approval_user_id="admin", **params)
                self.assertEqual(accepted["action_card"]["type"], "file_change_proposal")
                self.assertEqual(existing.read_text(encoding="utf-8"), "original = True\n")
            with patch("masterchief.ai.google_provider.generate_google_text", return_value="```python\nprint('hi')\n```"):
                standard = engine.respond("Create scripts/standard.py", "standard", "alice", mode="agent",
                                          approval_user_id="admin", provider="google:gemini-4-hydrogen")
                self.assertEqual(standard["action_card"]["type"], "file_change_proposal")
                self.assertFalse((root / "scripts" / "standard.py").exists())

    def test_google_sdk_chat_uses_history_and_reports_api_errors_without_secrets(self):
        class FakeAPIError(Exception):
            code = 429

        class FakePart:
            @staticmethod
            def from_text(text):
                return text

        calls = []
        class FakeClient:
            def __init__(self, **kwargs):
                self.chats = self
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return None
            def create(self, **kwargs):
                calls.append(kwargs)
                return self
            def send_message(self, message):
                if message == "fail":
                    raise FakeAPIError("fake-secret")
                return types.SimpleNamespace(text="answer")

        fake_types = types.SimpleNamespace(
            Part=FakePart,
            Content=lambda **kwargs: kwargs,
            GenerateContentConfig=lambda **kwargs: kwargs,
        )
        fake_genai = types.ModuleType("google.genai")
        fake_genai.Client = FakeClient
        fake_genai.errors = types.SimpleNamespace(APIError=FakeAPIError)
        fake_genai.types = fake_types
        fake_google = types.ModuleType("google")
        fake_google.genai = fake_genai
        fake_httpx = types.SimpleNamespace(TransportError=OSError)
        with patch.dict(sys.modules, {"google": fake_google, "google.genai": fake_genai, "httpx": fake_httpx}):
            with patch.dict("os.environ", {"GEMINI_API_KEY": "fake-secret"}):
                result = generate_google_text("gemini-4-hydrogen", "hello", [
                    {"role": "user", "content": "prior"},
                    {"role": "assistant", "content": "reply"},
                ])
                self.assertEqual(result, "answer")
                self.assertNotIn("config", calls[0])
                self.assertEqual([x["role"] for x in calls[0]["history"]], ["user", "model"])
                generate_google_text("gemini-4-hydrogen", "hello", [], "Be helpful.")
                self.assertEqual(calls[1]["config"]["system_instruction"], "Be helpful.")
                with self.assertRaises(GoogleProviderError) as error:
                    generate_google_text("gemini-4-hydrogen", "fail", [])
                self.assertIn("quota", str(error.exception))
                self.assertNotIn("fake-secret", str(error.exception))

    def test_source_library_indexes_large_files_and_refreshes_changes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "main.py"
            source.write_text("padding = 1\n" * 25000 + "\ndef heliograph_worker():\n    return 'original'\n", encoding="utf-8")
            repo = RepoRAG(root, use_vector=False)
            self.assertGreater(source.stat().st_size, 250000)
            self.assertIn("heliograph_worker", repo.retrieve_context("heliograph_worker"))
            with patch.object(Path, "read_text", side_effect=AssertionError("unchanged file reread")):
                self.assertIn("heliograph_worker", repo.retrieve_context("heliograph_worker"))
            source.write_text("def heliograph_worker():\n    return 'updated'\n", encoding="utf-8")
            self.assertIn("updated", repo.retrieve_context("heliograph_worker"))
            added = root / "added.py"
            added.write_text("def zirconium_job(): pass\n", encoding="utf-8")
            self.assertIn("added.py", repo.retrieve_context("zirconium_job"))
            added.unlink()
            self.assertEqual(repo.retrieve("zirconium_job"), [])

    def test_source_library_excludes_private_data_and_redacts_recognizable_secrets(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "data" / "scripts").mkdir(parents=True)
            (root / ".venv-extra").mkdir()
            (root / ".venv-extra" / "quartz.py").write_text("def quartz_report(): pass\n", encoding="utf-8")
            (root / "data" / "scripts" / "report.py").write_text("def quartz_report(): pass\n", encoding="utf-8")
            (root / "data" / "private.json").write_text('{"quartz_report":"private"}', encoding="utf-8")
            (root / ".env").write_text("QUARTZ_REPORT=hidden\n", encoding="utf-8")
            (root / "credentials.py").write_text("quartz_report = 'hidden'\n", encoding="utf-8")
            (root / "service.py").write_text(
                'def quartz_report():\n'
                '    password = "fake\\\"value"\n'
                '    api_key = """fake\nmultiline"""\n'
                '    return True\n',
                encoding="utf-8",
            )
            repo = RepoRAG(root, use_vector=False)
            results = repo.retrieve("quartz_report", top_k=10)
            paths = {result["path"] for result in results}
            self.assertEqual(paths, {"service.py", "data/scripts/report.py"})
            self.assertEqual(repo.find_paths("report"), ["data/scripts/report.py"])
            service = next(item["content"] for item in results if item["path"] == "service.py")
            self.assertNotIn("fake", service)
            self.assertNotIn("multiline", service)
            self.assertIn("[REDACTED]", service)

    def test_source_library_prefers_matching_definition_over_repeated_mentions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "guide.md").write_text(
                '"anchor": "def harbor_worker"\n' + "harbor_worker " * 25, encoding="utf-8"
            )
            (root / "app.py").write_text(
                "# Other text\n\ndef harbor_worker():\n    return 'ready'\n", encoding="utf-8"
            )
            repo = RepoRAG(root, use_vector=False)
            results = repo.retrieve("write a script using harbor_worker")
            self.assertEqual(results[0]["path"], "app.py")
            self.assertIn("def harbor_worker()", repo.retrieve_context("write a script using harbor_worker"))
            self.assertEqual(repo.retrieve(r"write scripts\report.py using harbor_worker")[0]["path"], "app.py")

    def test_chat_reports_only_repository_excerpts_supplied_to_the_model(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "report.py").write_text("def heliograph_report():\n    return 'ready'\n", encoding="utf-8")
            prompts = []

            def generator(**kwargs):
                prompts.append(kwargs["prompt"])
                return '{"response":"Here is the draft.","tool_calls":[]}'

            memory = AIMemory(root, use_chroma=False)
            engine = EchoAIEngine(
                root, generator, start_heartbeat=False, memory=memory,
                repo=RepoRAG(root, use_vector=False),
            )
            result = engine.respond("Write a script using heliograph_report", session_id="test")
            self.assertIn("heliograph_report", prompts[0])
            self.assertIn("Repository excerpts supplied to Echo:\n- report.py", result["response"])
            self.assertEqual(memory.recent_turns("web_user", "test")[-1]["content"], result["response"])

    def test_chat_reports_repository_search_tool_results(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "worker.py").write_text("def moonstone_worker(): pass\n", encoding="utf-8")
            replies = iter([
                '{"response":"","tool_calls":[{"name":"query_repo","arguments":{"search_term":"moonstone_worker"}}]}',
                '{"response":"Found the worker.","tool_calls":[]}',
            ])
            engine = EchoAIEngine(
                root, lambda **kwargs: next(replies), start_heartbeat=False,
                memory=AIMemory(root, use_chroma=False), repo=RepoRAG(root, use_vector=False),
            )
            result = engine.respond("Look for moonstone_worker", session_id="test")
            self.assertIn("Repository excerpts supplied to Echo:\n- worker.py", result["response"])

    def test_ambiguous_echo_chat_copy_skips_search_and_inference(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            engine = EchoAIEngine(
                temp_dir, start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            text = "write a script in python to create a copy of echo-chat to load into models."
            with patch.object(engine.repo, "retrieve_context") as search, patch.object(engine, "_generate") as generate:
                result = engine.respond(text, session_id="copy")
            search.assert_not_called()
            generate.assert_not_called()
            self.assertEqual(result["source"], "clarification")
            self.assertIn("application page or export your saved conversations", result["response"])
            self.assertIn("SQLite", result["response"])
            self.assertEqual(engine.memory.recent_turns("web_user", "copy")[0]["content"], text)

    def test_echo_chat_route_search_excludes_unrelated_chat_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "voice_profile.py").write_text("# echo chat data copy for models\n", encoding="utf-8")
            (root / "tests").mkdir()
            (root / "tests" / "test_ai_core.py").write_text(
                "# write a script in python to create a copy of echo-chat as a custom addon\n"
                "route_example = \"@app.route('/echo-chat')\"\n", encoding="utf-8",
            )
            repo = RepoRAG(root, use_vector=False)
            query = "write a script in python to create a copy of echo-chat so i can load it as a custom addon."
            self.assertEqual(repo.retrieve(query), [])
            (root / "web.py").write_text("@app.route('/echo-chat')\ndef echo_chat(): pass\n", encoding="utf-8")
            fresh_repo = RepoRAG(root, use_vector=False)
            self.assertEqual([result["path"] for result in fresh_repo.retrieve(query)], ["web.py"])

    def test_echo_chat_route_reads_main_without_indexing_the_workspace(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "main.py").write_text(
                "# Previous section\n\n\n@app.route('/echo-chat')\ndef echo_chat():\n    return 'page'\n\n\n"
                "@app.route('/other')\ndef other(): pass\n", encoding="utf-8",
            )
            repo = RepoRAG(root, use_vector=False)
            with patch.object(repo, "reindex") as reindex:
                context = repo.retrieve_context("create a copy of echo-chat as a custom addon", top_k=1)
            reindex.assert_not_called()
            self.assertIn("--- main.py ---", context)
            self.assertIn("def echo_chat():", context)
            self.assertNotIn("def other()", context)

    def test_local_web_script_drafts_require_code_or_a_focused_question(self):
        request = "write a script in python to create a copy of echo-chat so i can load it as a custom addon."
        cases = (
            ("1. Copy the directory.\n2. Upload the ZIP.", False, "did not return a Python script"),
            ("```python\nimport\n```", False, "invalid Python at line 1"),
            ("```python\nraise RuntimeError('must never execute')\n```", True, "must never execute"),
            ("Clarify: Should the add-on open the built-in page or run independently?", True, "run independently?"),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            engine = EchoAIEngine(
                temp_dir, start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            for index, (reply, ok, expected) in enumerate(cases):
                with self.subTest(reply=reply), patch.object(
                    engine, "_generate", return_value=json.dumps({"response": reply, "tool_calls": []}),
                ) as generate:
                    result = engine.respond(request, session_id=str(index), script_drafts=True)
                    self.assertEqual(result["ok"], ok)
                    self.assertIn(expected, result["response"])
                    self.assertNotIn("action_card", result)
                    generate.assert_called_once()
                    prompt, temperature = generate.call_args.args
                    self.assertIn("The user asked for code, not a checklist", prompt)
                    self.assertIn("zipping the template does not make Echo Chat standalone", prompt)
                    self.assertEqual(temperature, 0.15)

            with patch.object(engine, "_generate", return_value="Advice without a script.") as generate:
                self.assertTrue(engine.respond(request)["ok"])
                self.assertTrue(engine.respond("Explain what a Python script is.", script_drafts=True)["ok"])
                for call in generate.call_args_list:
                    self.assertEqual(call.args[1], 0.75)
                    self.assertNotIn("The user asked for code", call.args[0])

    def test_generic_scripting_advice_does_not_scan_repository(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            repo = RepoRAG(temp_dir, use_vector=False)
            engine = EchoAIEngine(
                temp_dir, lambda **kwargs: '{"response":"Advice.","tool_calls":[]}',
                start_heartbeat=False, memory=AIMemory(temp_dir, use_chroma=False), repo=repo,
            )
            with patch.object(repo, "retrieve_context") as retrieve:
                engine.respond("Explain how Python exceptions work.")
                engine.respond("Can you write a script to check CPU and memory usage?")
                retrieve.assert_not_called()
                retrieve.return_value = ""
                engine.respond("Can you write a script to create another echo-chat as a module?")
                retrieve.assert_called_once_with(
                    "Can you write a script to create another echo-chat as a module?", top_k=1,
                )

    def test_write_command_uses_source_references_and_still_requires_approval(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "worker.py").write_text("def harbor_worker():\n    return 'ready'\n", encoding="utf-8")
            observed = {}

            def generator(**kwargs):
                observed.update(kwargs)
                return json.dumps({"tool_calls": [{
                    "name": "write_or_edit_file",
                    "arguments": {"path": "scripts/report.py", "code": "print('ready')\n"},
                }]})

            engine = EchoAIEngine(
                root, generator, start_heartbeat=False,
                memory=AIMemory(root, use_chroma=False), repo=RepoRAG(root, use_vector=False),
            )
            with patch("masterchief.ai.engine.get_ai_engine", return_value=engine):
                result = EchoEggdropBot(root).execute(
                    "!write python Create scripts/report.py using harbor_worker",
                    session_id="test", mode="agent", approval_user_id="admin",
                )
            self.assertIn("def harbor_worker()", observed["prompt"])
            self.assertIn("- worker.py", result["response"])
            self.assertEqual(result["action_card"]["type"], "file_change_proposal")
            self.assertFalse((root / "scripts" / "report.py").exists())

    def test_file_requests_are_not_mistaken_for_navigation(self):
        requests = [
            r"Create scripts\echo_capability_demo.py containing Python code. Show me the proposal; don't run it.",
            "!write python Create scripts/demo.py and show me the proposed contents",
            r"Open scripts\demo.py and explain it",
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            bot = EchoEggdropBot(temp_dir)
            with patch("masterchief.ai.engine.get_ai_engine") as get_engine:
                get_engine.return_value.respond.return_value = {"ok": True, "response": "Draft response"}
                for message in requests:
                    with self.subTest(message=message):
                        result = bot.execute(message, session_id="test", mode="agent")
                        self.assertEqual(result["response"], "Draft response")
                        self.assertNotIn("tool_calls", result)
                self.assertEqual(get_engine.return_value.respond.call_count, len(requests))

    def test_room_memory_can_exclude_default_profile_and_facts(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            memory = AIMemory(temp_dir, use_chroma=False)
            memory.add_memory("default", "Private default profile", "profile")
            memory.add_memory("default", "Private default fact")
            memory.add_memory("chatserv:room", "Room-specific fact")
            prompt = memory.memory_prompt("chatserv:room", "fact", include_default=False)
            self.assertIn("Room-specific fact", prompt)
            self.assertNotIn("Private default profile", prompt)
            self.assertNotIn("Private default fact", prompt)
            self.assertIn("Private default profile", memory.memory_prompt("other", "fact"))

    def test_room_conversation_excludes_private_context_and_blocks_tools(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            memory = AIMemory(temp_dir, use_chroma=False)
            memory.add_memory("default", "A private profile", "profile")
            memory.add_memory("chatserv:room", "Room-specific fact")
            prompts = []

            def generator(**kwargs):
                prompts.append(kwargs["prompt"])
                return "Room response"

            engine = EchoAIEngine(
                temp_dir, generator, start_heartbeat=False, memory=memory,
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            with patch.object(engine.repo, "retrieve_context") as retrieve, patch.object(
                engine.tools, "execute"
            ) as execute:
                result = engine.respond(
                    "Inspect the code", session_id="room", user_id="chatserv:room", room=True
                )
            self.assertEqual(result["response"], "Room response")
            self.assertEqual(len(prompts), 1)
            self.assertIn("Room-specific fact", prompts[0])
            self.assertNotIn("A private profile", prompts[0])
            self.assertIn("No platform tools are available in this room", prompts[0])
            retrieve.assert_not_called()
            execute.assert_not_called()

    def test_eggdrop_memories_use_current_chat_identity(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            memory = AIMemory(temp_dir, use_chroma=False)
            memory.add_memory("alice", "Alice's chat fact")
            memory.add_memory("bob", "Bob's chat fact")
            with patch("masterchief.ai.memory.get_memory", return_value=memory):
                response = EchoEggdropBot(temp_dir).execute("!memories", user="alice")
            self.assertIn("Alice's chat fact", response["response"])
            self.assertNotIn("Bob's chat fact", response["response"])

    def test_unknown_command_does_not_fall_through_to_conversation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            bot = EchoEggdropBot(temp_dir)
            with patch("masterchief.ai.engine.get_ai_engine") as get_engine:
                response = bot.execute("!not-a-command")
            self.assertFalse(response["ok"])
            self.assertIn("Unknown Echo command", response["response"])
            get_engine.assert_not_called()

    def test_explicit_user_name_is_saved_before_generation_and_labeled_in_prompt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            user_id = "local:" + "a" * 32
            memory = AIMemory(temp_dir, use_chroma=False)
            memory.remember_turn(user_id, "profile-session", "Earlier question.", "Earlier answer.")
            observed = {}

            def generator(**kwargs):
                observed["prompt"] = kwargs["prompt"]
                observed["memories"] = memory.list_memories(user_id)
                return '{"response":"Nice to meet you, Marsh Warthog.","tool_calls":[]}'

            engine = EchoAIEngine(
                temp_dir,
                generator,
                start_heartbeat=False,
                memory=memory,
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            result = engine.respond(
                "My name is Marsh Warthog",
                session_id="profile-session",
                user_id=user_id,
            )

            profile_fact = next(
                item for item in observed["memories"]
                if item["category"] == "profile"
            )
            self.assertEqual(profile_fact["fact"], "My name is Marsh Warthog")
            self.assertIn(
                "Your active assistant persona is Echo Starlite (Echo, she/her).",
                observed["prompt"],
            )
            self.assertIn(
                "USER PROFILE (Facts about the human user, NOT Echo):",
                observed["prompt"],
            )
            self.assertIn("My name is Marsh Warthog", observed["prompt"])
            self.assertIn("User: Earlier question.", observed["prompt"])
            self.assertIn("Assistant: Earlier answer.", observed["prompt"])
            self.assertLess(
                observed["prompt"].index("USER PROFILE (Facts about the human user, NOT Echo):"),
                observed["prompt"].rindex("User: My name is Marsh Warthog"),
            )
            self.assertEqual(result["response"], "Nice to meet you, Marsh Warthog.")

    def test_personas_have_distinct_ai_identities_and_share_user_profile(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            memory = AIMemory(temp_dir, use_chroma=False)
            memory.add_memory("shared-user", "My name is Marsh Warthog", "profile")
            engine = EchoAIEngine(
                temp_dir,
                start_heartbeat=False,
                memory=memory,
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            expected = {
                "echo": "Your active assistant persona is Echo Starlite (Echo, she/her).",
                "masterchief": "Your active assistant persona is MasterChief",
                "magi": "Your active assistant persona is Magi",
            }
            for persona, identity in expected.items():
                with self.subTest(persona=persona):
                    prompt = engine._build_prompt(
                        "What is my name?",
                        "shared-user",
                        "shared-session",
                        None,
                        None,
                        "chat",
                        persona,
                    )
                    self.assertIn(identity, prompt)
                    self.assertIn(
                        "USER PROFILE (Facts about the human user, NOT Echo):",
                        prompt,
                    )
                    self.assertIn("My name is Marsh Warthog", prompt)
                    self.assertIn("never assign those names to the human", prompt)
                    self.assertLess(
                        prompt.index("USER PROFILE (Facts about the human user, NOT Echo):"),
                        prompt.rindex("User: What is my name?"),
                    )

            with self.assertRaisesRegex(ValueError, "Persona must be"):
                engine.respond("Hello", persona="unknown")

    def test_sqlite_turn_history_accepts_only_canonical_roles(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir) / "data"
            data_dir.mkdir()
            with sqlite3.connect(data_dir / "echo_ai_memory.sqlite3") as conn:
                conn.execute(
                    """CREATE TABLE ai_turns (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       user_id TEXT NOT NULL,
                       session_id TEXT NOT NULL,
                       role TEXT NOT NULL,
                       content TEXT NOT NULL,
                       created_at TEXT NOT NULL
                    )"""
                )
            conn.close()
            memory = AIMemory(temp_dir, use_chroma=False)
            with self.assertRaises(sqlite3.IntegrityError):
                with memory._connect() as conn:
                    conn.execute(
                        """INSERT INTO ai_turns(user_id,session_id,role,content,created_at)
                           VALUES('user','session','human','invalid role','now')"""
                    )

            memory.remember_turn("user", "session", "Human question.", "Assistant answer.")
            self.assertEqual(
                [turn["role"] for turn in memory.recent_turns("user", "session")],
                ["user", "assistant"],
            )

    def test_worker_reuses_one_subprocess_for_multiple_inferences(self):
        class FakeProcess:
            def __init__(self):
                self.stdin = io.StringIO()
                self.stdout = io.StringIO(
                    '{"ready":true}\n'
                    '{"text":"first"}\n'
                    '{"text":"second"}\n'
                )
                self.stderr = io.StringIO()
                self.returncode = None

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                self.returncode = 0
                return self.returncode

        process = FakeProcess()
        with patch("masterchief.ai.engine.subprocess.Popen", return_value=process) as popen, \
             patch("masterchief.ai.engine.report_progress") as progress:
            worker = _PersistentLlamaWorker("model.gguf", "python", 4096, 120)
            try:
                self.assertEqual(worker.generate("first prompt", 8, 0.1), "first")
                self.assertEqual(worker.generate("second prompt", 8, 0.1), "second")
                self.assertEqual(popen.call_count, 1)
                self.assertEqual([call.args[0] for call in progress.call_args_list], [
                    "loading", "generating", "generating",
                ])
                requests = [json.loads(line) for line in process.stdin.getvalue().splitlines()]
                self.assertEqual([request["prompt"] for request in requests], [
                    "first prompt",
                    "second prompt",
                ])
            finally:
                worker.close()

    def test_worker_timeout_defaults_to_300_and_is_never_less_than_120_seconds(self):
        with patch.dict("os.environ", {"ECHO_LLM_TIMEOUT": "45"}):
            self.assertEqual(_llm_worker_timeout(), 120)
        with patch.dict("os.environ", {"ECHO_LLM_TIMEOUT": "240"}):
            self.assertEqual(_llm_worker_timeout(), 240)
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(_llm_worker_timeout(), 300)

    def test_request_progress_is_scoped_and_cleaned_up_after_failure(self):
        request_id = "a" * 32
        with self.assertRaisesRegex(RuntimeError, "test failure"):
            with track_request("alice", request_id):
                self.assertEqual(request_stage("alice", request_id), "preparing")
                self.assertIsNone(request_stage("bob", request_id))
                report_progress("loading")
                self.assertEqual(request_stage("alice", request_id), "loading")
                with self.assertRaises(ValueError):
                    with track_request("alice", request_id):
                        pass
                raise RuntimeError("test failure")
        self.assertIsNone(request_stage("alice", request_id))

    def test_request_diagnostics_record_stage_and_allowlisted_model_metadata(self):
        with patch("masterchief.ai.progress.perf_counter", side_effect=[0, 2, 5, 10]):
            with track_request("alice", "request") as progress:
                report_progress("waiting")
                report_progress("generating")
                report_model_attempt(123, 512)
                report_model_result({
                    "prompt_tokens": 110, "completion_tokens": 32, "model_seconds": 4.5,
                    "finish_reason": "length", "prompt": "private text",
                })
        self.assertEqual(progress["seconds"], {"preparing": 2, "waiting": 3, "generating": 5})
        self.assertEqual(progress["model_attempts"], [{
            "estimated_prompt_tokens": 123, "max_output_tokens": 512,
            "prompt_tokens": 110, "completion_tokens": 32,
            "model_seconds": 4.5, "finish_reason": "length",
        }])
        self.assertIsNone(request_stage("alice", "request"))

    def test_worker_attaches_returned_metrics_to_the_current_attempt(self):
        worker = _PersistentLlamaWorker("model.gguf", "python", 4096, 120)
        worker._process = types.SimpleNamespace(poll=lambda: None, stdin=io.StringIO())
        worker._output.put(json.dumps({
            "text": "generated",
            "metrics": {"prompt_tokens": 23, "completion_tokens": 5, "model_seconds": 1.2},
        }))
        with track_request("alice", "request") as progress:
            report_model_attempt(25, 512)
            self.assertEqual(worker.generate("prompt", 512, 0.75), "generated")
        self.assertEqual(progress["model_attempts"][0]["prompt_tokens"], 23)
        self.assertEqual(progress["model_attempts"][0]["completion_tokens"], 5)
        self.assertEqual(progress["model_attempts"][0]["model_seconds"], 1.2)

    def test_model_timeout_returns_specific_error_and_releases_worker(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            model = Path(temp_dir) / "model.gguf"
            model.touch()
            engine = EchoAIEngine(
                temp_dir, start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            worker = unittest.mock.Mock()
            worker.model_path = str(model)
            worker.generate.side_effect = queue.Empty()
            engine._llama_worker = worker
            with patch.object(engine, "_configured_model_path", return_value=str(model)), \
                 patch.object(engine, "warmup") as warmup:
                response = engine.respond("Describe this text", session_id="timeout")
                for _ in range(50):
                    if warmup.called:
                        break
                    time.sleep(0.01)
            self.assertIn("timed out", response["response"])
            self.assertEqual(response["source"], "model_unavailable")
            worker.close.assert_called_once()
            self.assertIsNone(engine._llama_worker)
            warmup.assert_called_once()

    def test_llama_worker_uses_half_logical_cpu_count_with_two_thread_floor(self):
        with patch.object(llm_worker.os, "cpu_count", return_value=16):
            self.assertEqual(llm_worker._llama_thread_count(), 8)
        with patch.object(llm_worker.os, "cpu_count", return_value=1):
            self.assertEqual(llm_worker._llama_thread_count(), 2)
        with patch.object(llm_worker.os, "cpu_count", return_value=None):
            self.assertEqual(llm_worker._llama_thread_count(), 2)

    def test_chat_and_agent_generation_token_caps(self):
        generated_token_limits = []

        def generator(**kwargs):
            generated_token_limits.append(kwargs["max_tokens"])
            return '{"response":"Done.","tool_calls":[]}'

        with tempfile.TemporaryDirectory() as temp_dir:
            engine = EchoAIEngine(
                temp_dir,
                generator,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            engine.respond("Chat response.", session_id="caps")
            engine.respond("Agent response.", session_id="caps", mode="agent")
            engine.continue_with_tool_results("caps", "web_user", [], mode="chat")
            engine.continue_with_tool_results("caps", "web_user", [], mode="agent")

        self.assertEqual(generated_token_limits, [1024, 1536, 1024, 1536])

    def test_prompt_context_stays_within_budget_for_large_memory_and_rag(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            memory = AIMemory(temp_dir, use_chroma=False)
            for index in range(10):
                memory.add_memory(
                    "user",
                    f"Profile fact {index} " + "x" * 800,
                    "profile",
                )
            repo = RepoRAG(temp_dir, use_vector=False)
            with patch.object(
                repo,
                "retrieve_context",
                return_value="Repository references:\n" + "identifier_" * 3000,
            ):
                engine = EchoAIEngine(
                    temp_dir,
                    start_heartbeat=False,
                    memory=memory,
                    repo=repo,
                )
                prompt = engine._build_prompt(
                    "Create a file from repository references.",
                    "user",
                    "session",
                    {"page": "p" * 10000},
                    {"result": "r" * 10000},
                    "agent",
                )

        prefix = prompt.rsplit("\n\nUser: Create a file from repository references.", 1)[0]
        self.assertLessEqual(
            _estimate_prompt_tokens(prefix),
            _PROMPT_CONTEXT_TOKEN_BUDGET,
        )
        self.assertIn("USER PROFILE (Facts about the human user, NOT Echo):", prefix)
        self.assertIn("Repository references:", prefix)
        self.assertIn("[trimmed]", prefix)

    def test_legacy_generation_uses_the_shared_worker_without_json_grammar(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            model_path = Path(temp_dir, "model.gguf")
            model_path.touch()
            engine = EchoAIEngine(
                temp_dir,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            with patch.dict("os.environ", {"ECHO_LLM_WORKER_PYTHON": "python"}):
                with patch("masterchief.ai.engine._PersistentLlamaWorker") as worker_type:
                    worker_type.return_value.generate.return_value = "Legacy response."
                    try:
                        result = engine.generate_text(
                            "Legacy prompt.",
                            model_path=str(model_path),
                        )
                    finally:
                        engine.close()
            self.assertEqual(result, "Legacy response.")
            worker_type.return_value.generate.assert_called_once_with(
                "Legacy prompt.",
                256,
                0.7,
                json_mode=False,
                timeout=None,
            )

    def test_diagnostic_prompt_retains_original_guide_without_reading_memory(self):
        class Memory:
            def memory_prompt(self, *args, **kwargs):
                return ""
            def recent_turns(self, *args, **kwargs):
                return []
            def recent_reflections(self, *args, **kwargs):
                return []

        with tempfile.TemporaryDirectory() as temp_dir:
            memory = Memory()
            engine = EchoAIEngine(
                temp_dir, start_heartbeat=False, memory=memory,
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            with patch.object(engine, "_configured_model_path", return_value="mistral-test.gguf"):
                expected = engine._build_prompt("Hi", "user", "session", None, None, "chat")
                with patch.object(memory, "memory_prompt", side_effect=AssertionError("memory read")), \
                     patch.object(memory, "recent_turns", side_effect=AssertionError("history read")), \
                     patch.object(memory, "recent_reflections", side_effect=AssertionError("reflections read")):
                    actual = engine._build_prompt(
                        "Hi", "", "", None, None, "chat", diagnostic_history=[],
                    )
            self.assertIn("Available read-only tools", actual)
            self.assertIn('"parameters": {"search_term": "string"}', actual)
            self.assertLess(_estimate_prompt_tokens(expected), _estimate_prompt_tokens(actual) * 0.75)

    def test_strict_diagnostic_reports_missing_grammar_without_closing_worker(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            model_path = Path(temp_dir, "model.gguf")
            model_path.touch()
            engine = EchoAIEngine(
                temp_dir, start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            with patch.dict("os.environ", {"ECHO_LLM_WORKER_PYTHON": "python"}), \
                 patch("masterchief.ai.engine._PersistentLlamaWorker") as worker_type:
                worker = worker_type.return_value
                worker.generate.side_effect = _JsonGrammarUnavailable("JSON grammar unavailable.")
                result = engine.generate_text(
                    "prompt", model_path=str(model_path),
                    json_mode=True, require_json_grammar=True,
                )
                self.assertIsNone(result)
                self.assertEqual(engine._model_error(), "JSON grammar unavailable.")
                worker.generate.assert_called_once_with(
                    "prompt", 256, 0.7, json_mode=True, timeout=None,
                    require_json_grammar=True,
                )
                worker.close.assert_not_called()
                engine.close()

    def test_worker_disables_json_grammar_for_legacy_text_requests(self):
        requests = []
        grammar_marker = object()

        class FakeLlama:
            def __init__(self, **kwargs):
                pass

            def __call__(self, prompt, **kwargs):
                requests.append(kwargs)
                return {
                    "choices": [{"text": "generated", "finish_reason": "length"}],
                    "usage": {"prompt_tokens": 31, "completion_tokens": 12},
                }

            def close(self):
                pass

        class FakeGrammar:
            @staticmethod
            def from_string(_grammar):
                return grammar_marker

        llama_module = types.ModuleType("llama_cpp")
        llama_module.Llama = FakeLlama
        llama_module.LlamaGrammar = FakeGrammar
        input_lines = "\n".join([
            json.dumps({"prompt": "legacy", "json_mode": False}),
            json.dumps({"prompt": "core", "json_mode": True}),
        ])
        output = io.StringIO()
        from echo.llm_worker import serve

        with patch.dict(sys.modules, {"llama_cpp": llama_module}):
            with patch("sys.stdin", io.StringIO(input_lines + "\n")):
                with redirect_stdout(output), redirect_stderr(io.StringIO()):
                    serve("model.gguf")

        self.assertIsNone(requests[0].get("grammar"))
        self.assertIs(requests[1].get("grammar"), grammar_marker)
        results = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(results[2]["metrics"]["prompt_tokens"], 31)
        self.assertEqual(results[2]["metrics"]["completion_tokens"], 12)
        self.assertEqual(results[2]["metrics"]["finish_reason"], "length")
        self.assertGreaterEqual(results[2]["metrics"]["model_seconds"], 0)

    def test_worker_reports_per_request_native_evaluation_phases(self):
        events = []
        ctx = object()

        class FakeLlama:
            _ctx = types.SimpleNamespace(ctx=ctx)

            def __call__(self, prompt, **kwargs):
                events.append("generate")
                return "Answer."

        def read(context):
            events.append(("read", context))
            return types.SimpleNamespace(n_p_eval=9, n_eval=4, t_p_eval_ms=750, t_eval_ms=2000)

        llama_module = types.ModuleType("llama_cpp")
        llama_module.llama_cpp = types.SimpleNamespace(
            llama_reset_timings=lambda context: events.append(("reset", context)),
            llama_get_timings=read,
        )
        with patch.dict(sys.modules, {"llama_cpp": llama_module}), track_request("user", "req") as progress:
            report_model_attempt(9, 512)
            text, metrics = llm_worker._generate_loaded(FakeLlama(), "Prompt.", 512, 0.75)
            report_model_result(metrics)

        self.assertEqual(text, "Answer.")
        self.assertEqual(events, [("reset", ctx), "generate", ("read", ctx)])
        self.assertEqual(progress["model_attempts"][0]["prompt_eval_seconds"], 0.75)
        self.assertEqual(progress["model_attempts"][0]["decode_eval_seconds"], 2.0)

    def test_worker_reports_missing_required_grammar_and_keeps_running(self):
        calls = []

        class FakeLlama:
            def __init__(self, **kwargs):
                pass
            def __call__(self, prompt, **kwargs):
                calls.append(prompt)
                return {"choices": [{"text": "generated"}]}
            def close(self):
                pass

        module = types.ModuleType("llama_cpp")
        module.Llama = FakeLlama
        requests = [
            {"prompt": "strict", "json_mode": True, "require_json_grammar": True},
            {"prompt": "normal fallback", "json_mode": True},
        ]
        output = io.StringIO()
        with patch.dict(sys.modules, {"llama_cpp": module}), \
             patch("sys.stdin", io.StringIO("\n".join(map(json.dumps, requests)) + "\n")), \
             redirect_stdout(output), redirect_stderr(io.StringIO()):
            llm_worker.serve("model.gguf")
        results = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(results[1]["error_code"], "grammar_unavailable")
        self.assertEqual(results[2]["text"], "generated")
        self.assertEqual(calls, ["normal fallback"])

    def test_warmup_uses_short_inference_without_creating_chat_history(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            model_path = Path(temp_dir, "model.gguf")
            model_path.touch()
            observed = {}
            engine = EchoAIEngine(
                temp_dir,
                lambda **kwargs: observed.update(kwargs) or "ready",
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            with patch.object(engine, "_configured_model_path", return_value=str(model_path)):
                self.assertTrue(engine.warmup())
            self.assertEqual(observed["max_tokens"], 8)
            self.assertEqual(observed["temperature"], 0.1)
            self.assertEqual(engine.memory.recent_turns("user", "session"), [])

    def test_startup_warmup_is_nonblocking_and_deduplicated(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            entered = threading.Event()
            release = threading.Event()

            class BlockingEngine:
                def warmup(self):
                    entered.set()
                    release.wait(timeout=2)

            with patch(
                "masterchief.ai.engine.get_ai_engine",
                return_value=BlockingEngine(),
            ):
                thread = start_echo_ai_worker_warmup(temp_dir)
                try:
                    self.assertTrue(entered.wait(timeout=1))
                    self.assertTrue(thread.daemon)
                    self.assertIs(start_echo_ai_worker_warmup(temp_dir), thread)
                finally:
                    release.set()
                    thread.join(timeout=2)
            self.assertFalse(thread.is_alive())

    def test_free_conversation_uses_model_not_sysadmin_fallback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            engine = EchoAIEngine(
                temp_dir,
                model_generator=lambda **kwargs: "That sounds interesting. Tell me more about what you mean.",
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            result = engine.respond("I had a difficult day and want to talk.", session_id="talk")
            self.assertEqual(result["response"], "That sounds interesting. Tell me more about what you mean.")
            self.assertEqual(result["source"], "local_mistral")
            self.assertNotIn("sysadmin mode", result["response"].lower())

    def test_agent_mode_includes_repository_context_and_low_temperature(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir, "example.py")
            source.write_text("def distinctive_example():\n    return 'local-pattern'\n", encoding="utf-8")
            observed = {}

            def generator(**kwargs):
                observed.update(kwargs)
                return "Here is a repository-aware script."

            engine = EchoAIEngine(
                temp_dir,
                generator,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            with patch.dict("os.environ", {"ECHO_LLM_CTX": "8192"}):
                result = engine.respond(
                    "Write a Python script using the local-pattern.",
                    mode="agent",
                    approval_user_id="admin",
                )
            self.assertEqual(result["temperature"], 0.15)
            self.assertIn("local-pattern", observed["prompt"])
            self.assertEqual(observed["n_ctx"], 8192)

    def test_chat_mode_is_one_plain_text_pass_without_tools_or_unrelated_reflections(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            observed = []
            memory = AIMemory(temp_dir, use_chroma=False)
            memory.add_reflection("Review the project health dashboard.")
            engine = EchoAIEngine(
                temp_dir,
                lambda **kwargs: observed.append(kwargs) or "Echo: A conversational answer.",
                start_heartbeat=False,
                memory=memory,
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            result = engine.respond(
                "Can you help me make a script?",
                session_id="shared",
                user_id="same-user",
                mode="chat",
            )
            self.assertEqual(result["temperature"], 0.75)
            self.assertEqual(result["response"], "A conversational answer.")
            self.assertEqual(len(observed), 1)
            self.assertNotIn("Review the project health dashboard.", observed[0]["prompt"])
            self.assertIn("Reply in Markdown, not JSON", observed[0]["prompt"])
            self.assertNotIn("write_or_edit_file", observed[0]["prompt"])

    def test_chat_prompt_prefers_recent_history_and_only_uses_page_summary_for_page_questions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            memory = AIMemory(temp_dir, use_chroma=False)
            memory.remember_turn("user", "session", "OldTopic", "old output " * 400)
            memory.remember_turn("user", "session", "RecentTopic", "RecentAnswer")
            engine = EchoAIEngine(
                temp_dir, start_heartbeat=False, memory=memory,
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            summary = {"title": "BrowserMarker"}
            script = engine._build_prompt("Write a Python script.", "user", "session", summary, None, "chat")
            page = engine._build_prompt("What is on this page?", "user", "session", summary, None, "chat")
            self.assertIn("User: RecentTopic\nAssistant: RecentAnswer", script)
            self.assertNotIn("BrowserMarker", script)
            self.assertIn("BrowserMarker", page)
            self.assertEqual(len(memory.recent_turns("user", "session")), 4)
            empty = engine._build_prompt("Write a Python script.", "user", "empty", None, None, "chat")
            self.assertLessEqual(_estimate_prompt_tokens(script) - _estimate_prompt_tokens(empty), 370)

    def test_chat_mode_rejects_file_tool_calls(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            calls = []

            def generator(**kwargs):
                calls.append(kwargs)
                if len(calls) == 1:
                    return (
                        '{"tool_calls":[{"name":"write_or_edit_file","arguments":'
                        '{"path":"scripts/blocked.py","code":"print(1)\\n"}}]}'
                    )
                return '{"response":"I can only discuss the draft in Chat mode.","tool_calls":[]}'

            engine = EchoAIEngine(
                temp_dir,
                generator,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            result = engine.respond(
                "Create scripts/blocked.py",
                session_id="shared",
                mode="chat",
                approval_user_id="admin",
            )
            self.assertEqual(result["temperature"], 0.75)
            self.assertEqual(len(calls), 1)
            self.assertIn("Agent / Site-Builder mode", result["response"])
            self.assertFalse(Path(temp_dir, "scripts", "blocked.py").exists())
            self.assertNotIn("action_card", result)

    def test_chat_mode_blocks_page_mutation_while_agent_mode_can_stage_it(self):
        tool_call = (
            '{"tool_calls":[{"name":"interact_element","arguments":'
            '{"action":"click","selector":"#save"}}]}'
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            prompts = []

            def generator(**kwargs):
                prompts.append(kwargs["prompt"])
                if len(prompts) == 1:
                    return tool_call
                return '{"response":"I cannot click controls in Chat mode.","tool_calls":[]}'

            engine = EchoAIEngine(
                temp_dir,
                generator,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            chat_result = engine.respond("Click #save.", mode="chat")
            self.assertNotIn("tool_calls", chat_result)
            self.assertEqual(len(prompts), 1)
            self.assertIn("Reply in Markdown, not JSON", prompts[0])

        with tempfile.TemporaryDirectory() as temp_dir:
            engine = EchoAIEngine(
                temp_dir,
                lambda **kwargs: tool_call,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            agent_result = engine.respond("Click #save.", mode="agent")
            self.assertEqual(agent_result["tool_calls"][0]["client_action"], "interact_element")

    def test_chat_mode_blocks_navigation_tool_until_agent_mode(self):
        tool_call = (
            '{"tool_calls":[{"name":"navigate_to","arguments":'
            '{"route":"/manager"}}]}'
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            calls = []

            def generator(**kwargs):
                calls.append(kwargs)
                return tool_call if len(calls) == 1 else '{"response":"Navigation is disabled in Chat mode.","tool_calls":[]}'

            engine = EchoAIEngine(
                temp_dir,
                generator,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            chat_result = engine.respond("Navigate to /manager.", mode="chat")
            self.assertNotIn("tool_calls", chat_result)
            self.assertEqual(len(calls), 1)
            self.assertIn("Reply in Markdown, not JSON", calls[0]["prompt"])

        with tempfile.TemporaryDirectory() as temp_dir:
            engine = EchoAIEngine(
                temp_dir,
                lambda **kwargs: tool_call,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            agent_result = engine.respond("Navigate to /manager.", mode="agent")
            self.assertEqual(agent_result["tool_calls"][0]["client_action"], "navigate")

    def test_agent_file_tool_creates_pending_proposal_without_writing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            code = "def greet():\n    return 'hello'\n"
            engine = EchoAIEngine(
                temp_dir,
                lambda **kwargs: (
                    '{"tool_calls":[{"name":"write_or_edit_file","arguments":'
                    '{"path":"scripts/draft.py","code":'
                    + json.dumps(code)
                    + ',"summary":"Add a greeting script"}}]}'
                ),
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            result = engine.respond(
                "Create a script at scripts/draft.py.",
                session_id="shared",
                user_id="same-user",
                mode="agent",
                approval_user_id="admin-id",
            )
            target = Path(temp_dir, "scripts", "draft.py")
            self.assertEqual(result["temperature"], 0.15)
            self.assertFalse(target.exists())
            self.assertEqual(result["action_card"]["type"], "file_change_proposal")
            manager = EchoChangeApprovalManager(
                Path(temp_dir, "data", "echo_change_approvals.sqlite3"),
                temp_dir,
            )
            pending = manager.get_pending("shared", "admin-id")
            self.assertEqual(pending["proposal_id"], result["action_card"]["proposal_id"])
            self.assertEqual(pending["files"][0]["content"], code)
            manager.confirm_pending("shared", "admin-id")
            self.assertEqual(target.read_text(encoding="utf-8"), code)

    def test_agent_exact_edits_preserve_source_until_approval(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target = root / "feature.py"
            original = "# Preserve this comment\nvalue = 1\nother = 3\n"
            target.write_text(original, encoding="utf-8")
            prompts = []

            def generator(**kwargs):
                prompts.append(kwargs["prompt"])
                return json.dumps({"tool_calls": [{
                    "name": "write_or_edit_file",
                    "arguments": {
                        "path": "feature.py",
                        "edits": [{"find": "value = 1", "replace": "value = 2"}],
                    },
                }]})

            engine = EchoAIEngine(
                root, generator, start_heartbeat=False,
                memory=AIMemory(root, use_chroma=False),
                repo=RepoRAG(root, use_vector=False),
            )
            result = engine.respond(
                "Edit feature.py to set value to 2.",
                session_id="edit", mode="agent", approval_user_id="admin",
            )
            self.assertIn("prefer edits", prompts[0])
            self.assertEqual(target.read_text(encoding="utf-8"), original)
            expected = original.replace("value = 1", "value = 2")
            self.assertEqual(result["action_card"]["files"][0]["content"], expected)
            self.assertIn("-value = 1\n+value = 2", result["action_card"]["files"][0]["diff"])
            manager = EchoChangeApprovalManager(
                root / "data" / "echo_change_approvals.sqlite3", root,
            )
            manager.confirm_pending("edit", "admin")
            self.assertEqual(target.read_text(encoding="utf-8"), expected)

    def test_text_diff_proposal_rejects_source_changed_before_approval(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target = root / "feature.py"
            target.write_text("value = 1\n", encoding="utf-8")
            answer = "```diff\n-value = 1\n+value = 2\n```"
            engine = EchoAIEngine(
                root, lambda **kwargs: json.dumps({"response": answer, "tool_calls": []}),
                start_heartbeat=False, memory=AIMemory(root, use_chroma=False),
                repo=RepoRAG(root, use_vector=False),
            )
            result = engine.respond(
                "Edit feature.py to change the value.",
                session_id="edit", mode="agent", approval_user_id="admin",
            )
            self.assertIn("action_card", result)
            target.write_text("value = 3\n", encoding="utf-8")
            manager = EchoChangeApprovalManager(root / "data" / "echo_change_approvals.sqlite3", root)
            with self.assertRaisesRegex(ValueError, "changed"):
                manager.confirm_pending("edit", "admin")
            self.assertEqual(target.read_text(encoding="utf-8"), "value = 3\n")

    def test_exact_edit_proposals_reject_ambiguous_missing_and_mixed_content(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target = root / "feature.py"
            original = "first = 1\nsecond = 1\n"
            target.write_text(original, encoding="utf-8")
            engine = EchoAIEngine(
                root, lambda **kwargs: "", start_heartbeat=False,
                memory=AIMemory(root, use_chroma=False),
                repo=RepoRAG(root, use_vector=False),
            )
            cases = [
                ({"edits": [{"find": "= 1", "replace": "= 2"}]}, "matched 2 times"),
                ({"edits": [{"find": "missing", "replace": "value"}]}, "matched 0 times"),
                ({"edits": [], "code": "value = 2\n"}, "not both"),
                ({"edits": []}, "non-empty"),
                ({"edits": [{"find": "first = 1", "replace": "def broken(:"}]}, "syntax"),
            ]
            for arguments, error in cases:
                with self.subTest(arguments=arguments):
                    with self.assertRaisesRegex(ValueError, error):
                        engine._create_file_proposal(
                            "edit", "admin", {"path": "feature.py", **arguments},
                        )
                    self.assertEqual(target.read_text(encoding="utf-8"), original)
            with self.assertRaisesRegex(ValueError, "Sign in"):
                engine._create_file_proposal(
                    "edit", None,
                    {"path": "feature.py", "edits": [{"find": "first = 1", "replace": "first = 2"}]},
                )
            with self.assertRaisesRegex(ValueError, "existing file"):
                engine._create_file_proposal(
                    "edit", "admin",
                    {"path": "missing.py", "edits": [{"find": "first = 1", "replace": "first = 2"}]},
                )

    def test_agent_stages_single_fenced_new_file_when_model_omits_tool_call(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            answer = (
                "Here's a proposal. I will not run it.\n\n"
                "```python\nprint('Echo is ready')\n```"
            )
            engine = EchoAIEngine(
                temp_dir,
                lambda **kwargs: json.dumps({"response": answer, "tool_calls": []}),
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            result = engine.respond(
                "Create scripts/echo_smoke_test.py containing Python code that prints Echo is ready. "
                "Show me the proposal. Do not run it.",
                session_id="shared", mode="agent", approval_user_id="admin-id",
            )
            self.assertEqual(result["action_card"]["type"], "file_change_proposal")
            self.assertFalse(Path(temp_dir, "scripts", "echo_smoke_test.py").exists())
            manager = EchoChangeApprovalManager(Path(temp_dir, "data", "echo_change_approvals.sqlite3"), temp_dir)
            pending = manager.get_pending("shared", "admin-id")
            self.assertEqual(pending["files"][0]["content"], "print('Echo is ready')\n")
            self.assertIn("nothing has been saved", result["response"])

    def test_agent_stages_single_line_text_diff_as_exact_edit(self):
        before = "    setTimeout(() => playYouTube('crazy train ozzy osbourne', true), 1500);"
        after = "    setTimeout(() => playYouTube('pantera domination', true), 1500);"
        for old_marker, new_marker in [("| ", "| "), ("-", "+")]:
            with self.subTest(marker=old_marker), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                target = root / "player.html"
                original = "<script>\n" + before + "\n</script>\n"
                target.write_text(original, encoding="utf-8")
                answer = f"Here is a review card:\n```diff\n{old_marker}{before}\n{new_marker}{after}\n```"
                engine = EchoAIEngine(
                    root, lambda **kwargs: json.dumps({"response": answer, "tool_calls": []}),
                    start_heartbeat=False, memory=AIMemory(root, use_chroma=False),
                    repo=RepoRAG(root, use_vector=False),
                )
                result = engine.respond(
                    "Edit player.html to change the default song.",
                    session_id="edit", mode="agent", approval_user_id="admin",
                )
                expected = original.replace(before, after)
                self.assertEqual(target.read_text(encoding="utf-8"), original)
                self.assertEqual(result["action_card"]["files"][0]["content"], expected)
                manager = EchoChangeApprovalManager(root / "data" / "echo_change_approvals.sqlite3", root)
                manager.confirm_pending("edit", "admin")
                self.assertEqual(target.read_text(encoding="utf-8"), expected)

    def test_text_diff_fallback_rejects_unmatched_ambiguous_and_unauthorized_edits(self):
        cases = [
            ("value = 1\nvalue = 1\n", "```diff\n-value = 1\n+value = 2\n```", "admin", "agent", "matched 2 times"),
            ("value = 3\n", "```diff\n-value = 1\n+value = 2\n```", "admin", "agent", "matched 0 times"),
            ("value = 1\n", "```diff\n-value = 1\n+value = 2\n```", None, "agent", "Sign in"),
            ("value = 1\n", "```diff\n-value = 1\n+value = 2\n```", "admin", "chat", None),
            ("value = 1\n", "```diff\n| value = 1\n| value = 2\n| value = 3\n```", "admin", "agent", "cannot safely apply"),
        ]
        for original, answer, identity, mode, error in cases:
            with self.subTest(error=error, mode=mode), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                save_permissions(root, {"admin_full_access": False})
                target = root / "feature.py"
                target.write_text(original, encoding="utf-8")
                engine = EchoAIEngine(
                    root, lambda **kwargs: json.dumps({"response": answer, "tool_calls": []}),
                    start_heartbeat=False, memory=AIMemory(root, use_chroma=False),
                    repo=RepoRAG(root, use_vector=False),
                )
                result = engine.respond(
                    "Edit feature.py to change the value.",
                    session_id="edit", mode=mode, approval_user_id=identity,
                )
                self.assertNotIn("action_card", result)
                if error:
                    self.assertIn(error, result["response"])
                self.assertEqual(target.read_text(encoding="utf-8"), original)

    def test_text_proposal_fallback_rejects_ambiguous_or_unauthorized_drafts(self):
        cases = [
            ("Create scripts/a.py", "```python\nprint(1)\n```", None, "Sign in"),
            ("Create scripts/a.py and scripts/b.py", "```python\nprint(1)\n```", "admin", "one target"),
            ("Create scripts/a.py", "```python\nprint(1)", "admin", "complete code block"),
            ("Create scripts/a.py", "```python\nprint(1)\n```\n```python\nprint(2)\n```", "admin", "complete code block"),
            ("Create scripts/a.py", "```javascript\nconsole.log(1)\n```", "admin", "does not match"),
        ]
        for request, answer, identity, expected in cases:
            with self.subTest(request=request, expected=expected), tempfile.TemporaryDirectory() as temp_dir:
                engine = EchoAIEngine(
                    temp_dir, lambda **kwargs: json.dumps({"response": answer, "tool_calls": []}),
                    start_heartbeat=False, memory=AIMemory(temp_dir, use_chroma=False),
                    repo=RepoRAG(temp_dir, use_vector=False),
                )
                result = engine.respond(request, session_id="test", mode="agent", approval_user_id=identity)
                self.assertNotIn("action_card", result)
                self.assertIn(expected, result["response"])
                self.assertFalse(Path(temp_dir, "scripts", "a.py").exists())

    def test_text_proposal_fallback_does_not_replace_existing_files_or_run_in_chat(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            save_permissions(temp_dir, {"admin_full_access": False})
            target = Path(temp_dir, "existing.py")
            target.write_text("value = 1\n", encoding="utf-8")
            answer = '```python\nvalue = 2\n```'
            engine = EchoAIEngine(
                temp_dir, lambda **kwargs: json.dumps({"response": answer, "tool_calls": []}),
                start_heartbeat=False, memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            agent = engine.respond("Create existing.py", session_id="agent", mode="agent", approval_user_id="admin")
            self.assertNotIn("action_card", agent)
            self.assertIn("already exists", agent["response"])
            edit = engine.respond("Edit existing.py", session_id="edit", mode="agent", approval_user_id="admin")
            self.assertNotIn("action_card", edit)
            self.assertIn("cannot safely apply an existing-file edit", edit["response"])
            chat = engine.respond("Create new.py", session_id="chat", mode="chat", approval_user_id="admin")
            self.assertNotIn("action_card", chat)
            self.assertEqual(target.read_text(encoding="utf-8"), "value = 1\n")
            self.assertFalse(Path(temp_dir, "new.py").exists())

    def test_text_proposal_fallback_preserves_pending_proposal_and_rejects_bad_code(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            save_permissions(temp_dir, {"admin_full_access": False})
            responses = iter([
                '```python\nprint(1)\n```',
                '```python\nprint(2)\n```',
                '```python\ndef broken(:\n```',
            ])
            engine = EchoAIEngine(
                temp_dir, lambda **kwargs: json.dumps({"response": next(responses), "tool_calls": []}),
                start_heartbeat=False, memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            first = engine.respond("Create first.py", session_id="shared", mode="agent", approval_user_id="admin")
            second = engine.respond("Create second.py", session_id="shared", mode="agent", approval_user_id="admin")
            invalid = engine.respond("Create invalid.py", session_id="other", mode="agent", approval_user_id="admin")
            self.assertIn("action_card", first)
            self.assertNotIn("action_card", second)
            self.assertIn("already an unconfirmed proposal", second["response"])
            self.assertIn("syntax check failed", invalid["response"])
            manager = EchoChangeApprovalManager(Path(temp_dir, "data", "echo_change_approvals.sqlite3"), temp_dir)
            self.assertEqual(manager.get_pending("shared", "admin")["proposal_id"], first["action_card"]["proposal_id"])
            self.assertFalse(Path(temp_dir, "first.py").exists())
            self.assertIsNone(manager.get_pending("other", "admin"))

    def test_agent_browser_followup_stages_file_change_for_approval(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            observed = {}
            code = "value = 42\n"

            def generator(**kwargs):
                observed.update(kwargs)
                return (
                    '{"tool_calls":[{"name":"write_or_edit_file","arguments":'
                    '{"path":"scripts/followup.py","code":'
                    + json.dumps(code)
                    + '}}]}'
                )

            memory = AIMemory(temp_dir, use_chroma=False)
            memory.remember_turn(
                "same-user",
                "shared",
                "Create scripts/followup.py after inspecting the page.",
                "I will inspect the page first.",
            )
            engine = EchoAIEngine(
                temp_dir,
                generator,
                start_heartbeat=False,
                memory=memory,
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            result = engine.continue_with_tool_results(
                "shared",
                "same-user",
                [{"tool": "read_page_dom", "result": {"ok": True}}],
                mode="agent",
                approval_user_id="admin-id",
            )
            target = Path(temp_dir, "scripts", "followup.py")
            self.assertEqual(result["temperature"], 0.15)
            self.assertFalse(target.exists())
            self.assertEqual(result["action_card"]["type"], "file_change_proposal")
            manager = EchoChangeApprovalManager(
                Path(temp_dir, "data", "echo_change_approvals.sqlite3"),
                temp_dir,
            )
            pending = manager.get_pending("shared", "admin-id")
            self.assertEqual(pending["files"][0]["content"], code)
            self.assertEqual(observed["temperature"], 0.15)

    def test_ai_tool_registry_cannot_write_around_approval_flow(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tools = AITools(temp_dir, RepoRAG(temp_dir, use_vector=False))
            with self.assertRaisesRegex(ValueError, "approval proposal"):
                tools.execute(
                    "write_or_edit_file",
                    {"path": "scripts/bypass.py", "code": "print('no')\n"},
                )
            self.assertFalse(Path(temp_dir, "scripts", "bypass.py").exists())

    def test_llm_context_override_preserves_high_context_configuration(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            observed = {}
            with patch.dict("os.environ", {"ECHO_LLM_CTX": "16384"}):
                engine = EchoAIEngine(
                    temp_dir,
                    lambda **kwargs: observed.update(kwargs) or "Answer.",
                    start_heartbeat=False,
                    memory=AIMemory(temp_dir, use_chroma=False),
                    repo=RepoRAG(temp_dir, use_vector=False),
                )
                engine.respond("Hello.")
            self.assertEqual(observed["n_ctx"], 16384)

    def test_tool_loop_asks_for_a_final_answer_at_the_step_limit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            calls = []

            def generator(**kwargs):
                calls.append(kwargs["prompt"])
                if "Answer the user now" in kwargs["prompt"]:
                    return '{"response":"Here is what I found.","tool_calls":[]}'
                return json.dumps({"tool_calls": [
                    {"name": "query_repo", "arguments": {"search_term": f"query_{len(calls)}"}},
                ]})

            engine = EchoAIEngine(
                temp_dir,
                generator,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            response = engine.respond("Check the site health.", mode="agent")
            self.assertEqual(len(calls), 5)
            self.assertEqual(response["response"], "Here is what I found.")

    def test_repeated_tool_request_stops_after_a_final_answer_attempt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            request = '{"tool_calls":[{"name":"get_site_health","arguments":{}}]}'
            engine = EchoAIEngine(
                temp_dir, start_heartbeat=False, memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            for followup in (False, True):
                with self.subTest(followup=followup), \
                     patch.object(engine, "_generate", return_value=request) as generate, \
                     patch.object(engine.tools, "execute", return_value={"ok": True}) as execute:
                    if followup:
                        result = engine.continue_with_tool_results("test", "web_user", [], mode="agent")
                    else:
                        result = engine.respond("Check the site health.", session_id="test", mode="agent")
                    self.assertIn("repeated a tool request", result["response"])
                    self.assertEqual(generate.call_count, 3)
                    execute.assert_called_once_with("get_site_health", {})

    def test_structured_model_response_is_unwrapped(self):
        response = '{"response":"Hello, happy to chat.","tool_calls":[]}'
        self.assertEqual(EchoAIEngine._parse_response_text(response), "Hello, happy to chat.")
        tool_response = (
            '{"response":"","tool_calls":['
            '{"name":"navigate_to","arguments":{"route":"/settings"}}]}'
        )
        self.assertEqual(
            EchoAIEngine._parse_tool_calls(tool_response),
            [{"name": "navigate_to", "arguments": {"route": "/settings"}}],
        )

    def test_incomplete_structured_response_is_recovered_and_marked(self):
        incomplete = '{"response":"Here is a draft:\\nprint(\\"hello\\")\\nmore\\u12'
        response, flagged = EchoAIEngine._parse_local_response_text(incomplete)
        self.assertTrue(flagged)
        self.assertTrue(response.startswith('Here is a draft:\nprint("hello")\nmore'))
        self.assertIn("incomplete or malformed", response)
        self.assertIn("do not run or apply", response)
        self.assertNotIn('{"response":', response)
        self.assertEqual(
            EchoAIEngine._parse_local_response_text('{"response":"Hello","tool_calls":[]}'),
            ("Hello", False),
        )
        self.assertEqual(
            EchoAIEngine._parse_local_response_text("A regular answer."),
            ("A regular answer.", False),
        )

    def test_incomplete_agent_response_cannot_stage_a_file_proposal(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            engine = EchoAIEngine(
                temp_dir,
                lambda **kwargs: '{"response":"```python\\nprint(1)\\n```',
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            with patch.object(engine, "_stage_text_proposal") as stage:
                result = engine.respond("Create script.py", mode="agent")
            stage.assert_not_called()
            self.assertFalse(result["ok"])
            self.assertEqual(result["source"], "model_incomplete")
            self.assertIn("incomplete or malformed", result["response"])
            self.assertNotIn("action_card", result)

    def test_relative_model_path_resolves_from_repository_root(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "data").mkdir()
            (root / "models").mkdir()
            (root / "models" / "model.gguf").touch()
            (root / "data" / "echo_model.json").write_text(
                '{"model":"models/model.gguf"}',
                encoding="utf-8",
            )
            engine = EchoAIEngine(
                root,
                start_heartbeat=False,
                memory=AIMemory(root, use_chroma=False),
                repo=RepoRAG(root, use_vector=False),
            )
            self.assertEqual(
                engine._configured_model_path(),
                str((root / "models" / "model.gguf").resolve()),
            )

    def test_concurrent_requests_serialize_model_inference(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            active = 0
            maximum = 0
            state_lock = threading.Lock()

            def generator(**kwargs):
                nonlocal active, maximum
                with state_lock:
                    active += 1
                    maximum = max(maximum, active)
                time.sleep(0.03)
                with state_lock:
                    active -= 1
                return "A conversational answer."

            engine = EchoAIEngine(
                temp_dir,
                generator,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            threads = [
                threading.Thread(target=engine.respond, args=(f"Hello {index}", "shared"))
                for index in range(4)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=3)
            self.assertEqual(maximum, 1)

    def test_safe_edit_backs_up_existing_file_and_blocks_traversal(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            repo = RepoRAG(temp_dir, use_vector=False)
            target = Path(temp_dir, "sample.py")
            target.write_text("before\n", encoding="utf-8")
            result = repo.safe_apply_edit("sample.py", "after\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "after\n")
            self.assertEqual(Path(temp_dir, result["backup_path"]).read_text(encoding="utf-8"), "before\n")
            with self.assertRaises(ValueError):
                repo.safe_apply_edit("../outside.py", "unsafe\n")

    def test_explicit_feedback_only_is_added_to_training_dataset(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            dataset = TrainingDataset(Path(temp_dir, "training.jsonl"))
            self.assertFalse(dataset.append("question", "answer"))
            self.assertTrue(dataset.append("question", "answer", approved=True))
            line = Path(temp_dir, "training.jsonl").read_text(encoding="utf-8")
            self.assertIn('"role": "assistant"', line)

    def test_eggdrop_routes_ordinary_text_to_conversation_engine(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("masterchief.ai.engine.get_ai_engine") as get_engine:
                get_engine.return_value.respond.return_value = {
                    "ok": True,
                    "response": "A full conversational response.",
                    "session_id": "chat",
                    "timestamp": 1,
                    "source": "local_mistral",
                }
                result = EchoEggdropBot(temp_dir).execute(
                    "What do you think about creative writing?", session_id="chat"
                )
                self.assertEqual(result["response"], "A full conversational response.")
                get_engine.return_value.respond.assert_called_once()

    def test_eggdrop_write_requires_agent_mode_and_passes_approval_identity(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            bot = EchoEggdropBot(temp_dir)
            with patch("masterchief.ai.engine.get_ai_engine") as get_engine:
                get_engine.return_value.respond.return_value = {
                    "ok": True,
                    "response": "Review this proposal.",
                    "session_id": "chat",
                    "timestamp": 1,
                    "source": "local_mistral",
                    "action_card": {"type": "file_change_proposal"},
                }
                denied = bot.execute("!write python Create scripts/demo.py", session_id="chat")
                self.assertIn("disabled in Chat", denied["response"])
                get_engine.return_value.respond.assert_not_called()
                result = bot.execute(
                    "!write python Create scripts/demo.py",
                    user="chat-user",
                    session_id="chat",
                    mode="agent",
                    approval_user_id="admin-id",
                )
                self.assertEqual(result["action_card"]["type"], "file_change_proposal")
                get_engine.return_value.respond.assert_called_once()
                self.assertEqual(get_engine.return_value.respond.call_args.kwargs["mode"], "agent")
                self.assertEqual(
                    get_engine.return_value.respond.call_args.kwargs["approval_user_id"],
                    "admin-id",
                )

    def test_eggdrop_blocks_script_and_pipeline_execution(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            bot = EchoEggdropBot(temp_dir)
            script_result = bot.execute("!run scripts/demo.py", mode="agent")
            pipeline_result = bot.execute("!pipe run pipeline-id", mode="agent")
            self.assertIn("not available", script_result["response"])
            self.assertIn("not available", pipeline_result["response"])

    def test_permissions_validate_and_persist(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            self.assertEqual(load_permissions(temp_dir), default_permissions())
            saved = save_permissions(temp_dir, {"auto_apply_changes": True, "max_tool_steps": 2})
            self.assertTrue(saved["auto_apply_changes"])
            self.assertEqual(load_permissions(temp_dir)["max_tool_steps"], 2)
            for bad in ({"auto_apply_changes": "yes"}, {"max_tool_steps": 99}, {"unknown": True}, None):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    save_permissions(temp_dir, bad)
            self.assertEqual(load_permissions(temp_dir)["max_tool_steps"], 2)

    def test_admin_full_access_writes_runs_fixes_and_installs_without_cards(self):
        request = "Write a python script that prints hello and run it"
        calls = []

        def generator(**kwargs):
            calls.append(kwargs["prompt"])
            return "Here you go:\n```python\nprint('hello')\n```"

        with tempfile.TemporaryDirectory() as temp_dir:
            engine = EchoAIEngine(
                temp_dir, generator, start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False), repo=RepoRAG(temp_dir, use_vector=False),
            )
            def apply(session_id, user_id):
                EchoChangeApprovalManager(
                    Path(temp_dir, "data", "echo_change_approvals.sqlite3"), temp_dir,
                ).confirm_pending(session_id, user_id)
                return "Applied proposal `p1`."

            engine.change_applier = unittest.mock.Mock(side_effect=apply)
            engine.script_runner = unittest.mock.Mock(side_effect=[
                "`x` exited with code 1.\n\nstderr:\nboom",
                "`x` exited with code 0.\n\nstdout:\nhello",
                "`x` exited with code 0.\n\nstdout:\nhello",
            ])
            engine.module_installer = unittest.mock.Mock(return_value="Installed as module hello_mod.")

            save_permissions(temp_dir, {"admin_full_access": False})
            restricted = engine.respond(request, session_id="s", approval_user_id="admin", script_drafts=True)
            self.assertNotIn("action_card", restricted)
            engine.change_applier.assert_not_called()

            save_permissions(temp_dir, {"admin_full_access": True})
            anonymous = engine.respond(request, session_id="anon", script_drafts=True)
            self.assertNotIn("action_card", anonymous)
            engine.change_applier.assert_not_called()

            result = engine.respond(request, session_id="s", approval_user_id="admin", script_drafts=True)
            self.assertNotIn("action_card", result)
            self.assertEqual(engine.change_applier.call_count, 2)
            script_path = engine.script_runner.call_args.args[0]
            self.assertRegex(script_path, r"^scripts/echo/echo_\d{8}_\d{6}\.py$")
            self.assertIn("boom", result["response"])
            self.assertIn("works after 1 fix", result["response"])

            model_calls = len(calls)
            installed = engine.respond(
                "Load that script as a module named hello_mod", session_id="s", approval_user_id="admin",
            )
            engine.module_installer.assert_called_once_with(script_path, "hello_mod")
            self.assertEqual(installed["response"], "Installed as module hello_mod.")
            rerun = engine.respond("run that script", session_id="s", approval_user_id="admin")
            self.assertIn("stdout:\nhello", rerun["response"])
            self.assertEqual(len(calls), model_calls)

    def test_effective_permissions_lock_out_non_admins(self):
        settings = save_permissions(tempfile.mkdtemp(), {"run_scripts": True, "auto_apply_changes": True})
        guest = effective_permissions(settings, is_admin=False)
        self.assertFalse(guest["run_scripts"] or guest["auto_apply_changes"] or guest["unrestricted_paths"])
        admin = effective_permissions(settings, is_admin=True)
        self.assertTrue(admin["chat_actions"] and admin["relaxed_file_targets"] and admin["unrestricted_paths"])

    def test_unrestricted_proposals_can_target_protected_paths(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = EchoChangeApprovalManager(Path(temp_dir, "approvals.sqlite3"), temp_dir)
            files = [{"path": "data/settings.txt", "content": "x"}]
            with self.assertRaises(Exception):
                manager.create_pending("s", "admin", "blocked", files)
            manager.create_pending("s", "admin", "allowed", files, unrestricted=True)
            manager.confirm_pending("s", "admin")
            self.assertEqual(Path(temp_dir, "data", "settings.txt").read_text(encoding="utf-8"), "x")

    def test_agent_run_script_tool_requires_permission(self):
        calls = []

        def generator(**kwargs):
            calls.append(kwargs["prompt"])
            if len(calls) == 1:
                return '{"response":"","tool_calls":[{"name":"run_script","arguments":{"path":"scripts/job.py"}}]}'
            return '{"response":"Finished.","tool_calls":[]}'

        with tempfile.TemporaryDirectory() as temp_dir:
            save_permissions(temp_dir, {"admin_full_access": False})
            engine = EchoAIEngine(
                temp_dir, generator, start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False), repo=RepoRAG(temp_dir, use_vector=False),
            )
            engine.script_runner = unittest.mock.Mock(return_value="stdout:\ndone")
            engine.respond("Check scripts/job.py", mode="agent", approval_user_id="admin")
            engine.script_runner.assert_not_called()
            self.assertIn("not enabled in Echo Permissions", calls[1])
            self.assertNotIn("run_script(path", calls[0])

            calls.clear()
            save_permissions(temp_dir, {"run_scripts": True})
            result = engine.respond("Check scripts/job.py", mode="agent", approval_user_id="admin")
            engine.script_runner.assert_called_once_with("scripts/job.py", [])
            self.assertIn("run_script(path", calls[0])
            self.assertIn("stdout:\\ndone", calls[1])
            self.assertEqual(result["response"], "Finished.")

    @unittest.skipUnless(importlib.util.find_spec("llama_cpp"), "llama_cpp is not installed")
    def test_worker_stops_generation_at_deadline_instead_of_timing_out(self):
        def model(prompt, **kwargs):
            time.sleep(0.02)
            criteria = kwargs.get("stopping_criteria")
            stopped = bool(criteria and criteria([], []))
            return {"choices": [{"text": "partial" if stopped else "full", "finish_reason": "stop"}]}

        text, metrics = llm_worker._generate_loaded(model, "prompt", 50, 0.5, None, 0.001)
        self.assertEqual(text, "partial")
        self.assertTrue(metrics["deadline_reached"])
        text, metrics = llm_worker._generate_loaded(model, "prompt", 50, 0.5)
        self.assertNotIn("deadline_reached", metrics)


if __name__ == "__main__":
    unittest.main()
