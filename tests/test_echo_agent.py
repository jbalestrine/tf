import os
import sys
import unittest
import ast
import re
import threading
import tempfile
import types
import time
import uuid
from pathlib import Path
from unittest.mock import patch

from flask import Flask, request, jsonify

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

from managers.rag_engine import RepoRAGEngine, retrieve_repo_context, get_rag_engine
from managers.memory_manager import EchoMemoryManager, get_memory_manager
from managers.app_tools import AppInteractionBridge, get_app_bridge
from managers.echo_eggdrop import EchoEggdropBot
from masterchief.ai.progress import report_progress


class TestEchoAgentSuite(unittest.TestCase):
    def setUp(self):
        self.root_dir = str(Path(__file__).parent.parent)

    def test_google_route_requires_admin_same_origin_and_discards_page_context(self):
        tree = ast.parse((Path(self.root_dir) / "main.py").read_text(encoding="utf-8"))
        route = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "api_echo_chat")
        route.decorator_list = []
        module = ast.fix_missing_locations(ast.Module(body=[route], type_ignores=[]))
        app = Flask(__name__)
        app.testing = True
        access = {"admin": False, "origin": True}
        namespace = {
            "app": app, "request": request, "jsonify": jsonify, "re": re, "time": time, "uuid": uuid,
            "current_user": types.SimpleNamespace(get_id=lambda: "admin"),
            "_echo_chat_user_id": lambda data: "alice",
            "_echo_operator_account_authorized": lambda: access["admin"],
            "_echo_operator_request_is_same_origin": lambda: access["origin"],
        }
        exec(compile(module, "main.py", "exec"), namespace)
        app.add_url_rule("/chat", view_func=namespace["api_echo_chat"], methods=["POST"])
        payload = {"message": "Hello", "provider": "google:gemini-4-hydrogen",
                   "page_summary": {"private": "do not send"}, "google_style": "enhanced"}
        with app.test_client() as client, patch("managers.echo_eggdrop.EchoEggdropBot") as bot:
            bot.return_value.execute.return_value = {"ok": True, "response": "Hello"}
            self.assertEqual(client.post("/chat", json=payload).status_code, 403)
            access["admin"], access["origin"] = True, False
            self.assertEqual(client.post("/chat", json=payload).status_code, 403)
            access["origin"] = True
            self.assertTrue(client.post("/chat", json=payload).get_json()["ok"])
            kwargs = bot.return_value.execute.call_args.kwargs
            self.assertIsNone(kwargs["page_summary"])
            self.assertEqual(kwargs["provider"], payload["provider"])
            self.assertEqual(kwargs["google_style"], "enhanced")
            self.assertEqual(client.post("/chat", json={**payload, "tool_results": [1]}).status_code, 400)
            self.assertEqual(client.post("/chat", json={**payload, "provider": "google:unknown"}).status_code, 400)
            self.assertEqual(client.post("/chat", json={**payload, "provider": "google:gemini-future-preview"}).status_code, 200)

    def test_google_history_routes_resume_only_the_signed_in_users_conversation(self):
        from masterchief.ai.google_provider import google_session_id, google_user_id
        from masterchief.ai.memory import AIMemory

        with tempfile.TemporaryDirectory() as root:
            memory = AIMemory(root, use_chroma=False)
            memory.remember_turn(google_user_id("alice"), google_session_id("session1", "standard"),
                                 "Hello", "Hi there")
            tree = ast.parse((Path(self.root_dir) / "main.py").read_text(encoding="utf-8"))
            routes = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                      and node.name in {"api_echo_google_sessions", "api_echo_google_history"}]
            for route in routes:
                route.decorator_list = []
            module = ast.fix_missing_locations(ast.Module(body=routes, type_ignores=[]))
            app = Flask(__name__)
            state = {"admin": True, "user": "alice"}
            namespace = {
                "app": app, "request": request, "jsonify": jsonify,
                "_echo_operator_account_authorized": lambda: state["admin"],
                "_echo_chat_user_id": lambda: state["user"],
            }
            exec(compile(module, "main.py", "exec"), namespace)
            app.add_url_rule("/sessions", view_func=namespace["api_echo_google_sessions"])
            app.add_url_rule("/history", view_func=namespace["api_echo_google_history"])
            with patch("masterchief.ai.memory.get_memory", return_value=memory), app.test_client() as client:
                sessions = client.get("/sessions")
                self.assertEqual(sessions.headers["Cache-Control"], "no-store")
                self.assertEqual(sessions.get_json()["sessions"][0]["session_id"], "session1")
                query = {"session_id": "session1", "style": "standard"}
                self.assertEqual(client.get("/history", query_string=query).get_json()["history"][1]["content"], "Hi there")
                state["user"] = "bob"
                self.assertEqual(client.get("/sessions").get_json()["sessions"], [])
                self.assertEqual(client.get("/history", query_string=query).get_json()["history"], [])
                state["admin"] = False
                self.assertEqual(client.get("/history", query_string=query).status_code, 403)
                self.assertEqual(client.get("/sessions").status_code, 403)

    def test_plain_help_uses_command_reference_without_model_or_configured_commands(self):
        tree = ast.parse((Path(self.root_dir) / "main.py").read_text(encoding="utf-8"))
        route = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "api_echo_chat")
        route.decorator_list = []
        module = ast.fix_missing_locations(ast.Module(body=[route], type_ignores=[]))
        app = Flask(__name__)
        namespace = {
            "app": app, "request": request, "jsonify": jsonify,
            "_echo_chat_user_id": lambda data: "test",
            "_echo_operator_account_authorized": lambda: False,
            "_install_echo_action_hooks": lambda: None,
        }

        exec(compile(module, "main.py", "exec"), namespace)
        app.add_url_rule("/api/echo/chat", view_func=namespace["api_echo_chat"], methods=["POST"])
        with patch("managers.echo_eggdrop.EchoEggdropBot") as bot:
            bot.return_value._cmd_help.return_value = "Help reference"
            for message in ("help", " HELP ", "!help"):
                with self.subTest(message=message):
                    response = app.test_client().post("/api/echo/chat", json={"message": message})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.get_json()["response"], "Help reference")
                    self.assertEqual(response.get_json()["source"], "command")
            self.assertEqual(bot.return_value._cmd_help.call_count, 3)

    def test_chat_progress_route_tracks_active_request_and_limits_other_users(self):
        tree = ast.parse((Path(self.root_dir) / "main.py").read_text(encoding="utf-8"))
        routes = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name in {"api_echo_chat", "api_echo_chat_progress"}]
        for route in routes:
            route.decorator_list = []
        module = ast.fix_missing_locations(ast.Module(body=routes, type_ignores=[]))
        app = Flask(__name__)
        app.testing = True
        namespace = {
            "app": app, "request": request, "jsonify": jsonify, "re": re,
            "_echo_chat_user_id": lambda data: data.get("user_id", "local_profile"),
            "_echo_operator_account_authorized": lambda: False,
            "_install_echo_action_hooks": lambda: None,
        }

        exec(compile(module, "main.py", "exec"), namespace)
        app.add_url_rule("/chat", view_func=namespace["api_echo_chat"], methods=["POST"])
        app.add_url_rule("/progress", view_func=namespace["api_echo_chat_progress"])
        ready = threading.Event()
        release = threading.Event()
        request_id = "b" * 32
        replies = []

        def execute_bot(*args, **kwargs):
            report_progress("generating")
            ready.set()
            if not release.wait(5):
                raise TimeoutError("Test did not release chat request")
            return {"ok": True, "response": "Done"}

        def send_chat():
            with app.test_client() as client:
                replies.append(client.post("/chat", json={
                    "message": "Explain", "user_id": "alice", "request_id": request_id,
                }))

        with patch("managers.echo_eggdrop.EchoEggdropBot") as bot:
            bot.return_value.execute.side_effect = execute_bot
            thread = threading.Thread(target=send_chat)
            thread.start()
            try:
                self.assertTrue(ready.wait(5))
                with app.test_client() as client:
                    response = client.get("/progress", query_string={"user_id": "alice", "request_id": request_id})
                    self.assertEqual(response.get_json()["stage"], "generating")
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    self.assertEqual(client.get("/progress", query_string={"user_id": "bob", "request_id": request_id}).status_code, 404)
            finally:
                release.set()
                thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(replies[0].get_json()["response"], "Done")
        with app.test_client() as client:
            self.assertEqual(client.get("/progress", query_string={"user_id": "alice", "request_id": request_id}).status_code, 404)

    def test_rag_engine_retrieval(self):
        engine = get_rag_engine(self.root_dir)
        context_str = retrieve_repo_context("Azure Studio pipelines cloud", max_results=3, root_dir=self.root_dir)
        self.assertIsInstance(context_str, str)
        self.assertIn("MASTERCHIEF REPOSITORY CONTEXT", context_str)

    def test_memory_manager_store_and_recall(self):
        mm = EchoMemoryManager(db_path=":memory:")
        saved = mm.save_memory(
            user="test_admin",
            session_id="test_session",
            fact="Always use Terraform for cloud infrastructure definitions.",
            category="rule"
        )
        self.assertTrue(saved)

        recalled = mm.recall_relevant("How should I write cloud infrastructure?", user="test_admin", limit=2)
        self.assertIsInstance(recalled, list)
        self.assertGreater(len(recalled), 0)
        self.assertIn("Terraform", recalled[0]["fact"])

    def test_memory_continuous_learning_extraction(self):
        mm = EchoMemoryManager(db_path=":memory:")
        mm.extract_and_learn(
            user="test_admin",
            session_id="session_123",
            user_message="Please remember that my default subscription is Azure subscription 1.",
            assistant_response="Understood, I have noted that."
        )
        memories = mm.list_memories(user="test_admin")
        self.assertGreater(len(memories), 0)
        self.assertTrue(any("subscription" in m["fact"].lower() for m in memories))

    def test_app_tools_navigation_intent(self):
        bridge = get_app_bridge(self.root_dir)
        nav = bridge.detect_navigation_intent("take me to the azure studio please")
        self.assertIsNotNone(nav)
        self.assertEqual(nav["tool"], "navigate_to_page")
        self.assertEqual(nav["arguments"]["route"], "/azure-studio")

        nav_pipe = bridge.detect_navigation_intent("open pipeline studio")
        self.assertIsNotNone(nav_pipe)
        self.assertEqual(nav_pipe["arguments"]["route"], "/pipelines")
        nav_scripts = bridge.detect_navigation_intent("show me the scripts.")
        self.assertIsNotNone(nav_scripts)
        self.assertEqual(nav_scripts["arguments"]["route"], "/scripts")

    def test_app_tools_page_state(self):
        bridge = get_app_bridge(self.root_dir)
        state = bridge.get_current_page_state()
        self.assertIn("active_context", state)
        self.assertIn("available_routes", state)
        self.assertIn("tools", state)

    def test_echo_eggdrop_navigation_tool_call(self):
        bot = EchoEggdropBot(self.root_dir)
        res = bot.execute(
            "please switch to deploy center",
            user="test_user",
            session_id="test_s",
            mode="agent",
        )
        self.assertTrue(res["ok"])
        self.assertIn("tool_calls", res)
        self.assertEqual(len(res["tool_calls"]), 1)
        self.assertEqual(res["tool_calls"][0]["arguments"]["route"], "/deploy-center")

    def test_echo_eggdrop_blocks_navigation_in_chat_mode(self):
        bot = EchoEggdropBot(self.root_dir)
        res = bot.execute("please switch to deploy center", user="test_user", session_id="test_s")
        self.assertIn("disabled in Chat / Brainstorm mode", res["response"])
        self.assertNotIn("tool_calls", res)

    def test_echo_eggdrop_reindex_is_blocked_in_chat_mode(self):
        bot = EchoEggdropBot(self.root_dir)
        res = bot.execute("!reindex", user="test_user", session_id="test_s")
        self.assertTrue(res["ok"])
        self.assertIn("disabled in Chat / Brainstorm mode", res["response"])

    def test_echo_eggdrop_memories_command(self):
        bot = EchoEggdropBot(self.root_dir)
        res = bot.execute("!memories", user="test_user", session_id="test_s")
        self.assertTrue(res["ok"])
        self.assertIn("Memories", res["response"])


if __name__ == "__main__":
    unittest.main()
