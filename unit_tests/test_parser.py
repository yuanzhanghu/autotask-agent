import pytest
import json
import tempfile
import os
from pathlib import Path
from unittest.mock import Mock, patch
import textwrap  # NEW: For optional dedent to normalize test strings

from parser import apply_update  # Import the function from parser.py
from parser import parse_write_files_new_format
from parser import apply_hash_based_replacements
from parser import split_content_to_lines

# Test cases for successful UPDATE operations
def test_update_create_nested_path():
    """Test UPDATE with a completely new nested path, creating intermediate dicts."""
    data = {}
    apply_update(data, 'UPDATE a.b.c "value"')
    assert data == {"a": {"b": {"c": "value"}}}

def test_update_add_new_key_in_existing_dict():
    """Test UPDATE adding a new key in an existing nested dictionary."""
    data = {"a": {"b": {"c": "value_c"}}}
    apply_update(data, 'UPDATE a.b.d "new value"')
    assert data == {"a": {"b": {"d": "new value", "c": "value_c"}}}

def test_update_modify_existing_key():
    """Test UPDATE modifying an existing key's value."""
    data = {"a": {"b": {"c": "old"}}}
    apply_update(data, 'UPDATE a.b.c "new value"')
    assert data == {"a": {"b": {"c": "new value"}}}

# NEW: Test UPDATE normalization with existing data (doesn't lose other keys)
def test_update_normalization_with_existing_data():
    """Test UPDATE normalization (e.g., 2 keys) on existing structure without losing data."""
    data = {"high1": {"medium1": {"l3": "existing"}}}
    apply_update(data, 'UPDATE high1.medium1 "new value"')
    # Normalizes to high1.medium1.low_default, overwrites low_default but keeps l3
    assert data == {"high1": {"medium1": {"low_default": "new value", "l3": "existing"}}}

def test_update_normalization_single_key_with_existing():
    """Test single-key UPDATE normalization on existing structure."""
    data = {"high1": {"other": "keep me"}}
    apply_update(data, 'UPDATE high1 "new value"')
    assert data == {"high1": {"medium_default": {"low_default": "new value"}, "other": "keep me"}}

# Test cases for successful DELETE operations
def test_delete_existing_key():
    """Test DELETE removing an existing key."""
    data = {"a": {"b": {"c": "value"}}}
    apply_update(data, 'DELETE a.b.c')
    assert data == {"a": {"b": {}}}  # Intermediate dicts are not removed

def test_delete_single_level_key():
    """Test DELETE with a single-level key."""
    data = {"key": "value"}
    apply_update(data, 'DELETE key')
    assert data == {}  # The key is removed, leaving an empty dict

# Test cases for error handling
def test_delete_non_existing_intermediate_key():
    """Test DELETE with a non-existing intermediate key in the path."""
    data = {}
    with pytest.raises(ValueError) as exc_info:
        apply_update(data, 'DELETE a.b.c')
    assert "Path not found: a" in str(exc_info.value)  # Error message as per code

def test_delete_non_existing_last_key():
    """Test DELETE with a non-existing last key in an existing path."""
    data = {"a": {"b": {}}}
    with pytest.raises(ValueError) as exc_info:
        apply_update(data, 'DELETE a.b.c')
    assert "Key not found: c" in str(exc_info.value)  # Error message as per code

def test_update_without_value():
    """Test UPDATE command without a value, which should raise an error."""
    data = {}
    with pytest.raises(ValueError) as exc_info:
        apply_update(data, 'UPDATE a.b')
    assert "UPDATE command requires a value" in str(exc_info.value)  # Updated to match actual error message

def test_invalid_command_format():
    """Test invalid command format with insufficient parts."""
    data = {}
    with pytest.raises(ValueError) as exc_info:
        apply_update(data, 'UPDATE')  # Only one part, should fail
    assert "Invalid command format" in str(exc_info.value)  # Error message as per code

