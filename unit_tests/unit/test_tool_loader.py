import unittest
import tempfile
import os
import sys
import shutil
from unittest.mock import Mock, patch, MagicMock
from modules.tool_loader import ToolLoader


class TestToolLoader(unittest.TestCase):
    def setUp(self):
        # Create a temporary tools directory
        self.temp_dir = tempfile.mkdtemp()
        self.tools_dir = os.path.join(self.temp_dir, 'tools')
        os.makedirs(self.tools_dir, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def _create_tool_file(self, name, schema_str, execute_body):
        """Create a tool Python file in the tools directory."""
        file_path = os.path.join(self.tools_dir, f'{name}.py')
        content = f'''TOOL_SCHEMA = {schema_str}

def execute(args, context):
    {execute_body}
'''
        with open(file_path, 'w') as f:
            f.write(content)
        return file_path

    def test_load_all_tools_success(self):
        # Create a valid tool file
        schema = {"type": "function", "function": {"name": "test_tool", "description": "test", "parameters": {}}}
        self._create_tool_file('test_tool', str(schema), 'return {"status": "success", "result": args}')
        loader = ToolLoader(tools_dir=self.tools_dir)
        loader.load_all_tools()
        self.assertIn('test_tool', loader.tool_registry)
        self.assertEqual(loader.list_tools(), ['test_tool'])

    def test_load_all_tools_missing_schema(self):
        # Create a tool file missing TOOL_SCHEMA
        file_path = os.path.join(self.tools_dir, 'bad_tool.py')
        with open(file_path, 'w') as f:
            f.write('def execute(args, context): return {}')
        loader = ToolLoader(tools_dir=self.tools_dir)
        with self.assertRaises(ImportError):
            loader.load_all_tools()

    def test_load_all_tools_missing_execute(self):
        # Create a tool file missing execute function
        file_path = os.path.join(self.tools_dir, 'bad_tool.py')
        with open(file_path, 'w') as f:
            f.write('TOOL_SCHEMA = {}')
        loader = ToolLoader(tools_dir=self.tools_dir)
        with self.assertRaises(ImportError):
            loader.load_all_tools()

    def test_load_all_tools_no_directory(self):
        # Non-existent tools directory
        loader = ToolLoader(tools_dir='/nonexistent')
        with self.assertRaises(FileNotFoundError):
            loader.load_all_tools()

    def test_get_tool_schemas_all(self):
        schema1 = {"type": "function", "function": {"name": "tool1", "description": "desc"}}
        schema2 = {"type": "function", "function": {"name": "tool2", "description": "desc"}}
        self._create_tool_file('tool1', str(schema1), 'pass')
        self._create_tool_file('tool2', str(schema2), 'pass')
        loader = ToolLoader(tools_dir=self.tools_dir)
        loader.load_all_tools()
        schemas = loader.get_tool_schemas()
        self.assertEqual(len(schemas), 2)
        names = [s['function']['name'] for s in schemas]
        self.assertIn('tool1', names)
        self.assertIn('tool2', names)

    def test_get_tool_schemas_enabled(self):
        schema1 = {"type": "function", "function": {"name": "tool1", "description": "desc"}}
        schema2 = {"type": "function", "function": {"name": "tool2", "description": "desc"}}
        self._create_tool_file('tool1', str(schema1), 'pass')
        self._create_tool_file('tool2', str(schema2), 'pass')
        loader = ToolLoader(tools_dir=self.tools_dir)
        loader.load_all_tools()
        schemas = loader.get_tool_schemas(['tool1'])
        self.assertEqual(len(schemas), 1)
        self.assertEqual(schemas[0]['function']['name'], 'tool1')

    def test_get_tool_schemas_enabled_missing(self):
        # Enabled tool name not in registry should be ignored
        schema1 = {"type": "function", "function": {"name": "tool1", "description": "desc"}}
        self._create_tool_file('tool1', str(schema1), 'pass')
        loader = ToolLoader(tools_dir=self.tools_dir)
        loader.load_all_tools()
        schemas = loader.get_tool_schemas(['tool1', 'missing'])
        self.assertEqual(len(schemas), 1)
        self.assertEqual(schemas[0]['function']['name'], 'tool1')

    def test_execute_tool_success(self):
        schema = {"type": "function", "function": {"name": "echo", "description": "echo"}}
        self._create_tool_file('echo', str(schema), 'return {"status": "success", "echo": args["message"]}')
        loader = ToolLoader(tools_dir=self.tools_dir)
        loader.load_all_tools()
        result = loader.execute_tool('echo', {'message': 'hello'}, {})
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['echo'], 'hello')

    def test_execute_tool_not_found(self):
        loader = ToolLoader(tools_dir=self.tools_dir)
        loader.load_all_tools()  # no tools loaded
        with self.assertRaises(ValueError):
            loader.execute_tool('nonexistent', {}, {})


if __name__ == '__main__':
    unittest.main()