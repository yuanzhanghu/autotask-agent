#!/usr/bin/env python3
"""
Agent configuration utility for autotask.
Configure system_prompt and enabled_tools fields for agents in the database.
If the agent member does not exist, a new agent member will be created.
"""

import argparse
import sys
import os
from typing import Optional

# Add current directory to sys.path to import modules
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules.state_manager import StateManager
    from modules.ai_handler import AIHandler
except ImportError as e:
    print(f"Error importing modules: {e}", file=sys.stderr)
    print("Make sure you are in the project root directory.", file=sys.stderr)
    sys.exit(1)


DEFAULT_DB_PATH = 'autotask.db'
DEFAULT_SYSTEM_PROMPT = AIHandler.DEFAULT_SYSTEM_MESSAGE
DEFAULT_ENABLED_TOOLS = ["shell", "write_file", "read_file", "plan"]


def list_agents(state_manager: StateManager) -> None:
    """Print all agents and their configuration."""
    agents_config = state_manager.get_config("agents") or {}
    if not agents_config:
        print("No agents found.")
        return
    for agent_name, config in agents_config.items():
        print('\n' + "="*80)
        print(f"Agent: {agent_name}")
        system_prompt = config.get("system_prompt", "(default)")
        enabled_tools = config.get("enabled_tools", [])
        enabled_skills = config.get("enabled_skills", [])
        enabled_memory_types = config.get("enabled_memory_types", [])
        print(f"  system_prompt: {system_prompt}")
        print(f"  enabled_tools: {enabled_tools}")
        print(f"  enabled_skills: {enabled_skills or '(all)'}")
        print(f"  enabled_memory_types: {enabled_memory_types or '(all)'}")


def configure_agent(
    state_manager: StateManager,
    agent_name: str,
    system_prompt: Optional[str] = None,
    enabled_tools: Optional[list] = None,
    enabled_skills: Optional[list] = None,
    enabled_memory_types: Optional[list] = None,
) -> bool:
    """
    Update agent configuration. If agent does not exist, create new one.
    Returns True if successful.
    """
    agents_config = state_manager.get_config("agents") or {}
    agent_exists = agent_name in agents_config
    if not agent_exists:
        # Create new agent with defaults, then override with provided values
        agents_config[agent_name] = {
            "system_prompt": DEFAULT_SYSTEM_PROMPT,
            "enabled_tools": DEFAULT_ENABLED_TOOLS.copy(),
        }

    # Update fields if provided
    if system_prompt is not None:
        agents_config[agent_name]["system_prompt"] = system_prompt
    if enabled_tools is not None:
        agents_config[agent_name]["enabled_tools"] = enabled_tools
    if enabled_skills is not None:
        agents_config[agent_name]["enabled_skills"] = enabled_skills
    if enabled_memory_types is not None:
        agents_config[agent_name]["enabled_memory_types"] = enabled_memory_types

    # Save back
    state_manager.upsert_config("agents", agents_config)
    print(f"Agent '{agent_name}' {'created' if not agent_exists else 'updated'} successfully.")
    return True

def delete_agent(state_manager: StateManager, agent_name: str) -> bool:
    """
    Delete agent configuration.
    Returns True if successful.
    """
    agents_config = state_manager.get_config("agents") or {}
    if agent_name not in agents_config:
        print(f"Agent '{agent_name}' not found.", file=sys.stderr)
        return False
    del agents_config[agent_name]
    state_manager.upsert_config("agents", agents_config)
    print(f"Agent '{agent_name}' deleted successfully.")
    return True

def parse_comma_list(s: str) -> list:
    """Parse comma-separated string into list of strings, stripping whitespace."""
    if not s:
        return []
    return [item.strip() for item in s.split(",") if item.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Configure agent system_prompt and enabled_tools in autotask.db",
        epilog="If agent does not exist, a new agent will be created with defaults."
    )
    parser.add_argument("--agent", required=False, help="Agent name (required unless --list-agents)")
    parser.add_argument("--system-prompt", help="System prompt text")
    parser.add_argument("--system-prompt-from-file", help="Path to file containing system prompt text")
    parser.add_argument("--enabled-tools", help="Comma-separated list of tool names (e.g., 'shell,write_file,read_file')")
    parser.add_argument("--enabled-skills", help="Comma-separated list of skill names to surface in the index (empty list = all)")
    parser.add_argument("--enabled-memory-types", help="Comma-separated list of memory types to surface (user,feedback,project,reference; empty = all)")
    parser.add_argument("--delete", action="store_true",
                        help="Delete the specified agent (requires --agent)")
    parser.add_argument("--list-agents", action="store_true",
                        help="List all agents and exit")
    parser.add_argument("--db-path", default=DEFAULT_DB_PATH,
                        help=f"Path to autotask.db (default: {DEFAULT_DB_PATH})")
    args = parser.parse_args()

    if args.list_agents:
        state_manager = StateManager(args.db_path)
        state_manager.init_db()
        list_agents(state_manager)
        return
    
    if not args.agent:
        parser.error("The following arguments are required unless --list-agents: --agent")
    
    # Parse comma-separated list flags if provided
    enabled_tools_list = None
    if args.enabled_tools is not None:
        enabled_tools_list = parse_comma_list(args.enabled_tools)
    enabled_skills_list = None
    if args.enabled_skills is not None:
        enabled_skills_list = parse_comma_list(args.enabled_skills)
    enabled_memory_types_list = None
    if args.enabled_memory_types is not None:
        enabled_memory_types_list = parse_comma_list(args.enabled_memory_types)
    # Handle system prompt from file
    system_prompt_val = args.system_prompt
    if args.system_prompt_from_file:
        if system_prompt_val is not None:
            parser.error("Cannot specify both --system-prompt and --system-prompt-from-file")
        try:
            with open(args.system_prompt_from_file, 'r', encoding='utf-8') as f:
                system_prompt_val = f.read()
        except Exception as e:
            print(f"Error reading system prompt file: {e}", file=sys.stderr)
            sys.exit(1)

    state_manager = StateManager(args.db_path)
    state_manager.init_db()
    
    if args.delete:
        success = delete_agent(state_manager, args.agent)
    else:
        success = configure_agent(
            state_manager,
            args.agent,
            system_prompt=system_prompt_val,
            enabled_tools=enabled_tools_list,
            enabled_skills=enabled_skills_list,
            enabled_memory_types=enabled_memory_types_list,
        )
    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()