def test_unknown_action():
    """Test an unknown action in the command."""
    data = {}
    with pytest.raises(ValueError) as exc_info:
        apply_update(data, 'UNKNOWN a.b')
    assert "Unknown action: UNKNOWN" in str(exc_info.value)  # Error message as per code

def test_delete_path_with_non_dict_intermediate():
    """Test DELETE with an existing key that is not a dictionary."""
    data = {"a": "not a dict"}
    with pytest.raises(ValueError) as exc_info:
        apply_update(data, 'DELETE a.b')
    assert "Path not found: a" in str(exc_info.value)  # Code raises this for non-dict values too

# Additional test for the specific scenarios described in the query
def test_update_specific_scenario_1():
    """Test the first specific UPDATE scenario: empty dict to nested dict."""
    data = {}
    apply_update(data, 'UPDATE high1.medium_default.low_default "new value"')
    assert data == {"high1": {"medium_default": {"low_default": "new value"}}}

def test_update_specific_scenario_2():
    """Test the second specific UPDATE scenario, assuming a typo in the query (using "medium1" instead of "medju1')."""
    data = {}
    apply_update(data, 'UPDATE high1.medium1.low_default "new value"')
    assert data == {"high1": {"medium1": {"low_default": "new value"}}}

def test_update_specific_scenario_3():
    """ If medium or low keys not specified, medium_default and low_default keys should be used """
    data = {}
    apply_update(data, 'UPDATE high1 "new value"')
    assert data == {"high1": {"medium_default": {"low_default": "new value"}}}

def test_update_specific_scenario_4():
    """ If medium or low keys not specified, medium_default and low_default keys should be used """
    data = {"high2":{"m2": {"l3": "value3"}}}
    apply_update(data, 'UPDATE high2.m2 "new value"')
    assert data == {"high2": {"m2": {"low_default": "new value", "l3": "value3"}}}

# NEW: Test deep UPDATE without normalization
def test_update_deep_path_overwrite():
    """Test UPDATE with 3+ keys, overwriting existing deep value."""
    data = {"a": {"b": {"c": {"d": "old"}}}}
    apply_update(data, 'UPDATE a.b.c.d "new"')
    assert data == {"a": {"b": {"c": {"d": "new"}}}}

# Specific tests for the queried UPDATE cases
def test_update_high_port_check_medium_default_low_default():
    """Test the exact first UPDATE case with long string."""
    data = {}
    long_value = "If a valid regex causes 'Unterminated regular expression' in a build tool (esbuild), replace it with logic-based string parsing using heuristics to avoid parser edge cases."
    apply_update(data, f'UPDATE high_port_check.medium_default.low_default "{long_value}"')
    expected = {"high_port_check": {"medium_default": {"low_default": long_value}}}
    assert data == expected

def test_update_high_go_proxy_medium_testing_low_cookie_setting():
    """Test the exact second UPDATE case with backticks and long string."""
    data = {}
    long_value = "When `esbuild` flags a valid regex as 'Unterminated regular expression', prefer replacing complex regex logic with robust string parsing using heuristics (e.g., detecting date fragments in `Set-Cookie` headers)."
    apply_update(data, f'UPDATE high_go_proxy.medium_testing.low_cookie_setting "{long_value}"')
    expected = {"high_go_proxy": {"medium_testing": {"low_cookie_setting": long_value}}}
    assert data == expected

def test_update_high_go_proxy_medium_testing_low_compression_decompression_handling_sequential():
    """Test the third UPDATE case sequentially after the second, preserving siblings."""
    data = {}
    value2 = "When `esbuild` flags a valid regex as 'Unterminated regular expression', prefer replacing complex regex logic with robust string parsing using heuristics (e.g., detecting date fragments in `Set-Cookie` headers)."
    value3 = "ESM modules used in testing require explicit `export` statements for functions to be accessible."
    apply_update(data, f'UPDATE high_go_proxy.medium_testing.low_cookie_setting "{value2}"')
    apply_update(data, f'UPDATE high_go_proxy.medium_testing.low_compression_decompression_handling "{value3}"')
    expected = {
        "high_go_proxy": {
            "medium_testing": {
                "low_cookie_setting": value2,
                "low_compression_decompression_handling": value3
            }
        }
    }
    assert data == expected

