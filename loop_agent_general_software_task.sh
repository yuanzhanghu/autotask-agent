#!/bin/bash

# Configuration variables (defaults)
WORKDIR="$(cd "$(dirname "$0")" && pwd)"
TARGET_AGENT="software_developer"
LOG_FILE="autotask_task_loop.log"
ITERATION=1
FULL_TASK=""
COUNT=""  # empty means loop forever

# Parse command-line arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --workdir)
            WORKDIR="$2"
            shift 2
            ;;
        --task)
            FULL_TASK="$2"
            shift 2
            ;;
        --count)
            COUNT="$2"
            shift 2
            ;;
        *)
            echo "Unknown option: $1"
            echo "Usage: $0 [--workdir <dir>] [--task <task>] [--count <n>]"
            exit 1
            ;;
    esac
done

# Validate required arguments
if [ -z "$FULL_TASK" ]; then
    echo "Error: --task is required."
    echo "Usage: $0 --task \"<task description>\" [--workdir <dir>] [--count <n>]"
    exit 1
fi

if [ -n "$COUNT" ] && ! [[ "$COUNT" =~ ^[0-9]+$ ]]; then
    echo "Error: --count must be a positive integer."
    exit 1
fi

echo "Starting task loop for $TARGET_AGENT system prompt" | tee -a "$LOG_FILE"
echo "Workdir: $WORKDIR" | tee -a "$LOG_FILE"
echo "Task: $FULL_TASK" | tee -a "$LOG_FILE"
echo "Count: ${COUNT:-infinite (loop forever)}" | tee -a "$LOG_FILE"
echo "Log file: $LOG_FILE" | tee -a "$LOG_FILE"

while true; do
    echo -e "\n===================== Starting task run ITERATION $ITERATION at $(date)=====================" | tee -a "$LOG_FILE"
    rm -rf go_reverse_proxy/
    
    # Execute autotask_new.py with correct supported parameters
    python3 autotask_new.py \
        --thinking \
        --workdir "$WORKDIR" \
        --task "$FULL_TASK" \
        2>&1 | tee -a "$LOG_FILE"
    
    # Increment iteration counter
    ITERATION=$((ITERATION + 1))
    
    # Check if we've reached the count limit
    if [ -n "$COUNT" ] && [ "$ITERATION" -gt "$COUNT" ]; then
        echo "Completed $COUNT iterations. Exiting loop." | tee -a "$LOG_FILE"
        break
    fi
    
    # Wait 100 seconds before next run to avoid resource exhaustion
    echo "Waiting 100 seconds before next iteration..." | tee -a "$LOG_FILE"
    sleep 100
done
