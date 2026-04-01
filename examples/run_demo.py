#!/usr/bin/env python3
"""Quick start script for the demo agent."""

import sys
from pathlib import Path

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from examples.demo_agent import run_demo

if __name__ == "__main__":
    print("=" * 60)
    print("DEMO AGENT - Infinite Running")
    print("=" * 60)
    run_demo()