# Tests for split_content_to_lines
def test_split_content_to_lines():
    content = "  line1  \nline2\n\n  line3  "
    lines = split_content_to_lines(content)
    assert lines == ["  line1  ", "line2", "", "  line3  "]  # Preserves spaces and empty lines

def test_split_content_to_lines_empty():
    assert split_content_to_lines("") == []
    assert split_content_to_lines("\n\n") == ["", ""]  # Preserves empty lines

def test_split_content_to_lines_single_line():
    assert split_content_to_lines("  single  ") == ["  single  "]  # Preserves spaces
    assert split_content_to_lines("single\n") == ["single"]  # No trailing empty

# Updated tests for parse_write_files_new_format (now preserves spaces and empty lines)
def test_parse_write_files_new_format_full_replacement():
    """Test parsing of a full file replacement using the new WRITE_FILE format (preserves spaces)."""
    current_dir = os.getcwd()
    write_file_text = """WRITE_FILE: FULL_WRITE /tmp/test_file.txt
  This is the full new content.  
Line 2 of new content.

Empty line after.
"""
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 1
    file_dict = parsed_files[0]
    assert file_dict['path'] == '/tmp/test_file.txt'
    assert file_dict['type'] == 'full'
    assert file_dict['start_hash'] is None
    assert file_dict['end_hash'] is None
    assert file_dict['new_lines'] == [
        '  This is the full new content.  ',
        'Line 2 of new content.',
        '',
        'Empty line after.'
    ]  # Preserves spaces and empty lines

def test_parse_write_files_new_format_modify_with_hashes():
    """Test parsing of a modify with hashes (preserves spaces)."""
    current_dir = os.getcwd()
    write_file_text = """WRITE_FILE: MODIFY /tmp/test_file.txt hash1,hash2
  Replacement line 1  
Replacement line 2

Empty replacement line.
"""
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 1
    file_dict = parsed_files[0]
    assert file_dict['path'] == '/tmp/test_file.txt'
    assert file_dict['type'] == 'modify'
    assert file_dict['start_hash'] == 'hash1'
    assert file_dict['end_hash'] == 'hash2'
    assert file_dict['new_lines'] == [
        '  Replacement line 1  ',
        'Replacement line 2',
        '',
        'Empty replacement line.'
    ]  # Preserves spaces and empty lines

# NEW: Test space preservation specifically for MODIFY (per note)
def test_parse_write_files_new_format_modify_spaces_preserved():
    """Test that prefix/suffix spaces are not removed in MODIFY new_lines."""
    current_dir = os.getcwd()
    write_file_text = """WRITE_FILE: MODIFY /tmp/test.txt start,end
Leading   spaces.
Trailing spaces   .
  Both leading and trailing.  
"""
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 1
    assert parsed_files[0]['new_lines'] == [
        'Leading   spaces.',
        'Trailing spaces   .',
        '  Both leading and trailing.  '
    ]  # Spaces preserved

# UPDATED: Test invalid hash parsing now skips invalid block (returns empty list) instead of raising
def test_parse_write_files_new_format_invalid_hash():
    """Test invalid [hash] format (e.g., no comma) skips the block during parsing (no exception, empty list)."""
    current_dir = os.getcwd()
    write_file_text = """WRITE_FILE: MODIFY /tmp/test.txt invalidhash
Content with spaces  
"""
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 0  # Skipped invalid block
    # Note: Spaces in content are irrelevant here since parsing skips early

# NEW: Test FULL_WRITE with unexpected hash argument skips the block
def test_parse_write_files_new_format_full_with_hash_skipped():
    """Test FULL_WRITE with hash arguments skips the invalid block (no exception)."""
    current_dir = os.getcwd()
    write_file_text = """WRITE_FILE: FULL_WRITE /tmp/test.txt invalidhash
Content  
"""
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 0  # Skipped

