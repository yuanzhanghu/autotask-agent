"""Targeted tests for parser.py: lines 135 and 183."""
from parser import parse_write_files_new_format, apply_hash_based_replacements


def test_valid_modify_followed_by_write_file(tmp_path):
    """Line 135: valid MODIFY block followed by another WRITE_FILE -> break."""
    content = (
        'WRITE_FILE: MODIFY /tmp/a.txt abc123,def456\n'
        'replacement content\n'
        'WRITE_FILE: FULL_WRITE /tmp/b.txt\n'
        'other content\n'
    )
    result = parse_write_files_new_format(content, str(tmp_path))
    assert len(result) == 2
    assert result[0]['type'] == 'modify'
    assert result[0]['start_hash'] == 'abc123'
    assert result[0]['end_hash'] == 'def456'
    assert result[0]['new_lines'] == ['replacement content']
    assert result[1]['type'] == 'full'
    assert result[1]['path'].endswith('b.txt')


def test_hash_replacement_unknown_op_type(tmp_path):
    """Line 183: op type != 'modify' -> continue (skipped in the modify loop)."""
    target = tmp_path / 'a.txt'
    target.write_text('line1\nline2\n')
    ops = [{'type': 'unknown', 'start_hash': 'a', 'end_hash': 'b', 'new_lines': ['x']}]
    log = []
    result = apply_hash_based_replacements(str(target), ops, log.append)
    # No modify ops -> returns original lines unchanged
    assert result is not None
    assert result == ['line1', 'line2']
