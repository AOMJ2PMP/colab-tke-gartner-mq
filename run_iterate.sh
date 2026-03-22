#!/bin/bash
# run_iterate.sh — run full iteration outside Claude Code's I/O environment
# Usage: bash run_iterate.sh

cd "/Users/luxlu/Desktop/coding projects/GarnerMQContainer/gartner-mq-skill"

export PERPLEXITY_API_KEY=${PERPLEXITY_API_KEY:-"pplx-your-key-here"}

echo "Starting full iteration run at $(date)"
echo "Output → logs/run_iterate_stdout.log"

python3 scripts/mq_iterate.py --workers 4 \
  >> logs/run_iterate_stdout.log 2>&1

echo "Done at $(date)" >> logs/run_iterate_stdout.log
