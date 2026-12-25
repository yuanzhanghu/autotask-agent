import pytest
import sys
import os
from unittest.mock import Mock, patch

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tools.web_search import execute, TOOL_SCHEMA, BACKENDS
from bs4 import BeautifulSoup


@pytest.fixture
def mock_context():
    """Create a mock context for tool execution."""
    return {
        'logger': Mock(),
        'workdir': '.',
        'tool_executor': None
    }


class TestWebSearchE2E:
    """End-to-end tests for web_search tool."""
    
    def test_tool_schema_valid(self):
        """Verify tool schema is valid and complete."""
        assert TOOL_SCHEMA['type'] == 'function'
        assert TOOL_SCHEMA['function']['name'] == 'web_search'
        assert 'mode' in TOOL_SCHEMA['function']['parameters']['properties']
        assert 'search' in TOOL_SCHEMA['function']['parameters']['properties']['mode']['enum']
        assert 'fetch' in TOOL_SCHEMA['function']['parameters']['properties']['mode']['enum']

    @patch('tools.web_search.DDGS')
    def test_search_mode_integration(self, mock_ddgs_class, mock_context):
        """Test search mode with mocked DDG client."""
        mock_ddgs = Mock()
        mock_ddgs.__enter__ = Mock(return_value=mock_ddgs)
        mock_ddgs.__exit__ = Mock(return_value=False)
        mock_ddgs.text.return_value = [
            {
                'title': 'Python Programming',
                'href': 'https://python.org',
                'body': 'Official Python website'
            },
            {
                'title': 'Python Tutorial',
                'href': 'https://w3schools.com/python',
                'body': 'Learn Python programming'
            }
        ]
        mock_ddgs_class.return_value = mock_ddgs
        
        args = {'mode': 'search', 'query': 'python programming', 'max_results': 2}
        result = execute(args, mock_context)
        
        assert result['status'] == 'success'
        assert result['results_count'] == 2
        assert 'Python Programming' in result['output']
        assert 'python.org' in result['output']
        mock_context['logger'].info.assert_called_once()

    @patch('tools.web_search.httpx.get')
    def test_fetch_mode_integration(self, mock_httpx_get, mock_context):
        """Test fetch mode with mocked HTTP response."""
        mock_response = Mock()
        mock_response.text = '<html><head><title>Test</title></head><body><p>Test content</p></body></html>'
        mock_response.raise_for_status = Mock()
        mock_httpx_get.return_value = mock_response
        
        soup = BeautifulSoup('<html><body>test</body></html>', 'html.parser')
        soup.get_text = Mock(return_value='Test content')
        
        with patch('tools.web_search.BeautifulSoup', return_value=soup):
            args = {'mode': 'fetch', 'url': 'https://example.com'}
            result = execute(args, mock_context)
        
        assert result['status'] == 'success'
        assert result['url'] == 'https://example.com'
        mock_context['logger'].info.assert_called_once()

    @patch('tools.web_search.DDGS')
    def test_search_with_default_max_results(self, mock_ddgs_class, mock_context):
        """Test search uses default max_results when not specified."""
        mock_ddgs = Mock()
        mock_ddgs.__enter__ = Mock(return_value=mock_ddgs)
        mock_ddgs.__exit__ = Mock(return_value=False)
        mock_ddgs.text.return_value = []
        mock_ddgs_class.return_value = mock_ddgs
        
        args = {'mode': 'search', 'query': 'test'}
        result = execute(args, mock_context)
        
        assert result['status'] == 'success'
        mock_ddgs.text.assert_called_once_with('test', max_results=10, backend=BACKENDS)

    @patch('tools.web_search.httpx.get')
    def test_fetch_with_cleanup(self, mock_httpx_get, mock_context):
        """Test that fetch properly cleans HTML content."""
        html_content = '''
        <html>
        <head><script>alert('test');</script></head>
        <body>
            <nav>Navigation</nav>
            <header>Header</header>
            <main>Main content here</main>
            <footer>Footer</footer>
            <style>.hidden{}</style>
        </body>
        </html>
        '''
        mock_response = Mock()
        mock_response.text = html_content
        mock_response.raise_for_status = Mock()
        mock_httpx_get.return_value = mock_response
        
        soup = BeautifulSoup(html_content, 'html.parser')
        soup.get_text = Mock(return_value='Main content here')
        
        with patch('tools.web_search.BeautifulSoup', return_value=soup):
            args = {'mode': 'fetch', 'url': 'https://example.com'}
            result = execute(args, mock_context)
        
        assert result['status'] == 'success'

    @patch('tools.web_search.httpx.post', side_effect=OSError('offline'))
    @patch('tools.web_search.DDGS')
    def test_error_handling_network_failure(self, mock_ddgs_class, _post, mock_context):
        """Test error handling for network failures in search."""
        mock_ddgs = Mock()
        mock_ddgs.__enter__ = Mock(return_value=mock_ddgs)
        mock_ddgs.__exit__ = Mock(return_value=False)
        mock_ddgs.text.side_effect = Exception('Connection refused')
        mock_ddgs_class.return_value = mock_ddgs
        
        args = {'mode': 'search', 'query': 'test'}
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        assert 'Connection refused' in result['message']

    @patch('tools.web_search.httpx.get')
    def test_error_handling_http_error(self, mock_httpx_get, mock_context):
        """Test error handling for HTTP errors in fetch."""
        mock_response = Mock()
        mock_response.raise_for_status.side_effect = Exception('HTTP 500 Internal Server Error')
        mock_httpx_get.return_value = mock_response
        
        args = {'mode': 'fetch', 'url': 'https://example.com/error'}
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        assert 'HTTP 500' in result['message']

    def test_validation_search_no_query(self, mock_context):
        """Test validation: search mode requires query."""
        args = {'mode': 'search'}
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        assert 'query' in result['message'].lower()

    def test_validation_fetch_no_url(self, mock_context):
        """Test validation: fetch mode requires url."""
        args = {'mode': 'fetch'}
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        assert 'url' in result['message'].lower()

    def test_validation_invalid_url_scheme(self, mock_context):
        """Test validation: URL must use http/https."""
        invalid_urls = [
            'ftp://example.com',
            'file:///etc/passwd',
            'javascript:alert(1)',
            '//example.com',
        ]
        
        for url in invalid_urls:
            args = {'mode': 'fetch', 'url': url}
            result = execute(args, mock_context)
            assert result['status'] == 'error'
            assert 'http://' in result['message'] or 'https://' in result['message']

    def test_validation_max_results_bounds(self, mock_context):
        """Test validation: max_results must be 1-50."""
        invalid_values = [0, -1, 51, 100, 1000]
        
        for value in invalid_values:
            args = {'mode': 'search', 'query': 'test', 'max_results': value}
            result = execute(args, mock_context)
            assert result['status'] == 'error'
            assert 'between 1 and 50' in result['message']

    @patch('tools.web_search.DDGS')
    def test_validation_valid_max_results(self, mock_ddgs_class, mock_context):
        """Test validation: valid max_results values."""
        mock_ddgs = Mock()
        mock_ddgs.__enter__ = Mock(return_value=mock_ddgs)
        mock_ddgs.__exit__ = Mock(return_value=False)
        mock_ddgs.text.return_value = []
        mock_ddgs_class.return_value = mock_ddgs
        
        valid_values = [1, 10, 25, 50]
        
        for value in valid_values:
            args = {'mode': 'search', 'query': 'test', 'max_results': value}
            result = execute(args, mock_context)
            assert result['status'] == 'success'

    def test_invalid_mode(self, mock_context):
        """Test error handling for invalid mode."""
        args = {'mode': 'invalid_mode'}
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        assert 'Invalid mode' in result['message']

    @patch('tools.web_search.httpx.get')
    def test_content_truncation(self, mock_httpx_get, mock_context):
        """Test that long content is properly truncated."""
        mock_response = Mock()
        # Create very long content
        long_content = 'A' * 15000
        mock_response.text = f'<html><body>{long_content}</body></html>'
        mock_response.raise_for_status = Mock()
        mock_httpx_get.return_value = mock_response
        
        soup = BeautifulSoup('<html><body>test</body></html>', 'html.parser')
        soup.get_text = Mock(return_value=long_content)
        
        with patch('tools.web_search.BeautifulSoup', return_value=soup):
            args = {'mode': 'fetch', 'url': 'https://example.com'}
            result = execute(args, mock_context)
        
        assert result['status'] == 'success'
        assert result['content_length'] == 8003  # 8000 + '...'
        assert len(result['output']) == 8003
        assert result['output'].endswith('...')


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
