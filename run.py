#!/usr/bin/env python3
"""
Top-level entry point for Jetson Nano AI Vision Search Platform.

Usage:
    python run.py serve                     # Run web dashboard (Home + Search + Stream)
    python run.py serve --port 8080         # Run on custom port
    python run.py record                    # Manual video recording
    python run.py index                     # Bulk index dataset folder
    python run.py live --query-image <path> # Console live matching debug
"""
import os
import sys
from pathlib import Path

# Auto-bootstrap local virtual environment if invoked with system python
_project_root = Path(__file__).resolve().parent
_venv_python = _project_root / "venv" / "bin" / "python3"
if _venv_python.exists() and sys.executable != str(_venv_python) and not os.environ.get("_VENV_REEXEC"):
    os.environ["_VENV_REEXEC"] = "1"
    os.environ["VIRTUAL_ENV"] = str(_project_root / "venv")
    os.environ["PATH"] = f"{_project_root / 'venv' / 'bin'}:{os.environ.get('PATH', '')}"
    os.execv(str(_venv_python), [str(_venv_python)] + sys.argv)

from backend.cli import main

if __name__ == "__main__":
    main()