# NEW: Test MODIFY without hash skips the block
def test_parse_write_files_new_format_modify_without_hash_skipped():
    """Test MODIFY without hash arguments skips the invalid block (no exception)."""
    current_dir = os.getcwd()
    write_file_text = """WRITE_FILE: MODIFY /tmp/test.txt
Content  
"""
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 0  # Skipped

def test_parse_write_files_new_format_relative_path():
    """Test parsing with a relative path, ensuring it resolves to absolute (preserves spaces)."""
    current_dir = '/current/dir'
    write_file_text = """WRITE_FILE: FULL_WRITE test_file.txt
  Some content with spaces  
"""
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 1
    file_dict = parsed_files[0]
    expected_path = os.path.abspath(os.path.join(current_dir, 'test_file.txt'))
    assert file_dict['path'] == expected_path
    assert file_dict['type'] == 'full'
    assert file_dict['new_lines'] == ['  Some content with spaces  ']  # Spaces preserved

def test_parse_write_files_new_format_no_matches():
    """Test no matches (no WRITE_FILE: lines) returns empty list."""
    current_dir = os.getcwd()
    write_file_text = """Some invalid text without WRITE_FILE:
No file here.
"""
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 0

def test_parse_write_files_new_format_multiple_replacements_same_file():
    """Test parsing multiple replacements for the same file (preserves spaces)."""
    current_dir = os.getcwd()
    write_file_text = """WRITE_FILE: FULL_WRITE /tmp/test_file.txt
  New content 1  

WRITE_FILE: MODIFY /tmp/test_file.txt hashA,hashB
  New content 2 with spaces
"""
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 2
    assert all(f['path'] == '/tmp/test_file.txt' for f in parsed_files)
    assert parsed_files[0]['type'] == 'full'
    assert parsed_files[0]['new_lines'] == ['  New content 1  ', '']  # Spaces and empty
    assert parsed_files[1]['type'] == 'modify'
    assert parsed_files[1]['new_lines'] == ['  New content 2 with spaces']  # Spaces preserved
    assert parsed_files[1]['start_hash'] == 'hashA'
    assert parsed_files[1]['end_hash'] == 'hashB'

def test_parse_write_files_new_format_empty_content():
    """Test parsing with empty content after WRITE_FILE (new_lines should include empty lines)."""
    current_dir = os.getcwd()
    write_file_text = """WRITE_FILE: FULL_WRITE /tmp/test_file.txt


WRITE_FILE: MODIFY /tmp/another.txt hash1,hash2



"""
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 2
    assert parsed_files[0]['new_lines'] == ['', '']  # Empty lines preserved
    assert parsed_files[1]['new_lines'] == ['', '', '']  # Empty lines preserved
    assert parsed_files[0]['type'] == 'full'
    assert parsed_files[1]['type'] == 'modify'

# FIXED: Test that invalid blocks are skipped while valid ones are parsed.
# Adjusted write_file_text to ensure the trailing line after "Valid content" is truly empty ('').
# Used consistent 2-space indentation for the content line to match other tests; change if needed.
def test_parse_write_files_new_format_mixed_valid_invalid():
    """Test that invalid blocks are skipped while valid ones are parsed."""
    current_dir = os.getcwd()
    # FIXED: Reformatted the multiline string to have a truly empty line (no spaces) after "Valid content".
    # The blank line is now \n\n with no indentation.
    write_file_text = textwrap.dedent("""
        WRITE_FILE: MODIFY /tmp/invalid.txt invalidhash
            Invalid content

        WRITE_FILE: FULL_WRITE /tmp/valid.txt
          Valid content

        WRITE_FILE: MODIFY /tmp/another_invalid.txt nohash
        Another invalid
        """).strip()
    # Alternative without textwrap (manual): 
    # write_file_text = """WRITE_FILE: MODIFY /tmp/invalid.txt invalidhash
    #         Invalid content
    #
    # WRITE_FILE: FULL_WRITE /tmp/valid.txt
    #   Valid content
    #
    # WRITE_FILE: MODIFY /tmp/another_invalid.txt nohash
    # Another invalid
    # """
    parsed_files = parse_write_files_new_format(write_file_text, current_dir)
    assert len(parsed_files) == 1  # Only the full write is valid
    assert parsed_files[0]['path'] == '/tmp/valid.txt'
    assert parsed_files[0]['type'] == 'full'
    assert parsed_files[0]['new_lines'] == ['  Valid content', '']  # FIXED: Now truly empty line; 2 spaces on content for consistency

