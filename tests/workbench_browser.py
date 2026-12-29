"""Exercise recipes and diagnostics using the production bundle and synthetic data."""

import json
import os
import re
from pathlib import Path

from gallery_browser import EXTENDED, button, fixture, settle
from playwright.sync_api import expect


def watch_motion(page, selector):
    # Observe actual inline GSAP frames, even when Playwright waits for stability.
    page.evaluate(
        """selector => {
        window.probe?.disconnect()
        window.framesSeen = []
        window.probe = new MutationObserver(records => {
            for (const {target} of records) {
                if (!target.matches(selector) || !target.style.transform) continue
                const m = new DOMMatrix(getComputedStyle(target).transform)
                if (m.e || m.f || m.a !== 1) framesSeen.push([m.e,m.f,m.a])
            }
        })
        probe.observe(document.body,{subtree:true,attributes:true,attributeFilter:['style']})
    }""",
        selector,
    )


def moved(page, axis=1):
    page.wait_for_function(
        "axis => framesSeen.some(f => f[axis] !== (axis===2 ? 1 : 0))", arg=axis
    )
    page.evaluate("probe.disconnect()")


def check_members(page):
    rows = page.locator(".member")
    join = button(page, "加入 LoRA")
    expect(join).to_be_focused()
    expect(page.locator(".picker")).to_have_count(0)
    night = rows.filter(has_text="Night Street")
    night.evaluate("el => window.nightRow = el")
    for direction, index in [("上移", 0), ("下移", 1)]:
        watch_motion(page, ".member")
        page.get_by_title(direction + " Night Street").click()
        moved(page)
        assert rows.nth(index).evaluate("el => el === nightRow")
        expect(rows.nth(index)).to_be_focused()
        assert (
            page.locator(".output pre")
            .text_content()
            .startswith("<lora:Night Street" if not index else "<lora:Mist Temple")
        )
    watch_motion(page, ".member")
    button(page, "移除 Mist Temple").click()
    moved(page)
    expect(night).to_be_focused()
    expect(page.locator(".output pre")).not_to_contain_text("Mist Temple")
    watch_motion(page, ".member")
    button(page, "撤销移除 Mist Temple").click()
    moved(page)
    assert rows.last.evaluate("el => el === nightRow")
    expect(rows.first).to_be_focused()

    watch_motion(page, ".picker")
    join.click()
    expect(page.get_by_label("搜索 LoRA")).to_be_focused()
    moved(page)
    expect(page.locator(".matches button", has_text="Night Street")).to_be_disabled()
    button(page, "移除 Night Street").click()
    page.locator(".matches button", has_text="Night Street").click()
    expect(button(page, "撤销移除 Night Street")).to_be_disabled()
    watch_motion(page, ".picker[inert]")
    button(page, "完成").click()
    moved(page)
    expect(join).to_be_focused()
    expect(page.locator(".picker")).to_have_count(0)

    join.click()
    page.emulate_media(reduced_motion="reduce")
    expect(page.locator(".picker")).to_have_css("transform", "none")
    button(page, "完成").click()
    expect(page.locator(".picker")).to_have_count(0)
    button(page, "ComfyUI 清单").click()
    expect(page.locator(".formats .plate")).to_have_css("transform", "none")
    button(page, "WebUI").click()
    page.emulate_media(reduced_motion="no-preference")
    if EXTENDED:
        page.set_viewport_size({"width": 1080, "height": 680})
        page.evaluate("document.documentElement.style.fontSize='200%'")
        watch_motion(page, ".formats .plate")
        button(page, "ComfyUI 清单").click()
        assert page.evaluate("""() => {
            probe.disconnect()
            const [web,list] = document.querySelectorAll('.formats button')
            return web.offsetTop === list.offsetTop || !framesSeen.length
        }""")
        button(page, "WebUI").click()
        page.evaluate("document.documentElement.style.fontSize=''")
        page.set_viewport_size({"width": 1440, "height": 900})
    print(
        "PASS member identity, reorder, picker, undo, duplicate guard and reduced motion"
    )


