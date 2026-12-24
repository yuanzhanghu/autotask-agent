import unittest
from tools import web_search
from unittest.mock import Mock, patch, MagicMock
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tools.web_search import ddg_search, ddg_fetch, execute, TOOL_SCHEMA
from bs4 import BeautifulSoup


class TestWebSearchSchema(unittest.TestCase):
    def test_tool_schema_structure(self):
        """Test that TOOL_SCHEMA has correct structure."""
        self.assertIn('type', TOOL_SCHEMA)
        self.assertEqual(TOOL_SCHEMA['type'], 'function')
        self.assertIn('function', TOOL_SCHEMA)
        self.assertIn('name', TOOL_SCHEMA['function'])
        self.assertEqual(TOOL_SCHEMA['function']['name'], 'web_search')
        self.assertIn('description', TOOL_SCHEMA['function'])
        self.assertIn('parameters', TOOL_SCHEMA['function'])
        self.assertIn('properties', TOOL_SCHEMA['function']['parameters'])
        self.assertIn('required', TOOL_SCHEMA['function']['parameters'])
        self.assertEqual(TOOL_SCHEMA['function']['parameters']['required'], ['mode'])

    def test_tool_schema_parameters(self):
        """Test that TOOL_SCHEMA has all required parameters."""
        props = TOOL_SCHEMA['function']['parameters']['properties']
        self.assertIn('mode', props)
        self.assertIn('query', props)
        self.assertIn('url', props)
        self.assertIn('max_results', props)
        self.assertEqual(props['mode']['enum'], ['search', 'fetch'])


class TestDdgSearch(unittest.TestCase):
    @patch('tools.web_search.DDGS')
    def test_ddg_search_success(self, mock_ddgs_class):
        """Test successful DDG search."""
        mock_ddgs = Mock()
        mock_ddgs.__enter__ = Mock(return_value=mock_ddgs)
        mock_ddgs.__exit__ = Mock(return_value=False)
        mock_ddgs.text.return_value = [
            {'title': 'Result 1', 'href': 'http://example.com/1', 'body': 'Snippet 1'},
            {'title': 'Result 2', 'href': 'http://example.com/2', 'body': 'Snippet 2'}
        ]
        mock_ddgs_class.return_value = mock_ddgs
        
        result = ddg_search('test query', max_results=2)
        
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['results_count'], 2)
        self.assertIn('Result 1', result['output'])
        self.assertIn('http://example.com/1', result['output'])
        mock_ddgs.text.assert_called_once_with('test query', max_results=2, backend=web_search.BACKENDS)

    @patch('tools.web_search.DDGS')
    def test_ddg_search_empty_results(self, mock_ddgs_class):
        """Test DDG search with no results."""
        mock_ddgs = Mock()
        mock_ddgs.__enter__ = Mock(return_value=mock_ddgs)
        mock_ddgs.__exit__ = Mock(return_value=False)
        mock_ddgs.text.return_value = []
        mock_ddgs_class.return_value = mock_ddgs
        
        result = ddg_search('unlikely query xyz123')
        
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['results_count'], 0)
        self.assertEqual(result['output'], '')

    @patch('tools.web_search.DDGS')
    def test_ddg_search_exception(self, mock_ddgs_class):
        """Test DDG search with exception."""
        mock_ddgs = Mock()
        mock_ddgs.__enter__ = Mock(return_value=mock_ddgs)
        mock_ddgs.__exit__ = Mock(return_value=False)
        mock_ddgs.text.side_effect = Exception('Network error')
        mock_ddgs_class.return_value = mock_ddgs
        
        result = ddg_search('test query')
        
        self.assertEqual(result['status'], 'error')
        self.assertIn('Network error', result['message'])
        self.assertEqual(result['returncode'], 1)


