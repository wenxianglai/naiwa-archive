"""管理端与批处理脚本共用同一套轻量权重和独立推理环境。"""
import os
from pathlib import Path
import sys

from app.database import PROJECT, setting


def _python(models: Path) -> Path:
    return models / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def light_models() -> Path | None:
    bundled = PROJECT / "models/light"
    local = PROJECT / ".naiwa-light"
    default = ""
    if _python(bundled).is_file():
        default = str(bundled)
    elif local.is_dir():
        default = str(local)
    directory = setting("NAIWA_LIGHT_MODELS", default)
    return (PROJECT / Path(directory).expanduser()).resolve() if directory else None


def light_python(models: Path) -> str:
    python = _python(models)
    return str(python) if python.is_file() else sys.executable
