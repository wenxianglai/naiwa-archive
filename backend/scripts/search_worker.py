"""只接受父进程的逐行 JSON 请求。标准输出只写图片摘要。"""
from importlib import import_module
import json
import os
from pathlib import Path
import sys


def load(index: Path):
    if index.suffix == ".npz":
        from student_search import Searcher

        return Searcher(index)
    import search

    torch = import_module("torch")
    torch.set_num_threads(2)

    class CpuSearcher(search.Searcher):
        def __init__(self):
            extra = {"meta.json": ""}
            self.net = torch.jit.load(str(index.with_suffix(".cpu")), map_location="cpu", _extra_files=extra)
            meta = json.loads(extra["meta.json"])
            data = torch.load(index, map_location="cpu", weights_only=True)
            if data["stamp"] != meta["stamp"]:
                raise ValueError("模型与索引版本不同")
            self.tok = search.tokenizer(meta["vocab"])
            self.simple, self.letters_count = meta["simple"], meta["letters"]
            self.device, self.items = "cpu", data["items"]
            self.ready()

    if index.with_suffix(".cpu").is_file():
        try:
            return CpuSearcher()
        except (OSError, ValueError, KeyError, RuntimeError, EOFError, TypeError):
            # 编译缓存损坏时仍可用原模型和同一图库索引。
            pass
    return search.Searcher(index)


def main():
    index = Path(sys.argv[1])
    os.environ["HF_HUB_OFFLINE"] = "1"
    sys.path.insert(0, str(index.parents[1] / "scripts"))
    engine = load(index)
    for line in sys.stdin:
        query = json.loads(line)
        matches = engine.find(query, n=100)
        print(json.dumps([item["sha256"] for item in matches if item.get("sha256")]), flush=True)


if __name__ == "__main__":
    main()
