#!/usr/bin/env python3
import hashlib
import os
import argparse

def append_log(log_content):
    """
    Append the given log content to log.txt in the current directory.
    
    Args:
        log_content: string to append (will add a newline)
    """
    try:
        with open('log.txt', 'a', encoding='utf-8', errors='replace') as f:
            f.write(log_content + '\n')
    except (IOError, OSError):
        pass


def get_hash_line_list(absolute_path):
    """
    Read a file and return two parallel lists:
    1. ordered_hashes: list of hash strings for each line (6 characters)
    2. ordered_lines: list of line content strings (without trailing newlines)
    
    Returns (ordered_hashes, ordered_lines) or None if file cannot be read.
    
    The hash for each line is computed as MD5 of (absolute_path + line_number),
    truncated to first 6 characters.
    Lines are stripped of trailing newlines but preserve other whitespace.
    """
    try:
        # Check if file exists
        if not os.path.exists(absolute_path):
            return None
        
        # Read file content
        with open(absolute_path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        
        # Split into lines without trailing newlines (like splitlines())
        lines = content.splitlines()
        
        # Compute hash for each line
        ordered_hashes = []
        ordered_lines = []
        
        for line_num, line in enumerate(lines):
            # Compute MD5 hash of absolute_path + line_number
            hash_input = f"{absolute_path}{line_num}"
            line_hash = hashlib.md5(hash_input.encode('utf-8')).hexdigest()[:6]
            ordered_hashes.append(line_hash)
            ordered_lines.append(line)
        
        return (ordered_hashes, ordered_lines)
    
    except (IOError, OSError):
        return None
    except Exception:
        return None


def get_line_hash(absolute_path, line_number):
    """
    Utility function to compute hash for a single line.
    Useful for testing or when you need to compute hashes for comparison.
    
    Args:
        absolute_path: absolute path to the file
        line_number: line number (0-indexed)
    
    Returns:
        MD5 hash as 6-character hexadecimal string
    """
    hash_input = f"{absolute_path}{line_number}"
    return hashlib.md5(hash_input.encode('utf-8')).hexdigest()[:6]


def display_file_with_hashes(absolute_path):
    """
    Debug/utility function to display file content with line hashes.
    Useful for understanding what hashes correspond to which lines.
    
    Args:
        absolute_path: path to the file
    
    Returns:
        String representation of file with hashes, or None if file cannot be read
    """
    result = get_hash_line_list(absolute_path)
    if result is None:
        return None
    
    ordered_hashes, ordered_lines = result
    
    output = []
    for i, (hash_val, line) in enumerate(zip(ordered_hashes, ordered_lines)):
        output.append(f"{hash_val} {line}")
    
    return "\n".join(output)


def find_hash_range(absolute_path, start_hash, end_hash):
    """
    Find the line numbers corresponding to a hash range.
    
    Args:
        absolute_path: path to the file
        start_hash: hash of the starting line (6 characters)
        end_hash: hash of the ending line (6 characters)
    
    Returns:
        (start_line_num, end_line_num) tuple or None if hashes not found
        Line numbers are 0-indexed
    """
    result = get_hash_line_list(absolute_path)
    if result is None:
        return None
    
    ordered_hashes, ordered_lines = result
    
    start_idx = None
    end_idx = None
    
    # Find first occurrence of start_hash
    for i, h in enumerate(ordered_hashes):
        if h == start_hash and start_idx is None:
            start_idx = i
        if h == end_hash:
            end_idx = i
    
    if start_idx is None or end_idx is None:
        return None
    
    if start_idx > end_idx:
        return None
    
    return (start_idx, end_idx)


def validate_hash_range(absolute_path, start_hash, end_hash):
    """
    Validate that a hash range is valid in a file.
    
    Args:
        absolute_path: path to the file
        start_hash: hash of the starting line (6 characters)
        end_hash: hash of the ending line (6 characters)
    
    Returns:
        (is_valid: bool, message: str)
    """
    result = get_hash_line_list(absolute_path)
    if result is None:
        return (False, f"Cannot read file: {absolute_path}")
    
    ordered_hashes, ordered_lines = result
    
    if len(ordered_hashes) == 0:
        return (False, "File is empty")
    
    start_idx = None
    end_idx = None
    
    for i, h in enumerate(ordered_hashes):
        if h == start_hash and start_idx is None:
            start_idx = i
        if h == end_hash:
            end_idx = i
    
    if start_idx is None:
        return (False, f"Start hash not found: {start_hash}")
    
    if end_idx is None:
        return (False, f"End hash not found: {end_hash}")
    
    if start_idx > end_idx:
        return (False, f"Invalid range: start line {start_idx} > end line {end_idx}")
    
    return (True, f"Valid range: lines {start_idx}-{end_idx}")

def strip_hash_prefixes(lines):
    """
    Strip 'hash ' prefixes (6 hex digits + space) from each line independently.
    
    Lines with a valid prefix are stripped; lines without are returned unchanged.
    
    Handles edge cases:
    - Empty lines: counted as having a prefix (strip to empty).
    - Exactly 6 hex chars (no space): counted as having a prefix (strip to empty).
    
    Args:
        lines (list[str]): List of lines, possibly with prefixes.
    
    Returns:
        list[str]: Lines with prefixes stripped where present; others unchanged.
    """
    if not lines:
        return lines
    
    hex_chars = set('0123456789abcdef')
    
    def has_hash_prefix(line):
        if not line:
            return True  # Count empty lines as having prefix
        if len(line) < 6:
            return False  # Too short to be a valid prefix
        prefix = line[:6].lower()  # Case-insensitive check for hex
        if not all(c in hex_chars for c in prefix):
            return False
        # Valid if: full prefix + space, OR exactly 6 hex chars (no space)
        if len(line) >= 7 and line[6] == ' ':
            return True
        if len(line) == 6:
            return True
        return False

    # strip \n for each line
    lines = [l.strip('\n') for l in lines]
    # Strip prefix from lines that have it; leave others unchanged
    return [line[7:] if has_hash_prefix(line) else line for line in lines]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Compute and display line hashes for file(s) based on absolute path and line numbers."
    )
    parser.add_argument(
        'paths',
        nargs='+',
        help='One or more paths to the files to process (absolute or relative)'
    )
    args = parser.parse_args()

    # Process each provided path
    for path in args.paths:
        # Convert the provided path to absolute (handles both relative and absolute paths)
        absolute_path = os.path.abspath(path)
        
        # Print separator line
        separator = f"------------- hash-indexed {absolute_path} -----------"
        print(separator)
        
        result = display_file_with_hashes(absolute_path)
        if result is not None:
            print(result)
        else:
            error_msg = f"Error: Could not read file at {absolute_path}"
            print(error_msg)
            append_log(error_msg)
        
        # Add a blank line after each file for better readability (except possibly the last, but it's fine)
        print()