"""Read one local metadata file and print editorial review candidates."""
import argparse
import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path


FIELDS = ("name", "tag", "series")
FILE_LIKE = re.compile(r"\.(?:jpe?g|png|img|webp|gif)$|^(?:NW-)?\d+$|^\d{4}\s+\S|^[0-9a-f]{32,}$", re.I)


def quote(text: str) -> str:
    # repr makes control characters and non-breaking spaces visible in the terminal.
    return repr(text if len(text) <= 80 else text[:77] + "…")


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 键重复 {quote(key)}")
        result[key] = value
    return result


def check_columns(columns, where):
    for column in columns:
        key = column.strip().lower()
        expected = "tag" if key == "tags" else key
        if expected in FIELDS and expected != column:
            raise ValueError(f"{where} 请把字段 {quote(column)} 改为 {quote(expected)}")


def json_rows(data):
    # A file in an import manifest may literally be named "data".
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        if data.keys() - {"data", "liked_ids", "total", "next_cursor"}:
            raise ValueError("data 数组与列表响应以外的字段混用，请单独提供记录数组")
        data = data["data"]
    if isinstance(data, list):
        rows = ((f"第 {index} 条", row) for index, row in enumerate(data, 1))
    elif isinstance(data, dict):
        rows = ((quote(filename), row) for filename, row in data.items())
    else:
        raise ValueError("JSON 需要记录数组、含 data 数组的列表响应或按文件名索引的清单")
    for where, row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"{where} 需要标注对象")
        check_columns(row, where)
        if isinstance(data, dict) and row.keys() - set(FIELDS):
            raise ValueError(f"清单 {where} 只能包含 name、tag、series")
        if row and row.keys().isdisjoint((*FIELDS, "id")):
            raise ValueError(f"{where} 缺少可识别的 name、tag、series 或 id")
        yield where, row


def csv_rows(source):
    reader = csv.reader(source, strict=True)
    header = next(reader, [])
    check_columns(header, "CSV 表头")
    if not set(header).intersection(FIELDS) or len(set(header)) != len(header):
        raise ValueError("CSV 表头不能重复，至少需要 name、tag、series 中的一列")
    last = reader.line_num
    for cells in reader:
        first, last = last + 1, reader.line_num
        if not cells:
            continue
        lines = str(first) if first == last else f"{first}–{last}"
        where = f"CSV 第 {lines} 行"
        if len(cells) != len(header):
            raise ValueError(f"{where} 列数与表头不符")
        row: dict[str, str | list[str] | None] = {}
        for field, text in zip(header, cells):
            if field == "tag":
                row[field] = re.split(r"[,，、]", text) if text else []
            elif field in ("name", "series"):
                row[field] = text or None
        yield where, row


def records(path: Path):
    suffix = path.suffix.lower()
    if suffix not in {".json", ".csv"} or not path.is_file():
        raise ValueError("请指定一个本地 .json 或 .csv 文件")
    with path.open(encoding="utf-8-sig", newline="") as source:
        if suffix == ".json":
            yield from json_rows(json.load(source, object_pairs_hook=unique_keys))
        else:
            yield from csv_rows(source)


def text_issues(text: str):
    if not 1 <= len(text.strip()) <= 40:
        yield "去首尾空白后应为 1–40 个字符"
    if text != text.strip():
        yield "首尾空白"
    if "  " in text or any(c != " " and c.isspace() for c in text):
        yield "连续空格或特殊空白"
    if any(unicodedata.category(c) in {"Cc", "Cf"} for c in text):
        yield "控制符或格式字符"