def check_layout(page):
    expect(page.locator(".recipe-actions button")).to_have_count(2)
    close = page.get_by_title("关闭配方").bounding_box()
    delete = button(page, "删除配方").bounding_box()
    assert abs(delete["y"] - close["y"]) > 72
    for selector in (".member", ".output", ".effects"):
        block = page.locator(selector).first
        expect(block).to_have_css("border-top-width", "0px")
        expect(block).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    expect(page.locator(".output pre")).to_have_count(1)
    expect(page.locator(".output pre")).to_have_css(
        "background-color", "rgb(245, 245, 247)"
    )
    assert page.get_by_label("Night Street 精调").evaluate(
        "e=>e.offsetWidth >= 5.5 * parseFloat(getComputedStyle(e).fontSize)"
    )
    if EXTENDED:
        page.set_viewport_size({"width": 780, "height": 760})
        expect(button(page, "跳到复制预览")).to_be_visible()
        assert page.locator(".recipe-columns").evaluate(
            "e=>e.lastElementChild.offsetTop >= e.firstElementChild.offsetTop + e.firstElementChild.offsetHeight"
        )
        button(page, "跳到复制预览").click()
        expect(page.get_by_role("heading", name="复制预览")).to_be_focused()
        button(page, "返回配方成员").click()
        page.set_viewport_size({"width": 1440, "height": 900})
    expect(page.locator(".effects-title button")).to_have_count(2)
    button(page, "ComfyUI 清单").click()
    page.locator(".output .primary").click()
    expect(page.locator(".output .primary")).to_contain_text("已复制")
    button(page, "WebUI").click()
    expect(page.locator(".recipe-title small")).to_have_text("已保存")


def check_touch_selection(browser, url):
    page = browser.new_page(
        viewport={"width": 1440, "height": 900}, has_touch=True, reduced_motion="reduce"
    )
    page.goto(url)
    button(page, "组合配方").click()
    page.locator(".recipe-card", has_text="Blue Hour").click()
    tiles = page.locator(".effects-grid button:first-child")
    image = tiles.last.locator("img")
    delete = page.locator(".tile-delete").last
    confirm = page.get_by_role("dialog", name="删除效果图")
    expect(tiles).to_have_text(["A", "B", ""])
    for width, height, font in (
        (
            (640, 800, 100),
            (640, 800, 200),
            (540, 340, 100),
            (1440, 900, 100),
        )
        if EXTENDED
        else [(1440, 900, 100)]
    ):
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate(
            "size => document.documentElement.style.fontSize = size", f"{font}%"
        )
        image.scroll_into_view_if_needed()
        box = image.bounding_box()
        expect(delete).to_have_css("opacity", "1")
        target = delete.bounding_box()
        assert min(target["width"], target["height"]) >= 44
        # A locator tap checks for interception before dispatching the touch.
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        expect(confirm).to_have_count(0)
        expect(tiles).to_have_text(["A", "", "B"])
        delete.tap()
        expect(confirm).to_be_visible()
        button(page, "取消").tap()
        expect(confirm).to_have_count(0)
        expect(tiles).to_have_text(["A", "", "B"])
        assert image.bounding_box()["height"] == box["height"]
        tiles.nth(1).tap()
        expect(tiles).to_have_text(["A", "B", ""])
        print("PASS touch selection and delete cancel", width, height, font)
    page.close()


def check_selection(page):
    tiles = page.locator(".effects-grid button:first-child")
    watch_motion(page, ".effects-grid strong")
    tiles.last.click()
    moved(page, 2)
    expect(tiles.last).to_contain_text("B")
    expect(tiles.last).to_have_css("border-top-color", "rgb(0, 113, 227)")
    expect(tiles.first).to_contain_text("A")
    tiles.last.click()
    expect(button(page, "对比 A / B")).to_be_disabled()
    tiles.nth(1).click()
    expect(tiles.nth(1)).to_contain_text("B")
    expect(tiles.last).not_to_contain_text("B")


def cancel_drag(page, repeat, expected, tabs=0):
    slider = page.get_by_role("slider", name="Night Street 权重")
    weight = page.get_by_label("Night Street 精调")
    output = page.locator(".output pre")
    before = output.text_content()
    slider.scroll_into_view_if_needed()
    box = slider.bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 30, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.4, y)
    expect(weight).not_to_have_value(expected)
    if tabs:
        expect(weight).to_have_value("0.65")
        page.keyboard.press("Tab")
        expect(weight).to_be_focused()
        if tabs == 2:
            page.keyboard.press("Tab")
            expect(weight).not_to_be_focused()
            expect(slider).not_to_be_focused()
        page.mouse.move(box["x"] + box["width"] * 0.5, y)
        expect(weight).to_have_value("0.80")
        page.keyboard.press("Escape")
    elif repeat:
        page.keyboard.down("Escape")
        page.keyboard.down("Escape")
        page.keyboard.up("Escape")
    else:
        page.keyboard.press("Escape")
        page.keyboard.press("Shift")
    page.mouse.move(box["x"] + box["width"] * 0.6, y)
    page.mouse.up()
    expect(page.locator("dialog[open]")).to_have_count(1)
    if not tabs:
        expect(slider).to_be_focused()
    expect(weight).to_have_value(expected)
    expect(slider).to_have_value(str(float(expected)))
    assert output.text_content() == before


