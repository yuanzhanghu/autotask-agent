"""Extra tests to push past 96% — small remaining branches across modules."""
import os
import sys
import json
import tempfile
import shutil
import unittest
from unittest.mock import Mock, MagicMock, patch


# ----------- tools/sub_agent line 165 (exception during cleanup) ----------

class TestToolsSubAgentCleanupException(unittest.TestCase):
    def test_general_exception_with_cleanup(self):
        from tools.sub_agent import execute
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.dict(os.environ, env, clear=True), \
             patch('tools.sub_agent.TaskOrchestrator') as MockOrch:
            inst = MagicMock()
            inst.run_task.side_effect = RuntimeError('crash')
            MockOrch.return_value = inst
            r = execute({'task': 't', 'agent_name': 'a', 'workdir': '/tmp'}, {'logger': Mock()})
        self.assertEqual(r['status'], 'error')
        # _cleanup should have been invoked from the except branch
        inst._cleanup.assert_called()


# ----------- tools/web_search line 124 (unknown mode fallthrough) ---------

class TestWebSearchUnknownModeFallthrough(unittest.TestCase):
    def test_max_results_out_of_range(self):
        """Cover max_results bounds check."""
        from tools import web_search
        r = web_search.execute({'mode': 'search', 'query': 'q', 'max_results': 0}, {})
        self.assertEqual(r['status'], 'error')
        r = web_search.execute({'mode': 'search', 'query': 'q', 'max_results': 100}, {})
        self.assertEqual(r['status'], 'error')

    def test_fetch_invalid_url_scheme(self):
        from tools import web_search
        r = web_search.execute({'mode': 'fetch', 'url': 'ftp://x.com'}, {})
        self.assertEqual(r['status'], 'error')
        self.assertIn('http', r['message'])


# ----------- read_file lines 41-42 (validate_file_path exception) ---------

class TestReadFileValidateException(unittest.TestCase):
    def test_validate_exception(self):
        from tools import read_file as rf
        from unittest.mock import patch as mpatch
        with mpatch.object(rf, 'validate_file_path', side_effect=RuntimeError('bad path lib')):
            r = rf.execute({'file_path': 'x.txt', 'workdir': '/tmp'}, {'logger': Mock()})
        self.assertEqual(r['status'], 'error')
        self.assertIn('bad path lib', r['message'])


# ----------- shell tool lines 118-119 (askpass cleanup OSError) -----------

class TestShellAskpassCleanupError(unittest.TestCase):
    def test_askpass_cleanup_os_error_silenced(self):
        from tools import shell as shell_mod
        ctx = {'logger': Mock(), 'sudo_enabled': True, 'sudo_password': 'pw'}
        with patch('builtins.input', return_value='y'), \
             patch('subprocess.run') as mrun, \
             patch('os.unlink', side_effect=OSError('cant unlink')):
            mrun.return_value = MagicMock(stdout='', stderr='', returncode=0)
            r = shell_mod.execute({'command': 'sudo ls', 'workdir': '/tmp'}, ctx)
        # Should still succeed despite cleanup failure
        self.assertEqual(r['status'], 'success')


# ----------- tool_executor lines 27-28 (default loader load failure) -----

class TestToolExecutorDefaultLoaderFailure(unittest.TestCase):
    def test_default_loader_load_failure_warns(self):
        from modules.tool_executor import ToolExecutor
        from modules.logger import OrchestratorLogger
        logger = OrchestratorLogger(name='te_def_fail', console_output=False)
        with patch('modules.tool_executor.ToolLoader') as TL:
            inst = MagicMock()
            inst.load_all_tools = MagicMock(side_effect=RuntimeError('no tools'))
            TL.return_value = inst
            te = ToolExecutor(logger_instance=logger)
            self.assertEqual(te.tool_loader, inst)


# ----------- tool_executor line 204 (merge result for single-id call) ---

