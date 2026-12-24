#!/usr/bin/env python3
"""Standalone shell helper with AI-assisted command execution."""

import argparse
import os
import sys
from shell_helper_core import ShellHelperCore


def main():
    parser = argparse.ArgumentParser(description='AI-assisted shell helper')
    parser.add_argument('--workdir', default='.', help='Working directory')
    parser.add_argument('--shell', default='/bin/bash', help='Shell path')
    parser.add_argument('--config-db', default='./autotask.db', help='Config database')
    parser.add_argument('--log-file', default='shell_helper.log', help='Log file')
    args = parser.parse_args()
    
    # Get API credentials from environment
    api_key = os.environ.get('AI_API_KEY')
    model = os.environ.get('AI_MODEL_NAME', 'default-model')
    base_url = os.environ.get('AI_BASE_URL', 'https://openrouter.ai/api/v1')
    provider = os.environ.get('AI_PROVIDER')
    
    if not api_key:
        print("Error: AI_API_KEY environment variable required", file=sys.stderr)
        sys.exit(1)
    
    helper = ShellHelperCore(
        api_key=api_key,
        model=model,
        base_url=base_url,
        provider=provider,
        workdir=args.workdir,
        shell_path=args.shell,
        config_db=args.config_db,
        log_file=args.log_file
    )
    
    try:
        helper.start()
    except KeyboardInterrupt:
        print("\nInterrupted. Cleaning up...")
    finally:
        helper.cleanup()


if __name__ == '__main__':
    main()