import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.metadata_quality.check import main


class QualityTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_cli(self, data, *args, suffix=".json", error=False):
        path = self.folder / ("sample" + suffix)
        if not isinstance(data, str):
            data = json.dumps(data, ensure_ascii=False)
        path.write_text(data, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            if error:
                with self.assertRaises(SystemExit) as raised:
                    main([str(path), *args])
                self.assertEqual(raised.exception.code, 2)
                self.assertEqual(out.getvalue(), "")
                return err.getvalue()
            main([str(path), *args])
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(path.read_text(encoding="utf-8"), data)
        return out.getvalue()

    def test_manifest_never_opens_filenames_and_distinguishes_missing_fields(self):
        manifest: dict[str, dict[str, object]] = {
            "data": {}, "10.img": {"name": None, "series": None, "tag": []},
        }
        with patch.object(Path, "open", autospec=True, side_effect=Path.open) as opened:
            result = self.run_cli(manifest)
        self.assertTrue(all(call.args[0] == self.folder / "sample.json" for call in opened.call_args_list))
        for key in ("name", "series", "tag"):
            self.assertIn(f"未提供 {key}  1 项\n  'data'", result)
        for key in ("name=null", "series=null", "tag=[]"):
            self.assertIn(f"{key}  1 项\n  '10.img'", result)
        self.assertNotIn("请核对", result)

    def test_tag_counts_and_order_on_one_api_page(self):
        page = {"total": 42, "next_cursor": "opaque", "data": [
            {"id": 9, "name": "等雨停", "tag": ["等车", "雨", " 等车 ", "雨鞋"]},
            {"id": 8, "name": "等雨停", "tag": ["雨", "雨鞋", "长椅"]},
        ]}
        result = self.run_cli(page)
        self.assertIn("共 2 条记录，4 种标签", result)
        self.assertIn("第 1 条 tag[3] ' 等车 ' 与 tag[1] 重复", result)
        self.assertIn("首尾空白", result)
        self.assertLess(result.index("'雨' 2 条"), result.index("'雨鞋' 2 条"))
        self.assertLess(result.index("'等车' 1 条"), result.index("'长椅' 1 条"))
        self.assertNotIn("写法相近", result)

    def test_variants_are_field_local_and_do_not_change_counts(self):
        result = self.run_cli([
            {"name": "下  雨", "tag": ["Ａ组", "雨\u200b天"], "series": "河 畔"},
            {"name": "河畔", "tag": ["a组", "雨天"], "series": "河畔"},
        ])
        self.assertIn("4 种标签", result)
        self.assertIn("连续空格", result)
        self.assertIn(r"雨\u200b天'  控制符", result)
        self.assertIn("tag[1] 'Ａ组' 与 第 2 条 tag[1] 'a组'", result)
        self.assertIn("tag[2] '雨\\u200b天' 与 第 2 条 tag[2] '雨天'", result)
        self.assertIn("series '河 畔' 与 第 2 条 series '河畔'", result)
        self.assertNotIn("name '河畔' 与", result)

    def test_review_numbers_without_assuming_missing_ids(self):
        result = self.run_cli([
            {"name": "等车-9", "series": "雨天01"},
            {"name": "等车-10", "series": "雨天2"},
            {"name": "0004 雨.jpg", "series": "游园-1"},
            {"name": "NW-000004", "series": "游园2"},
        ])
        self.assertEqual(result.count("疑似文件名或编号"), 2)
        self.assertIn("'雨天01' 与 第 2 条 series '雨天2'  编号补零不一致", result)
        self.assertIn("编号分隔符不同", result)
        self.assertNotIn("等车", result)

    def test_mixed_padding_respects_input_order_and_ignores_zero_width_spaces(self):
        result = self.run_cli([
            {"name": "春游01", "series": "雨天09"},
            {"name": "春游００\u200b２", "series": "雨天10"},
        ])
        self.assertIn(r"'春游01' 与 第 2 条 name '春游００\u200b２'  编号补零不一致", result)
        self.assertNotIn("雨天", result)

    def test_padding_and_separator_conflicts_in_one_group(self):
        result = self.run_cli([{"name": name} for name in ("放学01", "放学2", "放学3", "放学-4")])
        self.assertIn("'放学2'  编号补零不一致", result)
        self.assertIn("'放学-4'  编号分隔符不同", result)
        self.assertIn("请核对编号  2 项", result)

    def test_csv_multiline_locations_and_ignored_extra_fields(self):
        result = self.run_cli('name,tag,note\n"雨\n夜",候车,批注\n\n等车,黄伞,批注\n', suffix=".csv")
        self.assertIn("CSV 第 2–3 行 name", result)
        self.assertIn("CSV 第 5 行 tag[1]", result)
        self.assertNotIn("批注", result)
        self.assertNotIn("批注", self.run_cli([{"tag": ["黄伞"], "note": "批注"}]))

    def test_csv_delimiters_bom_manual_pairs_and_example_limit(self):
        sample = '\ufeffname,tag,series\n等车,"打伞,雨，撑伞、长椅",\n出门,雨,\n'
        self.assertNotIn("疑似近义", self.run_cli(sample, suffix=".csv"))
        result = self.run_cli(sample, "--limit", "1", "--compare-tags", "打伞", "撑伞",
                              "--compare-tags", "打伞", "开伞", suffix=".csv")
        self.assertIn("人工指定的疑似近义标签  1 项", result)
        self.assertIn("'撑伞' 1 条（首次见于 CSV 第 2 行 tag[3]）", result)
        self.assertIn("仅出现一次的标签  3 项，仅显示前 1 项", result)
        self.assertIn("'雨' 2 条", result)
        self.assertNotIn("长椅", result)
        self.assertNotIn("开伞", result)

    def test_length_after_trimming_and_empty_tag(self):
        result = self.run_cli([{"name": " 雨" + "雪" * 39, "tag": ["", "雪" * 41]}])
        self.assertEqual(result.count("1–40"), 2)
        self.assertIn("tag[1] ''", result)
        self.assertIn("首尾空白", result)

    def test_bad_input_stops_before_any_report(self):
        for data, suffix, hint in [
            ('{"x":{},"x":{}}', ".json", "键重复"),
            ({"data": [], "2.img": {}}, ".json", "混用"),
            ({"2.img": {"tags": []}}, ".json", "2.img"),
            ({"2.img": {"note": "批注"}}, ".json", "只能包含"),
            ([{"id": 1, "tags": ["雨"]}], ".json", "请把字段 'tags' 改为 'tag'"),
            ("name,tags\n等车,雨\n", ".csv", "请把字段 'tags' 改为 'tag'"),
            ([{"tag": ["雨"]}, {"tag": [None]}], ".json", "第 2 条 tag[1]"),
            ([{"tag": "雨"}], ".json", "字符串数组"),
            ([{"series": 1}], ".json", "series"),
            ("name,tag\n雨,花,草\n", ".csv", "第 2 行"),
            ("tag,tag\n", ".csv", "表头"),
            ("name,tag\n", ".txt", ".csv"),
        ]:
            with self.subTest(data=data):
                self.assertIn(hint, self.run_cli(data, suffix=suffix, error=True))
        self.assertIn("--limit", self.run_cli([], "--limit", "0", error=True))
        self.assertIn("不同", self.run_cli([], "--compare-tags", "雨", "雨", error=True))

    def test_json_parser_errors_are_actionable(self):
        self.assertIn("第 2 行第 2 列", self.run_cli('[{}\n,]', error=True))
        # CPython versions differ in how deep the JSON decoder can go.
        with patch("json.load", side_effect=RecursionError):
            self.assertIn("嵌套过深", self.run_cli([], error=True))
