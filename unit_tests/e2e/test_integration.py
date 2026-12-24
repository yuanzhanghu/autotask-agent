from unittest.mock import Mock
from modules.task_orchestrator import TaskOrchestrator

def test_basic_task_flow():
    # Smoke test: run_task drives the loop to completion and calls cleanup
    # without raising.
    orch = TaskOrchestrator(
        'fake_key', 'fake_model', 'https://openrouter.ai/api/v1', workdir='.', agent='software_developer'
    )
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
    orch.ai_handler.export_thread_to_report.assert_called()
