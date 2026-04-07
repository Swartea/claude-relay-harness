#!/usr/bin/env python3
"""Wrapper script for the packaged CLI entrypoint."""

from __future__ import annotations

from core.cli import main


if __name__ == "__main__":
    raise SystemExit(main())
