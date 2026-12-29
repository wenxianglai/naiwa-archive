"""轻量模型使用独立的 Python 3.12 环境，后端可继续使用 3.11。"""
import os
from pathlib import Path
import sys


def light_python(models: Path) -> str:
    python = models / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(python) if python.is_file() else sys.executable