class TestToolExecutorMergeOutputSingle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        from modules.tool_loader import ToolLoader
        from modules.tool_executor import ToolExecutor
        from modules.logger import OrchestratorLogger
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        loader = ToolLoader(tools_dir=os.path.join(project_root, 'tools'))
        loader.load_all_tools()
        self.te = ToolExecutor(workdir=self.tmp, tool_loader=loader,
                               logger_instance=OrchestratorLogger(name='te_single', console_output=False))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_single_write_outputs_one(self):
        from modules.ai_handler import ToolCall
        call = ToolCall(id='only', type='write_file',
                        args={'file_path': 's.txt', 'workdir': self.tmp, 'new_content': 'x'})
        out = self.te.execute_tools([call])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['tool_call_id'], 'only')


# ----------- task_orchestrator line 19 (logger_instance=None branch) -----

class TestTaskOrchestratorLoggerCreation(unittest.TestCase):
    def test_creates_logger_when_none_provided(self):
        from modules.task_orchestrator import TaskOrchestrator
        from unittest.mock import patch as mpatch
        with mpatch('modules.task_orchestrator.AIHandler'), \
             mpatch('modules.task_orchestrator.ToolLoader') as tl_cls, \
             mpatch('modules.task_orchestrator.StateManager') as sm_cls, \
             mpatch('modules.task_orchestrator.OrchestratorLogger') as ol_cls:
            sm = MagicMock(); sm.init_db = MagicMock()
            sm.get_config = MagicMock(return_value={'software_developer': {'system_prompt': '', 'enabled_tools': []}})
            sm.db_path = '/tmp/x.db'
            sm_cls.return_value = sm
            tl = MagicMock(); tl.load_all_tools = MagicMock(); tl.get_tool_schemas = MagicMock(return_value=[])
            tl_cls.return_value = tl
            ol_cls.return_value = MagicMock()
            TaskOrchestrator('k', 'm', 'http://x', logger_instance=None)
            ol_cls.assert_called()


# ----------- ai_handler line 19 (parse_custom_headers value with multiple colons) -

class TestAIHandlerHeaderEdge(unittest.TestCase):
    def test_value_strips_internal_only_leading_trailing(self):
        from modules.ai_handler import parse_custom_headers
        # Inner whitespace preserved
        h = parse_custom_headers('K:  inner with spaces  ')
        self.assertEqual(h, {'K': 'inner with spaces'})


# ----------- ai_handler lines 292-294 (general exception in submit_tool_outputs) -

class TestAIHandlerSubmitToolOutputsException(unittest.TestCase):
    def test_non_string_output_triggers_general_exception(self):
        """json.loads on a bytes object raises TypeError (not JSONDecodeError),
        which falls into the general 'except Exception' branch."""
        from modules.ai_handler import AIHandler
        with patch('modules.ai_handler.openai.OpenAI'):
            logger = Mock(); logger.logger = Mock()
            ai = AIHandler(api_key='k', model='m', base_url='b', logger_instance=logger)
            # Force the str slice in the JSONDecodeError branch to fail by giving
            # an output that isn't a string at all — e.g. an int.
            ai.submit_tool_outputs([{'tool_call_id': 'c', 'output': 12345}])
            logger.logger.error.assert_called()


# ----------- token_estimate import error path (lines 9-12) ----------------

class TestTokenEstimateImportError(unittest.TestCase):
    def test_import_error_handling(self):
        """If tiktoken can't be imported, token_estimate exits at top.
        We exercise the code by injecting an import failure via runpy."""
        import runpy
        import sys as _sys
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        # Save tiktoken if loaded
        saved = _sys.modules.pop('tiktoken', None)
        # Stub import failure
        _sys.modules['tiktoken'] = None  # cause ImportError
        try:
            with self.assertRaises(SystemExit) as cm:
                runpy.run_path(os.path.join(project_root, 'token_estimate.py'),
                               run_name='__main__')
            self.assertEqual(cm.exception.code, 1)
        finally:
            if saved is not None:
                _sys.modules['tiktoken'] = saved
            else:
                _sys.modules.pop('tiktoken', None)


if __name__ == '__main__':
    unittest.main()
