#!/usr/bin/env python3

import os
import sys
from modules.task_orchestrator import TaskOrchestrator
from modules.logger import OrchestratorLogger

class SubAgent:
    """Thin sub-agent: Runs fresh independent task execution."""

    def __init__(self):
        api_key = os.getenv('AI_API_KEY')
        if not api_key:
            print('ERROR: AI_API_KEY environment variable required.', file=sys.stderr)
            sys.exit(1)
        model_name = os.getenv('AI_MODEL_NAME')
        if not model_name:
            print('ERROR: AI_MODEL_NAME environment variable required.', file=sys.stderr)
            sys.exit(1)
        # Create logger instance for sub-agent
        self.logger = OrchestratorLogger(name='sub_agent')
        self.orchestrator = TaskOrchestrator(
            api_key, model_name, os.getenv('AI_BASE_URL', 'https://openrouter.ai/api/v1'), logger_instance=self.logger
        )

    def __del__(self):
        """Destructor: Cleanup orchestrator automatically on object destruction."""
        if hasattr(self, 'orchestrator'):
            try:
                self.orchestrator._cleanup()
                self.logger.info('\ud83e\uddf9 SubAgent cleanup completed automatically.')
            except Exception as e:
                self.logger.warning(f'\u26a0\ufe0f  Cleanup failed in __del__: {e}')

    def run_task(self, task_prompt: str) -> str:
        """Execute task prompt on fresh orchestrator, return last assistant text."""
        self.logger.info('\ud83d\udd0d Running TASK via sub-agent...')
        try:
            self.orchestrator.run_task(task_prompt)
            return self.orchestrator.ai_handler.get_last_assistant_text()
        except KeyboardInterrupt:
            self.logger.info('\u23f9\ufe0f  Task interrupted. Cleaning up...')
            self.orchestrator._cleanup()
            sys.exit(1)