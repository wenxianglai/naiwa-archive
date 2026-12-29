"""生成示例或真实图库的搜索索引，或导出已有索引的联想词。"""
import argparse
from hashlib import sha256
from importlib import import_module
from io import BytesIO
import json
import os
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "backend"))

from app.services.search_models import SearchModels


def demo_changed(models: SearchModels, index: Path, compile_cpu: bool) -> bool:
    frontend = PROJECT / "frontend"
    library = frontend / "demo/library.json"
    pictures = json.loads(library.read_text("utf8"))["pictures"]
    inputs = [library, frontend / "demo/search.json", Path(__file__), *models.inputs()]
    inputs.extend(frontend / f"public/images/naiwa-{pic['id']:02d}.webp" for pic in pictures)
    outputs = [index, index.with_suffix(".json")]
    if compile_cpu:
        outputs.append(index.with_suffix(".cpu"))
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
    parser.add_argument("--models", type=Path)
    parser.add_argument("--light", action="store_true", help="使用轻量 ONNX 模型和独立的 .npz 索引")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--export", action="store_true", help="导出已有真实图库索引的联想词，不操作示例图库")
    source.add_argument("--real", action="store_true", help="用后端 Python 读取 PostgreSQL 图库，调用模型 Python 构建索引")
    source.add_argument("--archive-input", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--compile", action="store_true", help="编译 CPU 查询，轻量模型忽略此选项")
    parser.add_argument("--if-changed", action="store_true", help="图片、描述和模型未变化时跳过构建")
    args = parser.parse_args()
    if args.real:
        from scripts.search_archive import build_archive

        build_archive(args.models, args.compile, args.if_changed, light=args.light)
        return
    student = os.environ.get("NAIWA_LIGHT_MODELS")
    root = args.models or PROJECT / Path(student or ".naiwa-search").expanduser()
    models = SearchModels(root.resolve(), args.light or bool(student))
    compile_requested = args.compile and not models.light
    index = args.archive_input or models.index(demo=not args.export)
    if args.if_changed and not args.export and not args.archive_input and not demo_changed(models, index, compile_requested):
        return
    os.environ["HF_HUB_OFFLINE"] = "1"
    sys.path.insert(0, str(models.root / "scripts"))
    search = import_module("student_search" if models.light else "search")
    if not models.light:
        torch = import_module("torch")
        torch.set_num_threads(2)
    archive = json.load(sys.stdin) if args.archive_input else None
    if args.export:
        engine = search.Searcher(index)
    else:
        engine = search.Searcher(None)
        pictures = archive["pictures"] if archive else demo_pictures()
        engine.add(pictures)
        engine.predict(pictures, json.loads(search.TYPED.read_text("utf8")))
        engine.save(index)
    rows = [{k: row[k] for k in ("text", "likely", "sha256")}
            for row in engine.suggester.rows if row.get("sha256")]
    if not rows:
        sys.exit("索引没有关联原图，请提供原文件并重新建索引。")
    data = dict(rows=rows, simple=engine.simple, emoji=search.EMOJI)
    if archive:
        data["archive"] = archive["archive"]
    output = index.with_suffix(".json")
    temp = output.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf8")
    temp.replace(output)
    print(f"{output.name}，{len(engine.items)} 张图片，{len(rows)} 条联想词")
    if compile_requested:
        compile_cpu(engine, search, torch, index.with_suffix(".cpu"))


if __name__ == "__main__":
    main()
