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


def gallery_top(page):
    return page.locator(".scroll").evaluate("el=>el.scrollTop")


def focused_in_view(page, name, anchor):
    # Do not let Playwright scroll the focused card into view for us.
    card = page.locator(".fan-card[aria-current=true]")
    expect(card).to_have_text(name)
    expect(card).to_be_focused()
    assert card.evaluate("""el=>{
        const box=el.getBoundingClientRect()
        const view=el.closest("dialog").getBoundingClientRect()
        return box.top>=view.top && box.bottom<=view.bottom
    }"""), (card.bounding_box(), page.locator(".model-detail").bounding_box())
    assert gallery_top(page) == anchor, (anchor, gallery_top(page))


def check_focus(page, shot):
    card = page.locator(".fan-card[aria-current=true]")
    second = button(page, "查看服装 2 月白")
    drawer = page.locator(".model-detail")
    source = page.locator('.card[title="A/Mist Temple.safetensors"]')

    def resize(w, h):
        page.set_viewport_size({"width": w, "height": h})
        settle(page)

    def start(model=source):
        resize(1440, 900)
        if model is source and not model.count():
            page.locator(".scroll").evaluate("el=>el.scrollTop=el.scrollHeight")
        model.click()
        expect(card).to_be_visible()
        for _ in range(60):
            if card.evaluate("e=>e===document.activeElement"):
                break
            page.keyboard.press("Tab")
        expect(card).to_be_focused()
        page.keyboard.press("Home")
        for _ in range(3):
            page.keyboard.press("ArrowDown")
        expect(card).to_have_text("银杏")

    def check_navigation(position, stage):
        nav = drawer.locator(".fan-nav")
        expect(nav).to_have_text(f"{position} / 7")
        expect(card).to_have_css("outline-style", "solid")
        expect(card).to_be_focused()
        bounds = card.evaluate("""card=>{
            const dialog=card.closest("dialog")
            const view=dialog.getBoundingClientRect()
            const css=getComputedStyle(card)
            const ring=parseFloat(css.outlineWidth)+parseFloat(css.outlineOffset)
            const nav=dialog.querySelector(".fan-nav")
            const nodes=[nav,...nav.children,card]
            return nodes.map(node=>{
                const r=node.getBoundingClientRect()
                const edge=node===card?ring:0
                return Math.min(r.top-view.top, view.bottom-r.bottom,
                    r.left-view.left, view.right-r.right)-edge
            })
        }""")
        shot(stage)
        assert len(bounds) == 5 and min(bounds) >= 0, (stage, bounds)

    page.evaluate("document.documentElement.style.fontSize='200%'")
    for height in (600, 844):
        start()
        resize(390, height)
        anchor = gallery_top(page)
        check_navigation(4, f"resize-{height}")
        page.keyboard.press("End")
        check_navigation(7, f"end-{height}")
        page.keyboard.press("Enter")
        expect(drawer.locator(".viewing-costume h2")).to_have_text("Mist Temple / 夜幕")
        page.keyboard.press("Escape")
        focused_in_view(page, "夜幕", anchor)
        check_navigation(7, f"back-{height}")
        box = card.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        expect(drawer.locator(".fan-hint")).to_have_text("暂无服装词")
        check_navigation(7, f"held-{height}")
        page.keyboard.press("Escape")
        page.mouse.up()
        page.keyboard.press("Escape")
        expect(drawer).to_have_count(0)
    page.evaluate("document.documentElement.style.fontSize=''")

    # Use the leading model for a direct resize. Changing column count
    # otherwise repacks the gallery around its existing nonzero anchor.
    start(page.locator('.card[title="A/Cove.safetensors"]'))
    anchor = gallery_top(page)
    resize(390, 844)
    focused_in_view(page, "银杏", anchor)
    shot("direct-resize")
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)

    for w, h in [
        (820, 844),
        (819, 844),
        (390, 844),
        (390, 600),
        (1440, 389),
        (390, 560),
    ]:
        start()
        if h == 560:
            second.click()
        else:
            page.keyboard.press("Enter")
        expect(page.locator(".viewing-costume h2")).to_have_text(
            "Mist Temple / 月白" if h == 560 else "Mist Temple / 银杏"
        )
        resize(w, h)
        anchor = gallery_top(page)
        if h == 600:
            button(page, "返回").click()
        else:
            page.keyboard.press("Escape")
        focused_in_view(page, "银杏", anchor)
        if w == 390:
            expect(card).to_have_css("transform", "none")
            shot(f"return-{w}-{h}")
        page.keyboard.press("ArrowDown")
        focused_in_view(page, "海风", anchor)
        if h == 844 and w == 390:
            for key, name in [
                ("ArrowUp", "银杏"),
                ("End", "夜幕"),
                ("Home", "晨雾"),
            ]:
                drawer.evaluate("el=>el.scrollTop=0")
                page.keyboard.press(key)
                focused_in_view(page, name, anchor)
        page.keyboard.press("Escape")
        expect(drawer).to_have_count(0)

    start()
    second.click()
    page.keyboard.press("Escape")
    expect(second).to_be_focused()
    resize(1280, 569)
    anchor = gallery_top(page)
    focused_in_view(page, "银杏", anchor)
    page.keyboard.press("ArrowDown")
    focused_in_view(page, "海风", anchor)
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)
    print("PASS Tab, return, direct resize and offscreen keyboard navigation")


