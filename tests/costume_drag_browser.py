"""Real pointer, sidecar and recovery checks against the production build."""

import json
import logging
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from costumes_browser import serve
from gallery_browser import button, choose, settle
from playwright.sync_api import expect, sync_playwright
from ui_baseline import CENTER, DESKTOP, SOURCE, THUMBS, seed

API = "**/costume-preview"


def point(locator):
    box = locator.bounding_box()
    return [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2]


def run(page, root, url):
    seed(root)
    side = root / "A/Mist Temple.json"
    main = side.with_suffix(".png")
    shared = "Mist Temple_1.png"
    record = json.loads(side.read_text())
    rows = record["costumes"]
    for i, row in enumerate(rows):
        row["previews"] = [
            [shared],
            [shared],
            [shared, "Mist Temple_2.png"],
            [],
            [],
            [],
            ["gone.png"],
        ][i]
        row["main_preview_index"] = 0
    rows[0]["legacy"] = 42
    side.write_text(json.dumps(record))

    def read():
        return json.loads(side.read_text(encoding="utf8"))["costumes"]

    def images():
        return {p.name: p.read_bytes() for p in main.parent.glob("Mist*.png")}

    originals = images()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "console",
        lambda m: (
            errors.append(m.text) if m.type == "error" and "Error:" in m.text else None
        ),
    )
    page.set_default_timeout(5000)
    page.goto(url)
    choose(page, root)

    def open_detail():
        page.locator(".scroll").evaluate("el=>el.scrollTop=el.scrollHeight")
        page.locator(SOURCE).click()
        expect(page.locator(CENTER)).to_be_visible()
        settle(page)
        expect(page.locator(".detail-plate")).to_have_css("transform", "none")

    open_detail()
    hero = page.locator(".hero")
    fan = page.locator(".costume-fan").element_handle()
    ghost = page.locator(".preview-ghost")
    hint = page.locator(".transfer-hint")
    mouse = page.mouse

    def shot(name):
        if folder := os.getenv("DRAG_SHOTS"):
            page.screenshot(path=Path(folder) / (name + ".png"))

    def start(source=hero):
        source.scroll_into_view_if_needed()
        x, y = point(source)
        mouse.move(x, y)
        mouse.down()
        mouse.move(x + 6, y)
        expect(ghost).to_be_hidden()
        mouse.move(x + 7, y)
        expect(ghost).to_be_visible()

    def aim(n):
        center = int(page.locator(CENTER).get_attribute("data-index"))
        if center != n - 1:
            mouse.wheel(0, (n - 1 - center) * 32)
        card = page.locator(f'.fan-card[data-index="{n - 1}"][aria-current=true]')
        expect(card).to_be_visible()
        mouse.move(*point(card))
        expect(card).to_have_class(re.compile(r"\bhit\b"))

    def release(status=200):
        with page.expect_response(API) as r:
            mouse.up()
        assert r.value.status == status, r.value.text()
        expect(ghost).to_be_hidden()
        return r.value.json()

    def undo():
        button(page, "撤销").click()
        expect(page.locator(".transfer-receipt")).to_contain_text("已撤销")
        assert read() == rows and fan.evaluate("e=>e.isConnected")

    def current(name):
        expect(hero.locator("img")).to_have_attribute("alt", name)

    current(main.name)
    expect(button(page, "未归类")).to_have_attribute("aria-pressed", "true")
    hero.hover()
    expect(page.locator(".grab-tip")).to_be_visible()
    page.evaluate("navigator.clipboard.writeText('unchanged')")
    start()

    def check_target(card):
        expect(card).to_have_css("border-top-style", "dashed")
        expect(card).to_have_css("border-top-color", "rgb(255, 255, 255)")
        expect(card).to_have_css("background-color", "rgb(29, 29, 31)")

    check_target(page.locator(CENTER))
    x, y = point(hero)
    first = ghost.bounding_box()["x"]
    mouse.move(x - 7, y)
    assert abs(ghost.bounding_box()["x"] - first + 14) <= 2
    mouse.move(x + 7, y)
    shot("01-drag")
    aim(4)
    expect(hint).to_contain_text("松开归入 4 · 银杏 · 设为封面")
    target = page.locator(CENTER)
    expect(target).to_have_css("border-top-color", "rgb(0, 113, 227)")
    expect(target.locator("strong")).to_have_css("background-color", "rgb(0, 113, 227)")
    expect(target.locator("strong")).to_have_css("color", "rgb(255, 255, 255)")
    expect(page.locator(".fan-card.above strong").first).to_have_css("top", "0px")
    expect(target.locator("strong")).to_have_css("height", "40px")
    expect(page.locator(".fan-card.hit")).to_have_count(1)
    shot("02-hit")
    held = []
    page.route(API, held.append, times=1)
    with page.expect_request(API):
        mouse.up()
    expect(page.locator(".transfer-receipt")).to_contain_text("正在保存到 4")
    expect(button(page, "管理服装")).to_be_disabled()
    current(main.name)
    assert read() == rows
    held.pop().continue_()
    current("Mist Temple_3.png")
    expect(page.locator(CENTER)).to_have_text("银杏")
    assert read()[3]["previews"] == [main.name]
    expect(page.locator(".transfer-receipt")).to_contain_text("已设封面")
    settle(page)
    shot("03-saved")

    def mouse_targets(click=False):
        for name in ("Cloud Cloud", "cape cape"):
            control = button(page, name)
            assert control.evaluate("""el=>{
                const r=el.getBoundingClientRect()
                return [4,r.height/2,r.height-4].every(dy=>
                    el.contains(document.elementFromPoint(r.left+r.width/2,r.top+dy)))
            }"""), name
            if click:
                mouse.click(*point(control))
                expect(control).to_contain_text("已复制")
                assert (
                    page.evaluate("navigator.clipboard.readText()") == name.split()[0]
                )
        assert receipt.evaluate("""el=>{
            const r=el.getBoundingClientRect(), d=el.closest('dialog').getBoundingClientRect()
            return r.top>=0 && r.bottom<=innerHeight && (r.bottom<=d.top || r.top>=d.bottom)
        }""")

    # Follow the real tab order without letting locator.click() reveal controls.
    receipt = page.locator(".transfer-receipt")
    mouse_targets()
    assert not receipt.locator(":focus").count()
    visited = set()
    covered = []
    for _ in range(60):
        page.keyboard.press("Tab")
        state = page.evaluate("""() => {
            const el = document.activeElement
            const receipt = document.querySelector('.transfer-receipt')
            const box = el.getBoundingClientRect()
            const bar = receipt.getBoundingClientRect()
            const style = getComputedStyle(el)
            const edge = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset)
            const overlaps = box.bottom + edge > bar.top && box.top - edge < bar.bottom &&
                box.left - edge < bar.right && box.right + edge > bar.left
            return [el.getAttribute('aria-label') || el.textContent.trim(),
                    !receipt.contains(el) && overlaps, box.bottom + edge, bar.top]
        }""")
        name, hidden, *_ = state
        if hidden:
            covered.append(state)
        if name in ("Cloud Cloud", "cape cape", "服装图 1"):
            visited.add(name)
            shot(
                {
                    "Cloud Cloud": "06-cloud",
                    "服装图 1": "07-outfit",
                    "cape cape": "08-cape",
                }[name]
            )
        if name == "撤销":
            break
    expect(button(page, "撤销")).to_be_focused()
    assert len(visited) == 3, visited
    assert not covered, covered
    page.keyboard.press("Enter")
    expect(receipt).to_contain_text("已撤销")
    assert read() == rows and fan.evaluate("e=>e.isConnected")
    current(main.name)
    settle(page)
    shot("04-undo")
    # Reproduce the pointer path from the full model rail without Tab scrolling.
    page.locator(".close-detail").click()
    open_detail()
    button(page, "全部").click()
    thumb = page.get_by_title(shared, exact=True)
    thumb.hover()
    tip = page.locator(".grab-tip")
    expect(tip).to_be_visible()
    assert tip.evaluate("""el=>el.getBoundingClientRect().bottom <=
        document.querySelector('.thumbnails').getBoundingClientRect().top""")
    thumb.click()
    fan = page.locator(".costume-fan").element_handle()
    settle(page)
    start()
    aim(7)
    release()
    expect(button(page, "撤销")).to_be_visible()
    mouse_targets(click=True)
    undo()
    mouse_targets(click=True)
    page.evaluate("navigator.clipboard.writeText('unchanged')")
    button(receipt, "关闭提示").click()
    expect(receipt).to_have_count(0)
    expect(hero).to_be_visible()
    page.get_by_title(main.name, exact=True).click()
    button(page, "未归类").click()
    current(main.name)
    print("PASS mouse copy targets after save/undo, dismiss, thumbnail tooltip")
    start()
    aim(4)
    release()
    expect(button(page, "撤销")).to_be_visible()
    button(page, "全部").click()
    start(page.get_by_title(shared, exact=True))
    aim(2)
    assert not release()["changed"]
    expect(receipt).to_contain_text("归属未变")
    shot("09-duplicate")
    expect(button(receipt, "撤销")).to_have_count(0)
    assert read()[3]["previews"] == [main.name]
    last = button(page, "撤销上次归入 4 · 银杏")
    expect(last).to_be_visible()
    page.route(API, lambda r: r.fulfill(status=422, json={"error": "invalid"}), times=1)
    start()
    aim(5)
    release(422)
    expect(button(page, "重试")).to_be_visible()
    button(receipt, "关闭提示").click()
    expect(last).to_be_visible()
    shot("10-retained")
    last.click()
    expect(receipt).to_contain_text("已撤销")
    assert read() == rows
    current(main.name)
    print(
        "PASS Tab rings clear of receipt, explicit previous undo after duplicate and 422"
    )
    second = page.get_by_title("Mist Temple_3.png", exact=True)
    second.focus()
    start(second)
    aim(7)
    release()
    current(main.name)
    undo()
    settle(page)
    expect(second).to_be_focused()
    shot("11-focus")
    print("PASS undo restores rebuilt thumbnail focus without selecting it")
    start()
    aim(4)
    page.locator(".model-detail").evaluate("d=>d.releasePointerCapture(1)")
    mouse.move(4, 4)
    expect(ghost).to_be_hidden()
    mouse.up()
    expect(hero).to_be_visible()
    assert read() == rows
    for event in ("blur", "resize"):
        start()
        aim(4)
        page.evaluate("name=>window.dispatchEvent(new Event(name))", event)
        expect(ghost).to_be_hidden()
        mouse.up()
        expect(hero).to_be_visible()
        assert read() == rows
    assert page.evaluate("navigator.clipboard.readText()") == "unchanged"
    start()
    mouse.move(*point(button(page, "下一套")))
    expect(page.locator(CENTER)).to_have_text("7 · 夜幕 · 0")
    check_target(page.locator(CENTER))
    aim(7)
    expect(hint).to_contain_text("设为封面")
    release()
    assert read()[6]["main_preview_index"] == 1 and read()[6]["previews"] == [
        "gone.png",
        main.name,
    ]
    undo()
    start(page.locator(THUMBS).nth(1))
    aim(3)
    expect(hint).to_have_text("松开归入 3 · 暖砂")
    release()
    current(main.name)
    undo()
    button(page, "全部").click()
    start(page.get_by_title(shared, exact=True))
    aim(1)
    assert not release()["changed"]
    expect(page.locator(".transfer-receipt")).to_contain_text("归属未变")
    start(page.get_by_title(shared, exact=True))
    aim(4)
    expect(hint).to_contain_text("保留原归属")
    release()
    assert read()[:3] == rows[:3]
    undo()
    start(page.get_by_alt_text("服装预览"))
    aim(1)
    assert not release()["changed"] and read() == rows
    start(page.get_by_alt_text("服装预览"))
    aim(2)
    expect(hint).to_contain_text("仅移出 1 · 晨雾")
    release()
    assert not read()[0]["previews"] and read()[1:] == rows[1:]
    undo()
    page.locator(CENTER).click()
    settle(page)
    start()
    aim(4)
    shot("05-move")
    release()
    expect(hero).to_have_text("未绑定预览")
    assert read()[1:3] == rows[1:3] and read()[3]["previews"] == [shared]
    undo()
    current(shared)
    start(button(page, "服装图 1"))
    aim(7)
    page.keyboard.press("Escape")
    mouse.up()
    expect(page.locator(".viewing-costume")).to_be_visible()
    expect(page.locator(".fan-card.hit, .costume-fan.sorting")).to_have_count(0)
    expect(page.locator(CENTER)).to_have_css("border-top-style", "solid")
    page.keyboard.press("Escape")
    settle(page)
    start()
    mouse.move(4, 4)
    mouse.up()
    expect(hero).to_be_visible()
    assert read() == rows
    x, y = point(page.locator(CENTER))
    mouse.move(x, y)
    mouse.down()
    mouse.move(x + 80, y)
    mouse.up()
    settle(page)
    assert page.evaluate("navigator.clipboard.readText()") == "cape, silk 0"
    assert read() == rows and images() == originals
    print("PASS assign, wheel, hover, legacy cover, shared moves, undo, cancel, copy")
    page.route(
        API, lambda route: route.fulfill(status=422, json={"error": "invalid"}), times=1
    )
    start()
    aim(4)
    release(422)
    expect(page.locator(".transfer-receipt")).to_contain_text("未保存")
    assert read() == rows
    button(page, "重试").click()
    expect(button(page, "撤销")).to_be_visible()
    undo()
    page.route(API, lambda route: route.abort(), times=1)
    start()
    aim(4)
    mouse.up()
    expect(button(page, "撤销")).to_have_count(0)
    button(page, "刷新核对").click()
    expect(button(page, "管理服装")).to_be_enabled()
    assert read() == rows
    print("PASS held response, simulated 422 retry and offline reconciliation")
    start()
    aim(4)
    rows[3]["name"] = "新名字"
    side.write_text(json.dumps(record))
    release(409)
    expect(button(page, "撤销")).to_have_count(0)
    button(page, "刷新核对").click()
    expect(button(page, "管理服装")).to_be_enabled()
    start()
    aim(4)
    main.write_bytes((root / "Frost.png").read_bytes())
    release(409)
    assert read() == rows
    main.write_bytes(originals[main.name])
    button(page, "刷新核对").click()
    expect(button(page, "管理服装")).to_be_enabled()
    start()
    aim(4)
    release()
    page.get_by_title("关闭详情").click()
    settle(page)
    page.get_by_title("设置", exact=True).click()
    button(page, "强制重扫").click()
    settle(page)
    page.get_by_title("全部 LoRA", exact=True).click()
    open_detail()
    expect(button(page, "全部")).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".preview-range")).to_contain_text("新名字")
    button(page, "4 · 新名字").click()
    expect(page.get_by_alt_text("服装预览")).to_have_attribute(
        "src", hero.locator("img").get_attribute("src")
    )
    assert images() == originals
    print("PASS stale sidecar, replaced image, reopen after force scan")
    button(page, "未归类").click()
    assert not page.locator(THUMBS).filter(has_text="主图").count()
    expect(button(page, "设为主图")).to_be_enabled()
    for _ in range(page.locator(THUMBS).count()):
        start()
        aim(4)
        assert release()["changed"]
        expect(button(page, "撤销")).to_be_visible()
    expect(hero).to_have_text("已全部归类")
    button(page, "全部").click()
    expect(page.locator(THUMBS)).to_have_count(len(originals))
    assert images() == originals
    changed = read()
    changed[4]["prompt"] = "other window"
    side.write_text(json.dumps({**record, "costumes": changed}))
    with page.expect_response(API) as conflict:
        button(page, "撤销").click()
    assert conflict.value.status == 409 and read() == changed
    button(page, "刷新核对").click()
    expect(button(page, "管理服装")).to_be_enabled()
    print("PASS full gallery, empty unassigned, stale undo")
    uploads = []
    page.on(
        "request",
        lambda r: uploads.append(r.url) if "upload-preview" in r.url else None,
    )
    hero.evaluate("""e=>{const d=new DataTransfer();d.setData('text/plain','a')
       e.dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:d}))}""")
    settle(page)
    assert not uploads
    scans = []
    page.route("**/scan-all-loras", scans.append, times=1)
    with (
        page.expect_request("**/scan-all-loras"),
        page.expect_response("**/upload-preview") as upload,
    ):
        hero.evaluate("""async e=>{const d=new DataTransfer()
          const blob=await (await fetch(e.querySelector('img').src)).blob()
          d.items.add(new File([blob],'new.png',{type:'image/png'}))
          e.dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:d}))}""")
    assert upload.value.ok and len(uploads) == 1 and not errors, errors
    close = page.get_by_title("关闭详情")
    expect(close).to_be_disabled()
    scans.pop().continue_()
    expect(close).to_be_enabled()
    print("PASS external Files only and close guard during upload readback")
    settle(page)
    for index in [None, 8, 0]:
        page.get_by_title("关闭详情").click()
        expect(page.locator(".model-detail")).to_have_count(0)
        target = rows[3]
        target["previews"] = ["Mist Temple_2.png"]
        if index is None:
            target.pop("main_preview_index")
        else:
            target["main_preview_index"] = index
        side.write_text(json.dumps(record))
        open_detail()
        expect(page.locator('.model-detail[style*="--reveal"]')).to_have_count(0)
        button(page, "全部").click()
        page.get_by_title(main.name, exact=True).click()
        current(main.name)
        start()
        aim(4)
        if index is None:
            shot("12-legacy")
        expect(hint).to_have_text(
            "松开归入 4 · 新名字" + (" · 设为封面" if index != 0 else "")
        )
        release()
        expect(button(page, "撤销")).to_be_visible()
        assert read()[3]["previews"] == target["previews"] + [main.name]
        assert read()[3]["main_preview_index"] == (1 if index != 0 else 0)
        button(page, "撤销").click()
        expect(receipt).to_contain_text("已撤销")
        assert (
            read()[3]["main_preview_index"] == 0
            and read()[3]["previews"] == target["previews"]
        )
    assert not errors, errors
    print("PASS missing, out-of-bounds and valid legacy cover predictions")


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with (
        TemporaryDirectory() as temp,
        sync_playwright() as pw,
        serve(Path(temp) / "state") as url,
    ):
        browser = pw.chromium.launch()
        page = browser.new_page(
            viewport=DESKTOP, permissions=["clipboard-read", "clipboard-write"]
        )
        run(page, Path(temp) / "library", url)
        browser.close()
