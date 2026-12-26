"""在装有模型依赖的 Python 中生成示例图库索引，或导出已有图库的联想词。"""
import argparse
from hashlib import sha256
from importlib import import_module
from io import BytesIO
import json
import os
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[2]


def demo_changed(models: Path, index: Path) -> bool:
    frontend = PROJECT / "frontend"
    library = frontend / "demo/library.json"
    pictures = json.loads(library.read_text("utf8"))["pictures"]
    inputs = [library, frontend / "demo/search.json", Path(__file__),
              models / "scripts/search.py", models / "scripts/suggest.py",
              models / "model/search.pt", models / "model/suggest.pt",
              models / "data/search_typed.json", models / "data/search_pinyin.json"]
    inputs.extend(frontend / f"public/images/naiwa-{pic['id']:02d}.webp" for pic in pictures)
    outputs = [index, index.with_suffix(".json"), index.with_suffix(".cpu")]
    if not all(path.is_file() for path in outputs):
        return True
    return max(path.stat().st_mtime_ns for path in inputs) > min(path.stat().st_mtime_ns for path in outputs)


def demo_pictures():
    from PIL import Image

    frontend = PROJECT / "frontend"
    demo = frontend / "demo"
    pictures = json.loads((demo / "library.json").read_text("utf8"))["pictures"]
    extra = json.loads((demo / "search.json").read_text("utf8"))
    paragraphs = {}
    for pic in pictures:
        number, name = pic["id"], pic["name"]
        filename = f"naiwa-{number:02d}.webp"
        # 与 frontend/demo/library.py 的 as_jpeg 保持一致。
        buf = BytesIO()
        with Image.open(frontend / "public/images" / filename) as image:
            image.convert("RGB").save(buf, "JPEG", quality=90)
        also = extra.get(str(number), [])
        shows = [name, name.removesuffix("奶蛙"), *pic["tag"], pic["series"], *also]
        paragraphs[filename] = dict(zh=name, tag=pic["tag"], series=pic["series"], also=also,
                                    shows=list(dict.fromkeys(shows)), sha256=sha256(buf.getvalue()).hexdigest())
    return paragraphs


def compile_cpu(engine, search, torch, target):
    """只编译单条、无填充的查询。分词和图片排序仍由原模型代码处理。"""
    ids, mask = search.batch(engine.tok, ["我太生气了"], search.LONGEST)
    with torch.no_grad():
        words, whole = engine.net(ids, mask)
        compare = (words, mask.float(), whole, engine.words[:1], engine.mask[:1], engine.whole[:1])
        traced = torch.jit.trace_module(engine.net, {"forward": (ids, mask), "compare": compare}, check_trace=False)
        net = torch.jit.freeze(traced, preserved_attrs=["compare"])
        for query in ("艺", "累成狗", "我快要气死了", "tired", "猫咪" * 50):
            batch = search.batch(engine.tok, [query], search.LONGEST)
            torch.testing.assert_close(net(*batch), engine.net(*batch))
        original = engine.net
        queries = ["车窗外面下雨了", "我要累死了", "笑死我了啊", "生气"]
        expected = [engine.find(q) for q in queries]
        engine.net = net
        if [engine.find(q) for q in queries] != expected:
            raise ValueError("编译前后搜索结果不一致")
        engine.net = original
    tokens = engine.tok.get_vocab()
    vocab = sorted(tokens, key=tokens.get)
    meta = dict(vocab=vocab, simple=engine.simple, stamp=engine.stamp, letters=engine.letters_count)
    temp = target.with_suffix(".building")
    torch.jit.save(net, str(temp), _extra_files={"meta.json": json.dumps(meta)})
    temp.replace(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=PROJECT / ".naiwa-search")
    parser.add_argument("--export", action="store_true", help="导出已有 search_index.pt，不操作示例图库")
    parser.add_argument("--compile", action="store_true", help="编译 CPU 查询，缩短首次搜索的等待时间")
    parser.add_argument("--if-changed", action="store_true", help="示例图和模型未变化时跳过构建")
    args = parser.parse_args()
    models = args.models.resolve()
    index = models / "review" / ("search_index.pt" if args.export else "demo.pt")
    if args.if_changed and not args.export and not demo_changed(models, index):
        return
    os.environ["HF_HUB_OFFLINE"] = "1"
    sys.path.insert(0, str(models / "scripts"))
    import search

    torch = import_module("torch")
    torch.set_num_threads(2)
    if args.export:
        engine = search.Searcher(index)
    else:
        engine = search.Searcher(None)
        pictures = demo_pictures()
        engine.add(pictures)
        engine.predict(pictures, json.loads(search.TYPED.read_text("utf8")))
        engine.save(index)
    rows = [{k: row[k] for k in ("text", "likely", "sha256")}
            for row in engine.suggester.rows if row.get("sha256")]
    if not rows:
        sys.exit("索引没有关联原图，请提供原文件并重新建索引。")
    data = dict(rows=rows, simple=engine.simple, emoji=search.EMOJI)
    output = index.with_suffix(".json")
    temp = output.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf8")
    temp.replace(output)
    print(f"{output}，{len(engine.items)} 张图片，{len(rows)} 条联想词")
    if args.compile:
        compile_cpu(engine, search, torch, index.with_suffix(".cpu"))


if __name__ == "__main__":
    main()
