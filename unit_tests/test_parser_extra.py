"""Extra tests for parser.py: cover the missing branches."""
import os
import tempfile
import pytest

from parser import apply_update, parse_write_files_new_format, apply_hash_based_replacements


# -- apply_update: edge cases --

def test_update_path_exists_but_not_dict():
    """Line 33: intermediate path exists but is not a dict."""
    data = {"a": "scalar_value"}
    with pytest.raises(ValueError) as exc:
        apply_update(data, 'UPDATE a.b "value"')
    assert "Path not found" in str(exc.value)


def test_delete_with_value_errors():
    """Line 41: DELETE should not accept a value."""
    data = {"a": {"b": "c"}}
    with pytest.raises(ValueError) as exc:
        apply_update(data, 'DELETE a.b "extra"')
    assert "DELETE command should not have a value" in str(exc.value)


# -- parse_write_files_new_format: skip-block paths --

def test_full_write_with_hash_skipped(tmp_path):
    """Line 94: FULL_WRITE block with an optional hash must be skipped."""
    content = (
        'WRITE_FILE: FULL_WRITE /tmp/a.txt abc123\n'
        'some content\n'
    )
    result = parse_write_files_new_format(content, str(tmp_path))
    # Skipped invalid block -> no file produced.
    assert result == []


def test_modify_without_hash_skipped(tmp_path):
    """Line 115: MODIFY block without hashes must be skipped."""
    content = (
        'WRITE_FILE: MODIFY /tmp/a.txt\n'
        'replacement line\n'
    )
    result = parse_write_files_new_format(content, str(tmp_path))
    assert result == []


def test_modify_invalid_hash_format_skipped(tmp_path):
    """Line 135: MODIFY with bad hash format must be skipped."""
    content = (
        'WRITE_FILE: MODIFY /tmp/a.txt h1, h2\n'  # space in hash
        'replacement line\n'
    )
    result = parse_write_files_new_format(content, str(tmp_path))
    assert result == []

    # Also: only one hash.
    content2 = (
        'WRITE_FILE: MODIFY /tmp/a.txt h1only\n'
        'replacement line\n'
    )
    result2 = parse_write_files_new_format(content2, str(tmp_path))
    assert result2 == []


# -- apply_hash_based_replacements: error branches --

def test_hash_replacement_no_lines(tmp_path):
    """Line 183: empty file (no lines) -> None."""
    target = tmp_path / 'empty.txt'
    target.write_text('')
    ops = [{'type': 'modify', 'start_hash': 'a', 'end_hash': 'b', 'new_lines': ['x']}]
    log = []
    result = apply_hash_based_replacements(str(target), ops, log.append)
    assert result is None
    assert any('No lines' in m for m in log)


def test_hash_replacement_start_hash_not_found(tmp_path):
    """Line 199-200: start hash missing -> None."""
    target = tmp_path / 'a.txt'
    target.write_text('line1\nline2\n')
    ops = [{'type': 'modify', 'start_hash': 'nope1', 'end_hash': 'zzzzzz', 'new_lines': ['x']}]
    log = []
    result = apply_hash_based_replacements(str(target), ops, log.append)
    assert result is None
    assert any('Start hash not found' in m for m in log)
