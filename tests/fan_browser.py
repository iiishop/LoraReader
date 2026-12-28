"""Exercise the native modal stack and real clipboard on a synthetic library."""

import json
import logging
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from costumes_browser import serve
from gallery_browser import button, choose, fixture, settle
from playwright.sync_api import expect, sync_playwright


def check(browser, root, state):
    fixture(root, "Cloud", 15)
    names = ["晨雾", "月白", "暖砂", "银杏", "海风", "霜色", "夜幕"]
    rows = []
    for i, name in enumerate(names):
        file = f"Mist Temple_{i + 1}.png"
        if i:
            (root / "A" / file).write_bytes(
                (
                    root
                    / [
                        "",
                        "Night Street",
                        "A/Iris",
                        "Frost",
                        "A/Echo",
                        "Foundry",
                        "A/Autumn",
                    ][i]
                )
                .with_suffix(".png")
                .read_bytes()
            )
        rows.append(
            {
                "name": name,
                "prompt": f"cape, silk {i}" if i < 6 else "",
                "previews": ["Mist Temple.png", file if i < 6 else "gone.png"],
                "main_preview_index": 1,
            }
        )

    def write(model, outfits):
        (root / model).with_suffix(".json").write_text(
            json.dumps({"activation text": "Cloud, cape", "costumes": outfits})
        )

    write("A/Mist Temple", rows)
    write(
        "Night Street",
        [dict(rows[0], previews=["Night Street.png"], main_preview_index=0)],
    )
    for model in ["Cove", "Orbit"]:
        write(
            "A/" + model,
            [
                dict(row, previews=[model + ".png"], main_preview_index=0)
                for row in rows
            ],
        )
    video = os.environ.get("FAN_VIDEO")
    page = browser.new_page(
        viewport={"width": 1440, "height": 900},
        permissions=["clipboard-read", "clipboard-write"],
        record_video_dir=video,
        record_video_size={"width": 1440, "height": 900} if video else None,
    )
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def pause(ms=600):
        if video:
            page.wait_for_timeout(ms)

    def shot(name):
        if os.environ.get("FAN_SHOTS"):
            page.screenshot(path=Path(os.environ["FAN_SHOTS"]) / f"{name}.png")

    fan = page.locator(".costume-fan")
    card = fan.locator("[aria-current=true]")
    sheet = page.locator(".fan-sheet")

    def drag(target, x, action=None):
        r = target.bounding_box()
        a, b = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
        page.mouse.move(a, b)
        page.mouse.down()
        page.mouse.move(a + x, b, steps=16 if video else 4)
        pause(350)
        if action == "back":
            page.mouse.move(a, b, steps=8)
        if action == "escape":
            page.keyboard.press("Escape")
        if action == "lost":
            target.evaluate("e=>e.releasePointerCapture(1)")
        page.mouse.up()
        pause()
        expect(sheet).to_have_count(0)

    def read():
        return page.evaluate("navigator.clipboard.readText()")

    with serve(state) as url:
        page.goto(url)
        page.evaluate("""() => {
          const write=navigator.clipboard.writeText.bind(navigator.clipboard)
          window.writes=0
          navigator.clipboard.writeText=text=>{window.writes++;return write(text)}
        }""")
        choose(page, root)
        settle(page)
        source = page.locator('.card[title="A/Mist Temple.safetensors"]')
        source.scroll_into_view_if_needed()
        pause()
        source.click()
        settle(page)
        expect(fan).to_be_visible()
        settle(page)
        expect(card.locator("img")).to_have_attribute("src", re.compile("_1.png"))
        before = page.locator(".scroll").evaluate("el=>el.scrollTop")
        shot("open")
        card.hover()
        for direction in [1, 1, 1, -1, 1]:
            page.mouse.wheel(0, 120 * direction)
            pause(300)
        expect(card).to_have_text(names[3])
        settle(page)
        assert page.locator(".scroll").evaluate("el=>el.scrollTop") == before
        expect(fan.locator(".fan-slot:not([inert])")).to_have_count(5)
        expect(page.locator(".outfit pre")).to_have_text("cape, silk 3")
        shot("arc")
        card.click()
        expect(sheet.locator("h2")).to_have_text(names[3])
        expect(sheet.locator("pre")).to_have_text("cape, silk 3")
        pause(950)
        shot("outfit")
        button(page, "返回").click()
        expect(card).to_be_focused()
        pause()
        assert page.evaluate("window.writes") == 0
        drag(card, -86)
        assert read() == "Cloud, cape, silk 3", read()
        print("left", read())
        drag(card, 88)
        assert read() == "cape, silk 3"
        print("right", read())
        expect(fan.get_by_role("status")).to_have_text("已复制")
        drag(card, -89, "back")
        expect(fan.get_by_role("status")).to_have_count(0)
        assert read() == "cape, silk 3"
        assert page.evaluate("window.writes") == 2
        page.locator(".hero").hover()
        page.mouse.wheel(0, 120)
        page.wait_for_function("document.querySelector('.drawer').scrollTop>0")
        page.get_by_title("关闭详情").click()
        expect(fan).to_have_count(0)
        pause()
        expect(source).to_be_focused()
        video = None
        page.locator(".scroll").evaluate("el=>el.scrollTop=0")
        for name in ["Cove", "Orbit"]:
            page.locator(f'.card[title="A/{name}.safetensors"]').click()
            expect(card).to_be_in_viewport()
            settle(page)
            panel = page.locator(".drawer").bounding_box()
            box = fan.bounding_box()
            assert 0 < box["x"] < 1440 - box["width"]
            if name == "Cove":
                assert box["x"] > panel["x"] + panel["width"]
                drag(card, -85)
                assert read() == "Cloud, cape, silk 0"
                drag(card, 82)
                assert read() == "cape, silk 0"
            shot(name)
            page.keyboard.press("Escape")
        source.click()
        settle(page)
        card.hover()
        for d in [1] * 9 + [-1, 1]:
            page.mouse.wheel(0, d * 100)
        expect(card).to_contain_text("暂无封面")
        settle(page)
        drag(card, 80)
        expect(fan.get_by_role("status")).to_have_text("暂无服装词")
        assert read() == "cape, silk 0"
        other = button(page, "查看服装 6 霜色")
        other.click()
        expect(sheet.locator("h2")).to_have_text(names[5])
        page.keyboard.press("Escape")
        expect(other).to_be_focused()
        expect(card).to_contain_text("暂无封面")
        drag(other, -80)
        assert read() == "Cloud, cape, silk 5"
        for x, action in [(24, None), (83, "escape"), (88, "lost")]:
            drag(other, x, action)
            assert read() == "Cloud, cape, silk 5"
        assert page.evaluate("window.writes") == 5
        page.evaluate(
            "() => {navigator.clipboard.writeText=()=>Promise.reject(new Error())}"
        )
        drag(other, 80)
        expect(page.get_by_role("dialog", name="手动复制")).to_be_visible()
        expect(page.locator("textarea")).to_have_value("cape, silk 5")
        page.keyboard.press("Escape")
        page.emulate_media(reduced_motion="reduce")
        card.focus()
        page.keyboard.press("Home")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        expect(sheet.locator("h2")).to_have_text(names[1])
        page.set_viewport_size({"width": 390, "height": 844})
        page.keyboard.press("Escape")
        expect(card).to_be_focused()
        card.scroll_into_view_if_needed()
        shot("narrow")
        card.click()
        page.mouse.click(3, 3)
        expect(sheet).to_have_count(0)
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 1280, "height": 800})
        page.get_by_title("瀑布流", exact=True).click()
        page.locator('.card[title="Night Street.safetensors"]').click()
        expect(fan.locator(".fan-card")).to_have_count(1)
        card.click()
        sheet.get_by_text("管理服装", exact=True).click()
        expect(button(page, "保存服装")).to_be_visible()
        field = page.get_by_label("服装词", exact=True)
        field.fill("unsaved")
        page.keyboard.press("Escape")
        button(page, "继续编辑").click()
        expect(field).to_have_value("unsaved")
        button(page, "取消修改").click()
        expect(fan).to_be_visible()
        page.keyboard.press("Escape")
        page.locator('.card[title="A/Iris.safetensors"]').click()
        expect(page.locator(".costumes")).to_be_visible()
        expect(fan).to_have_count(0)
        assert not errors, errors
        page.close()
        print("PASS fan")


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
        print(browser.version)
        check(browser, Path(tmp) / "library", Path(tmp) / "state")
        browser.close()
