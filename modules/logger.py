import logging
import traceback
from typing import Optional

class OrchestratorLogger:
    """Logger instance bound to a specific orchestrator."""
    
    def __init__(self, name: str = 'autotask', log_file: Optional[str] = None, file_level: str = 'DEBUG', console_output: bool = True, quiet_console: bool = False):
        """
        Initialize a logger instance for an orchestrator.
        
        Args:
            name: Logger name (default: 'autotask')
            log_file: Optional log file path
            file_level: Logging level for file handler (default: 'DEBUG')
            console_output: Whether to output logs to console (default: True)
            quiet_console: Show only warnings and errors on the console, without the log prefix
        """
        self.logger = logging.getLogger(f'autotask.{name}')
        self.logger.setLevel(logging.DEBUG)
        
        # Avoid adding duplicate handlers if logger already exists
        if not self.logger.hasHandlers():
            # Console handler (optional)
            if console_output:
                console_handler = logging.StreamHandler()
                console_handler.setLevel(logging.INFO)
                formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
                if quiet_console:
                    console_handler.setLevel(logging.WARNING)
                    # \r overwrites the interactive "Thinking..." indicator
                    formatter = logging.Formatter('\r%(levelname)s: %(message)s')
                console_handler.setFormatter(formatter)
                self.logger.addHandler(console_handler)
            
            # File handler (optional)
            if log_file:
                self.setup_file_logging(log_file, file_level)
    
    def setup_file_logging(self, log_file: str, file_level_str: str = 'DEBUG'):
        """Set up file logging at the specified level."""
        file_level = getattr(logging, file_level_str.upper())
        file_handler = logging.FileHandler(log_file)
        file_handler.setLevel(file_level)
        file_handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
        self.logger.addHandler(file_handler)
        self.logger.info(f'File logging enabled at {log_file} (level: {file_level_str})')
    
    def info(self, msg: str):
        self.logger.info(msg)
    
    def debug(self, msg: str):
        self.logger.debug(msg)
    
    def warning(self, msg: str):
        self.logger.warning(msg)
    
    def error(self, msg: str):
        self.logger.error(msg)
    
    def hasHandlers(self):
        return self.logger.hasHandlers()
    
    def addHandler(self, handler):
        self.logger.addHandler(handler)




def log_task_start(description: str, logger_instance: OrchestratorLogger):
    """Log task start. Requires logger_instance."""
    logger_instance.logger.info(f'Starting autotask session: {description}')


def log_task_end(success: bool, logger_instance: OrchestratorLogger):
    """Log task end. Requires logger_instance."""
    logger_instance.logger.info(f'Autotask session ended with success: {success}')


def log_tool_execution(tool_type: str, result: dict, logger_instance: OrchestratorLogger):
    """Log tool execution. Requires logger_instance."""
    try:
        status = result.get('status', 'unknown')
        lines_part = ''
        if result.get('lines_written') is not None:
            lines_part = f", wrote {result.get('lines_written')} lines"
        elif result.get('lines_read') is not None:
            lines_part = f", read {result.get('lines_read')} lines"
        else:
            lines_part = f"{result}"
        # Do not log the generic line for shell commands
        if not tool_type.startswith("shell"):
            logger_instance.logger.info(f"Executed {tool_type}: status={status}{lines_part}")
        if tool_type.startswith('read_file'):
            logger_instance.logger.debug(f'Full {tool_type} result: {result}')
            return
        # For shell commands, show only last 3 lines of output and last 3 lines of error
        output = result.get('output', '')
        error = result.get('error', '')
        if output:
            output_lines = output.splitlines()
            last_output_lines = output_lines[-3:] if len(output_lines) > 3 else output_lines
            output_str = "\n".join(last_output_lines)
            logger_instance.logger.info(f'{tool_type} output (last 3 lines):\n{output_str}')
        if error:
            error_lines = error.splitlines()
            last_error_lines = error_lines[-3:] if len(error_lines) > 3 else error_lines
            error_str = "\n".join(last_error_lines)
            logger_instance.logger.info(f'{tool_type} error (last 3 lines):\n{error_str}')
        logger_instance.logger.debug(f'Full {tool_type} result: {result}')
    except Exception as e:
        logger_instance.logger.error(f'Error in log_tool_execution for {tool_type}: {e}')
        logger_instance.logger.error(f'Result type: {type(result)}, result: {repr(result)[:500]}')
        logger_instance.logger.error(f'Traceback:\n{traceback.format_exc()}')


if __name__ == '__main__':
    # Test with a temporary logger instance
    test_logger = OrchestratorLogger(name='test')
    log_task_start('Test', test_logger)
    log_tool_execution('test_tool', {'result': 'ok'}, test_logger)
    log_task_end(True, test_logger)