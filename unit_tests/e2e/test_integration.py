import pytest
import json
from unittest.mock import Mock
from modules.task_orchestrator import TaskOrchestrator
from modules.state_manager import StateManager

def test_basic_task_flow(temp_db_path):
    # Smoke test: run_task drives the loop to completion and calls cleanup
    # without raising. As of v2.6.24, last_response_id is no longer persisted
    # (chat-completions path never reads it), so we only verify cleanup ran.
    orch = TaskOrchestrator(
        'fake_key', 'fake_model', 'https://openrouter.ai/api/v1', db_path=temp_db_path, workdir='.', agent='software_developer'
    )
    orch.state_manager = Mock()
    orch.state_manager.get_config.side_effect = lambda k: {}
    orch.ai_handler = Mock()
    orch.ai_handler.input_history = []
    orch.ai_handler.previous_response_id = None
    orch.ai_handler.response_ids = []
    orch.ai_handler.get_context_tokens.return_value = 5000
    orch.ai_handler.get_last_assistant_text.return_value = 'test summary'
    orch.ai_handler.perform_self_check.return_value = (True, False, '')
    def mock_send(msg):
        orch.ai_handler.last_response_id = 'fake_id'
        return []
    orch.ai_handler.send_message_and_run = mock_send
    orch.run_task('test task')
    orch.state_manager.close.assert_called()
    orch.ai_handler.export_thread_to_report.assert_called()

def test_migration(temp_db_path):
    state = StateManager(db_path=temp_db_path)
    state.init_db()
    old_config = {
        'agents': {'task': {'prompt': 'test'}},
        'high_level_experience': {'test': 'exp'}
    }
    json_path = temp_db_path + '.json'
    with open(json_path, 'w') as f:
        json.dump(old_config, f)
    state.migrate_from_json(json_path)
    agents = state.get_config('agents')
    experience = state.get_config('high_level_experience')
    assert agents == old_config['agents']
    assert experience == old_config['high_level_experience']