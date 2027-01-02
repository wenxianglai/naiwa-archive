"""索引脚本和 API 共用的搜索模型目录与文件。独立建索引无需安装后端依赖。"""
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SearchModels:
    root: Path
    light: bool

    def index(self, *, demo: bool) -> Path:
        if self.light:
            name = "student_demo.npz" if demo else "student_search_index.npz"
        else:
            name = "demo.pt" if demo else "search_index.pt"
        return self.root / "review" / name

    def inputs(self) -> list[Path]:
        files = ["scripts/suggest.py", "data/search_typed.json", "data/search_pinyin.json"]
        if self.light:
            files.extend(["scripts/student_search.py", "scripts/student_core.py", "scripts/gallery_check.py",
                          "model/student/search.onnx", "model/gallery.json"])
        else:
            files.extend(["scripts/search.py", "model/search.pt", "model/suggest.pt"])
        return [self.root / name for name in files]


def configured_models(project: Path, directory: Path | None = None, *, light: bool = False) -> tuple[SearchModels, str]:
    from app.database import setting
    from app.light_models import light_python

    student = setting("NAIWA_LIGHT_MODELS")
    root = directory or project / Path(student or setting("NAIWA_SEARCH_MODELS", ".naiwa-search")).expanduser()
    models = SearchModels(root.resolve(), light or bool(student))
    python = setting("NAIWA_SEARCH_PYTHON")
    if not python:
        python = light_python(models.root) if models.light else setting("NAIWA_DEV_PYTHON") or "python"
    return models, python