class TestDdgFetch(unittest.TestCase):
    @patch('tools.web_search.httpx.get')
    def test_ddg_fetch_success(self, mock_httpx_get):
        """Test successful URL fetch."""
        mock_response = Mock()
        mock_response.text = '<html><body><p>Hello World</p></body></html>'
        mock_response.raise_for_status = Mock()
        mock_httpx_get.return_value = mock_response
        
        # Use real BeautifulSoup but mock get_text
        soup = BeautifulSoup('<html><body><p>Hello World</p></body></html>', 'html.parser')
        soup.get_text = Mock(return_value='Hello World')
        
        with patch('tools.web_search.BeautifulSoup', return_value=soup):
            result = ddg_fetch('http://example.com')
        
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['url'], 'http://example.com')
        mock_httpx_get.assert_called_once_with('http://example.com', timeout=30.0, follow_redirects=True, verify=False)

    @patch('tools.web_search.httpx.get')
    def test_ddg_fetch_http_error(self, mock_httpx_get):
        """Test URL fetch with HTTP error."""
        mock_response = Mock()
        mock_response.raise_for_status.side_effect = Exception('HTTP 404')
        mock_httpx_get.return_value = mock_response
        
        result = ddg_fetch('http://example.com/404')
        
        self.assertEqual(result['status'], 'error')
        self.assertIn('HTTP 404', result['message'])

    @patch('tools.web_search.httpx.get')
    def test_ddg_fetch_timeout(self, mock_httpx_get):
        """Test URL fetch with timeout."""
        mock_httpx_get.side_effect = Exception('Timeout')
        
        result = ddg_fetch('http://slow-site.com')
        
        self.assertEqual(result['status'], 'error')
        self.assertIn('Timeout', result['message'])

    @patch('tools.web_search.httpx.get')
    def test_ddg_fetch_content_truncation(self, mock_httpx_get):
        """Test that long content is truncated."""
        mock_response = Mock()
        long_text = 'A' * 10000  # 10000 chars
        mock_response.text = f'<html><body>{long_text}</body></html>'
        mock_response.raise_for_status = Mock()
        mock_httpx_get.return_value = mock_response
        
        # Use real BeautifulSoup but mock get_text to return long content
        soup = BeautifulSoup('<html><body>test</body></html>', 'html.parser')
        truncated_text = 'B' * 9000
        soup.get_text = Mock(return_value=truncated_text)
        
        with patch('tools.web_search.BeautifulSoup', return_value=soup):
            result = ddg_fetch('http://example.com')
        
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['content_length'], 8003)  # 8000 + '...'
        self.assertTrue(result['output'].endswith('...'))


class TestExecuteFunction(unittest.TestCase):
    def setUp(self):
        self.mock_context = {
            'logger': Mock(),
            'workdir': '.',
            'tool_executor': None
        }

    @patch('tools.web_search.ddg_search')
    def test_execute_search_mode(self, mock_search):
        """Test execute with search mode."""
        args = {'mode': 'search', 'query': 'test query', 'max_results': 5}
        mock_search.return_value = {'status': 'success', 'output': 'results'}
        result = execute(args, self.mock_context)
        
        mock_search.assert_called_once_with('test query', 5)
        self.assertEqual(result['status'], 'success')

    @patch('tools.web_search.ddg_fetch')
    def test_execute_fetch_mode(self, mock_fetch):
        """Test execute with fetch mode."""
        args = {'mode': 'fetch', 'url': 'http://example.com'}
        mock_fetch.return_value = {'status': 'success', 'output': 'content'}
        result = execute(args, self.mock_context)
        
        mock_fetch.assert_called_once_with('http://example.com')
        self.assertEqual(result['status'], 'success')

    def test_execute_invalid_mode(self):
        """Test execute with invalid mode."""
        args = {'mode': 'invalid'}
        result = execute(args, self.mock_context)
        
        self.assertEqual(result['status'], 'error')
        self.assertIn('Invalid mode', result['message'])

    def test_execute_search_missing_query(self):
        """Test execute with search mode but missing query."""
        args = {'mode': 'search'}
        result = execute(args, self.mock_context)
        
        self.assertEqual(result['status'], 'error')
        self.assertIn("'query' parameter is required", result['message'])

    def test_execute_fetch_missing_url(self):
        """Test execute with fetch mode but missing url."""
        args = {'mode': 'fetch'}
        result = execute(args, self.mock_context)
        
        self.assertEqual(result['status'], 'error')
        self.assertIn("'url' parameter is required", result['message'])

    def test_execute_invalid_url_scheme(self):
        """Test execute with fetch mode but invalid URL."""
        args = {'mode': 'fetch', 'url': 'ftp://example.com'}
        result = execute(args, self.mock_context)
        
        self.assertEqual(result['status'], 'error')
        self.assertIn('http:// or https://', result['message'])

    def test_execute_max_results_validation(self):
        """Test execute with invalid max_results."""
        args = {'mode': 'search', 'query': 'test', 'max_results': 100}
        result = execute(args, self.mock_context)
        
        self.assertEqual(result['status'], 'error')
        self.assertIn('must be between 1 and 50', result['message'])

    def test_execute_max_results_zero(self):
        """Test execute with zero max_results."""
        args = {'mode': 'search', 'query': 'test', 'max_results': 0}
        result = execute(args, self.mock_context)
        
        self.assertEqual(result['status'], 'error')
        self.assertIn('must be between 1 and 50', result['message'])

    def test_execute_logging(self):
        """Test that execute logs appropriately."""
        with patch('tools.web_search.ddg_search') as mock_search:
            mock_search.return_value = {'status': 'success', 'output': 'results'}
            args = {'mode': 'search', 'query': 'test query'}
            result = execute(args, self.mock_context)
            
            self.mock_context['logger'].info.assert_called()


if __name__ == '__main__':
    unittest.main()
