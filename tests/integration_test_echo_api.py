"""
Integration tests for Echo Chat API endpoints.
"""

import os
import sys
import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

# Import after path is set
import main

app = main.app


class TestEchoAPI(unittest.TestCase):
    """Test Echo chat API endpoints."""
    
    def setUp(self):
        """Set up test client."""
        self.app = app
        self.app.config['TESTING'] = True
        self.client = self.app.test_client()

    def test_legacy_startup_configures_bot_without_loading_in_process_model(self):
        previous_chatbot = main.chatbot
        try:
            with patch('main.get_default_model_path', return_value='models/test.gguf'):
                with patch('echo.chat_bot.get_chat_bot') as get_bot:
                    with patch('echo.conversation_storage.get_storage'):
                        with patch('echo.runtime.model_runtime.load_model') as load_model:
                            main.init_chat()
            get_bot.return_value.set_local_model.assert_called_once_with('models/test.gguf')
            load_model.assert_not_called()
        finally:
            main.chatbot = previous_chatbot
    
    def test_echo_chat_page_loads(self):
        """Test that Echo chat page loads successfully."""
        response = self.client.get('/echo-chat')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Echo Starlite - Chat', response.data)
        self.assertIn(b'Training Stats', response.data)
        self.assertIn(b'echoModeToggle', response.data)
        self.assertIn(b'Chat / Brainstorm', response.data)
        self.assertIn(b'Agent / Site-Builder', response.data)
        self.assertIn(b'echoPersonaSelect', response.data)
        self.assertIn(b'value="magi"', response.data)
        self.assertIn(b'id="echoViewToggle" aria-pressed="false"', response.data)
        self.assertIn(b'id="echoSidebarToggle" aria-controls="echoSidebar"', response.data)
        self.assertIn(b'href="/echo-approvals">Approvals</a>', response.data)
        self.assertIn(b'Approve and save', response.data)
        self.assertIn(b'Reject proposal', response.data)
        self.assertIn(b'user_id:userId', response.data)
        self.assertIn(b'persona:persona', response.data)
        self.assertNotIn(b'/api/ide/save', response.data)

    def test_anonymous_chat_profile_id_is_shared_with_history(self):
        from masterchief.ai.memory import AIMemory

        user_id = 'local:' + 'b' * 32
        session_id = 'profile-id-session'
        with patch('managers.echo_eggdrop.EchoEggdropBot') as bot_type:
            bot_type.return_value.execute.return_value = {
                'ok': True,
                'response': 'Hello.',
            }
            response = self.client.post(
                '/api/echo/chat',
                json={
                    'message': 'Hello',
                    'session_id': session_id,
                    'user_id': user_id,
                    'mode': 'chat',
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(bot_type.return_value.execute.call_args.kwargs['user'], user_id)
        self.assertEqual(bot_type.return_value.execute.call_args.kwargs['persona'], 'echo')

        with tempfile.TemporaryDirectory() as temp_dir:
            memory = AIMemory(temp_dir, use_chroma=False)
            memory.remember_turn(user_id, session_id, 'Human message.', 'Echo reply.')
            with patch('masterchief.ai.memory.get_memory', return_value=memory):
                history_response = self.client.get(
                    '/api/echo/history',
                    query_string={'session_id': session_id, 'user_id': user_id},
                )
        history = json.loads(history_response.data)['history']
        self.assertEqual([turn['role'] for turn in history], ['user', 'assistant'])
        self.assertEqual([turn['message'] for turn in history], ['Human message.', 'Echo reply.'])

    def test_library_command_uses_shared_source_index(self):
        with patch('masterchief.ai.repo_rag.get_repo_rag') as get_repo:
            get_repo.return_value.find_paths.return_value = ['data/scripts/report.py', 'main.py']
            response = self.client.post('/api/echo/chat', json={'message': '!library find report'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('data/scripts/report.py', response.get_json()['response'])
        get_repo.return_value.find_paths.assert_called_once_with('report')

    def test_echo_chat_rejects_unknown_mode(self):
        response = self.client.post(
            '/api/echo/chat',
            json={'message': 'Hello', 'session_id': 'invalid-mode', 'mode': 'execute'},
        )
        self.assertEqual(response.status_code, 400)

    def test_echo_chat_rejects_unknown_persona(self):
        response = self.client.post(
            '/api/echo/chat',
            json={
                'message': 'Hello',
                'session_id': 'invalid-persona',
                'persona': 'unknown',
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()['error'], 'Persona must be echo, masterchief, or magi.')

    def test_echo_chat_forwards_mode_to_agent_and_tool_followup(self):
        with patch('managers.echo_eggdrop.EchoEggdropBot') as bot_class:
            bot_class.return_value.execute.return_value = {
                'ok': True,
                'response': 'Agent response.',
                'session_id': 'mode-forwarding',
            }
            response = self.client.post(
                '/api/echo/chat',
                json={
                    'message': 'Inspect the page',
                    'session_id': 'mode-forwarding',
                    'mode': 'agent',
                    'persona': 'magi',
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(bot_class.return_value.execute.call_args.kwargs['mode'], 'agent')
        self.assertEqual(bot_class.return_value.execute.call_args.kwargs['persona'], 'magi')
        self.assertEqual(bot_class.return_value.execute.call_args.kwargs['approval_user_id'], None)

        with patch('masterchief.ai.engine.get_ai_engine') as get_engine:
            get_engine.return_value.continue_with_tool_results.return_value = {
                'ok': True,
                'response': 'Follow-up response.',
            }
            response = self.client.post(
                '/api/echo/chat',
                json={
                    'session_id': 'mode-forwarding',
                    'mode': 'agent',
                    'persona': 'masterchief',
                    'tool_results': [{'tool': 'read_page_dom', 'result': {'ok': True}}],
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            get_engine.return_value.continue_with_tool_results.call_args.kwargs['mode'],
            'agent',
        )
        self.assertEqual(
            get_engine.return_value.continue_with_tool_results.call_args.kwargs['persona'],
            'masterchief',
        )

    def test_echo_chat_keeps_memory_and_approval_identities_distinct(self):
        user = Mock()
        user.username = 'echo-admin'
        user.get_id.return_value = 'rbac:42'
        with patch('main.current_user', user):
            with patch('main._echo_operator_account_authorized', return_value=True):
                with patch('managers.echo_eggdrop.EchoEggdropBot') as bot_class:
                    bot_class.return_value.execute.return_value = {
                        'ok': True,
                        'response': 'Agent response.',
                        'session_id': 'identity-test',
                    }
                    response = self.client.post(
                        '/api/echo/chat',
                        json={'message': 'Create a file', 'session_id': 'identity-test', 'mode': 'agent'},
                    )
        self.assertEqual(response.status_code, 200)
        call = bot_class.return_value.execute.call_args.kwargs
        self.assertEqual(call['user'], 'echo-admin')
        self.assertEqual(call['approval_user_id'], 'rbac:42')

    def test_chat_catalog_and_custom_commands_use_shared_dispatcher(self):
        configured = [
            {'name': 'maintenance', 'description': 'Maintenance', 'script': 'scripts/job.py', 'enabled': True},
            {'name': 'paused', 'description': 'Paused', 'script': 'scripts/job.py', 'enabled': False},
        ]
        headers = {'Origin': 'http://localhost'}
        with patch('main._load_echo_command_config', return_value=configured):
            with patch('main._echo_operator_account_authorized', return_value=True):
                with patch('main.current_user', new=Mock()) as user:
                    user.is_authenticated = True
                    user.get_id.return_value = 'admin'
                    with patch('main._echo_execute_script', return_value='script complete') as run:
                        catalog = self.client.post('/api/echo/chat', json={'message': '!commands'})
                        self.assertIn('!maintenance', catalog.get_json()['response'])
                        response = self.client.post(
                            '/api/echo/chat',
                            json={'message': '!maintenance "two words"', 'mode': 'chat'},
                            headers=headers,
                        )
                        self.assertEqual(response.get_json()['response'], 'script complete')
                        run.assert_called_once_with('scripts/job.py', ['two words'], None)
                        response = self.client.post(
                            '/api/echo/chat', json={'message': '!paused'}, headers=headers
                        )
                        self.assertIn('disabled', response.get_json()['response'])
                        self.assertEqual(run.call_count, 1)

    def test_chat_script_command_requires_admin_and_same_origin(self):
        with patch('main._load_echo_command_config', return_value=[]):
            with patch('main._echo_operator_account_authorized', return_value=False):
                with patch('main._echo_execute_script') as run:
                    response = self.client.post(
                        '/api/echo/chat', json={'message': '!run scripts/job.py'},
                        headers={'Origin': 'http://localhost'},
                    )
                    self.assertIn('denied', response.get_json()['response'])
                    run.assert_not_called()
            with patch('main._echo_operator_account_authorized', return_value=True):
                with patch('main.current_user', new=Mock()) as user:
                    user.is_authenticated = True
                    user.get_id.return_value = 'admin'
                    with patch('main._echo_execute_script') as run:
                        response = self.client.post(
                            '/api/echo/chat', json={'message': '!run scripts/job.py'},
                            headers={'Origin': 'https://other.example'},
                        )
                        self.assertIn('denied', response.get_json()['response'])
                        run.assert_not_called()

    def test_chat_custom_command_executes_temporary_script(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / 'scripts').mkdir()
            (root / 'scripts' / 'hello.py').write_text(
                'import sys\nprint("Hello " + sys.argv[1])\n', encoding='utf-8'
            )
            configured = [{
                'name': 'greet', 'description': 'Greet',
                'script': 'scripts/hello.py', 'enabled': True,
            }]
            with patch('main.__file__', str(root / 'main.py')):
                with patch('main._load_echo_command_config', return_value=configured):
                    with patch('main._echo_operator_account_authorized', return_value=True):
                        with patch('main.current_user', new=Mock()) as user:
                            user.is_authenticated = True
                            user.username = 'admin'
                            user.get_id.return_value = 'admin'
                            with patch('main._echo_operator_audit'), patch(
                                'main._echo_send_email_update', return_value=(False, 'email not configured')
                            ):
                                response = self.client.post(
                                    '/api/echo/chat',
                                    json={'message': '!greet "Echo user"'},
                                    headers={'Origin': 'http://localhost'},
                                )
            self.assertIn('exited with code 0', response.get_json()['response'])
            self.assertIn('Hello Echo user', response.get_json()['response'])

    def test_chatserv_model_context_uses_separate_room_identity(self):
        with patch('masterchief.ai.engine.get_ai_engine') as get_engine:
            main._chatserv_llm_handler('hello', 'chatserv-#Room')
        self.assertEqual(
            get_engine.return_value.respond.call_args.kwargs['user_id'],
            'chatserv:chatserv-#room',
        )
        self.assertTrue(get_engine.return_value.respond.call_args.kwargs['room'])

    def test_chatserv_page_and_public_room_state_load(self):
        page = self.client.get('/chatserv')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Echo ChatServ', page.data)

        state = self.client.get('/api/chatserv/state?channel=%23lobby')
        self.assertEqual(state.status_code, 200)
        self.assertIn('Welcome to MasterChief Echo ChatServ', state.get_json()['motd'])

    def test_gguf_model_listing_uses_success_response_contract(self):
        response = self.client.get('/api/echo/models')

        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data['ok'])
        self.assertIsInstance(data['models'], list)

    def test_gguf_selection_requires_rbac_admin(self):
        response = self.client.post(
            '/api/echo/select_model',
            json={'model': 'example.gguf'},
            headers={'Origin': 'http://localhost'},
        )
        self.assertEqual(response.status_code, 403)
    
    def test_echo_chat_api(self):
        """Test Echo chat API endpoint."""
        response = self.client.post('/api/echo/chat',
                                     json={'message': 'Hello', 'session_id': 'test'})
        self.assertEqual(response.status_code, 200)
        
        data = json.loads(response.data)
        self.assertIn('response', data)
        self.assertIn('session_id', data)
        self.assertIn('timestamp', data)
        self.assertIn('message_id', data)
        self.assertEqual(data['session_id'], 'test')

    def test_echo_chat_followup_stays_on_topic(self):
        """Short follow-up should remain anchored to active session topic."""
        sid = 'followup_topic_test'
        r1 = self.client.post('/api/echo/chat',
                              json={'message': 'I need help designing a deployment pipeline', 'session_id': sid})
        self.assertEqual(r1.status_code, 200)

        r2 = self.client.post('/api/echo/chat',
                              json={'message': 'and what about rollback?', 'session_id': sid, 'debug': True})
        self.assertEqual(r2.status_code, 200)
        d2 = json.loads(r2.data)
        self.assertIn('response', d2)
        # Ensure this is not a generic unknown fallback.
        self.assertNotIn("I'm still learning", d2['response'])
        self.assertNotIn("That's new to me", d2['response'])
        # Debug contract helps IDE/coding-check integrations understand the route taken.
        self.assertIn('_path', d2)

    def test_echo_chat_debug_contract(self):
        """Debug mode returns stable trace metadata for integration diagnostics."""
        response = self.client.post('/api/echo/chat',
                                    json={'message': 'hello', 'session_id': 'debug_contract', 'debug': True})
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertIn('response', data)
        self.assertIn('_path', data)
        self.assertIn('_session_has_topic', data)
    
    def test_echo_chat_api_no_message(self):
        """Test Echo chat API with no message."""
        response = self.client.post('/api/echo/chat',
                                     json={'session_id': 'test'})
        self.assertEqual(response.status_code, 400)
        
        data = json.loads(response.data)
        self.assertIn('error', data)
    
    def test_echo_stats_api(self):
        """Test Echo stats API endpoint."""
        response = self.client.get('/api/echo/stats')
        self.assertEqual(response.status_code, 200)
        
        data = json.loads(response.data)
        self.assertIn('total_examples', data)
        self.assertIn('quality_distribution', data)
        self.assertIn('patterns_learned', data)
    
    def test_echo_train_api(self):
        """Test Echo training API endpoint."""
        response = self.client.post('/api/echo/train',
                                     json={
                                         'user_message': 'test question',
                                         'bot_response': 'test answer',
                                         'quality': 'excellent'
                                     })
        self.assertEqual(response.status_code, 200)
        
        data = json.loads(response.data)
        self.assertIn('success', data)
        self.assertTrue(data['success'])
    
    def test_echo_history_api(self):
        """Test Echo history API endpoint."""
        # First, send a message
        self.client.post('/api/echo/chat',
                         json={'message': 'Test message', 'session_id': 'history_test'})
        
        # Then get history
        response = self.client.get('/api/echo/history?session_id=history_test')
        self.assertEqual(response.status_code, 200)
        
        data = json.loads(response.data)
        self.assertIn('history', data)
        self.assertIsInstance(data['history'], list)
    
    def test_echo_search_api(self):
        """Test Echo search API endpoint."""
        response = self.client.get('/api/echo/search?q=test')
        self.assertEqual(response.status_code, 200)
        
        data = json.loads(response.data)
        self.assertIn('results', data)
        self.assertIn('count', data)
        self.assertIsInstance(data['results'], list)
    
    def test_echo_search_api_no_query(self):
        """Test Echo search API with no query parameter."""
        response = self.client.get('/api/echo/search')
        self.assertEqual(response.status_code, 400)
        
        data = json.loads(response.data)
        self.assertIn('error', data)

class TestEchoIntegrations(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        config_patch = patch.dict(app.config, {'ECHO_INTEGRATIONS': None})
        config_patch.start()
        self.addCleanup(config_patch.stop)
        file_patch = patch(
            'blueprints.echo_control_routes._echo_integrations_file',
            return_value=Path(self.temp_dir.name) / 'echo_integrations.json',
        )
        file_patch.start()
        self.addCleanup(file_patch.stop)

    def test_echo_integrations_defaults(self):
        """Echo integrations should expose stable default policy shape."""
        response = self.client.get('/api/echo/integrations')
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertTrue(data.get('ok'))
        self.assertIn('config', data)
        self.assertIn('effective', data)
        self.assertIn('chat', data['effective'])
        self.assertIn('web_ide', data['effective'])
        self.assertIn('training', data['effective'])
        self.assertIn('modules', data['effective'])

    def test_echo_integrations_module_toggle(self):
        """Per-module toggle should be writable and reflected in effective projection."""
        set_resp = self.client.post('/api/echo/integrations',
                                    json={'module': 'rbac', 'enabled': True})
        self.assertEqual(set_resp.status_code, 200)
        set_data = json.loads(set_resp.data)
        self.assertTrue(set_data.get('ok'))

        get_resp = self.client.get('/api/echo/integrations')
        self.assertEqual(get_resp.status_code, 200)
        get_data = json.loads(get_resp.data)
        self.assertTrue(get_data.get('effective', {}).get('modules', {}).get('rbac', False))

    def test_echo_integrations_core_scopes_protected_by_default(self):
        """chat/web_ide/training stay enabled by default lock policy."""
        response = self.client.post('/api/echo/integrations',
                                    json={'auto': {'chat': False, 'web_ide': False, 'training': False}})
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertTrue(data.get('ok'))
        self.assertTrue(data.get('effective', {}).get('chat'))
        self.assertTrue(data.get('effective', {}).get('web_ide'))
        self.assertTrue(data.get('effective', {}).get('training'))

    def test_echo_integrations_save_failure_is_reported(self):
        response = self.client.post('/api/echo/integrations', json={'module': 'rbac', 'enabled': True})
        self.assertEqual(response.status_code, 200)
        with patch('blueprints.echo_control_routes._save_echo_integrations', side_effect=OSError('disk error')):
            response = self.client.post('/api/echo/integrations', json={'module': 'rbac', 'enabled': False})
        self.assertEqual(response.status_code, 500)
        self.assertFalse(response.get_json()['ok'])
        self.assertTrue(app.config['ECHO_INTEGRATIONS']['modules']['rbac'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