def check_resize(page, shot):
    drawer = page.locator(".model-detail")
    card = page.locator(".fan-card[aria-current=true]")
    second = button(page, "查看服装 2 月白")
    source = page.locator('.card[title="A/Mist Temple.safetensors"]')

    def resize(w, h):
        page.set_viewport_size({"width": w, "height": h})
        settle(page)

    def fourth():
        expect(card).to_be_visible()
        card.focus()
        page.keyboard.press("Home")
        for _ in range(3):
            page.keyboard.press("ArrowDown")
        expect(card).to_have_text("银杏")

    resize(1440, 900)
    source.click()
    for height, action in [
        (570, "Escape"),
        (569, "Escape"),
        (510, "返回"),
        (510, "shade"),
        (569, "back"),
    ]:
        resize(1440, 900)
        fourth()
        second.click()
        expect(page.locator(".viewing-costume h2")).to_have_text("Mist Temple / 月白")
        resize(1280, height)
        if action == "返回":
            button(page, "返回").click()
        elif action == "shade":
            page.mouse.click(4, 4)
        elif action == "back":
            page.go_back()
        else:
            page.keyboard.press("Escape")
        expect(card).to_have_text("银杏")
        expect(card if height < 570 else second).to_be_focused()
        page.keyboard.press("ArrowDown")
        expect(card).to_have_text("海风")

    def inside(el):
        expect(el).to_be_visible()
        box = el.bounding_box()
        view = drawer.bounding_box()
        for axis, length in [("x", "width"), ("y", "height")]:
            assert (
                view[axis] <= box[axis]
                and box[axis] + box[length] <= view[axis] + view[length]
            ), (box, view)

    for width, height, block, key, dx in [
        (390, 600, "end", "", 80),
        (640, 380, "center", "Home", -70),
        (390, 844, "start", "End", 80),
        (540, 340, "end", "Home", 80),
    ]:
        resize(width, height)
        fourth()
        if key:
            page.keyboard.press(key)
        card.evaluate("(el,b)=>el.scrollIntoView({block:b})", block)
        expect(card).to_be_in_viewport(ratio=0.99)
        card.hover()
        hint = page.locator(".fan-hint")
        box = card.bounding_box()
        page.mouse.down()
        inside(hint)
        page.mouse.move(
            box["x"] + box["width"] / 2 + dx, box["y"] + box["height"] / 2, steps=4
        )
        if key == "End":
            expect(hint).to_have_text("暂无服装词")
        else:
            expect(hint.locator("span")).to_have_count(1)
            expect(hint.locator(".armed")).to_contain_text("松开")
        inside(hint)
        shot(f"drag-{width}-{height}")
        page.mouse.up()
        status = page.locator(".fan-receipt [role=status]")
        expect(status).to_have_text("暂无服装词" if key == "End" else "已复制")
        inside(status)
        shot(f"receipt-{width}-{height}")

    page.evaluate("document.documentElement.style.fontSize='200%'")
    for height in (600, 844):
        resize(390, height)
        fourth()
        page.keyboard.press("End")
        card.evaluate("e=>e.scrollIntoView({block:'center'})")
        card.hover()
        count = page.evaluate("window.writes")
        page.mouse.down()
        expect(hint).to_have_text("暂无服装词")
        for shift in [0, 76]:
            if shift:
                page.mouse.move(195 + shift, card.bounding_box()["y"] + 70)
            inside(hint)
            expect(hint).to_have_text("暂无服装词")
            assert card.evaluate("""card=>{
              const rect=el=>el.getBoundingClientRect()
              const nav=rect(document.querySelector('.fan-nav'))
              const hint=rect(document.querySelector('.fan-hint'))
              const icon=rect(card.querySelector('.missing-cover'))
              const name=rect(card.querySelector('strong'))
              return icon.bottom < name.top && (hint.bottom<=nav.top || hint.top>=nav.bottom)
            }""")
        page.mouse.up()
        assert page.evaluate("window.writes") == count
    for scale in ["100%", "200%"]:
        page.evaluate("scale=>document.documentElement.style.fontSize=scale", scale)
        resize(390, 844)
        fourth()
        card.evaluate("el=>el.scrollIntoView({block:'center'})")
        if scale == "200%":
            card.hover()
            card_box = card.bounding_box()
            page.mouse.down()
            page.mouse.move(card_box["x"] - 20, card_box["y"] + card_box["height"] / 2)
            inside(hint)
            shot("large-hint")
            page.mouse.move(
                card_box["x"] + card_box["width"] / 2,
                card_box["y"] + card_box["height"] / 2,
            )
            page.mouse.up()
            expect(status).to_have_count(0)
        resize(1440, 900)
        expect(card).to_be_in_viewport()
        settle(page)
        assert drawer.evaluate("""el=>{
            const r=el.getBoundingClientRect()
            return [...el.querySelectorAll('.fan-slot:not([inert]),.fan-nav,.costume-fan')].every(node=>{
                const b=node.getBoundingClientRect()
                return b.left>=0 && b.right<=innerWidth && (b.right<=r.left || b.left>=r.right)
            })
        }""")
        shot("restore-" + scale[:-1])
        page.get_by_text("复制完整词", exact=True).click()
        assert page.evaluate("navigator.clipboard.readText()") == "Cloud, cape, silk 3"
        close = page.get_by_title("关闭详情").bounding_box()
        page.mouse.click(
            close["x"] + close["width"] / 2, close["y"] + close["height"] / 2
        )
        expect(drawer).to_have_count(0)
        if scale == "100%":
            source.click()
    page.evaluate("document.documentElement.style.fontSize=''")
    print("PASS fan resize focus, inline feedback and panel hit targets")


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
    sheet = page.locator(".viewing-costume")

    def drag(target, x, action=None):
        r = target.bounding_box()
        a, b = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
        page.mouse.move(a, b)
        page.mouse.down()
        page.mouse.move(a + x, b, steps=16 if video else 4)
        pause(350)
        if action == "back":
            page.mouse.move(a, b, steps=8)
            expect(page.locator(".fan-hint")).to_have_text("松开取消")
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
        page.keyboard.press("ArrowRight")
        expect(page.locator(".hero img")).to_have_attribute("alt", "Mist Temple_1.png")
        model_image = page.locator(".hero img").get_attribute("src")
        card.click()
        expect(sheet.locator("h2")).to_have_text("Mist Temple / " + names[3])
        expect(sheet.locator("pre")).to_have_text("cape, silk 3")
        expect(page.locator("dialog[open]")).to_have_count(1)
        expect(page.locator(".costume-layer,.fan-shade,.fan-sheet")).to_have_count(0)
        expect(fan).to_have_attribute("inert", "")
        expect(fan).to_be_hidden()
        expect(button(page, "返回")).to_be_focused()
        expect(sheet.locator(".hero img")).to_have_attribute("alt", "Mist Temple_4.png")
        sheet.locator(".hero").click()
        expect(page.locator(".canvas")).to_be_visible()
        page.keyboard.press("ArrowLeft")
        page.keyboard.press("Escape")
        expect(page.locator("dialog[open]")).to_have_count(1)
        expect(sheet.locator(".hero img")).to_have_attribute("alt", "Mist Temple.png")
        pause(950)
        shot("outfit")
        button(page, "返回").click()
        expect(card).to_be_focused()
        pause()
        expect(page.locator(".hero img")).to_have_attribute("src", model_image)
        assert page.evaluate("window.writes") == 0
        page.evaluate("""()=>{
            const write=navigator.clipboard.writeText
            navigator.clipboard.writeText=text=>new Promise(resolve=>{
              window.releaseWrite=()=>{navigator.clipboard.writeText=write;resolve(write(text))}
            })
        }""")
        drag(card, -86)
        expect(fan.locator("[aria-busy=true]")).to_have_count(1)
        expect(fan.get_by_role("status")).to_have_count(0)
        page.evaluate("releaseWrite()")
        expect(fan.get_by_role("status")).to_have_text("已复制")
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
            expect(fan).not_to_have_class(re.compile(r"\bspreading\b"))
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
        expect(card.get_by_role("img", name="暂无封面")).to_be_visible()
        settle(page)
        drag(card, 80)
        expect(fan.get_by_role("status")).to_have_text("暂无服装词")
        assert read() == "cape, silk 0"
        other = button(page, "查看服装 6 霜色")
        other.click()
        expect(sheet.locator("h2")).to_have_text("Mist Temple / " + names[5])
        page.keyboard.press("Escape")
        expect(other).to_be_focused()
        expect(card.get_by_role("img", name="暂无封面")).to_be_visible()
        drag(other, -80)
        assert read() == "Cloud, cape, silk 5"
        for x, action in [(24, None), (83, "escape"), (88, "lost")]:
            drag(other, x, action)
            assert read() == "Cloud, cape, silk 5"
        assert page.evaluate("window.writes") == 5
        page.keyboard.press("Escape")
        expect(source).to_be_focused()
        assert gallery_top(page) == before
        check_focus(page, shot)
        check_resize(page, shot)
        source.click()
        expect(card).to_be_visible()
        card.focus()
        page.keyboard.press("End")
        settle(page)
        page.evaluate(
            "() => {navigator.clipboard.writeText=()=>Promise.reject(new Error())}"
        )
        drag(other, 80)
        expect(page.get_by_role("dialog", name="手动复制")).to_be_visible()
        expect(page.locator("textarea")).to_have_value("cape, silk 5")
        assert page.locator("textarea").evaluate(
            "el=>el.selectionStart===0 && el.selectionEnd===el.value.length"
        )
        page.keyboard.press("Escape")
        page.emulate_media(reduced_motion="reduce")
        expect(card).to_be_visible()
        card.focus()
        page.keyboard.press("Home")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        expect(sheet.locator("h2")).to_have_text("Mist Temple / " + names[1])
        expect(page.locator(".costume-flight")).to_have_count(0)
        page.set_viewport_size({"width": 390, "height": 844})
        settle(page)
        anchor = gallery_top(page)
        page.keyboard.press("Escape")
        focused_in_view(page, names[1], anchor)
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


