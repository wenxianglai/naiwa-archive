"""用两张合成图片核对逐张审核的按下、刷新、松开顺序。所有请求都由测试接管。

在项目根目录运行
    python -m pytest -q frontend/tests/browser/admin_review.py
"""

import os
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from subprocess import run

import pytest
from PIL import Image
from playwright.sync_api import Page, Route, expect, sync_playwright

ORIGIN = "https://admin.test"


@pytest.fixture(scope="module")
def admin_dist(tmp_path_factory):
    dist = tmp_path_factory.mktemp("admin")
    npm = "npm.cmd" if os.name == "nt" else "npm"
    run([npm, "run", "build:admin", "--", "--outDir", str(dist)],
        cwd=Path(__file__).resolve().parents[2], check=True)
    return dist


@pytest.fixture(scope="module")
def admin_browser():
    with sync_playwright() as playwright, playwright.chromium.launch() as browser:
        yield browser


@pytest.mark.parametrize("control", ["mouse", "space"])
@pytest.mark.parametrize("change", ["none", "queue", "filter", "labels"])
def test_admin_approval(admin_dist, admin_browser, control, change, tmp_path):
    with admin_browser.new_context(viewport={"width": 1440, "height": 1050}, service_workers="block") as context:
        page = context.new_page()
        try:
            check_approval(page, admin_dist, control, change)
        except Exception:
            page.screenshot(path=tmp_path / f"admin-{change}-{control}.png")
            raise


def picture(name: str, color: str):
    data = BytesIO()
    Image.new("RGB", (48, 48), color).save(data, "PNG")
    raw = data.getvalue()
    return {"name": name, "digest": sha256(raw).hexdigest(), "bytes": len(raw), "state": "waiting"}, raw


def check_approval(page: Page, dist: Path, control: str, change: str):
    a, red = picture("A.png", "red")
    b, blue = picture("B.png", "blue")
    first, second = a["digest"], b["digest"]
    inbox = {"folder": "test", "pictures": [a, b], "inbox_revision": "before"}
    suggestion = {"name": "A", "tag": [], "series": None, "answer": "yes", "version": "a" * 12}
    if change == "labels":
        # 提前显示建议栏，更新内容时按钮仍在原位。
        a["suggestion"] = suggestion

    files = {ORIGIN + "/": dist / "index.html"}
    files.update({f"{ORIGIN}/assets/{path.name}": path for path in (dist / "assets").iterdir()})
    images = {f"{ORIGIN}/inbox/{first}/image": red, f"{ORIGIN}/inbox/{second}/image": blue}
    targets = {f"{ORIGIN}/inbox/{digest}/accept": digest for digest in (first, second)}
    accepted, polls, errors = [], [], []

    def respond(route: Route):
        request = route.request
        url = request.url
        if request.method == "GET":
            if url in files:
                return route.fulfill(path=files[url])
            if url in images:
                return route.fulfill(body=images[url], content_type="image/png")
            if url == ORIGIN + "/status":
                return route.fulfill(json={"waiting": 2, "temporary": True, "cloud": True})
            if url == ORIGIN + "/vocabulary":
                return route.fulfill(json={"tag": [{"name": "新标签", "count": 1}], "series": []})
            if url in {ORIGIN + "/inbox?review=true", ORIGIN + f"/inbox?review=true&focus={first}"}:
                return route.fulfill(json=inbox)
            if url == ORIGIN + "/model-review":
                polls.append(route)  # 等真实的鼠标或空格键按下后才回包。
                return None
        if request.method == "POST" and url in targets:
            digest = targets[url]
            accepted.append((digest, request.post_data_json))
            inbox["pictures"] = [p for p in inbox["pictures"] if p["digest"] != digest]
            return route.fulfill(json={"status": "imported", "id": 1})
        errors.append((request.method, url))
        return route.abort()

    page.on("pageerror", lambda error: errors.append(str(error)))
    page.context.route("**/*", respond)
    page.clock.install()
    filename = page.locator("#fact-name")
    accept = page.locator("button#accept")
    # 在导航前开始等轮询，慢机器上即使已自然触发也能拿到这次请求。
    with page.expect_request(ORIGIN + "/model-review"):
        page.goto(f"{ORIGIN}/#/review/{first}")
        expect(filename).to_have_text("A.png", timeout=15_000)
        if not polls:
            page.clock.fast_forward(9_000)
    if change == "filter":
        page.get_by_label("整理状态").select_option(label="未添加标签")

    if control == "mouse":
        accept.hover()
        page.mouse.down()
    else:
        accept.focus()
        page.keyboard.down("Space")

    results = {}
    if change == "queue":
        inbox.update(pictures=[b], inbox_revision="after")
    elif change == "filter":
        results[first] = {**suggestion, "tag": ["新标签"]}
    elif change == "labels":
        results[first] = {**suggestion, "name": "新名称"}
    # 对照组也要完成一次云端轮询。没有模型在线、队列和标注都没变时可以正常通过。
    with page.expect_request_finished(lambda request: request.url == ORIGIN + "/model-review"):
        polls[0].fulfill(json={"inbox_revision": inbox["inbox_revision"], "jobs": {}, "results": results,
                               "operator": False, "connected": False})
    if change in {"queue", "filter"}:
        expect(filename).to_have_text("B.png", timeout=15_000)
        expect(page.get_by_role("group", name="审核队列").get_by_role("button")).to_have_count(1)
    else:
        name = "新名称" if change == "labels" else "A"
        expect(page.get_by_label("名称", exact=True)).to_have_value(name, timeout=15_000)
        expect(filename).to_have_text("A.png")

    if control == "mouse":
        page.mouse.up()
    else:
        page.keyboard.up("Space")

    # 等操作确实结束再检查请求数，避免在异步请求尚未发出时误判为通过。
    expect(page.locator(".message")).to_be_visible(timeout=15_000)
    assert not errors, errors
    if change == "none":
        assert accepted == [(first, {"name": "A", "tag": [], "series": None})]
        expect(filename).to_have_text("B.png")
    else:
        assert not accepted, accepted
        expect(page.get_by_role("alert")).to_contain_text("重新确认")
