#!/usr/bin/env python3

import sys
import os
import argparse

try:
    import tiktoken
except ImportError:
    print("Missing dependency: tiktoken")
    print("Install with: pip install tiktoken")
    sys.exit(1)


def estimate_tokens(text: str, model: str = "gpt-4o") -> int:
    """
    Estimate token count for a given string using OpenAI tokenization.
    """
    encoding = tiktoken.encoding_for_model(model)
    tokens = encoding.encode(text)
    return len(tokens)


if __name__ == "__main__":
    # Set up argument parser
    parser = argparse.ArgumentParser(
        description='Estimate token count in a text file. Default file is tokens.txt in current directory.'
    )
    parser.add_argument(
        'file',
        nargs='?',
        default='tokens.txt',
        help='Path to the text file to analyze (default: tokens.txt)'
    )
    parser.add_argument(
        '-m', '--model',
        default='gpt-4o',
        help='Model to use for tokenization (default: gpt-4o)'
    )
    
    args = parser.parse_args()
    
    # Check if file exists
    if not os.path.exists(args.file):
        print(f"Error: File '{args.file}' not found.")
        print(f"Current directory: {os.getcwd()}")
        sys.exit(1)
    
    # Read the file
    try:
        with open(args.file, 'r', encoding='utf-8') as f:
            input_text = f.read()
    except Exception as e:
        print(f"Error reading file '{args.file}': {e}")
        sys.exit(1)
    
    if not input_text.strip():
        print(f"Warning: File '{args.file}' is empty or contains only whitespace.")
        sys.exit(0)
    
    token_count = estimate_tokens(input_text, model=args.model)
    print(f"File: {args.file}")
    print(f"Model: {args.model}")
    print(f"Estimated token count: {token_count}")
    
    # Print approximate cost estimates for common models
    print("\nApproximate cost estimates:")
    print("Note: These are rough estimates based on OpenAI pricing as of early 2025")
    print("- 1000 tokens ≈ 750-1000 words")
    
    if "gpt-4" in args.model.lower():
        cost_per_1k = 0.01  # Approximate cost per 1K tokens for GPT-4
    elif "gpt-3.5" in args.model.lower():
        cost_per_1k = 0.001  # Approximate cost per 1K tokens for GPT-3.5
    else:
        cost_per_1k = 0.01  # Default to GPT-4 rate
    
    estimated_cost = (token_count / 1000) * cost_per_1k
    print(f"Estimated cost: ${estimated_cost:.4f} (at ~${cost_per_1k}/1K tokens)")