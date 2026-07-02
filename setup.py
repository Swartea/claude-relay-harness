"""Setup script for Agent Relay Harness package."""

from setuptools import setup, find_packages
from pathlib import Path

project_root = Path(__file__).parent
readme = (project_root / "README.md").read_text()

setup(
    name="agent-relay-harness",
    version="1.0.0",
    description="Repository-scoped relay harness for long-running coding sessions",
    long_description=readme,
    long_description_content_type="text/markdown",
    author="Agent Team",
    python_requires=">=3.9",
    packages=find_packages(),
    install_requires=[
        "psutil>=5.9.0",
    ],
    extras_require={
        "dev": [
            "pytest>=7.0.0",
            "pytest-asyncio>=0.21.0",
            "black>=23.0.0",
            "mypy>=1.0.0",
        ],
    },
    entry_points={
        "console_scripts": [
            "agent-relay=core.cli:main",
        ],
    },
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
    ],
)
