from contextlib import redirect_stderr, redirect_stdout
import io
import json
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
    _PersistentLlamaWorker,
    _estimate_prompt_tokens,
    _llm_worker_timeout,
    start_echo_ai_worker_warmup,
)
from masterchief.ai.memory import AIMemory
from masterchief.ai.repo_rag import RepoRAG
from masterchief.ai.trainer import TrainingDataset
from masterchief.ai.tools import AITools
from echo import llm_worker
from managers.echo_change_approvals import EchoChangeApprovalManager
from managers.echo_eggdrop import EchoEggdropBot


class EchoAICoreTests(unittest.TestCase):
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
                if len(prompts) == 1:
                    return '{"response":"","tool_calls":[{"name":"read_file","arguments":{"path":"private.py"}}]}'
                return '{"response":"Room response","tool_calls":[]}'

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
            self.assertIn("Room-specific fact", prompts[0])
            self.assertNotIn("A private profile", prompts[0])
            retrieve.assert_not_called()
            execute.assert_not_called()
            self.assertIn("not available in a ChatServ room", prompts[1])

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
        with patch("masterchief.ai.engine.subprocess.Popen", return_value=process) as popen:
            worker = _PersistentLlamaWorker("model.gguf", "python", 4096, 120)
            try:
                self.assertEqual(worker.generate("first prompt", 8, 0.1), "first")
                self.assertEqual(worker.generate("second prompt", 8, 0.1), "second")
                self.assertEqual(popen.call_count, 1)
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

        self.assertEqual(generated_token_limits, [512, 1024, 512, 1024])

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

    def test_worker_disables_json_grammar_for_legacy_text_requests(self):
        requests = []
        grammar_marker = object()

        class FakeLlama:
            def __init__(self, **kwargs):
                pass

            def __call__(self, prompt, **kwargs):
                requests.append(kwargs)
                return {"choices": [{"text": "generated"}]}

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

    def test_chat_mode_uses_fixed_temperature_reflections_and_read_only_tools(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            observed = {}
            memory = AIMemory(temp_dir, use_chroma=False)
            memory.add_reflection("Review the project health dashboard.")
            engine = EchoAIEngine(
                temp_dir,
                lambda **kwargs: observed.update(kwargs) or "A conversational answer.",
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
            self.assertIn("Review the project health dashboard.", observed["prompt"])
            self.assertIn("Available read-only tools", observed["prompt"])
            self.assertNotIn('"name": "write_or_edit_file"', observed["prompt"])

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
            self.assertIn("Available read-only tools", prompts[0])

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
            self.assertIn("Available read-only tools", calls[0]["prompt"])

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

    def test_tool_loop_stops_at_five_steps(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            calls = []

            def generator(**kwargs):
                calls.append(kwargs["prompt"])
                return '{"tool_calls":[{"name":"get_site_health","arguments":{}}]}'

            engine = EchoAIEngine(
                temp_dir,
                generator,
                start_heartbeat=False,
                memory=AIMemory(temp_dir, use_chroma=False),
                repo=RepoRAG(temp_dir, use_vector=False),
            )
            response = engine.respond("Check the site health.")
            self.assertEqual(len(calls), 5)
            self.assertIn("five-step tool limit", response["response"])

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


if __name__ == "__main__":
    unittest.main()