def check_compare_return(page):
    source = button(page, "对比 A / B")
    tiles = page.locator(".effects-grid button:first-child")
    tiles.last.click()
    drawer = page.locator(".recipe-drawer")
    for escape in (True, False):
        page.set_viewport_size({"width": 1440, "height": 900})
        drawer.evaluate("el => el.scrollTop = 0")
        source.press("Enter")
        expect(button(page, "返回配方")).to_be_focused()
        if EXTENDED:
            page.set_viewport_size({"width": 540, "height": 340})
        if escape:
            page.keyboard.press("Escape")
        else:
            button(page, "返回配方").click()
        expect(source).to_be_focused()
        box = source.bounding_box()
        assert 3 <= box["y"] <= page.viewport_size["height"] - 3 - box["height"], box
        expect(tiles.first).to_contain_text("A")
        expect(tiles.last).to_contain_text("B")
        expect(tiles.first).to_be_in_viewport(ratio=1)
        expect(tiles.last).to_be_in_viewport(ratio=1)
        expect(source).to_have_css("outline-width", "2px")
        if escape:
            expect(source).to_be_in_viewport(ratio=1)
            assert source.evaluate("el => el.matches(':focus-visible')")
        print("PASS resized compare return", "Esc" if escape else "button", box)
        if folder := os.getenv("WORKBENCH_SHOTS"):
            page.screenshot(path=Path(folder) / f"return-{escape}.png")
        before = drawer.evaluate("el => el.scrollTop")
        source.press("Enter")
        page.keyboard.press("Escape")
        expect(source).to_be_focused()
        assert drawer.evaluate("el => el.scrollTop") == before
    page.set_viewport_size({"width": 1440, "height": 900})
    tiles.nth(1).click()


def capture(page, label):
    folder = os.getenv("WORKBENCH_SHOTS")
    if not folder:
        return
    for width, height in (
        [
            (1440, 900),
            (1280, 760),
            (1080, 680),
            (720, 450),
            (640, 380),
            (540, 340),
        ]
        if EXTENDED
        else [(1440, 900)]
    ):
        page.set_viewport_size({"width": width, "height": height})
        settle(page)
        assert page.locator(".desk,dialog[open]").evaluate_all(
            "els=>els.every(e=>e.scrollWidth<=e.clientWidth+1)"
        ), (width, label)
        if width >= 960:
            page.screenshot(path=Path(folder) / f"{label}-{width}.png")
            if not EXTENDED:
                continue
            page.evaluate("document.documentElement.style.fontSize='200%'")
            settle(page)
            assert page.locator(".desk,dialog[open]").evaluate_all(
                "els=>els.every(e=>e.scrollWidth<=e.clientWidth+1)"
            ), (width, label, "large text")
            if width == 1080:
                page.screenshot(path=Path(folder) / f"{label}-{width}-large.png")
            page.evaluate("document.documentElement.style.fontSize=''")
        elif width == 540:
            page.screenshot(path=Path(folder) / f"{label}-{width}.png")
    page.set_viewport_size({"width": 1440, "height": 900})


def alternating_copy(page, first, second, positive, other):
    for target, text in [(first, positive), (second, other), (first, positive)]:
        target.click()
        expect(target).to_contain_text("已复制")
        assert page.evaluate("navigator.clipboard.readText()") == text


def check_horizontal_pan(page, frames, images):
    # Crossing the center of a replaced element can select the entire bitmap.
    if EXTENDED:
        page.set_viewport_size({"width": 1280, "height": 760})
    for frame in frames.all():
        box = frame.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        for offset in (44, -44):
            page.mouse.move(x - offset, y)
            page.mouse.down()
            page.mouse.move(x + offset, y, steps=8)
            page.mouse.up()
            assert not images.evaluate_all("""imgs => imgs.some(img =>
                getSelection().containsNode(img, true))"""), (x, offset)
    page.set_viewport_size({"width": 1440, "height": 900})
    print("PASS A/B horizontal pan in both directions without native selection")