def check_missing_preview(browser, root, state):
    fixture(root, "Cloud", 3)
    first = root / "A/Mist Temple.png"
    second = "Mist Temple_1.png"
    row = {
        "name": "晨雾",
        "prompt": "silk",
        "previews": [first.name, second],
        "main_preview_index": 1,
    }
    first.with_suffix(".json").write_text(json.dumps({"costumes": [row]}))
    with serve(state) as url:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(5000)
        # Disable HTTP cache without mocking the preview response.
        page.route("**/*", lambda route: route.continue_())
        page.goto(url)
        choose(page, root)
        page.locator('.card[title="A/Mist Temple.safetensors"]').click()
        page.locator(".fan-card[aria-current=true]").click()
        hero = page.locator(".viewing-costume .hero")
        hero.click()
        canvas = page.locator(".canvas")
        expect(canvas).to_be_visible()
        first.rename(root / "withdrawn.png")
        with page.expect_response(
            lambda r: "/api/preview?" in r.url and r.status == 404
        ):
            page.keyboard.press("ArrowLeft")
        retry = canvas.get_by_text("预览无法读取 · 重试")
        expect(retry).to_be_visible()
        expect(hero).to_be_disabled()
        page.keyboard.press("ArrowRight")
        expect(canvas.locator("img")).to_have_attribute("alt", second)
        page.keyboard.press("ArrowLeft")
        expect(retry).to_be_visible()
        expect(hero).to_be_disabled()
        page.keyboard.press("Escape")
        expect(page.locator("dialog[open]")).to_have_count(1)
        expect(button(page, "返回")).to_be_focused()
        button(page, "服装图 2").click()
        expect(hero.locator("img")).to_have_attribute("alt", second)
        expect(canvas).to_have_count(0)
        expect(page.locator("dialog[open]")).to_have_count(1)
        hero.click()
        expect(canvas).to_be_visible()
        page.keyboard.press("ArrowLeft")
        expect(retry).to_be_visible()
        (root / "withdrawn.png").rename(first)
        retry.click()
        expect(canvas.locator("img")).to_have_js_property("complete", True)
        page.keyboard.press("Escape")
        expect(hero.locator("img")).to_have_attribute("alt", first.name)
        expect(hero).to_be_enabled()
        page.close()
        print("PASS costume inspector 404, step, return, thumbnail and retry")


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
        print(browser.version)
        check_missing_preview(
            browser, Path(tmp) / "missing", Path(tmp) / "missing-state"
        )
        check(browser, Path(tmp) / "library", Path(tmp) / "state")
        browser.close()
