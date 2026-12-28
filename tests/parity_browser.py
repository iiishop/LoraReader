"""Production bundle, synthetic sidecars and real, revision-checked Flask writes."""

import json
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from gallery_browser import button, fixture, mist, settle
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from lora_reader import create_app


def capture(page, label):
    if folder := os.getenv("PARITY_SHOTS"):
        for width, height in [(1440, 900), (1080, 680), (540, 380)]:
            page.set_viewport_size({"width": width, "height": height})
            settle(page)
            assert page.locator("header,dialog[open]").evaluate_all(
                "els=>els.every(el=>el.scrollWidth<=el.clientWidth+1)"
            ), (label, width)
            if width >= 960:
                page.screenshot(path=Path(folder) / f"{label}-{width}.png")
        page.set_viewport_size({"width": 1440, "height": 900})


def filter_layout(page):
    def shot(width, state):
        if folder := os.getenv("FILTER_SHOTS"):
            page.screenshot(path=Path(folder) / f"{width}-{state}.png")

    errors = []
    menu = page.locator(".menu")
    count = page.locator(".title b")
    for width, height in [
        (540, 340),
        (640, 380),
        (720, 450),
        (1080, 680),
        (1280, 760),
        (1440, 900),
    ]:
        short = height <= 480
        page.set_viewport_size({"width": width, "height": height})
        page.reload()
        if not short:
            page.evaluate("document.documentElement.style.fontSize='200%'")
        expect(count).to_have_text("7")
        settle(page)
        trigger = (
            page.locator(".conditions .mobile") if short else button(page, "基模型")
        )
        trigger.click()
        expect(menu).to_be_focused()
        if short:
            target = menu.get_by_label("Illustrious", exact=True)
            for _ in range(menu.locator("input").count()):
                page.keyboard.press("Tab")
                if target.evaluate("el=>el===document.activeElement"):
                    break
            expect(target).to_be_focused()
            settle(page)
            shot(width, "focus")
            if not target.evaluate("""el=>{
                const r=el.getBoundingClientRect()
                return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===el
            }"""):
                errors.append((width, "obscured checkbox"))
                continue
            target.check()
            expect(count).to_have_text("1")
            menu.get_by_label("MOSS", exact=True).check()
            expect(count).to_have_text("2")
            expect(page.locator(".drawer")).to_have_count(0)
            expect(count.locator("i")).to_have_css("transform", "none")
            shot(width, "selected")
        else:
            badge = menu.get_by_text("SDXL-AnimalPony", exact=True)
            badge.scroll_into_view_if_needed()
            settle(page)
            shot(width, "family")
            dims = badge.evaluate("el=>[el.scrollWidth,el.clientWidth]")
            if dims[0] > dims[1] + 1:
                errors.append((width, "clipped badge", dims))
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)
        expect(trigger).to_be_focused()
        trigger.click()
        expect(menu).to_be_focused()
        page.keyboard.press("Escape")
        expect(trigger).to_be_focused()
    assert not errors, errors
    page.reload()
    expect(count).to_have_text("7")
    print(
        "PASS short window filter hit targets, keyboard return and 200% family badges"
    )


