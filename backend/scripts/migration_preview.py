"""Offline, directional comparison. Record IDs are local to their source."""
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.archive import Id, Label

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
SourceName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")]
State = Literal["published", "deleted", "merged", "waiting", "rejected"]
Issue = Literal["missing", "invalid", "checksum_mismatch"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class DefaultName(Strict):
    mode: Literal["default"]


class Annotation(Strict):
    name: Label | DefaultName | None
    tag: list[Label]
    series: Label | None

    @model_validator(mode="after")
    def check_text(self):
        for text in (self.name, self.series, *self.tag):
            if not isinstance(text, str):
                continue
            if "\x00" in text or text.startswith(("/", "\\", "~/")) or text[1:3] in (":\\", ":/"):
                raise ValueError("标注中含有路径或无效字符")
        self.tag = sorted(set(self.tag))
        return self


class Picture(Strict):
    id: Id | None
    sha256: Digest
    state: State
    metadata: Annotation | None
    width: int = Field(ge=0)
    height: int = Field(ge=0)
    dhash: str | None = Field(pattern=r"^[0-9a-f]{16}$")
    issue: Issue | None
    merged_into: Id | None = None
    media_owner: Id | None = None
    previous: list[Digest] = Field(default_factory=list)
    incomplete_history: bool = False

    @model_validator(mode="after")
    def check_state(self):
        if (self.id is None) != (self.state in ("waiting", "rejected")):
            raise ValueError("图片 ID 和审核状态不一致")
        if self.id is None and (self.previous or self.merged_into or self.media_owner):
            raise ValueError("Inbox 记录不能引用图库历史")
        if self.id and self.metadata is None:
            raise ValueError("缺少已收录图片的标注")
        if self.state != "waiting" and self.metadata and isinstance(self.metadata.name, DefaultName):
            raise ValueError("只有待审草稿可以沿用默认名称")
        if self.issue is None and not (self.width and self.height):
            raise ValueError("缺少原图尺寸")
        return self

    def ref(self, source: str) -> dict:
        return dict(source=source, id=self.id, sha256=self.sha256, state=self.state,
                    merged_into=self.merged_into, media_owner=self.media_owner, issue=self.issue)


class Catalog(Strict):
    format: Literal["naiwa.catalog"]
    version: int = Field(ge=1, le=1)
    source: SourceName
    exported_at: str
    includes_inbox: bool
    includes_drafts: bool
    items: list[Picture] = Field(max_length=100_000)

    @field_validator("exported_at")
    @classmethod
    def check_time(cls, value: str) -> str:
        if datetime.fromisoformat(value).tzinfo is None:
            raise ValueError("时间缺少时区")
        return value

    @model_validator(mode="after")
    def check_unique(self):
        ids = [p.id for p in self.items if p.id]
        if len(ids) != len(set(ids)) or len({p.sha256 for p in self.items}) != len(self.items):
            raise ValueError("来源 ID 或原图摘要重复")
        if any(p.id is None and p.metadata and (not self.includes_drafts or p.state != "waiting")
               for p in self.items):
            raise ValueError("清单未包含草稿或对应图片已退回")
        if not self.includes_inbox and (self.includes_drafts or len(ids) != len(self.items)):
            raise ValueError("清单范围与内容不一致")
        return self

    def header(self) -> dict:
        return dict(self.model_dump(exclude={"items"}), count=len(self.items),
                    fingerprint=sha256(self.model_dump_json().encode()).hexdigest())


class Index:
    def __init__(self, catalog: Catalog):
        self.ids = {p.id: p for p in catalog.items if p.id is not None}
        self.current = {p.sha256: p for p in catalog.items}
        self.merge_targets = {p.merged_into for p in catalog.items if p.merged_into is not None}
        self.history: dict[str, list[Picture]] = defaultdict(list)
        for p in catalog.items:
            for digest in sorted(set(p.previous)):
                self.history[digest].append(p)

    def incomplete(self, p: Picture) -> bool:
        target = self.ids.get(p.merged_into) if p.merged_into else None
        return (p.incomplete_history or (p.media_owner is not None and p.media_owner not in self.ids)
                or (p.state == "merged" and (target is None or target.state == "merged"))
                or (p.state != "merged" and p.merged_into is not None)
                or any(len(self.history[d]) > 1 or d in self.current for d in p.previous))

    def has_history(self, p: Picture) -> bool:
        return bool(p.previous or p.merged_into or p.media_owner or p.state in ("deleted", "merged")
                    or (p.id and p.id in self.merge_targets) or p.sha256 in self.history)

    def problems(self, p: Picture) -> list[str]:
        result = [str(p.issue)] if p.issue else []
        if self.incomplete(p):
            result.append("incomplete_history")
        return result

    def related(self, p: Picture) -> list[Picture]:
        matches = {}
        for digest in (p.sha256, *p.previous):
            for other in self.history.get(digest, []):
                matches[other.sha256] = other
            if digest in self.current:
                matches[digest] = self.current[digest]
        matches.pop(p.sha256, None)
        return list(matches.values())


LABELS = {
    "new": "新增候选", "identical": "相同原图", "metadata": "标注冲突", "id_collision": "同 ID 不同图",
    "state": "状态冲突", "history": "有关联历史", "incomplete_history": "历史不完整",
    "missing": "缺失原图", "invalid": "无法解码", "checksum_mismatch": "原图摘要不符",
    "similar": "疑似相似", "review": "需人工复核",
}


def compare(base: Catalog, incoming: Catalog) -> dict:
    if base.source == incoming.source:
        raise ValueError("两份清单的来源标识相同，请检查 --source")
    a, b = Index(base), Index(incoming)
    shown = [(int(p.dhash, 16), key) for key, p in a.ids.items()
             if p.state == "published" and not p.issue and p.dhash and p.dhash not in ("0"*16, "f"*16)]
    base_issues = [dict(p.ref(base.source), issues=issues) for p in base.items
                   if (issues := a.problems(p))]
    rows = []
    counts: Counter[str] = Counter()
    for p in incoming.items:
        match = a.current.get(p.sha256)
        collision = a.ids.get(p.id) if p.id else None
        history = a.related(p)
        flags = set(b.problems(p))
        differences = {}
        if collision and collision is not match:
            flags.add("id_collision")
        if match:
            flags.update(a.problems(match))
            if not p.issue and not match.issue:
                flags.add("identical")
            if match.state != p.state:
                flags.add("state")
            if p.metadata and match.metadata:
                original_fields = match.metadata.model_dump()
                for key, value in p.metadata.model_dump().items():
                    original = original_fields[key]
                    if original != value:
                        differences[key] = {"base": original, "incoming": value}
                if differences:
                    flags.add("metadata")
        if history or b.has_history(p) or (match and a.has_history(match)):
            flags.add("history")
        if (not match and not p.issue and p.state in ("published", "waiting")
                and not flags.intersection({"history", "incomplete_history"})):
            flags.add("new")

        # Same signal as Local Admin. A visual match never removes a new candidate.
        similar = None
        if not match and not p.issue and p.dhash and shown:
            bits = int(p.dhash, 16)
            if bits not in (0, 2**64 - 1):
                distance, nearest_id = min(((bits ^ h).bit_count(), key) for h, key in shown)
                if distance <= 6:
                    nearest = a.ids[nearest_id]
                    similar = dict(nearest.ref(base.source), distance=distance,
                                   width=nearest.width, height=nearest.height)
                    flags.add("similar")

        if flags == {"identical"} and p.state == "published":
            action = "reuse"
        elif flags == {"new"} and p.state == "published":
            action = "new"
        else:
            action = "review"
            flags.add("review")
        counts.update(flags)
        rows.append({
            "incoming": dict(p.ref(incoming.source), width=p.width, height=p.height),
            "matched": match.ref(base.source) if match else None,
            "collision": collision.ref(base.source) if collision and collision is not match else None,
            "related": [x.ref(base.source) for x in history],
            "similar": similar, "differences": differences, "flags": sorted(flags),
            "suggestion": action, "proposed_base_id": match.id if match and action == "reuse" else None,
        })
    return {"format": "naiwa.migration-preview", "version": 1,
            "base": base.header(), "incoming": incoming.header(),
            "counts": {key: counts[key] for key in LABELS}, "base_issues": base_issues, "rows": rows}