def check_compare(page):
    frames = page.locator(".pair")
    images = frames.locator("img")
    expect(images).to_have_count(2)

    def check_fit():
        for image in images.all():
            image.evaluate("im=>im.decode()")
            expect(image).to_have_css("object-fit", "contain")
            assert image.evaluate("""im=>{
                const rect = im.getBoundingClientRect(), frame=im.parentElement.getBoundingClientRect()
                return rect.left >= frame.left-1 && rect.right<=frame.right+1 &&
                    rect.top>=frame.top-1 && rect.bottom<=frame.bottom+1
            }""")

    def drag():
        box = frames.first.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + box["width"] * 0.4, y + box["height"] * 0.4, steps=4)
        page.mouse.up()

    # Only the filename should give up space, never the zoom controls or canvas.
    original = [frame.bounding_box() for frame in frames.all()]
    page.locator(".compare select").last.evaluate(
        "e=>e.selectedOptions[0].textContent='mist-temple-'.repeat(16)+'.png'"
    )
    for section in page.locator(".compare section").all():
        select = section.locator("select")
        expect(section.locator(".line")).to_have_css("color", "rgb(255, 255, 255)")
        expect(select).to_have_css("color", "rgb(29, 29, 31)")
        for control in section.locator(".line button").all():
            assert control.bounding_box()["y"] == select.bounding_box()["y"]
            assert control.bounding_box()["width"] >= 36
    expect(page.locator(".compare-tools label")).to_have_css(
        "color", "rgb(255, 255, 255)"
    )
    left, right = [frame.bounding_box() for frame in frames.all()]
    assert [left, right] == original
    assert abs(left["y"] - right["y"]) <= 1
    assert left["height"] == right["height"]
    assert right["x"] - left["x"] - left["width"] == 12
    images.first.evaluate("img=>img.src='data:image/png,broken'")
    frames.first.get_by_role("button", name="重试").click()
    expect(frames.first.locator("img")).to_have_attribute("src", re.compile("retry=1"))
    check_fit()
    drag()
    check_fit()
    plus = page.locator(".compare button", has_text="+").first
    plus.click()
    expect(page.locator(".compare")).to_contain_text("125%")
    check_horizontal_pan(page, frames, images)
    drag()
    # For both linked images, pan only the overflow beyond the fitted frame.
    for image in images.all():
        assert image.evaluate("""im=>{
            const m=new DOMMatrix(getComputedStyle(im).transform)
            const fit=Math.min(im.width/im.naturalWidth,im.height/im.naturalHeight)
            return m.a===1.25 && m.f>0 &&
              Math.abs(m.e)<=Math.max(0,(im.naturalWidth*fit*m.a-im.width)/2)+1 &&
              Math.abs(m.f)<=Math.max(0,(im.naturalHeight*fit*m.d-im.height)/2)+1
        }""")
    button(page, "复位").click()
    check_fit()
    plus.click()
    linked = page.get_by_label("联动缩放")
    linked.uncheck()
    page.locator(".compare select").first.select_option(index=2)
    expect(page.locator(".compare section").first).to_contain_text("100%")
    expect(page.locator(".compare section").last).to_contain_text("125%")
    linked.check()
    plus.click()
    page.locator(".compare select").first.select_option(index=0)
    check_fit()
    page.locator(".compare select").first.select_option(index=2)
    check_fit()
    if EXTENDED:
        page.set_viewport_size({"width": 640, "height": 380})
        check_fit()
        upper, lower = [frame.bounding_box() for frame in frames.all()]
        assert upper["x"] == lower["x"] and upper["height"] == lower["height"]
        assert lower["y"] > upper["y"] + upper["height"]
        frames.first.hover()
        page.mouse.wheel(0, 500)
        expect(frames.last).to_be_in_viewport(ratio=0.95)
        page.set_viewport_size({"width": 1440, "height": 900})
    print("PASS fitted compare, bounded linked pan, reset, swap")


def delayed_gallery(page):
    held = []
    pattern = "**/api/combination-previews/**"
    page.route(pattern, lambda route: held.append(route), times=1)
    with page.expect_request(pattern):
        page.locator(".recipe-card", has_text="Blue Hour").click()
    page.get_by_label("配方名称").fill("Blue Hour · Summer")
    with page.expect_response(lambda r: r.request.method == "PUT") as result:
        button(page, "保存配方").click()
    assert result.value.status == 200
    expect(page.locator(".recipe-title")).to_contain_text("已保存")
    stale = held[0]
    with page.expect_response(lambda r: r.url == stale.request.url) as old:
        stale.continue_()
    assert old.value.status == 409
    expect(page.locator(".effects-grid img")).to_have_count(2)
    page.get_by_label("配方名称").fill("Blue Hour · Fall")
    with page.expect_response(lambda r: r.request.method == "PUT") as again:
        button(page, "保存配方").click()
    assert again.value.status == 200
    expect(page.locator(".recipe-title")).to_contain_text("已保存")
    print("PASS PUT 200, stale gallery GET 409, refreshed gallery and PUT 200")


def check_note_conflict(browser, url, page, root):
    other = browser.new_page(
        viewport={"width": 1440, "height": 900},
    )
    other.goto(url)
    button(other, "库体检").click()
    other.locator(".issues button", has_text="缺少信息").click()
    for p in [page, other]:
        button(p.locator(".finding", has_text="A/Mist Temple"), "补备注").click()
        field = p.get_by_label("备注", exact=True)
        expect(field).to_be_focused()
        expect(field).to_have_value("")
    for p, text, status in [(page, "checked", 200), (other, "second", 409)]:
        p.get_by_label("备注", exact=True).fill(text)
        with p.expect_response("**/update-config") as saved:
            button(p, "保存").click()
        assert saved.value.status == status
    expect(other.locator(".drawer [role=alert]")).to_contain_text("草稿已保留")
    expect(button(other, "保存")).to_be_enabled()
    expect(other.get_by_label("备注", exact=True)).to_have_value("second")
    assert json.loads((root / "A/Mist Temple.json").read_text())["notes"] == "checked"
    button(other, "取消修改").click()
    expect(other.locator(".drawer")).to_contain_text("checked")
    expect(other.locator(".drawer [role=alert]")).to_have_count(0)
    other.close()
    expect(button(page, "编辑")).to_be_enabled()
    expect(page.locator(".drawer")).to_contain_text("checked")
    page.keyboard.press("Escape")
    print(
        "PASS same-field 409, original on disk, draft retained and cancel shows current"
    )


