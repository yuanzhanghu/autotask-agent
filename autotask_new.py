import argparse
import os
from modules.task_orchestrator import TaskOrchestrator
from modules.logger import OrchestratorLogger
import sys
import getpass

# Argument parsing
def parse_args():
    parser = argparse.ArgumentParser(description='Autotask - Modular OpenRouter Task Execution')
    parser.add_argument('--log-file', help='Optional log file')
    parser.add_argument('--workdir', help='Working directory (default: current directory)', default='.')
    parser.add_argument('--agent', help='Agent name from config (default: task_decomposer)', default='task_decomposer')
    parser.add_argument('--db', help='Database file path (default: ./autotask.db)', default='autotask.db')
    parser.add_argument('--sudo', action='store_true', help='Enable sudo command support: ask for password upfront and confirm all sudo commands before execution')
    parser.add_argument('--thinking', action=argparse.BooleanOptionalAction, default=True, help='Enable extended thinking mode for the AI model (default: enabled; use --no-thinking to disable)')

    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--task', help='Task description')
    group.add_argument('--interactive', action='store_true', help='Enter interactive mode (default: false)')
    return parser.parse_args()

def main():
    args = parse_args()
    if not args.log_file:
        args.log_file = 'logs.txt'
    api_key = os.getenv('AI_API_KEY')
    if not api_key:
        # Create a temporary logger for error messages
        temp_logger = OrchestratorLogger(name='autotask')
        temp_logger.error('Error: AI_API_KEY environment variable required')
        sys.exit(1)
    model = os.getenv('AI_MODEL_NAME')
    if not model:
        temp_logger = OrchestratorLogger(name='autotask')
        temp_logger.error('Error: AI_MODEL_NAME environment variable required')
        sys.exit(1)
    base_url = os.getenv('AI_BASE_URL', 'https://openrouter.ai/api/v1')
    provider = os.getenv('AI_PROVIDER')  # Optional provider preference for OpenRouter
    if provider:
        provider = provider.split(',')
    # Handle sudo password prompt
    sudo_password = None
    if args.sudo:
        sudo_password = getpass.getpass(prompt='Enter sudo password: ')
    # Create logger instance with file logging
    logger = OrchestratorLogger(name='autotask', log_file=args.log_file)
    logger.info(f"Model: {model}, Base URL: {base_url}")
    # Resolve workdir to absolute path
    workdir = os.path.abspath(args.workdir)
    if not os.path.exists(workdir):
        logger.error(f"Workdir {workdir} does not exist")
        sys.exit(1)
    # Initialize orchestrator
    db_path = os.path.expanduser(args.db)
    logger.info(f"Starting with workdir: {workdir}, db: {db_path}, sudo_enabled: {args.sudo}, thinking_enabled: {args.thinking}")
    orchestrator = TaskOrchestrator(api_key, model, base_url, db_path=db_path, provider=provider, workdir=workdir, agent=args.agent, logger_instance=logger, sudo_enabled=args.sudo, sudo_password=sudo_password, thinking_enabled=args.thinking)
    try:
        if args.interactive:
            orchestrator.enter_interactive()
        elif args.task:
            orchestrator.run_task(args.task)
    except KeyboardInterrupt:
        if args.interactive:
            logger.info('Program interrupted by Ctrl+C. Entering interactive mode.')
            orchestrator.enter_interactive()
        elif args.task:
            logger.info('Program interrupted by Ctrl+C.')
            orchestrator._cleanup()
            sys.exit(1)
    except Exception as e:
        logger.error(f'Error: {e}')
        try:
            orchestrator._cleanup()
        except:
            pass
        sys.exit(1)


if __name__ == '__main__':
    main()