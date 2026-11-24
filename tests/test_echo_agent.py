import os
import sys
import unittest
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

from managers.rag_engine import RepoRAGEngine, retrieve_repo_context, get_rag_engine
from managers.memory_manager import EchoMemoryManager, get_memory_manager
from managers.app_tools import AppInteractionBridge, get_app_bridge
from managers.echo_eggdrop import EchoEggdropBot


class TestEchoAgentSuite(unittest.TestCase):
    def setUp(self):
        self.root_dir = str(Path(__file__).parent.parent)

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
