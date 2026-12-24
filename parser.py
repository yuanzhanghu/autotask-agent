# Updated parser.py
import json
import re
import os
from cat_hash import get_hash_line_list
def apply_update(json_dict, command_line):
    parts = command_line.split(None, 2)  # Split the command into action, path, and optional value
    if len(parts) < 2:
        raise ValueError("Invalid command format")
    action = parts[0].strip().upper()  # Normalize action to uppercase
    path_part = parts[1].strip().strip('"').strip("'")  # Strip whitespace and optional quotes from path
    value_str = parts[2].strip() if len(parts) > 2 else None  # Get value string if present
    keys_str = path_part.split('.')  # Split the path into keys

    if action == 'UPDATE':
        if value_str is None:
            raise ValueError("UPDATE command requires a value")

        # Normalize keys for UPDATE to handle default keys
        if len(keys_str) == 1:
            effective_keys = [keys_str[0], "medium_default", "low_default"]
        elif len(keys_str) == 2:
            effective_keys = [keys_str[0], keys_str[1], "low_default"]
        else:  # len >= 3, use the keys as is
            effective_keys = keys_str

        # Traverse the dictionary using the effective keys
        d = json_dict
        for key in effective_keys[:-1]:  # Traverse all but the last key
            if key not in d:
                d[key] = {}  # Create a new dictionary if key is missing
            elif not isinstance(d[key], dict):
                raise ValueError(f"Path not found: {key}")  # Raise error if key exists but is not a dictionary
            d = d[key]  # Move to the sub-dictionary

        last_key = effective_keys[-1]  # Get the last key
        d[last_key] = json.loads(value_str)  # Set the value, overwriting if it exists

    elif action == 'DELETE':
        if value_str is not None:
            raise ValueError("DELETE command should not have a value")  # Ensure no value is provided for DELETE

        # Traverse the dictionary for DELETE (no normalization)
        d = json_dict
        for key in keys_str[:-1]:  # Traverse intermediate keys
            if key not in d or not isinstance(d[key], dict):
                raise ValueError(f"Path not found: {key}")  # Raise error if key is missing or not a dictionary
            d = d[key]  # Move to the sub-dictionary

        last_key = keys_str[-1]  # Get the last key
        if last_key not in d:
            raise ValueError(f"Key not found: {last_key}")  # Raise error if last key is missing
        del d[last_key]  # Delete the key

    else:
        raise ValueError(f"Unknown action: {action}")  # Handle unknown actions

def split_content_to_lines(new_content):
    """
    Split content into lines without trailing newlines, like splitlines().
    """
    return new_content.splitlines()

def parse_write_files_new_format(content, current_dir):
    """
    Parse the new WRITE_FILE format:
    WRITE_FILE: FULL_WRITE <absolute path>\n <plain new content>
    WRITE_FILE: MODIFY <absolute path> [start_line_hash, end_line_hash]\n <plain new content>

    Returns a list of dicts: [{'path': str, 'type': 'full' or 'modify', 'start_hash': str or None, 'end_hash': str or None, 'new_lines': list[str]}]
    """
    files_list = []
    lines = split_content_to_lines(content)
    i = 0
    while i < len(lines):
        full_line = lines[i]
        match = re.match(r'^\s*WRITE_FILE:\s*(FULL_WRITE|MODIFY)\s+([^\s]+)(?:\s+([^\s]+))?\s*', full_line, re.IGNORECASE)
        if not match:
            i += 1
            continue
        write_type, path_part, optional_hash_str = match.groups()
        write_type = write_type.upper().strip()
        path = path_part.strip().strip('"').strip("'")
        if not os.path.isabs(path):
            path = os.path.abspath(os.path.join(current_dir, path))

        if write_type == 'FULL_WRITE':
            if optional_hash_str is not None:
                # Invalid: skip the block
                i += 1
                while i < len(lines):
                    next_line_stripped = lines[i].strip()
                    if next_line_stripped.startswith('WRITE_FILE:'):
                        break
                    i += 1
                continue
            # Valid full write
            new_lines = []
            i += 1
            while i < len(lines):
                next_line_stripped = lines[i].strip()
                if next_line_stripped.startswith('WRITE_FILE:'):
                    break
                new_lines.append(lines[i])
                i += 1
            file_dict = {'path': path, 'type': 'full', 'start_hash': None, 'end_hash': None, 'new_lines': new_lines}
            files_list.append(file_dict)
        else:  # MODIFY
            if optional_hash_str is None:
                # Invalid: skip the block
                i += 1
                while i < len(lines):
                    next_line_stripped = lines[i].strip()
                    if next_line_stripped.startswith('WRITE_FILE:'):
                        break
                    i += 1
                continue
            hash_str = optional_hash_str.strip()
            parts = [p.strip() for p in hash_str.split(',')]
            if len(parts) != 2 or not parts[0] or not parts[1] or any(' ' in p for p in parts):
                # Invalid: skip the block
                i += 1
                while i < len(lines):
                    next_line_stripped = lines[i].strip()
                    if next_line_stripped.startswith('WRITE_FILE:'):
                        break
                    i += 1
                continue
            # Valid modify
            new_lines = []
            i += 1
            while i < len(lines):
                next_line_stripped = lines[i].strip()
                if next_line_stripped.startswith('WRITE_FILE:'):
                    break
                new_lines.append(lines[i])
                i += 1
            file_dict = {'path': path, 'type': 'modify', 'start_hash': parts[0], 'end_hash': parts[1], 'new_lines': new_lines}
            files_list.append(file_dict)
    return files_list

