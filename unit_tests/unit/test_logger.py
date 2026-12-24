import unittest
from unittest.mock import patch, MagicMock, PropertyMock
from modules.logger import OrchestratorLogger, log_task_start, log_task_end, log_tool_execution

class TestLogger(unittest.TestCase):
    def setUp(self):
        """Create a logger instance for testing."""
        self.logger_instance = OrchestratorLogger(name='test')
    
    def test_log_task_start(self):
        with patch.object(self.logger_instance.logger, 'info') as mock_info:
            log_task_start('test task', self.logger_instance)
            mock_info.assert_called_once_with('Starting autotask session: test task')

    def test_log_task_end(self):
        with patch.object(self.logger_instance.logger, 'info') as mock_info:
            log_task_end(True, self.logger_instance)
            mock_info.assert_called_once_with('Autotask session ended with success: True')

    def test_log_tool_execution(self):
        with patch.object(self.logger_instance.logger, 'debug') as mock_debug:
            log_tool_execution('shell', {'status': 'success'}, self.logger_instance)
            mock_debug.assert_called_once_with("Full shell result: {'status': 'success'}")


if __name__ == '__main__':
    unittest.main()