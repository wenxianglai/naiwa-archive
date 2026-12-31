"""Validate a C1 package offline. ZIP member paths never become local paths."""
from hashlib import sha256
import json
import stat
from zipfile import ZIP_STORED, ZipFile

from PIL import Image

from admin.inbox import inspect_picture
from app.services.ingest import decode
from scripts.migration import LIMIT, unique_fields
from scripts.migration_preview import Catalog, Picture

REVISION = "pg_0019"
TOTAL_LIMIT = 4 * 1024**3
DOCUMENTS = {"catalog.json", "manifest.json", "checksums.json"}


def encode(data: dict) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def image_details(raw: bytes, label: str) -> tuple[str, int, int, str]:
    try:
        ext, image = decode(raw)
        with image:
            width, height = image.size
        signal, _, _ = inspect_picture(raw)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError(f"{label} 无法解码，请检查静态 JPEG 或 PNG 原图") from exc
    if signal is None:
        raise ValueError(f"{label} 无法读取")
    return ext, width, height, f"{signal:016x}"


def manifest_for(catalog: Catalog, revision: str) -> dict:
    items = catalog.items
    published = sum(p.id is not None for p in items)
    return {
        "format": "naiwa.migration", "version": 1, "source": catalog.source, "schemaRevision": revision,
        "exportedAt": catalog.exported_at, "items": len(items), "published": published,
        "waiting": len(items) - published, "includesInbox": catalog.includes_inbox,
        "includesDrafts": catalog.includes_drafts,
        "draftsMatched": sum(p.id is None and p.metadata is not None for p in items),
        "withHistory": sum(bool(p.previous or p.media_owner or p.incomplete_history) for p in items),
        "incompleteHistory": sum(p.incomplete_history for p in items),
    }


def image_bytes(archive: ZipFile, item: Picture) -> tuple[bytes, str]:
    """Check the original again at point of use, even after successful validation."""
    folder = "originals" if item.id is not None else "inbox"
    for ext in ("jpg", "png"):
        try:
            raw = archive.read(f"{folder}/{item.sha256}.{ext}")
        except KeyError:
            continue
        if sha256(raw).hexdigest() != item.sha256:
            raise ValueError(f"原图 SHA-256 不匹配：{item.sha256[:12]}")
        return raw, ext
    raise ValueError(f"缺少原图：{item.sha256[:12]}")


def validate(archive: ZipFile, *, written: dict[str, str] | None = None) -> Catalog:
    entries = archive.infolist()
    names = {info.filename for info in entries}
    if len(names) != len(entries) or not DOCUMENTS <= names:
        raise ValueError("迁移包缺少清单或含重复条目")
    if len(names) > 100_003 or sum(info.file_size for info in entries) > TOTAL_LIMIT:
        raise ValueError("迁移包超过 10 万张或 4 GiB，请分批导出")
    for info in entries:
        if (info.filename != info.orig_filename or info.flag_bits & 1 or info.compress_type != ZIP_STORED
                or info.file_size != info.compress_size or not 0 < info.file_size <= LIMIT
                or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)):
            raise ValueError("仅支持无压缩、无加密且单个文件不超过 64 MiB 的普通条目")

    docs = {name: archive.read(name) for name in DOCUMENTS}
    data = {name: json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields) for name, raw in docs.items()}
    document = data["catalog.json"]
    catalog = Catalog.model_validate(document)
    if not catalog.items or encode(data["manifest.json"]) != encode(manifest_for(catalog, REVISION)):
        raise ValueError(f"迁移包为空、清单不匹配或 Revision 不是 {REVISION}")

    expected = {name: sha256(docs[name]).hexdigest() for name in ("catalog.json", "manifest.json")}
    for item, record in zip(catalog.items, document["items"], strict=True):
        if (item.state not in ("published", "waiting") or item.issue or item.merged_into
                or (item.id is None and item.incomplete_history)):
            raise ValueError("迁移包仅接受完整的已上架或待审图片")
        if item.metadata:
            # Preview normalizes tags as a set. Import respects the original display order.
            tags = record["metadata"]["tag"]
            if sorted(tags) != item.metadata.tag:
                raise ValueError("标签重复或含多余空白")
            item.metadata.tag = tags
        raw, ext = image_bytes(archive, item)
        if image_details(raw, item.sha256[:12]) != (ext, item.width, item.height, item.dhash):
            raise ValueError(f"原图格式、尺寸或 dHash 不符：{item.sha256[:12]}")
        folder = "originals" if item.id is not None else "inbox"
        expected[f"{folder}/{item.sha256}.{ext}"] = item.sha256
    if names != expected.keys() | {"checksums.json"} or data["checksums.json"] != expected:
        raise ValueError("迁移包文件列表或 SHA-256 清单不匹配")
    if written is not None:
        # The exporter can additionally check the checksum document against its in-memory copy.
        expected["checksums.json"] = sha256(docs["checksums.json"]).hexdigest()
        if expected != written:
            raise ValueError("写入的内容与导出时的 SHA-256 不符")
    return catalog
