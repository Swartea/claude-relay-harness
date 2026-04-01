#!/bin/bash
# Run the repository harness CLI

cd "$(dirname "$0")"
python3 main.py "$@"
