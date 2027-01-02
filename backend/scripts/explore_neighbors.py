"""只读比较在架图片的缓存特征，给探索页生成相似编号表。"""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile

import numpy as np
from sqlalchemy import select

from app.database import PROJECT, database
from app.models import ArchiveItem

OUTPUT = PROJECT / "frontend/src/data/explore-neighbors.generated.json"
THRESHOLD = 0.60


def model_version(models: Path) -> str:
    # 与模型 Similar.version 一致，避免混用不同版本的特征。
    config = json.loads((models / "model/gallery.json").read_text("utf8"))
    files = [models / "model/similar.pt", models / config["weights"]]
    return sha256(b"".join(sha256(path.read_bytes()).digest() for path in files)).hexdigest()


def neighbors(features: dict[int, bytes]) -> dict[int, list[int]]:
    if not features:
        return {}

    ids = np.array(sorted(features))
    vectors = np.stack([np.frombuffer(features[int(i)], np.float32) for i in ids])
    if not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=0.001):
        raise ValueError("相似图片特征无效，请先更新缓存")
    result = {}
    # 分块计算点积。网页双向检查，每对只需保存一次。
    for start in range(0, len(ids), 256):
        scores = vectors[start:start + 256] @ vectors.T
        for i, row in enumerate(scores, start):
            matches = ids[:i][row[:i] >= THRESHOLD]
            if len(matches):
                result[int(ids[i])] = matches.tolist()
    return result


def export(engine, cache: Path, version: str, output: Path) -> None:
    with engine.connect() as conn:
        if engine.dialect.name == "postgresql":
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        stmt = select(ArchiveItem.sha256, ArchiveItem.id).where(ArchiveItem.visible("static"))
        visible = dict(conn.execute(stmt).all())
    features: dict[int, bytes] = {}
    if visible:
        with closing(sqlite3.connect(cache.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute("SELECT name, theme FROM pictures WHERE version = ?", (version,))
            features = {visible[name]: data for name, data in rows if name in visible}
    pairs = neighbors(features)
    data = json.dumps(pairs, separators=(",", ":")) + "\n"
    if not output.exists() or output.read_text("utf8") != data:
        with NamedTemporaryFile("w", encoding="utf8", dir=output.parent, delete=False) as temp:
            temp.write(data)
        Path(temp.name).replace(output)
    print(f"探索页相似图片：已匹配 {len(features)} / {len(visible)} 张，共 {sum(map(len, pairs.values()))} 对")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=PROJECT.parent / "naiwa-yolo-model")
    parser.add_argument("--looks", type=Path, default=PROJECT / "inbox/.similar.db")
    args = parser.parse_args()
    engine = database()
    try:
        export(engine, args.looks, model_version(args.models), OUTPUT)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