def parity(page, url, app, root):
    fixture(root, "mist", 6)
    (root / "B/nested/Peak.safetensors").write_bytes(
        (root / "Night Street.safetensors").read_bytes()
    )
    side = root / "A/Mist Temple.json"
    original = {
        "description": "Old library · mountain study",
        "base_model": "SDXL-AnimalPony",
        "custom": {"keep": True},
    }
    side.write_text(json.dumps(original))
    untouched = side.read_bytes()
    image = side.with_suffix(".png")
    before = image.read_bytes()
    recipe = root / "LoraCombine/old/config.json"
    recipe.parent.mkdir(parents=True)
    recipe.write_text(json.dumps({"name": "Moonrise", "loras": []}))
    (recipe.parent / "sky.png").write_bytes(before)
    client = app.test_client()
    assert client.post("/config", json={"lora_path": str(root)}).status_code == 200
    library = client.get("/config").json["library_id"]
    deletes = []
    page.on("request", lambda r: deletes.append(r) if r.method == "DELETE" else None)
    page.goto(url)
    count = page.locator(".title b")
    scope = page.get_by_label("目录范围")
    expect(count).to_have_text("7")
    scope.select_option(label="仅当前目录")
    expect(count).to_have_text("3")
    page.reload()
    expect(count).to_have_text("3")
    branch = page.locator('.folder[title="B"]')
    expect(branch.locator("small")).to_have_text("0")
    branch.click()
    expect(count).to_have_text("0")
    scope.select_option(label="包含子目录")
    expect(branch.locator("small")).to_have_text("1")
    expect(count).to_have_text("1")
    button(page, "全部 LoRA").click()
    mist(page)
    expect(page.get_by_text(original["description"])).to_be_visible()
    button(page, "编辑").click()
    expect(page.get_by_label("基模型修正")).to_have_value(original["base_model"])
    assert side.read_bytes() == untouched
    check = page.get_by_label("可用于 Illustrious")
    check.check()
    capture(page, "edit")
    with page.expect_request("**/api/update-config") as update:
        button(page, "保存").click()
    patch = update.value.post_data_json
    flag = "works_in_illustrious"
    assert patch["config"] == {flag: True} and patch["expected"] == {flag: None}
    expect(button(page, "编辑")).to_be_enabled()
    assert json.loads(side.read_text()) == {**original, flag: True}
    page.reload()
    mist(page)
    expect(page.get_by_text("兼容备注 · 可用于 Illustrious")).to_be_visible()
    page.get_by_text("兼容备注 · 可用于 Illustrious").scroll_into_view_if_needed()
    capture(page, "detail")
    page.get_by_title("关闭详情").click()
    filter_layout(page)
    button(page, "基模型").click()
    page.get_by_label("Illustrious", exact=True).check()
    expect(count).to_have_text("1")
    page.get_by_label("MOSS", exact=True).check()
    expect(count).to_have_text("2")
    button(page, "完成").click()
    capture(page, "gallery")
    print("PASS directory counts, remembered scope, legacy fields and family union")

    button(page, "清空筛选").click()
    mist(page)
    button(page, "编辑").click()
    expect(check).to_be_checked()
    check.uncheck()
    with page.expect_request("**/api/update-config") as update:
        button(page, "保存").click()
    patch = update.value.post_data_json
    assert patch["config"] == {flag: False} and patch["expected"] == {flag: True}
    expect(button(page, "编辑")).to_be_enabled()
    assert json.loads(side.read_text()) == {**original, flag: False}
    page.get_by_title("关闭详情").click()
    button(page, "组合配方").click()
    card = page.locator(".recipe-card")
    card.click()
    remove = button(page, "删除配方")
    remove.click()
    expect(button(page, "取消")).to_be_focused()
    page.keyboard.press("Enter")
    expect(remove).to_be_focused()
    assert not deletes and recipe.exists()
    remove.click()
    capture(page, "confirm")
    recipe.write_text(json.dumps({"name": "New version", "loras": []}))
    with page.expect_response(lambda r: r.request.method == "DELETE") as conflict:
        button(page, "确认删除").click()
    assert conflict.value.status == 409 and recipe.exists()
    expect(page.locator(".recipe-drawer [role=alert]")).to_contain_text("刷新核对")
    expect(remove).to_be_disabled()
    button(page, "关闭并重新读取").click()
    expect(card).to_contain_text("New version")
    card.click()
    remove.click()
    button(page, "确认删除").evaluate("el=>{el.click();el.click()}")
    expect(button(page, "新建配方")).to_be_focused()
    expect(card).to_have_count(0)
    assert len(deletes) == 2 and not recipe.parent.exists()
    assert all(r.headers["x-library-id"] == library for r in deletes)
    revisions = [parse_qs(urlsplit(r.url).query)["revision"][0] for r in deletes]
    assert revisions[0] != revisions[1]
    assert image.read_bytes() == before
    print("PASS cancel, real 409, revision refresh, double submit and image isolation")


def run():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        app = create_app(Path(tmp) / "state")
        with make_server("127.0.0.1", 0, app, threaded=True) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(5000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                parity(
                    page,
                    f"http://127.0.0.1:{server.server_port}",
                    app,
                    Path(tmp) / "library",
                )
                assert not errors, errors
                browser.close()
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    run()
