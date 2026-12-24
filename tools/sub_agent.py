from typing import Dict, Any
from modules.task_orchestrator import TaskOrchestrator
from modules.logger import OrchestratorLogger
import os
from datetime import datetime


TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "sub_agent",
        "description": "Delegate a task to a sub-agent. The sub-agent will execute the task independently and return its final response. Useful for breaking down complex tasks or running specialized agents.",
        "parameters": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "The task description to delegate to the sub-agent"
                },
                "agent_name": {
                    "type": "string",
                    "description": "Name identifier for the sub-agent(to retrieve the agent from db"
                },
                "workdir": {
                    "type": "string",
                    "description": "Working directory for the sub-agent"
                }
            },
            "required": ["task", "agent_name", "workdir"]
        }
    }
}


def execute(args: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    """Execute a sub-agent call.
    
    Args:
        args: dict with 'task', 'agent_name', 'workdir'
        context: dict containing:
            - logger: logging interface (OrchestratorLogger instance)
            - workdir: current working directory
            - state_manager: database access (optional)
            - tool_executor: reference for advanced operations
    
    Returns:
        dict with status, output (last assistant message), and metadata
    """
    logger = context.get('logger')
    
    # Extract required parameters
    task = args.get('task')
    agent_name = args.get('agent_name')
    workdir = args.get('workdir')
    
    # Validate required parameters
    if not task:
        return {'status': 'error', 'message': "'task' parameter is required"}
    if not agent_name:
        return {'status': 'error', 'message': "'agent_name' parameter is required"}
    if not workdir:
        return {'status': 'error', 'message': "'workdir' parameter is required"}
    
    # Validate workdir exists
    if not os.path.exists(workdir):
        if logger:
            logger.warning(f"Workdir {workdir} does not exist")
        return {'status': 'error', 'message': f"Workdir '{workdir}' does not exist"}
    
    # Get API configuration from environment variables (same as autotask_new.py)
    api_key = os.getenv('AI_API_KEY')
    model = os.getenv('AI_MODEL_NAME')
    base_url = os.getenv('AI_BASE_URL', 'https://openrouter.ai/api/v1')
    provider = os.getenv('AI_PROVIDER')  # Optional provider preference for OpenRouter
    if provider:
        provider = provider.split(',')
    
    # Get db_path from environment variable, default to ./autotask.db (cwd)
    db_path = os.getenv('AUTOTASK_DB_PATH', 'autotask.db')
    
    # Validate required environment variables
    if not api_key:
        error_msg = "AI_API_KEY environment variable is required"
        if logger:
            logger.error(error_msg)
        return {'status': 'error', 'message': error_msg}
    if not model:
        error_msg = "AI_MODEL_NAME environment variable is required"
        if logger:
            logger.error(error_msg)
        return {'status': 'error', 'message': error_msg}
    
    if logger:
        logger.info(f"Starting sub-agent '{agent_name}' with task: {task[:100]}{'...' if len(task) > 100 else ''}")
    orchestrator = None
    sub_agent_logger = None
    try:
        # Generate a unique log file name for the sub-agent
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        log_file = os.path.join(workdir, f'sub_{agent_name}_{timestamp}.log')

        # Create a logger for the sub-agent (child of parent logger if available)
        if logger and isinstance(logger, OrchestratorLogger):
            # Create a sub-agent logger with a unique name and log file
            # Sub-agent logs go to file only (no console output by default)
            sub_agent_logger = OrchestratorLogger(name=f"sub_{agent_name}_{timestamp}_{id(logger)}", log_file=log_file, console_output=False)
        else:
            sub_agent_logger = OrchestratorLogger(name=f"sub_{agent_name}_{timestamp}", log_file=log_file, console_output=False)

        if logger:
            logger.info(f"Sub-agent '{agent_name}' logs will be written to: {log_file}")


        # Initialize orchestrator for sub-agent
        orchestrator = TaskOrchestrator(
            api_key=api_key,
            model=model,
            base_url=base_url,
            db_path=db_path,  # Use shared db path
            provider=provider,
            workdir=workdir,
            agent=agent_name,
            logger_instance=sub_agent_logger
        )

        # Run the task. run_task already calls _cleanup() on its happy path,
        # so we must not call it again here.
        orchestrator.run_task(task)

        # Get the last assistant message from the orchestrator's ai_handler
        last_assistant_text = orchestrator.ai_handler.get_last_assistant_text()
        last_assistant_text = f"Log file written to: {log_file}\n" + last_assistant_text

        if logger:
            logger.info(f"Sub-agent '{agent_name}' completed. Response length: {len(last_assistant_text)} chars")

        return {
            'status': 'success',
            'output': last_assistant_text,
            'agent_name': agent_name,
            'task': task,
            'response_length': len(last_assistant_text)
        }

    except SystemExit as e:
        error_msg = f"Sub-agent stopped due to context limit or exit: {e}"
        if logger:
            logger.error(error_msg)
        if orchestrator is not None:
            orchestrator._cleanup(success=False)
        return {'status': 'error', 'message': error_msg}
    except KeyboardInterrupt:
        error_msg = "Sub-agent interrupted by user"
        if logger:
            logger.error(error_msg)
        if orchestrator is not None:
            orchestrator._cleanup(success=False)
        return {'status': 'error', 'message': error_msg}
    except Exception as e:
        error_msg = f"Sub-agent execution failed: {str(e)}"
        if logger:
            logger.error(error_msg)
        if orchestrator is not None:
            orchestrator._cleanup(success=False)
        return {'status': 'error', 'message': error_msg}