# Tests for apply_hash_based_replacements (using patch for get_hash_line_list)
@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_full(mock_get_hash, capsys):
    """Test applying a full write (ignores file content, returns new_lines; preserves spaces)."""
    def log_action(msg):
        print(msg)
    ops = [
        {'type': 'full', 'start_hash': None, 'end_hash': None, 'new_lines': ['  Full line 1  ', 'Full line 2']}
    ]
    path = '/tmp/test.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result == ['  Full line 1  ', 'Full line 2']
    mock_get_hash.assert_not_called()  # Doesn't read file for full
    captured = capsys.readouterr()
    assert "Applying full write" in captured.out

@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_modify_single(mock_get_hash, capsys):
    """Test applying a single modify replacement (preserves spaces in old/new)."""
    def log_action(msg):
        print(msg)
    mock_get_hash.return_value = (['hash1', 'hash2', 'hash3'], ['  Old1  ', 'Old2', '  Old3  '])
    ops = [
        {'type': 'modify', 'start_hash': 'hash1', 'end_hash': 'hash2', 'new_lines': ['  New1  ', 'New2']}
    ]
    path = '/tmp/test.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result == ['  New1  ', 'New2', '  Old3  ']  # Spaces preserved
    mock_get_hash.assert_called_once_with(path)
    captured = capsys.readouterr()
    assert "Successfully applied 1 replacements" in captured.out

@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_multiple_non_overlapping(mock_get_hash, capsys):
    """Test applying multiple non-overlapping modify replacements (preserves spaces)."""
    def log_action(msg):
        print(msg)
    mock_get_hash.return_value = (['h1', 'h2', 'h3', 'h4', 'h5'], ['  L1  ', 'L2', ' L3 ', 'L4', 'L5  '])
    ops = [
        {'type': 'modify', 'start_hash': 'h1', 'end_hash': 'h1', 'new_lines': ['  N1a  ']},
        {'type': 'modify', 'start_hash': 'h3', 'end_hash': 'h3', 'new_lines': [' N3 ']},
        {'type': 'modify', 'start_hash': 'h5', 'end_hash': 'h5', 'new_lines': ['N5  ']}
    ]
    path = '/tmp/test.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result == ['  N1a  ', 'L2', ' N3 ', 'L4', 'N5  ']  # Spaces preserved
    captured = capsys.readouterr()
    assert "Successfully applied 3 replacements" in captured.out

@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_overlapping_failure(mock_get_hash, capsys):
    """Test failure on overlapping ranges."""
    def log_action(msg):
        print(msg)
    mock_get_hash.return_value = (['h1', 'h2', 'h3'], ['L1', 'L2', 'L3'])
    ops = [
        {'type': 'modify', 'start_hash': 'h1', 'end_hash': 'h2', 'new_lines': ['N1-2']},
        {'type': 'modify', 'start_hash': 'h2', 'end_hash': 'h3', 'new_lines': ['N2-3']}
    ]
    path = '/tmp/test.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result is None
    captured = capsys.readouterr()
    assert "Overlapping ranges detected" in captured.out

