"""从当前提交生成独立发布服务的 Docker 构建目录，不读取本地部署配置。"""

import argparse
from pathlib import Path
import re
import ssl
import subprocess

from pack import OVERLAYS

ROOT = Path(__file__).resolve().parents[2]


def sources():
    yield "wrangler.toml", "worker-template.toml"
    for name in (
        "requirements.txt",
        "requirements-access.txt",
        "requirements-dev.txt",
        "requirements-publisher.txt",
    ):
        yield f"backend/{name}", name
    yield "deploy/cloud/pack.py", "pack.py"
    for name in ("Dockerfile", "railway.toml", "ship.py"):
        yield f"deploy/cloud/release/{name}", name
    for service, files in OVERLAYS.items():
        for name in files:
            yield f"deploy/cloud/{service}/{name}", f"{service}/{name}"


def public_ca(path: Path) -> bytes:
    pem = path.read_text(encoding="ascii").strip()
    if not re.fullmatch(
        r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+\n-----END CERTIFICATE-----", pem
    ):
        raise ValueError("只接受单张 PEM 格式的公共 CA 证书")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=pem)
    if context.cert_store_stats()["x509_ca"] != 1:
        raise ValueError("需要 CA 证书")
    return (pem + "\n").encode("ascii")


def prepare(output: Path, ca: Path) -> str:
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)

    if output.resolve().is_relative_to(ROOT) or ca.resolve().is_relative_to(ROOT):
        raise ValueError("输出目录和证书路径均应位于工作区外")
    if git("status", "--porcelain"):
        raise ValueError("请先切换到干净的工作区")
    sha = git("rev-parse", "--verify", "HEAD").decode().strip()
    files = {name: git("show", f"{sha}:{source}") for source, name in sources()}
    files["anchor.txt"] = (sha + "\n").encode()
    files["admin/deploy/prod-ca-2021.crt"] = public_ca(ca)
    output.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        target = output / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(data)
    return sha


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ca", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(prepare(args.output, args.ca))
