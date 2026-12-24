from typing import Dict, Any

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "plan",
        "description": "Record the current plan. The plan is captured in the conversation transcript only; it is not persisted across sessions. Call this after thorough planning or when the plan updates significantly.",
        "parameters": {
            "type": "object",
            "properties": {
                "plan": {"type": "string", "description": "The complete current detailed plan as a string, with numbered steps and [COMPLETED] prefix for completed steps."}
            },
            "required": ["plan"]
        }
    }
}

def execute(args: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    """Record the plan in the conversation transcript; no DB persistence."""
    plan_content = args.get('plan', '')
    logger = context.get('logger')
    if logger:
        logger.info(f"Plan tool called with plan length {len(plan_content)} chars (not persisted)")
    return {'status': 'success', 'message': f"Plan recorded ({len(plan_content)} chars; not persisted)"}
