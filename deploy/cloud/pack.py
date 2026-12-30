"""仅复制发布需要的源码、构建结果与运行时配置。"""

from pathlib import Path
import shutil
import hashlib

ROOT = Path(__file__).resolve().parent

OVERLAYS = {
    "admin": (
        "Dockerfile",
        "railway.toml",
        "launch.sh",
        "supervise.py",
        "cloud_backup.py",
        "bootstrap.py",
        "avatar_transfer.py",
    ),
    "api": ("app/cloud_entry.py",),
}


def copy(src, dest):
    if src.is_symlink() or not src.is_file():
        raise ValueError("invalid source")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)


def package(src, target, svc):
    if svc not in ("admin", "api", "publisher"):
        raise ValueError(svc)
    target.mkdir(parents=True, exist_ok=False)
    paths = ["requirements.txt", "requirements-publisher.txt", "app/services/seed.json"]
    sections = ["app"]
    if svc == "admin":
        paths += ["requirements-access.txt"]
        sections += ["admin", "scripts"]
        for p in (src / "admin/dist").rglob("*"):
            if p.is_file():
                paths.append(p.relative_to(src).as_posix())
        if "admin/dist/index.html" not in paths:
            raise RuntimeError("admin assets missing")
    else:
        paths += [
            ".dockerignore",
            "Dockerfile.railway",
            "scripts/search_worker.py",
            "scripts/publish_r2.py",
            "deploy/start-api.sh",
            "railway.publisher.toml" if svc == "publisher" else "railway.toml",
        ]
    for part in sections:
        paths.extend(p.relative_to(src).as_posix() for p in (src / part).rglob("*.py"))
    for name in paths:
        source = src / name
        if not source.resolve().is_relative_to(src.resolve()):
            raise ValueError("path escaped")
        copy(source, target / ("railway.toml" if name == "railway.publisher.toml" else name))
    for name in OVERLAYS.get(svc, ()):
        copy(ROOT / svc / name, target / name)
    copy(ROOT / "admin/deploy/prod-ca-2021.crt", target / "deploy/prod-ca-2021.crt")
    if svc != "admin":
        with (target / ".dockerignore").open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n!deploy/prod-ca-2021.crt\n")
        with (target / "Dockerfile.railway").open("a", encoding="utf-8", newline="\n") as f:
            f.write("\nCOPY deploy/prod-ca-2021.crt deploy/\n")
    if svc == "api":
        launch = target / "deploy/start-api.sh"
        script = launch.read_text(encoding="utf-8")
        if script.count("app.production:create_production") != 1:
            raise ValueError("API launcher")
        launch.write_text(
            script.replace("app.production:create_production", "app.cloud_entry:create_app"),
            encoding="utf-8", newline="\n",
        )
    h = hashlib.sha256()
    for p in sorted(target.rglob("*"), key=lambda path: path.relative_to(target).parts):
        if p.is_file():
            h.update(
                p.relative_to(target).as_posix().encode()
                + b"\0"
                + hashlib.sha256(p.read_bytes()).digest()
            )
    return h.hexdigest()


if __name__ == "__main__":
    import sys

    for svc in sys.argv[3:]:
        print(svc, package(Path(sys.argv[1]), Path(sys.argv[2]) / svc, svc))