def folded_text(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return folded.replace("\u200b", "").replace("\ufeff", "")


def number_conflicts(words):
    """Compare suffixes within a stem. A change from 9 to 10 needs no padding."""
    groups = defaultdict(list)
    for word in words:
        if len(word) > 40:
            continue
        match = re.fullmatch(r"(.+?)([ _-]*)([0-9]+)", folded_text(word))
        if match and any(c.isalpha() for c in match[1]):
            groups["".join(match[1].split())].append((word, match[2], match[3]))
    for group in groups.values():
        first, separator, _ = group[0]
        padded = [item for item in group if item[2].startswith("0")]
        widest = max(padded, key=lambda item: len(item[2]), default=None)
        for item in group:
            if widest and len(item[2]) < len(widest[2]):
                left, right = sorted((widest, item), key=group.index)
                yield left[0], right[0], "编号补零不一致"
                break
        for word, sep, _ in group:
            if sep != separator:
                yield first, word, "编号分隔符不同"
                break


class Report:
    def __init__(self, limit: int):
        self.limit = limit
        self.total = 0
        self.counts: Counter[str] = Counter()
        self.examples: defaultdict[str, list[str]] = defaultdict(list)
        self.first: dict[str, dict[str, str]] = {field: {} for field in FIELDS}
        self.tags: Counter[str] = Counter()

    def note(self, section: str, detail: str):
        self.counts[section] += 1
        if self.counts[section] <= self.limit:
            self.examples[section].append(detail)

    def inspect(self, where: str, row: dict):
        self.total += 1
        for field in FIELDS:
            if field not in row:
                self.note(f"未提供 {field}", where)
                continue
            value = row[field]
            if field == "tag" and not isinstance(value, list):
                raise ValueError(f"{where} tag 需要字符串数组")
            if field == "tag" and not value:
                self.note("无标签 tag=[]", where)
                continue
            if field != "tag" and value is None:
                self.note(f"{field}=null", where)
                continue
            seen: dict[str, int] = {}
            for index, text in enumerate(value if field == "tag" else [value], 1):
                location = f"{where} {field}" + (f"[{index}]" if field == "tag" else "")
                if not isinstance(text, str):
                    raise ValueError(f"{location} 需要字符串")
                reasons = list(text_issues(text))
                word = text.strip()
                if field == "name" and FILE_LIKE.search(word):
                    reasons.append("疑似文件名或编号，核对是否有意保留")
                if reasons:
                    self.note("请核对文字", f"{location} {quote(text)}  {'、'.join(reasons)}")
                if not word:
                    continue
                self.first[field].setdefault(word, location)
                if field == "tag":
                    if word in seen:
                        self.note("同条记录内的重复标签", f"{location} {quote(text)} 与 tag[{seen[word]}] 重复")
                    else:
                        seen[word] = index
                        self.tags[word] += 1

    def compare(self, pairs):
        for field, words in self.first.items():
            variants: dict[str, str] = {}
            for word in words:
                key = "".join(folded_text(word).split())
                other = variants.setdefault(key, word)
                if key and word != other:
                    self.note("写法相近（忽略兼容字形、大小写和空白后相同）",
                              f"{words[other]} {quote(other)} 与 {words[word]} {quote(word)}")
            if field != "tag":
                for left, right, reason in number_conflicts(words):
                    self.note("请核对编号", f"{words[left]} {quote(left)} 与 {words[right]} {quote(right)}  {reason}")
        for left, right in pairs:
            if left in self.tags and right in self.tags:
                self.note("人工指定的疑似近义标签", f"{self.tag_summary(left)} 与 {self.tag_summary(right)}")
        for word, count in self.tags.most_common():
            self.note("标签分布（至少两条）" if count > 1 else "仅出现一次的标签", self.tag_summary(word))

    def tag_summary(self, word: str) -> str:
        return f"{quote(word)} {self.tags[word]} 条（首次见于 {self.first['tag'][word]}）"

    def show(self):
        print(f"共 {self.total} 条记录，{len(self.tags)} 种标签。名称、标签和合集都可选。仅供人工核对。")
        for section, total in self.counts.items():
            examples = self.examples[section]
            limit = f"，仅显示前 {len(examples)} 项" if total > len(examples) else ""
            print(f"\n{section}  {total} 项{limit}")
            for detail in examples:
                print(f"  {detail}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读检查奶蛙元数据，向终端输出人工复核建议")
    parser.add_argument("file", type=Path, help="UTF-8 JSON 或 CSV 文件")
    parser.add_argument("--limit", type=int, default=10, help="每组最多显示的条数，默认 10")
    parser.add_argument("--compare-tags", nargs=2, action="append", default=[], metavar=("甲", "乙"),
                        help="核对一对疑似近义标签，可多次指定")
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit 必须大于零")
    pairs = [(a.strip(), b.strip()) for a, b in args.compare_tags]
    if any(not a or not b or a == b for a, b in pairs):
        parser.error("--compare-tags 需要两个不同的非空标签")
    report = Report(args.limit)
    try:
        for where, row in records(args.file):
            report.inspect(where, row)
    except json.JSONDecodeError as exc:
        parser.error(f"JSON 格式错误，第 {exc.lineno} 行第 {exc.colno} 列")
    except RecursionError:
        parser.error("JSON 嵌套过深，请只提供标注清单或图片列表")
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    report.compare(pairs)
    report.show()


if __name__ == "__main__":
    main()