def apply_hash_based_replacements(path, ops, log_action):
    """
    For a single file, apply multiple hash-based modifications.
    ops: list of {'type': str, 'start_hash': str, 'end_hash': str, 'new_lines': list[str]}
    
    Optimized approach:
    1. Get full file content with ordered hashes
    2. Convert all hash ranges to line number ranges
    3. Check for overlaps (fail if found)
    4. Sort by line number and apply all replacements
    5. Construct new file
    
    Returns list of new lines or None if failed.
    Assumes get_hash_line_list preserves prefix/suffix spaces in ordered_lines.
    """
    # Check for full writes: take the last one if any
    last_full_lines = None
    for op in ops:
        if op['type'] == 'full':
            last_full_lines = op['new_lines']
    if last_full_lines is not None:
        log_action("Applying full write")
        return last_full_lines
    
    # Step 1: Get full file content with ordered hashes
    result = get_hash_line_list(path)
    if result is None:
        log_action(f"Failed to read hash content of {path}.")
        return None
    
    ordered_hashes, ordered_lines = result
    
    if len(ordered_lines) == 0:
        log_action(f"No lines found in {path}.")
        return None
    
    # Step 2: Convert all hash ranges to line number ranges
    line_ranges = []  # List of (start_line, end_line_inclusive, new_lines) tuples
    
    for op in ops:
        if op['type'] != 'modify':
            continue
            
        start_hash = op['start_hash']
        end_hash = op['end_hash']
        
        start_idx = None
        end_idx = None
        
        # Find start and end indices
        for i, h in enumerate(ordered_hashes):
            if start_hash == h and start_idx is None:
                start_idx = i
            if end_hash == h:
                end_idx = i
        
        if start_idx is None:
            log_action(f"Start hash not found for modify op on {path}: start_hash={start_hash}")
            return None
        
        if end_idx is None:
            log_action(f"End hash not found for modify op on {path}: end_hash={end_hash}")
            return None
        
        if start_idx > end_idx:
            log_action(f"Invalid range for {path}: start_idx={start_idx} > end_idx={end_idx}")
            return None
        
        # Store as (start_line, end_line_inclusive, new_lines)
        line_ranges.append((start_idx, end_idx, op['new_lines']))
    
    # Step 3: Check for overlaps
    # Sort by start line for efficient overlap detection
    sorted_ranges = sorted(line_ranges, key=lambda x: x[0])
    
    for i in range(len(sorted_ranges) - 1):
        current_start, current_end, _ = sorted_ranges[i]
        next_start, next_end, _ = sorted_ranges[i + 1]
        
        # Check if current range overlaps with next range
        if current_end >= next_start:
            log_action(f"Overlapping ranges detected in {path}: "
                      f"Range 1: lines {current_start}-{current_end}, "
                      f"Range 2: lines {next_start}-{next_end}")
            return None
    
    # Step 4: Apply all replacements by constructing new file
    new_lines = []
    current_pos = 0
    
    for start_idx, end_idx, replacement_lines in sorted_ranges:
        # Add lines before this replacement (preserves spaces)
        new_lines.extend(ordered_lines[current_pos:start_idx])
        
        # Add replacement lines (preserves spaces)
        new_lines.extend(replacement_lines)
        
        # Move position to after the replaced range
        current_pos = end_idx + 1
    
    # Add remaining lines after last replacement (preserves spaces)
    new_lines.extend(ordered_lines[current_pos:])
    
    # Step 5: Return constructed file
    log_action(f"Successfully applied {len(sorted_ranges)} replacements to {path}")
    return new_lines