def check_large_text(page):
    page.set_viewport_size({"width": 1280, "height": 760})
    page.evaluate("document.documentElement.style.fontSize='200%'")
    origin = button(page, "补触发词")
    origin.click()
    field = page.get_by_label("触发词", exact=True)
    expect(field).to_be_focused()
    assert field.evaluate("""el=>{
        const label=el.closest('label').getBoundingClientRect()
        return label.top>=4 && label.bottom<=innerHeight-4
    }""")
    page.keyboard.press("Escape")
    expect(origin).to_be_focused()
    page.evaluate("document.documentElement.style.fontSize=''")
    page.set_viewport_size({"width": 1440, "height": 900})


def workbench(browser, url, app, root):
    fixture(root, "demo", 15)
    first = root / "A/Mist Temple.png"
    second = root / "Night Street.png"
    for path, words in [(first, "mist, cinematic"), (second, "cinematic, lanterns")]:
        path.with_suffix(".json").write_text(
            json.dumps({"activation text": words, "base_model": "SDXL"})
        )
    (root / "B/Mist Temple.safetensors").write_bytes(
        first.with_suffix(".safetensors").read_bytes()
    )
    (root / "Dusk.json").write_text(json.dumps({"activation text": " , ， , "}))
    legacy = root / "LoraCombine/old/config.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(
        json.dumps(
            {
                "name": "Legacy",
                "positive_prompt": "mist, untouched",
                "custom": 123,
                "loras": [{"name": "Mist Temple.safetensors", "custom": "keep"}],
            }
        )
    )
    assert (
        app.test_client().post("/config", json={"lora_path": str(root)}).status_code
        == 200
    )
    page = browser.new_page(
        viewport={"width": 1440, "height": 900},
        permissions=["clipboard-read", "clipboard-write"],
    )
    page.set_default_timeout(4500)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("""{
      const write = navigator.clipboard.writeText.bind(navigator.clipboard)
      window.copyCount=0
      navigator.clipboard.writeText = value => {window.copyCount++;return write(value)}
    }""")
    page.goto(url)
    page.locator('button.card[title="A/Mist Temple.safetensors"]').click()
    alternating_copy(
        page,
        page.locator('.drawer [title^="复制标签 "]'),
        page.locator('.drawer [title^="全部复制 "]'),
        "<lora:Mist Temple:0.8>",
        "mist, cinematic",
    )
    page.keyboard.press("Escape")
    button(page, "组合配方").click()
    watch_motion(page, ".recipe-drawer[open]")
    button(page, "新建配方").click()
    moved(page, 0)
    drawer = page.locator(".recipe-drawer")
    search = page.get_by_label("搜索 LoRA")
    expect(search).to_be_in_viewport()
    search.fill("no-such-model")
    expect(page.locator(".matches")).to_contain_text("没有匹配")
    expect(search).to_have_value("no-such-model")
    search.clear()
    page.get_by_label("配方名称").fill("Blue Hour · 暮色街景")
    watch_motion(page, ".member")
    for name in ["A/Mist Temple", "Night Street"]:
        page.locator(".matches button", has_text=name).click()
    moved(page)
    button(page, "完成").click()
    check_members(page)
    expect(drawer).to_contain_text("SDXL · 同系列")
    weight = page.get_by_label("Night Street 精调")
    slider = page.get_by_role("slider", name="Night Street 权重")
    slider.press("End")
    expect(weight).to_have_value("1.50")
    slider.press("ArrowLeft")
    expect(weight).to_have_value("1.45")
    cancel_drag(page, False, "1.45")
    cancel_drag(page, True, "1.45")
    for tabs in (1, 2):
        cancel_drag(page, False, "1.45", tabs)
    slider.press("Home")
    expect(weight).to_have_value("0.10")
    slider.press("End")
    expect(weight).to_have_value("1.50")
    slider.press("ArrowLeft")
    slider.press("ArrowLeft")
    expect(weight).to_have_value("1.40")
    slider.press("ArrowRight")
    box = slider.bounding_box()
    page.mouse.move(box["x"] + 30, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + 60, box["y"] + box["height"] / 2)
    page.keyboard.press("Escape")
    page.mouse.up()
    expect(weight).to_have_value("1.45")
    expect(slider).to_be_focused()
    expect(page.locator("dialog[open]")).to_have_count(1)
    for interruption in ("pointercancel", "blur"):
        slider.hover()
        page.mouse.down()
        expect(weight).not_to_have_value("1.45")
        if interruption == "pointercancel":
            slider.dispatch_event("pointercancel", {"pointerId": 999})
            expect(weight).not_to_have_value("1.45")
            slider.dispatch_event("pointercancel")
        else:
            page.evaluate("window.dispatchEvent(new FocusEvent('blur'))")
        expect(weight).to_have_value("1.45")
        page.mouse.up()
        page.keyboard.press("Escape")
        expect(button(page, "继续编辑")).to_be_focused()
        button(page, "继续编辑").click()
        expect(slider).to_be_focused()
    page.keyboard.press("Tab")
    expect(weight).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(slider).to_be_focused()
    print("PASS drag across Tab × 1/2, pointercancel, blur and keyboard recovery")
    slider.dispatch_event("wheel", {"deltaY": -1})
    expect(weight).to_have_value("1.50")
    weight.fill("0.611")
    expect(weight).to_have_value("0.611")
    expect(page.locator(".output pre")).to_have_count(0)
    expect(button(page, "保存配方")).to_be_disabled()
    button(page, "定位第 2 项 · 权重无效").click()
    expect(page.locator(".member").last).to_be_focused()
    expect(weight).to_have_value("0.611")
    weight.fill("0.60")
    page.get_by_label("公共场景").fill("blue hour")
    page.get_by_label("负向提示词").fill("blur")
    for label, expected in [
        (
            "复制 WebUI",
            "<lora:Mist Temple:0.8> <lora:Night Street:0.6>, mist, cinematic, lanterns, blue hour",
        ),
        (
            "复制清单",
            "Mist Temple × 0.8\nNight Street × 0.6\n正向　mist, cinematic, lanterns, blue hour\n负向　blur",
        ),
    ]:
        if label == "复制清单":
            watch_motion(page, ".formats .plate")
            button(page, "ComfyUI 清单").click()
            moved(page, 0)
        assert page.locator(".output pre").text_content() == expected
        before = page.evaluate("copyCount")
        page.locator(".output .primary").dblclick()
        expect(page.locator(".output .primary")).to_contain_text("已复制")
        assert page.evaluate("navigator.clipboard.readText()") == expected
        assert page.evaluate("copyCount") == before + 1
    button(page, "WebUI").click()

    alternating_copy(
        page,
        page.locator(".output .primary"),
        page.locator(".output .copy").last,
        page.locator(".output pre").text_content(),
        "blur",
    )

    def lose_receipt(route):
        assert route.request.method == "POST"
        assert route.fetch().ok
        route.abort()

    page.route("**/api/lora-combinations", lose_receipt, times=1)
    page.locator(".member").first.evaluate("el => window.firstMember = el")
    page.locator(".recipe-title .primary").dblclick()
    expect(drawer).to_contain_text("已保存")
    assert page.locator(".member").first.evaluate("el => el === firstMember")
    expect(button(page, "撤销移除 Night Street")).to_have_count(0)
    cancel_drag(page, True, "0.60")
    page.keyboard.press("Escape")
    expect(page.locator(".recipe-card", has_text="Blue Hour")).to_be_focused()
    page.locator(".recipe-card", has_text="Blue Hour").click()
    print("PASS drag cancellation through Shift and repeated Esc, independent exit")
    expect(page.locator(".drop-zone")).to_be_enabled()
    page.locator(".effects input").set_input_files([first, second, root / "A/Iris.png"])
    expect(page.locator(".effects-grid img")).to_have_count(3)
    expect(button(page, "对比 A / B")).to_be_enabled()
    page.get_by_label("配方名称").focus()
    expect(button(page, "撤销移除 Night Street")).to_have_count(0)
    check_layout(page)
    check_touch_selection(browser, url)
    check_selection(page)
    check_compare_return(page)
    capture(page, "recipe")
    watch_motion(page, ".compare-tools")
    button(page, "对比 A / B").click()
    moved(page)
    check_compare(page)
    capture(page, "compare")
    page.keyboard.press("Escape")
    expect(button(page, "对比 A / B")).to_be_focused()
    expect(page.locator(".effects-grid strong").last).to_have_text("A")
    expect(page.locator(".recipe-title small")).to_have_text("已保存")
    tile = page.locator(".effects-grid > div").first
    delete = tile.get_by_role("button", name="删除")
    marks = page.locator(".effects-grid button:first-child")
    before = marks.all_text_contents()
    page.mouse.move(0, 0)
    expect(delete).to_have_css("opacity", "0")
    height = tile.locator("img").bounding_box()["height"]
    tile.hover()
    expect(delete).to_have_css("opacity", "1")
    assert tile.locator("img").bounding_box()["height"] == height
    page.mouse.move(0, 0)
    delete.focus()
    expect(delete).to_have_css("opacity", "1")
    assert tile.locator("img").bounding_box()["height"] == height
    watch_motion(page, 'dialog[aria-label="删除效果图"][open]')
    delete.click()
    moved(page, 2)
    expect(button(page, "取消")).to_be_focused()
    watch_motion(page, 'dialog[aria-label="删除效果图"][inert]')
    button(page, "取消").click()
    moved(page, 2)
    assert marks.all_text_contents() == before
    delete.click()
    watch_motion(page, ".effects-grid > div")
    button(page, "确认删除").click()
    moved(page, 0)
    expect(page.locator(".effects-grid img")).to_have_count(2)
    button(page, "加入 LoRA").click()
    page.locator(".matches button", has_text="B/Mist Temple").click()
    button(page, "完成").click()
    expect(drawer).to_contain_text("SDXL 与 Flux 可能不兼容")
    button(page, "保存配方").click()
    expect(drawer).to_contain_text("已保存")
    button(page, "删除配方").click()
    expect(button(page, "取消")).to_be_focused()
    button(page, "取消").click()
    watch_motion(page, ".recipe-drawer[inert]")
    page.get_by_title("关闭配方").click()
    moved(page, 0)
    expect(page.locator(".recipe-card", has_text="Blue Hour")).to_be_focused()
    expect(page.locator(".recipe-card")).to_have_count(2)
    page.locator(".recipe-card", has_text="Blue Hour").click()
    expect(page.locator(".recipe-card[aria-expanded=true]")).to_contain_text(
        "Blue Hour"
    )
    expect(page.locator(".recipe-drawer[open]")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(page.locator(".recipe-card", has_text="Blue Hour")).to_be_focused()
    capture(page, "cards")
    page.reload()
    button(page, "组合配方").click()
    delayed_gallery(page)
    expect(weight).to_have_value("0.60")
    expect(page.locator(".effects-grid img")).to_have_count(2)
    other = browser.new_page(
        viewport={"width": 1440, "height": 900},
    )
    other.goto(url)
    button(other, "组合配方").click()
    other.locator(".recipe-card", has_text="Blue Hour").click()
    other.get_by_label("公共场景").fill("newer")
    button(other, "保存配方").click()
    expect(other.locator(".recipe-drawer")).to_contain_text("已保存")
    other.close()
    page.get_by_label("公共场景").fill("draft")
    button(page, "保存配方").click()
    expect(page.locator(".recipe-drawer [role=alert]")).to_contain_text("草稿已保留")
    expect(page.get_by_label("公共场景")).to_have_value("draft")
    page.keyboard.press("Escape")
    expect(button(page, "继续编辑")).to_be_focused()
    button(page, "继续编辑").click()
    watch_motion(page, 'dialog[aria-label="未保存的配方"][open]')
    page.get_by_title("关闭配方").click()
    moved(page, 2)
    button(page, "放弃修改").click()
    page.locator(".recipe-card", has_text="Legacy").click()
    expect(page.locator(".output pre")).to_have_count(0)
    button(page, "重新关联").click()
    page.locator(".matches button", has_text="B/Mist Temple").click()
    page.get_by_label("Mist Temple 精调").fill("0.7")
    button(page, "保存配方").click()
    expect(drawer).to_contain_text("已保存")
    stored = json.loads(legacy.read_text())
    assert stored["positive_prompt"] == "mist, untouched" and stored["custom"] == 123
    assert (
        stored["loras"][0]["custom"] == "keep"
        and stored["loras"][0]["rel_path"] == "B/Mist Temple.safetensors"
    )
    button(page, "删除配方").click()
    button(page, "确认删除").click()
    expect(button(page, "新建配方")).to_be_focused()
    expect(page.locator(".recipe-card")).to_have_count(1)
    print(
        "PASS recipe outputs, shared image revision, compare, reload, 409 and legacy relink"
    )
    button(page, "库体检").click()
    page.locator(".issues button", has_text="疑似重复").click()
    expect(page.locator(".findings")).to_contain_text("B/Mist Temple")
    capture(page, "health")
    page.locator(".issues button", has_text="缺少信息").click()
    if EXTENDED:
        check_large_text(page)
    button(page, "补触发词").click()
    expect(page.get_by_label("触发词", exact=True)).to_be_focused()
    page.get_by_label("触发词", exact=True).fill("dusk")
    button(page, "保存").click()
    expect(button(page, "编辑")).to_be_enabled()
    page.keyboard.press("Escape")
    expect(button(page, "补触发词")).to_have_count(0)
    check_note_conflict(browser, url, page, root)
    page.locator(".issues button", has_text="无预览图").click()
    row = page.locator(".finding", has_text="Dusk")
    button(row, "补预览").click()
    expect(button(page, "添加预览")).to_be_focused()
    page.locator(".drawer input[type=file]").set_input_files(first)
    expect(page.locator(".hero img")).to_be_visible()
    expect(button(page, "添加预览")).to_be_enabled()
    settle(page)
    page.keyboard.press("Escape")
    expect(page.locator(".drawer")).to_have_count(0)
    expect(row).to_have_count(0)
    page.locator(".bar", has_text="SDXL").click()
    expect(page.locator(".card").first).to_be_visible()
    assert not errors, errors
    page.close()
    print("PASS diagnostics distribution, duplicates, focused edits, upload and return")


def check_compare_exit(browser, url, app, recipes):
    from legacy_integration_browser import legacy

    _, config = legacy(recipes)
    for i, image in enumerate(["A/Mist Temple.png", "Night Street.png"]):
        (config.parent / f"{i}.png").write_bytes((recipes / image).read_bytes())
    response = app.test_client().post("/config", json={"lora_path": str(recipes)})
    assert response.status_code == 200
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(url)
    compare_exit(page)
    page.close()
    for save in (False, True):
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(url)
        compare_back(page, save)
        page.close()


def compare_back(page, save):
    start = page.url
    button(page, "组合配方").click()
    card = page.locator(".recipe-card")
    card.click()
    name = page.get_by_label("配方名称")
    original = name.input_value()
    draft = original + " Back"
    name.fill(draft)
    drawer = page.evaluate("history.state.layer")
    compare = button(page, "对比 A / B")
    compare.click()
    expect(button(page, "返回配方")).to_be_focused()
    page.go_back()
    expect(compare).to_be_focused()
    page.go_back()
    resume = button(page, "继续编辑")
    expect(resume).to_be_focused()
    resume.click()
    expect(compare).to_be_focused()
    expect(name).to_have_value(draft)
    # Closing the confirmation rewinds its history entry asynchronously.
    page.wait_for_function(
        "id => history.state?.layer === id", arg=drawer, timeout=3000
    )
    if save:
        button(page, "保存配方").click()
        expect(page.locator(".recipe-title small")).to_have_text("已保存")
    page.go_back()
    assert page.url == start
    if not save:
        expect(resume).to_be_focused()
        button(page, "放弃修改").click()
    expect(page.locator("dialog:modal")).to_have_count(0)
    expect(card).to_be_focused()
    page.keyboard.press("Enter")
    expect(name).to_have_value(draft if save else original)
    print("PASS browser Back after resume", "saved" if save else "discarded")


def compare_exit(page):
    button(page, "组合配方").click()
    card = page.locator(".recipe-card")
    card.click()
    name = page.get_by_label("配方名称")
    compare = button(page, "对比 A / B")
    resume = button(page, "继续编辑")
    modals = page.locator("dialog:modal")

    def escape():
        page.keyboard.press("Escape")

    for delay in (430, 0):
        name.fill("Moonrise Draft")
        compare.click()
        expect(button(page, "返回配方")).to_be_focused()
        escape()
        # Evaluating the page between presses can grant user activation and
        # mask Chromium's non-cancelable second dialog cancel.
        if delay:
            page.wait_for_timeout(delay)
        escape()
        expect(resume).to_be_visible()
        expect(resume).to_be_focused()
        expect(modals).to_have_count(2)
        if delay:
            button(page, "放弃修改").click()
            expect(modals).to_have_count(0)
            expect(card).to_be_focused()
            page.keyboard.press("Enter")
            expect(name).to_have_value("Moonrise")
        else:
            resume.click()
            expect(compare).to_be_focused()
            expect(name).to_have_value("Moonrise Draft")
            button(page, "保存配方").click()
            expect(page.locator(".recipe-title small")).to_have_text("已保存")

    compare.click()
    escape()
    escape()
    expect(modals).to_have_count(0)
    expect(card).to_be_focused()
    card.click()
    expect(name).to_have_value("Moonrise Draft")
    name.fill("Another edit")
    compare.click()
    button(page, "返回配方").click()
    expect(compare).to_be_focused()
    expect(name).to_have_value("Another edit")
    page.get_by_title("关闭配方").click()
    expect(resume).to_be_focused()
    escape()
    expect(name).to_have_value("Another edit")
    escape()
    button(page, "放弃修改").click()
    expect(modals).to_have_count(0)
    card.click()
    name.fill("Direct edit")
    escape()
    expect(resume).to_be_focused()
    resume.click()
    expect(name).to_have_value("Direct edit")
    page.mouse.click(10, 450)  # Drawer backdrop
    button(page, "放弃修改").click()
    expect(modals).to_have_count(0)
    button(page, "全部 LoRA").click()
    expect(page.locator(".card").first).to_be_visible()
    print("PASS compare exit, discard, resume, save and sidebar")
