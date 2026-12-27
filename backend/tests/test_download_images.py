import hashlib
import json
import sys
from io import BytesIO

import httpx
import pytest
from PIL import Image

from scripts import download_images as cli
from scripts.naiwahub import BASE, INDEX


def image_bytes(fmt="PNG"):
    data = BytesIO()
    with Image.new("RGB", (15, 20), "green") as image:
        image.save(data, fmt)
    return data.getvalue()


def asset(key, raw, fmt="png", **extra):
    return dict(stableID=key, slug=f"meme-{key}", title={"zh": "奶蛙大笑"},
                file=f"originals/nai-wa/{key}.{fmt}", fileRole="original", format=fmt,
                frames=1, description={"zh": "捧腹"}, series={"id": "nai-wa", "label": {"zh": "奶蛙"}},
                tags={"zh": ["经典表情"]}, mood={"id": "happy", "zh": "开心"},
                bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(), rightsUnknown=True) | extra


@pytest.fixture
def run_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path / "live")
    calls = []

    def invoke(args, routes, assets=()):
        def handle(request):
            url = str(request.url)
            calls.append(url)
            if url == INDEX:
                return httpx.Response(200, json={"schemaVersion": 1, "assets": assets})
            value = routes[url]
            return value if isinstance(value, httpx.Response) else httpx.Response(200, content=value)

        with httpx.Client(transport=httpx.MockTransport(handle)) as client:
            return cli.run(cli.parse_args([*args, "--output", str(tmp_path / "inbox")]), client)

    return invoke, calls


def test_hub_preview_then_resume(run_cli, tmp_path, capsys):
    run, calls = run_cli
    url = "https://naiwahub.com/zh/topics/belly-laugh"
    raw = image_bytes()
    entry = asset("hello", raw)
    file_url = BASE + entry["file"]
    routes = {url: '<article data-meme-id="hello"></article><article data-meme-id="other"></article>'
                   '<article data-meme-id="hello"></article>已经看过 2 / 50 张', file_url: raw}
    assert run([url], routes, [entry]) == 0
    assert calls == [url, INDEX] and not (tmp_path / "inbox").exists()
    msg = capsys.readouterr().out
    assert "2 / 50" in msg and "未匹配 1" in msg
    for _ in range(2):
        assert run([url, "--download"], routes, [entry]) == 0
    assert calls.count(file_url) == 1
    record = json.loads((tmp_path / "inbox/sources.jsonl").read_text(encoding="utf-8"))
    assert record["rightsUnknown"] and record["page"].endswith("/meme-hello")
    saved = tmp_path / "inbox/images" / record["file"]
    assert saved.read_bytes() == raw
    saved.unlink()
    assert run([url, "--download"], routes, [entry]) == 0
    assert saved.read_bytes() == raw and calls.count(file_url) == 2


def test_detail_gif_goes_to_extras(run_cli, tmp_path):
    run, calls = run_cli
    raw = image_bytes("GIF")
    entry = asset("0325", raw, "gif", frames=64)
    assert run(["https://naiwahub.com/zh/memes/meme-0325", "--download"],
               {BASE + entry["file"]: raw}, [entry]) == 0
    assert not (tmp_path / "inbox/images").exists()
    assert next((tmp_path / "inbox/extras").glob("*.gif")).read_bytes() == raw
    assert len(calls) == 2


def test_filters_skip_preview_animation_hidden_and_mismatched_hash(run_cli, tmp_path):
    run, calls = run_cli
    raw = image_bytes()
    entries = [asset("preview", raw, fileRole="converted-preview"), asset("gif", raw, "gif"),
               asset("hidden", raw, discoveryHidden=True), asset("animated", raw, frames=3),
               asset("wrong", raw, tags={"zh": ["聊天"]}), asset("ok", raw)]
    url = BASE + entries[-1]["file"]
    assert run(["--series", "奶蛙", "--query", "捧腹 大笑", "--tag", "经典表情", "--mood", "开心",
                "--download"], {url: raw[::-1]}, entries) == 1
    assert calls == [INDEX, url] and not (tmp_path / "inbox").exists()


def test_saved_page_only_matches_its_cards(run_cli, tmp_path):
    run, calls = run_cli
    html = tmp_path / "expanded.html"
    html.write_text('<article data-meme-id="b"></article>', encoding="utf-8")
    raw = image_bytes()
    entries = [asset("a", raw), asset("b", raw)]
    url = BASE + entries[1]["file"]
    assert run([str(html), "--download"], {url: raw}, entries) == 0
    assert calls == [INDEX, url]


def test_generic_download_skips_preview_and_deduplicates(run_cli, tmp_path):
    run, calls = run_cli
    raw = image_bytes()
    start = "https://example.com/"
    routes = {start: '<a href="/original.jpg"><img src="/thumb.png"></a><a rel="next" href="/p2">',
              start + "p2": '<a download href="/second"></a><a rel="next" href="/">',
              start + "original.jpg": raw, start + "second": raw}
    assert run(["--gallery", start, "--pages", "4", "--download"], routes) == 0
    assert calls == list(routes)
    assert len(list((tmp_path / "inbox/images").glob("*.png"))) == 1
    assert len((tmp_path / "inbox/sources.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_reject_foreign_redirect_and_rate_limit(run_cli, tmp_path):
    run, calls = run_cli
    start = "https://example.com/"
    routes = {start: '<img src="/a"><img src="/b"><img src="/c">',
              start + "a": httpx.Response(302, headers={"Location": "https://other.example/file.png"}),
              start + "b": httpx.Response(429)}
    assert run(["--gallery", start, "--inline", "--download"], routes) == 1
    assert calls == list(routes)
    assert not (tmp_path / "inbox").exists()


def test_no_write_to_archive(run_cli, tmp_path):
    run, calls = run_cli
    live = tmp_path / "live"
    live.mkdir()
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(live), str(tmp_path / "inbox"))
    else:
        (tmp_path / "inbox").symlink_to(live, target_is_directory=True)
    with pytest.raises(ValueError, match="正式图库"):
        run(["--gallery", "https://example.com/", "--download"],
            {"https://example.com/": '<a download href="/a.png">'})
    assert len(calls) == 1
