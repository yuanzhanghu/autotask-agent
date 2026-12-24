"""Extra tests for parser.py: break-out-of-skip-block paths."""
from parser import parse_write_files_new_format, apply_hash_based_replacements


def test_full_write_with_hash_followed_by_valid(tmp_path):
    """Line 94: skip block followed by valid block -> break out of skip loop."""
    content = (
        'WRITE_FILE: FULL_WRITE /tmp/a.txt deadbeef\n'
        'skipped content\n'
        'WRITE_FILE: FULL_WRITE /tmp/b.txt\n'
        'valid content\n'
    )
    result = parse_write_files_new_format(content, str(tmp_path))
    # Only the valid block is kept.
    assert len(result) == 1
    assert result[0]['path'].endswith('b.txt')
    assert result[0]['type'] == 'full'


def test_modify_without_hash_followed_by_valid(tmp_path):
    """Line 115: skip block followed by valid block -> break out of skip loop."""
    content = (
        'WRITE_FILE: MODIFY /tmp/a.txt\n'
        'skipped content\n'
        'WRITE_FILE: FULL_WRITE /tmp/b.txt\n'
        'valid content\n'
    )
    result = parse_write_files_new_format(content, str(tmp_path))
    assert len(result) == 1
    assert result[0]['path'].endswith('b.txt')


def test_modify_invalid_hash_followed_by_valid(tmp_path):
    """Line 135: skip block followed by valid block -> break out of skip loop."""
    content = (
        'WRITE_FILE: MODIFY /tmp/a.txt h1, h2\n'  # space in hash -> invalid
        'skipped content\n'
        'WRITE_FILE: FULL_WRITE /tmp/b.txt\n'
        'valid content\n'
    )
    result = parse_write_files_new_format(content, str(tmp_path))
    assert len(result) == 1
    assert result[0]['path'].endswith('b.txt')


def test_hash_replacement_no_lines(tmp_path):
    """Line 183: file has no lines -> None."""
    target = tmp_path / 'empty.txt'
    target.write_text('')
    ops = [{'type': 'modify', 'start_hash': 'a', 'end_hash': 'b', 'new_lines': ['x']}]
    log = []
    result = apply_hash_based_replacements(str(target), ops, log.append)
    assert result is None
    assert any('No lines' in m for m in log)