# NEW: Test adjacent ranges (no overlap; succeeds)
@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_adjacent_ranges_success(mock_get_hash, capsys):
    """Test success on adjacent ranges (end + 1 == next_start)."""
    def log_action(msg):
        print(msg)
    mock_get_hash.return_value = (['h1', 'h2', 'h3'], ['L1', 'L2', 'L3'])
    ops = [
        {'type': 'modify', 'start_hash': 'h1', 'end_hash': 'h1', 'new_lines': ['N1']},
        {'type': 'modify', 'start_hash': 'h2', 'end_hash': 'h2', 'new_lines': ['N2']}
    ]
    path = '/tmp/test.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result == ['N1', 'N2', 'L3']
    captured = capsys.readouterr()
    assert "Successfully applied 2 replacements" in captured.out

@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_hash_not_found_failure(mock_get_hash, capsys):
    """Test failure when start or end hash not found."""
    def log_action(msg):
        print(msg)
    mock_get_hash.return_value = (['h1', 'h3'], ['L1', 'L3'])
    ops = [
        {'type': 'modify', 'start_hash': 'h1', 'end_hash': 'h2', 'new_lines': ['New']}
    ]
    path = '/tmp/test.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result is None
    captured = capsys.readouterr()
    assert "End hash not found" in captured.out  # Or start, depending

@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_file_not_readable_failure(mock_get_hash, capsys):
    """Test failure when file cannot be read (get_hash_line_list returns None)."""
    def log_action(msg):
        print(msg)
    mock_get_hash.return_value = None
    ops = [
        {'type': 'modify', 'start_hash': 'h1', 'end_hash': 'h2', 'new_lines': ['New']}
    ]
    path = '/tmp/nonexistent.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result is None
    captured = capsys.readouterr()
    assert "Failed to read hash content" in captured.out

@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_full_with_modifies(mock_get_hash, capsys):
    """Test that full write takes precedence over modifies (last full wins)."""
    def log_action(msg):
        print(msg)
    mock_get_hash.return_value = (['h1'], ['L1'])
    ops = [
        {'type': 'modify', 'start_hash': 'h1', 'end_hash': 'h1', 'new_lines': ['Mod']},
        {'type': 'full', 'start_hash': None, 'end_hash': None, 'new_lines': ['Full1', 'Full2']},
        {'type': 'full', 'start_hash': None, 'end_hash': None, 'new_lines': ['Last Full1', 'Last Full2']}  # Multiple fulls
    ]
    path = '/tmp/test.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result == ['Last Full1', 'Last Full2']  # Last full wins
    mock_get_hash.assert_not_called()  # Full takes precedence
    captured = capsys.readouterr()
    assert "Applying full write" in captured.out

@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_empty_file_failure(mock_get_hash, capsys):
    """Test failure on empty file for modify."""
    def log_action(msg):
        print(msg)
    mock_get_hash.return_value = ([], [])
    ops = [
        {'type': 'modify', 'start_hash': 'h1', 'end_hash': 'h1', 'new_lines': ['New']}
    ]
    path = '/tmp/empty.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result is None
    captured = capsys.readouterr()
    assert "No lines found" in captured.out

@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_invalid_range_start_after_end(mock_get_hash, capsys):
    """Test failure when start_idx > end_idx."""
    def log_action(msg):
        print(msg)
    mock_get_hash.return_value = (['h1', 'h2'], ['L1', 'L2'])
    ops = [
        {'type': 'modify', 'start_hash': 'h2', 'end_hash': 'h1', 'new_lines': ['New']}
    ]
    path = '/tmp/test.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result is None
    captured = capsys.readouterr()
    assert "start_idx=1 > end_idx=0" in captured.out

# NEW: Test empty ops returns original lines
@patch('parser.get_hash_line_list')
def test_apply_hash_based_replacements_empty_ops(mock_get_hash, capsys):
    """Test empty ops returns original file lines (preserves spaces)."""
    def log_action(msg):
        print(msg)
    mock_get_hash.return_value = (['h1'], ['  Original line  '])
    ops = []
    path = '/tmp/test.txt'
    result = apply_hash_based_replacements(path, ops, log_action)
    assert result == ['  Original line  ']  # Preserves spaces
    mock_get_hash.assert_called_once_with(path)
    captured = capsys.readouterr()
    assert "Failed" not in captured.out  # No error
