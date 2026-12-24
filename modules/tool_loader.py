import importlib.util
import os
import sys
from typing import Dict, Any, List, Optional, Callable

class ToolLoader:
    def __init__(self, tools_dir="tools"):
        self.tools_dir = tools_dir
        self.tool_registry = {}  # name -> {"schema": dict, "execute": function}
    
    def load_all_tools(self):
        """Scan tools directory and load all tool modules."""
        if not os.path.exists(self.tools_dir):
            raise FileNotFoundError(f"Tools directory '{self.tools_dir}' does not exist")
        for filename in os.listdir(self.tools_dir):
            if filename.endswith(".py") and not filename.startswith("_"):
                tool_name = filename[:-3]
                module_path = os.path.join(self.tools_dir, filename)
                
                spec = importlib.util.spec_from_file_location(tool_name, module_path)
                module = importlib.util.module_from_spec(spec)
                sys.modules[tool_name] = module
                spec.loader.exec_module(module)
                
                if hasattr(module, "TOOL_SCHEMA") and hasattr(module, "execute"):
                    self.tool_registry[tool_name] = {
                        "schema": module.TOOL_SCHEMA,
                        "execute": module.execute
                    }
                else:
                    raise ImportError(f"Tool module {filename} missing TOOL_SCHEMA or execute")
    
    def get_tool_schemas(self, enabled_names: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Return list of tool schemas for enabled tools."""
        if enabled_names is None:
            return [tool["schema"] for tool in self.tool_registry.values()]
        schemas = []
        for name in enabled_names:
            if name in self.tool_registry:
                schemas.append(self.tool_registry[name]["schema"])
            else:
                # maybe log warning
                pass
        return schemas
    
    def execute_tool(self, name: str, args: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a tool by name."""
        if name not in self.tool_registry:
            raise ValueError(f"Tool not found: {name}")
        return self.tool_registry[name]["execute"](args, context)
    def get_tool(self, name: str) -> Optional[Callable]:
        """Return the execute function for a tool by name, or None if not found."""
        if name in self.tool_registry:
            return self.tool_registry[name]["execute"]
        return None

    def list_tools(self) -> List[str]:
        """Return list of loaded tool names."""
        return list(self.tool_registry.keys())