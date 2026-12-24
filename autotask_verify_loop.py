#!/usr/bin/env python3
import argparse
import sys
from sub_agent import SubAgent


def main():
    parser = argparse.ArgumentParser(description='Autotask Verify Loop: Run task, verify completeness independently, loop until complete.')
    parser.add_argument('--task', required=True, help='Initial task prompt (e.g., "write a hello.py"')
    parser.add_argument('--log-file', default='verify_loop.log', help='Log file')
    parser.add_argument('--max-iters', type=int, default=10, help='Max loop iterations')
    args = parser.parse_args()
    

    original_task = args.task
    current_prompt = original_task
    iteration = 0
    print('🚀 Starting Autotask Verify Loop')
    print(f'Original task: {original_task}')
    print('-' * 80)

    while iteration < args.max_iters:
        print(f'='*40 + f" ITERATION {iteration + 1}/{args.max_iters} " + '='*40)
        print(f'Current task prompt:\n{current_prompt}\n')
        
        # Task execution
        sub_agent = SubAgent()
        last_msg = sub_agent.run_task(current_prompt)
        print('📝 Task attempt LAST ASSISTANT MSG:')
        print(last_msg)
        print('-' * 80)
        
        # Verifier: Check completeness independently against original task, NO AI output as input.
        # Use test commands/checks only. Output ONLY "SUCCESS" or "FAIL".
        verifier_prompt = f"""Original task: {original_task}

Please INDEPENDENTLY use tools to CHECK COMPLETENESS of above task ONLY.

If confirmed the task is success: Respond EXACTLY format:"SUCCESS <explain a bit>"

Else: Respond EXACTLY format: "FAIL <explain a bit>"
"""

        print('🔍 Running VERIFIER...')
        verifier_msg = sub_agent.run_task(verifier_prompt)
        print('✅ Verifier LAST MSG:')
        print(verifier_msg)
        print('=' * 80)

        # Parse verifier response
        vmsg = verifier_msg.strip().upper()
        if vmsg.startswith('SUCCESS'):
            print('🎉 TASK VERIFIED COMPLETE! Quitting.')
            return  # Quit on success

        print('🔄 Task incomplete, looping without new prompt...')
        iteration += 1


    print(f'⚠️  Max iterations ({args.max_iters}) reached. Task incomplete.')
    sys.exit(1)  # Fail on max iters


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\n👋 Bye.')
        sys.exit(0)
    except Exception as e:
        print(f'Unexpected error: {e}', file=sys.stderr)
        sys.exit(1)