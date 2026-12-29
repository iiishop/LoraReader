"""Production bundle, synthetic sidecars and real, revision-checked Flask writes."""

import json
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from costumes_browser import serve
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
    arrow = button(page, "展开 B")
    assert arrow.bounding_box()["width"] == 36
    assert branch.evaluate("""e=>{
      const row=e.parentElement.getBoundingClientRect(),r=e.getBoundingClientRect()
      return r.height>=36 && r.x===row.x+36 && r.right===row.right &&
        [r.left+1,r.right-1].every(x=>e.contains(document.elementFromPoint(x,r.y+r.height/2)))
    }""")
    arrow.click()
    expect(count).to_have_text("3")
    expect(arrow).to_have_attribute("aria-expanded", "true")
    branch.click(position={"x": branch.bounding_box()["width"] - 2, "y": 18})
    expect(arrow).to_have_attribute("aria-expanded", "true")
    expect(count).to_have_text("0")
    scope.select_option(label="包含子目录")
    expect(branch.locator("small")).to_have_text("1")
    expect(count).to_have_text("1")
    button(page, "全部 LoRA").click()
    mist(page)
    expect(page.get_by_text(original["description"])).to_be_visible()
    button(page, "编辑").click()
    expect(page.locator(".hero img")).to_be_hidden()
    expect(page.locator(".thumbnails")).to_be_hidden()
    expect(page.get_by_label("触发词", exact=True)).to_be_in_viewport(ratio=1)
    weight = page.get_by_label("推荐权重")
    original_weight = weight.input_value()
    weight.fill("invalid")
    expect(page.locator(".edit-status")).to_have_text("未保存")
    button(page, "保存").click()
    expect(weight).to_be_focused()
    expect(weight).to_have_value("invalid")
    weight.fill(original_weight)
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
    page.mouse.move(0, 0)
    expect(button(page, "基模型")).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    button(page, "基模型").click()
    option = page.get_by_label("Illustrious", exact=True)
    row = option.locator("..")
    row.click(position={"x": row.bounding_box()["width"] - 2, "y": 18})
    expect(option).to_be_checked()
    option.click()
    expect(option).not_to_be_checked()
    option.click()
    expect(option).to_be_checked()
    expect(count).to_have_text("1")
    page.get_by_label("MOSS", exact=True).check()
    expect(count).to_have_text("2")
    expect(page.locator("button.wide").first).to_contain_text("Illustrious +1")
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
    expect(page.locator(".banner.danger")).to_have_count(0)
    expect(count).to_have_text("7")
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


def responsive_navigation(page):
    menu = page.locator("main > .mobile")
    brand = page.locator(".brand")
    for width, height in [(720, 450), (640, 380), (540, 340)]:
        page.set_viewport_size({"width": width, "height": height})
        menu.press("Enter")
        expect(brand).to_be_focused()
        expect(page.locator("main")).to_have_js_property("inert", True)
        page.keyboard.press("Tab")
        expect(button(page, "全部 LoRA")).to_be_focused()
        row = page.locator(".folder").first
        row.focus()
        assert row.evaluate("""e=>{
            const r=e.getBoundingClientRect()
            return r.top>=0 && r.bottom<=innerHeight && e.clientHeight<=e.closest('.tree').clientHeight
        }""")
        page.keyboard.press("Escape")
        expect(menu).to_be_focused()

    trigger = page.locator(".conditions .mobile")
    trigger.click()
    popup = page.locator(".menu")
    popup.get_by_label("SDXL", exact=True).check()
    assert popup.evaluate("e=>{e.scrollTop=50;return e.scrollTop>0}")
    expect(popup).to_be_visible()
    scroll = page.locator("main > .scroll")
    assert scroll.evaluate("e=>{e.scrollTop=40;return e.scrollTop===40}")
    page.wait_for_function("""()=>{
       const t=document.querySelector('.conditions .mobile').getBoundingClientRect()
       const m=document.querySelector('.menu').getBoundingClientRect()
       return Math.abs(t.bottom+4-m.top)<1 || Math.abs(t.top-4-m.bottom)<1
    }""")
    scroll.evaluate("e=>e.scrollTop=230")
    expect(popup).to_have_count(0)
    scroll.evaluate("e=>e.scrollTop=0")
    expect(trigger).to_contain_text("1")
    button(page, "清空筛选").first.click()
    for width in (1280, 1080):
        page.set_viewport_size({"width": width, "height": 760})
        if width == 1080:
            expect(brand).to_have_attribute("aria-expanded", "false")
            brand.click()
        page.evaluate("document.documentElement.style.fontSize='200%'")
        settle(page)
        assert page.locator("aside").evaluate("""e=>{
          const r=s=>e.querySelector(s).getBoundingClientRect()
          return r('.brand strong').right<=e.getBoundingClientRect().right &&
            Math.abs(r('.plate').top-r('[aria-current]').top)<1 &&
            Math.abs(r('.plate').height-r('[aria-current]').height)<1
        }""")
        page.evaluate("document.documentElement.style.fontSize=''")
    page.keyboard.press("Escape")
    print("PASS overlay focus, short rail, anchored menu scroll and 200% brand/plate")


def motion_feedback(page, root):
    page.set_viewport_size({"width": 1440, "height": 900})
    page.reload()
    expect(page.locator(".title b")).to_have_text("7")
    brand = page.locator(".brand")
    brand.click()
    assert brand.evaluate("""async el=>{
      const x=()=>el.querySelector('svg').getBoundingClientRect().left+9
      const label=el.querySelector('.navlabel')
      const alpha=()=>Number(getComputedStyle(label).opacity)
      for(const a of label.getAnimations()){a.pause();a.currentTime=65}
      const before=alpha()
      el.click()
      await Promise.resolve()
      return x()===32 && before>0 && before<1 && Math.abs(before-alpha())<.08
    }""")
    branch = button(page, "展开 B")
    branch.click()
    child = page.locator('.folder[title="B/nested"]')
    expect(child).to_be_visible()
    assert branch.evaluate(
        "e=>getComputedStyle(e.querySelector('svg')).transitionDuration==='0.14s'"
    )
    assert branch.evaluate("""async e=>{
      e.click();await Promise.resolve()
      return !!document.querySelector('.branch-leave-active[inert]')
    }""")
    expect(child).to_have_count(0)
    branch.focus()
    page.set_viewport_size({"width": 1080, "height": 680})
    expect(brand).to_be_focused()
    # Collapsed rail disappears entirely on mobile. Exercise both directions
    # before opening the overlay, whose focus path is different.
    menu_button = page.locator("main > .mobile")
    expect(brand).to_have_attribute("aria-expanded", "false")
    page.set_viewport_size({"width": 720, "height": 450})
    expect(menu_button).to_be_focused()
    page.set_viewport_size({"width": 1080, "height": 680})
    expect(brand).to_be_focused()
    left = page.locator("main").bounding_box()["x"]
    brand.click()
    expect(branch).to_be_visible()
    assert left == page.locator("main").bounding_box()["x"] == 64
    branch.focus()
    page.set_viewport_size({"width": 720, "height": 450})
    expect(page.locator("main > .mobile")).to_be_focused()
    responsive_navigation(page)
    page.set_viewport_size({"width": 1440, "height": 900})
    expect(branch).to_be_visible()
    search = page.get_by_role("searchbox")
    branch.focus()
    assert branch.evaluate("""e=>e.dispatchEvent(new KeyboardEvent('keydown',
      {key:'k',ctrlKey:true,isComposing:true,cancelable:true,bubbles:true}))""")
    expect(branch).to_be_focused()
    page.keyboard.press("Control+k")
    expect(search).to_be_focused()
    expect(page.locator("kbd")).to_have_css("opacity", "0")
    search.fill("missing item")
    page.keyboard.press("Enter")
    expect(page.locator(".title b")).to_have_text("0")
    assert page.locator(".title i").evaluate("e=>!e.style.transform")
    button(page, "清除搜索").click()
    expect(page.locator(".title b")).to_have_text("7")
    button(page, "瀑布流").click()
    assert page.locator(".views .plate").evaluate("e=>!!e.style.transform")
    page.emulate_media(reduced_motion="reduce")
    expect(page.locator(".views .plate")).to_have_css("transform", "none")
    button(page, "网格").click()
    page.emulate_media(reduced_motion="no-preference")
    trigger = button(page, "基模型")
    trigger.evaluate("e=>e.style.transform='translateY(660px)'")
    trigger.click()
    menu = page.locator(".menu")
    assert menu.evaluate(
        "e=>e.style.transformOrigin.endsWith('100%') || e.style.transformOrigin.endsWith('bottom')"
    )
    assert button(page, "完成").evaluate("""async e=>{
      e.click(); await Promise.resolve()
      return !!document.querySelector('.menu[inert]') && document.activeElement.matches('.wide')
    }""")
    expect(menu).to_have_count(0)
    trigger.evaluate("e=>e.style.transform=''")
    trigger.click()
    flux = menu.get_by_label("Flux", exact=True)
    flux.check()
    assert page.locator(".title i").evaluate("e=>!!e.style.transform")
    page.keyboard.press("Space")
    expect(page.locator(".title b")).to_have_text("7")
    assert page.locator(".title i").evaluate("e=>!e.style.transform")
    page.keyboard.press("Escape")
    print(
        "PASS rail reversal, tree, breakpoint focus, menu flip/exit, layout plate and digit policy"
    )

    quick = page.locator(".quick .copy").first
    page.locator(".card").first.hover()
    page.evaluate("""()=>Object.defineProperty(navigator,'clipboard',{configurable:true,
      value:{writeText:()=>new Promise(resolve=>window.releaseCopy=resolve)}})""")
    width = quick.evaluate("e=>e.offsetWidth")
    quick.click()
    expect(quick).to_have_attribute("aria-busy", "true")
    assert quick.evaluate("e=>e.offsetWidth") == width
    page.evaluate("releaseCopy()")
    expect(quick).to_contain_text("已复制")
    expect(page.locator(".toast")).to_have_count(0)
    assert quick.evaluate("e=>e.offsetWidth") == width
    expect(quick.locator("small")).to_have_count(0)
    assert quick.evaluate("e=>e.offsetWidth") == width
    print("PASS compact copy width through pending, success and idle", width)
    side = root / "Night Street.json"
    side.write_text(
        json.dumps(
            {
                "costumes": [
                    {"name": name, "prompt": "silk", "previews": []}
                    for name in ("one", "two")
                ]
            }
        )
    )
    page.reload()
    page.locator('.card[title="Night Street.safetensors"]').click()
    copy = page.locator(".costumes .copy").first
    page.evaluate(
        "Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{}}})"
    )
    copy.click()
    expect(copy).to_contain_text("已复制")
    button(page, "2 · two").click()
    expect(copy).not_to_contain_text("已复制", timeout=500)
    page.evaluate("()=>{navigator.clipboard.writeText=async()=>{throw Error()}}")
    for action, text in [
        (copy, "mist, silk"),
        (page.locator(".costumes .copy").last, "silk"),
    ]:
        action.click()
        fallback = page.locator("dialog textarea[readonly]")
        expect(fallback).to_be_focused()
        expect(fallback).to_have_value(text)
        assert fallback.evaluate("e=>[e.selectionStart,e.selectionEnd]") == [
            0,
            len(text),
        ]
        button(page.get_by_role("dialog", name="手动复制"), "关闭").click()
        expect(action).to_be_focused()
    page.keyboard.press("Escape")
    print("PASS same-text selection reset and denied clipboard focus (mock clipboard)")

    source = root / "Night Street.png"
    preview = source.read_bytes()
    source.unlink()
    (root / "Frost.png").unlink()
    page.reload()
    button(page, "库体检").click()
    rows = page.locator(".findings article:not([inert])")
    expect(rows).to_have_count(3)
    first = rows.first.locator("code").inner_text()
    (root / first).with_suffix(".png").write_bytes(preview)
    (root / "extra.safetensors").write_bytes(
        (root / "Night Street.safetensors").read_bytes()
    )
    page.evaluate("""()=>{
      window.seen=new Set()
      new MutationObserver(()=>{
        for(const selector of ['.findings article:not([inert])','.notices > div:not([inert])','.issues b i']){
          if([...document.querySelectorAll(selector)].some(e=>e.style.transform))seen.add(selector)
        }
      }).observe(document.body,{attributes:true,subtree:true,attributeFilter:['style']})
      document.addEventListener('transitionrun',e=>{
        if(e.target.matches('.bar b'))seen.add('bar')
      })
    }""")
    scan = button(page, "重新扫描")
    page.set_viewport_size({"width": 1280, "height": 760})
    held = []
    page.route("**/scan-tasks?force=1", lambda route: held.append(route), times=1)
    top = scan.evaluate("e=>e.getBoundingClientRect().top")
    with page.expect_request("**/scan-tasks?force=1"):
        scan.click()
    expect(page.locator(".desk [role=status]")).to_contain_text("更新中")
    expect(page.locator(".banner")).to_have_count(0)
    assert (
        page.locator(".desk .push").first.evaluate("e=>e.getBoundingClientRect().top")
        == top
    )
    held.pop().continue_()
    expect(page.locator(".desk > .line")).to_contain_text("8 枚")
    expect(page.locator(".findings")).not_to_contain_text(first)
    assert scan.evaluate("e=>e.getBoundingClientRect().top") == top
    page.wait_for_function(
        "seen.has('bar') && seen.has('.findings article:not([inert])')"
    )
    print("PASS stable rescan top", top)
    page.route("**/scan-tasks?force=1", lambda r: r.abort(), times=1)
    scan.click()
    toasts = page.locator(".notices > div:not([inert]) .toast")
    expect(toasts).to_have_count(0)
    expect(page.locator(".banner.danger")).to_contain_text("仍显示上次扫描结果")
    with page.expect_request("**/scan-tasks?force=1"):
        button(page, "重试").click()
    expect(toasts).to_have_count(1)
    expect(toasts.first).to_contain_text("扫描完成")
    button(page, "全部 LoRA").click()
    page.locator('.card[title="extra.safetensors"]').click()
    button(page, "移动到").click()
    page.get_by_label("目标目录").select_option("A")
    button(page, "移动到此处").click()
    expect(page.locator(".model-detail")).to_have_count(0)
    expect(toasts).to_have_count(1)
    expect(toasts.first).to_contain_text("已移至 A")
    button(page, "库体检").click()
    with page.expect_request("**/scan-tasks?force=1"):
        button(page, "重新扫描").click()
    expect(toasts).to_have_count(2)
    assert page.evaluate("seen.has('.notices > div:not([inert])')")

    def drag(dx):
        box = toasts.last.bounding_box()
        x, y = box["x"] + 70, box["y"] + 16
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx, y)
        assert (
            toasts.last.evaluate("e=>new DOMMatrix(getComputedStyle(e).transform).m41")
            == dx
        )
        page.mouse.up()

    drag(-50)
    expect(toasts.last).to_have_css("transform", "none")
    page.evaluate("seen.clear()")
    drag(-145)
    expect(toasts).to_have_count(1)
    assert page.evaluate("seen.has('.notices > div:not([inert])')")
    print(
        "PASS actual rescan, distribution, resolved rows, force retry, stack shifts and drag"
    )


def retry_after_library_change(page, url, app, root):
    page.set_viewport_size({"width": 1440, "height": 900})
    other = root.parent / "other-window"
    fixture(root, "mist", 6)
    fixture(other, "new", 2)
    client = app.test_client()
    assert client.post("/config", json={"lora_path": str(root)}).status_code == 200
    page.goto(url)
    count = page.locator(".title b")
    expect(count).to_have_text("6")
    second = page.context.browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        second.goto(url)
        button(second, "设置").click()
        second.locator(".setup input").fill(str(other))
        mist(page)
        button(page, "编辑").click()
        page.get_by_label("可用于 Illustrious").check()

        # Hold the original post-save refresh until a second window has
        # committed its switch. All responses come from the same real server.
        def switch(route):
            button(second, "切换目录").click()
            expect(second.locator(".title b")).to_have_text("2")
            route.continue_()

        writes = []

        def record(request):
            path = urlsplit(request.url).path
            if request.method != "GET" and path != "/api/scan-tasks":
                writes.append(path)

        page.on("request", record)
        page.route("**/config", switch, times=1)
        button(page, "保存").click()
        alert = page.locator(".banner.danger")
        expect(alert).to_contain_text("其他窗口")
        expect(count).to_have_text("6")
        page.get_by_title("关闭详情").click()
        dismiss = button(page, "放弃修改")
        settle(page)
        if dismiss.is_visible():
            dismiss.click()
        expect(page.locator(".model-detail")).to_have_count(0)
        expect(page.locator(".card")).to_have_count(0)
        with page.expect_response("**/config") as response:
            button(alert, "重试").click()
        assert (
            response.value.json()["library_id"]
            == client.get("/config").json["library_id"]
        )
        expect(count).to_have_text("2")
        expect(alert).to_have_count(0)
        assert writes == ["/api/update-config"], writes
        page.remove_listener("request", record)
        print("PASS one retry adopts the current library without replaying the save")
    finally:
        second.close()


def retry_directory_switch(page, url, app, root):
    original = root / "original"
    destination = root / "destination"
    fixture(original, "old", 6)
    fixture(destination, "new", 2)
    client = app.test_client()

    def attempt(committed):
        assert (
            client.post("/config", json={"lora_path": str(original)}).status_code == 200
        )
        page.goto(url)
        count = page.locator(".title b")
        expect(count).to_have_text("6")
        button(page, "设置").click()
        page.locator(".setup input").fill(str(destination))
        requests = []

        def interrupt(route):
            requests.append(route.request.method)
            if len(requests) == 1:
                assert route.request.method == "POST"
                if committed:
                    # Real commit, but the browser never receives the response.
                    assert route.fetch().status == 200
                route.abort()
            elif not committed and len(requests) == 2:
                # If reconciliation itself fails, keep the intent but do not write.
                route.abort()
            else:
                route.continue_()

        page.route("**/config", interrupt)
        try:
            button(page, "切换目录").click()
            alert = page.locator(".banner.danger")
            retry = button(alert, "重试")
            expect(retry).to_be_visible()
            before = client.get("/config").json
            assert before["lora_path"] == str(destination if committed else original)
            if committed:
                expect(page.locator(".card, .setup code, .title b")).to_have_count(0)
                expect(alert).not_to_contain_text("仍显示")
                second = page.context.browser.new_page(
                    viewport={"width": 1440, "height": 900}
                )
                try:
                    second.goto(url)
                    expect(second.locator(".title b")).to_have_text("2")
                    statuses = []
                    second.on("response", lambda r: statuses.append(r.status))
                    retry.click()
                    expect(count).to_have_text("2")
                    mist(second)
                    settle(second)
                    assert 409 not in statuses, statuses
                    expect(button(second, "编辑")).to_be_enabled()
                    assert (
                        client.get("/config").json["library_id"] == before["library_id"]
                    )
                    assert requests == ["POST", "GET"], requests
                finally:
                    second.close()
            else:
                with page.expect_event(
                    "requestfailed", predicate=lambda r: r.url.endswith("/config")
                ):
                    retry.click()
                expect(retry).to_be_enabled()
                assert requests == ["POST", "GET"], requests
                assert client.get("/config").json == before
                retry.click()
                expect(count).to_have_text("2")
                assert requests == ["POST", "GET", "GET", "POST", "GET"], requests
            expect(alert).to_have_count(0)
            print("PASS directory switch recovery, committed", committed, requests)
        finally:
            page.unroute("**/config", interrupt)

    attempt(True)
    attempt(False)
    latest = root / "latest"
    fixture(latest, "latest", 4)
    retry_switch_conflicts(page, url, client, original, destination)
    for mode in ("delayed", "offline", "committed"):
        competing_switch(page, url, client, original, destination, latest, mode)


def retry_switch_conflicts(page, url, client, original, destination):
    initial = client.post("/config", json={"lora_path": str(original)}).json[
        "library_id"
    ]
    page.goto(url)
    expect(page.locator(".title b")).to_have_text("6")
    button(page, "设置").click()
    page.locator(".setup input").fill(str(destination))
    posts = []
    errors = ["Library busy", "Restore previous library first"]

    def intercept(route):
        if route.request.method == "POST":
            posts.append(route.request.post_data_json)
            if len(posts) == 1:
                return route.abort()
            if errors:
                return route.fulfill(status=409, json={"error": errors.pop(0)})
        route.continue_()

    page.route("**/config", intercept)
    try:
        submit = button(page, "切换目录")
        submit.click()
        alert = page.locator(".banner.danger")
        for _ in range(2):
            with page.expect_response(lambda r: r.status == 409):
                button(alert, "重试").click()
            expect(alert).to_contain_text("库正忙")
            expect(button(alert, "重试")).to_be_enabled()
            assert client.get("/config").json["library_id"] == initial
        # The user explicitly selects the same path again. This is a fresh write.
        submit.click()
        expect(page.locator(".title b")).to_have_text("2")
        fresh = {"lora_path": str(destination)}
        conditional = {**fresh, "expected_library_id": initial}
        assert posts == [fresh, conditional, conditional, fresh]
        print(
            "PASS busy and recovery conflicts retain the retry, explicit selection starts fresh"
        )
    finally:
        page.unroute("**/config", intercept)


def competing_switch(page, url, client, original, destination, latest, mode):
    """A stale retry must not replace the second window's newer selection."""
    initial = client.post("/config", json={"lora_path": str(original)}).json[
        "library_id"
    ]
    second = page.context.browser.new_page(viewport={"width": 1440, "height": 900})
    requests = []
    held = []

    def intercept(route):
        requests.append(route.request)
        if len(requests) == 1:
            if mode == "committed":
                assert route.fetch().status == 200
            route.abort()
        elif mode == "delayed" and len(requests) == 2:
            # Read A under the real server lock, then withhold just the response.
            held.append((route, route.fetch()))
        else:
            route.continue_()

    try:
        for window, target in ((page, destination), (second, latest)):
            window.goto(url)
            expect(window.locator(".title b")).to_have_text("6")
            settle(window)  # Finish old-library previews before measuring conflicts.
            button(window, "设置").click()
            window.locator(".setup input").fill(str(target))
        page.route("**/config", intercept)
        button(page, "切换目录").click()
        alert = page.locator(".banner.danger")
        retry = button(alert, "重试")
        expect(retry).to_be_visible()
        if mode == "delayed":
            with page.expect_request("**/config"):
                retry.click()
        button(second, "切换目录").click()
        expect(second.locator(".title b")).to_have_text("4")
        current = client.get("/config").json
        assert current["lora_path"] == str(latest)
        if mode == "delayed":
            route, response = held.pop()
            assert response.json()["library_id"] == initial
            with page.expect_response(
                lambda r: r.url.endswith("/config") and r.request.method == "POST"
            ) as rejected:
                route.fulfill(response=response)
            assert rejected.value.status == 409
            assert rejected.value.json() == {"error": "Library changed"}
            assert rejected.value.request.post_data_json == {
                "lora_path": str(destination),
                "expected_library_id": initial,
            }
        else:
            retry.evaluate("e=>{e.click();e.click()}")
        expect(page.locator(".title b")).to_have_text("4")
        expect(alert).to_have_count(0)
        assert requests[0].post_data_json == {"lora_path": str(destination)}
        methods = [r.method for r in requests]
        assert methods == (
            ["POST", "GET", "POST", "GET"] if mode == "delayed" else ["POST", "GET"]
        )
        assert client.get("/config").json == current
        conflicts = []
        second.on(
            "response",
            lambda r: conflicts.append(r.status) if r.status == 409 else None,
        )
        mist(second)
        expect(button(second, "编辑")).to_be_enabled()
        settle(second)
        assert not conflicts
        print(
            "PASS competing switch",
            mode,
            methods,
            "both windows 4, second window 0 conflicts",
        )
    finally:
        page.unroute("**/config", intercept)
        second.close()


def deep_folder(browser, url, app, root):
    path = "B/Illustrious-XL/Character-Costumes-2026"
    fixture(root, "mist", 15)
    (root / path).mkdir(parents=True)
    for file in (root / "A").glob("Mist Temple*"):
        file.rename(root / path / file.name)
    assert (
        app.test_client().post("/config", json={"lora_path": str(root)}).status_code
        == 200
    )

    def shot(name):
        if folder := os.getenv("FILTER_SHOTS"):
            page.screenshot(path=Path(folder) / f"{name}.png")

    for width, height in [(1280, 760), (390, 600)]:
        page = browser.new_page(
            viewport={"width": width, "height": height}, reduced_motion="reduce"
        )
        page.set_default_timeout(5000)
        page.goto(url)
        page.evaluate("document.documentElement.style.fontSize='200%'")
        expect(page.locator(".title b")).to_have_text("15")
        if width == 390:
            page.locator("main > .mobile").click()
        page.locator('.folder[title="B"]').focus()
        for key in ["ArrowRight", "ArrowDown", "ArrowRight", "ArrowDown"]:
            page.keyboard.press(key)
        folder = page.locator(f'.folder[title="{path}"]')
        expect(folder).to_be_focused()
        expect(folder.locator(".folder-path")).to_have_text(path)
        expect(folder.locator("small")).to_have_text("1")
        if width == 1280:
            shot("focused")
            assert folder.evaluate("""e=>{
              const t=e.closest('.tree'),r=t.getBoundingClientRect(),b=e.getBoundingClientRect()
              const css=getComputedStyle(e),edge=parseFloat(css.outlineWidth)+parseFloat(css.outlineOffset)
              return t.scrollWidth===t.clientWidth && t.scrollLeft===0 &&
                parseFloat(css.outlineWidth)>=2 && b.right+edge<=r.right && b.left-edge>=r.left &&
                [...e.querySelectorAll('.folder-path,small')].every(n=>{
                  const a=n.getBoundingClientRect()
                  return n.scrollWidth<=n.clientWidth && a.left>=r.left && a.right<=r.right &&
                    a.top>=r.top && a.bottom<=r.bottom
                })
            }""")
            print(
                "tree",
                page.locator(".tree").evaluate("e=>[e.clientWidth,e.scrollWidth]"),
            )
            page.close()
            continue
        page.keyboard.press("Enter")
        expect(page.locator("main > .mobile")).to_be_focused()
        trigger = page.locator(".conditions .mobile")
        trigger.click()
        page.locator(".menu").get_by_label("Flux", exact=True).check()
        page.keyboard.press("Escape")
        expect(trigger).to_be_focused()
        expect(trigger).to_have_text("筛选 · 1")
        expect(page.locator(".title b")).to_have_text("1")
        scroll = page.locator(".scroll")
        settle(page)
        shot("filtered")
        scroll.evaluate("e=>e.scrollTop=e.scrollHeight")
        settle(page)
        shot("scrolled")
        print(
            "filtered",
            scroll.evaluate(
                "e=>[e.clientHeight,e.querySelector('header').offsetHeight,e.querySelectorAll('.card').length]"
            ),
        )
        card = page.locator(".card")
        expect(page.locator("header")).to_have_css("position", "relative")
        expect(card).to_be_in_viewport(ratio=0.75)
        card.click()
        expect(page.locator(".model-detail h2")).to_have_text("Mist Temple")
        page.keyboard.press("Escape")
        expect(card).to_be_focused()
        expect(card).to_be_in_viewport()
        expect(page.locator("h1")).to_have_text(path)
        expect(trigger).to_have_text("筛选 · 1")
        page.set_viewport_size({"width": 1440, "height": 900})
        expect(page.locator("header")).to_have_css("position", "sticky")
        page.close()


def report_keyboard(page):
    scan = button(page, "重新扫描")
    groups = page.locator(".issues [aria-pressed]")
    repairs = page.locator(".preview-repair")
    family = page.locator(".bar").first
    scan.focus()
    page.keyboard.press("Tab")
    expect(family).to_be_focused()
    for width, height, size in [(760, 820, 100), (390, 600, 200)]:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("size=>document.documentElement.style.fontSize=size+'%'", size)
        with page.expect_response("**/health"):
            scan.click()
        expect(scan).to_be_enabled()
        expect(page.locator(".desk [role=status]")).to_contain_text("体检完成")
        expect(page.locator(".toast")).to_have_count(0)
        scan.focus()
        tabs, rows = groups.all(), repairs.all()
        assert len(tabs) == 3 and len(rows) == 2
        order = [scan, *tabs, *rows, family]
        for target in order[1:]:
            page.keyboard.press("Tab")
            expect(target).to_be_focused()
            if target is tabs[0]:
                assert page.locator(".desk").evaluate("el=>el.scrollTop") == 0
            if target is rows[0]:
                assert target.locator(".push").evaluate("""el=>{
                    const r=el.getBoundingClientRect()
                    return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===el
                }""")
        for target in reversed(order[:-1]):
            page.keyboard.press("Shift+Tab")
            expect(target).to_be_focused()
        assert page.locator(".desk").evaluate("e=>e.scrollWidth<=e.clientWidth")
    page.evaluate("document.documentElement.style.fontSize=''")
    page.set_viewport_size({"width": 1440, "height": 900})


def health_scope(page, url, app, root, empty):
    other = page.context.browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        for existing in (False, True):
            assert (
                app.test_client()
                .post("/config", json={"lora_path": str(root)})
                .status_code
                == 200
            )
            for window in (page, other):
                window.goto(url)
                expect(window.locator(".title b")).to_have_text("4")
            if existing:
                button(page, "库体检").click()
                expect(page.locator(".report")).to_be_visible()
            held = []
            page.route("**/health", held.append, times=1)
            with page.expect_request("**/health"):
                button(page, "重新扫描" if existing else "库体检").click()
            button(other, "设置").click()
            other.locator(".setup input").fill(str(empty))
            button(other, "切换目录").click()
            expect(other.locator(".empty")).to_be_visible()
            with page.expect_response("**/health") as conflict:
                held.pop().continue_()
            assert conflict.value.status == 409
            assert conflict.value.json()["error"] == "Library changed"
            expect(page.get_by_role("alert")).to_contain_text("其他窗口")
            expect(page.locator(".report,.card,.toast,.title b")).to_have_count(0)
            button(page, "全部 LoRA").click()
            expect(page.locator(".card,.empty")).to_have_count(0)
            with page.expect_response("**/config") as retry:
                button(page, "重试").click()
            assert retry.value.request.method == "GET"
            assert (
                retry.value.json()["library_id"]
                == app.test_client().get("/config").json["library_id"]
            )
            expect(page.locator(".title b")).to_have_text("0")
            expect(page.locator(".empty")).to_be_visible()
    finally:
        other.close()
    print(
        "PASS first and refreshed health 409 clear previous results and retry current library"
    )


def narrow_scan_actions(page, url, empty):
    empty.mkdir()
    page.set_viewport_size({"width": 390, "height": 600})
    page.goto(url)
    page.evaluate("document.documentElement.style.fontSize='200%'")
    page.get_by_label("本机路径").fill(str(empty))
    page.locator(".setup .primary").click()
    toast = page.locator(".notices > div:not([inert]) .toast")
    expect(toast).to_contain_text("扫描完成")
    toast.hover()
    page.wait_for_timeout(4200)  # Hover must outlast the four-second dismissal.
    expect(toast).to_be_visible()

    def tab_to(name):
        page.keyboard.press("Tab")
        action = button(page, name)
        expect(action).to_be_focused()
        expect(toast).to_be_visible()
        page.wait_for_function(
            """() => {
            const e = document.activeElement, r = e.getBoundingClientRect()
            const port = e.closest('.scroll,.center').getBoundingClientRect()
            const gap = 4 // outline and offset
            return e.matches(':focus-visible') && r.top >= port.top + gap &&
                r.bottom <= port.bottom - gap && r.left >= port.left + gap &&
                r.right <= port.right - gap && e.scrollWidth <= e.clientWidth &&
                e.scrollHeight <= e.clientHeight &&
                ['.notices', '.toast'].every(s => {
                    const n = document.querySelector(s)
                    return n && r.bottom + gap <= n.getBoundingClientRect().top
                }) && e.contains(document.elementFromPoint(r.x+r.width/2, r.y+r.height/2))
        }""",
            timeout=1500,
        )
        return action

    def click_center(action):
        box = action.bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    sort = page.get_by_title("降序", exact=True)
    sort.focus()
    tab_to("换个目录")
    rescan = tab_to("重新扫描")
    with page.expect_request("**/scan-tasks?force=1"):
        click_center(rescan)
    page.wait_for_function(
        "() => !document.querySelector('header [role=status]')?.textContent?.match(/正在|扫描|更新/)"
    )
    expect(page.locator(".empty:not([inert])")).to_be_visible()
    expect(button(page, "换个目录")).to_be_visible()
    sort.focus()
    click_center(tab_to("换个目录"))
    page.locator(".setup input").focus()
    force = tab_to("强制重扫")
    with page.expect_request("**/scan-tasks?force=1"):
        click_center(force)
    expect(button(page, "换个目录")).to_be_visible()
    print("PASS narrow scan actions and hover pause", empty.name)


def scan_feedback(page, url, app, root):
    fixture(root, "", 4)
    for name in ("Night Street", "Frost"):
        (root / name).with_suffix(".png").unlink()
    empty = root.parent / "empty"
    empty.mkdir()
    assert (
        app.test_client().post("/config", json={"lora_path": str(root)}).status_code
        == 200
    )
    page.emulate_media(reduced_motion="reduce")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(url)
    expect(page.locator(".title b")).to_have_text("4")
    button(page, "设置").click()
    force = button(page, "强制重扫")
    primary = page.locator(".setup .primary").bounding_box()
    setup_gap = float(
        page.locator(".setup")
        .evaluate("e => getComputedStyle(e).rowGap")
        .removesuffix("px")
    )
    assert (
        abs(force.bounding_box()["y"] - primary["y"] - primary["height"] - setup_gap)
        < 1
    )
    assert page.locator(".setup input").bounding_box()["height"] < 60
    held = []
    page.route("**/scan-tasks?force=1", held.append, times=1)
    with page.expect_request("**/scan-tasks?force=1"):
        force.click()
    expect(page.locator(".setup")).to_contain_text("正在扫描")
    expect(page.locator(".banner")).to_have_count(0)
    button(page, "全部 LoRA").click()
    expect(page.locator(".title")).to_contain_text("正在更新")
    expect(page.locator(".card")).to_have_count(4)
    held.pop().continue_()
    expect(page.locator(".toast")).to_have_count(1)
    page.locator('.card[title="Night Street.safetensors"]').click()
    button(page, "移动到").click()
    page.get_by_label("目标目录").select_option("A")
    button(page, "移动到此处").click()
    expect(page.locator(".model-detail")).to_have_count(0)
    expect(page.locator(".toast")).to_have_count(1)
    expect(page.locator(".toast").first).to_contain_text("已移至 A")
    button(page, "库体检").click()
    report = page.locator(".report")
    expect(report).to_have_css("column-gap", "24px")
    for panel in report.locator(".surface").all():
        expect(panel).to_have_css("border-top-width", "0px")
    button(page, "重新扫描").click()
    expect(page.locator(".toast")).to_have_count(2)
    page.set_viewport_size({"width": 959, "height": 760})
    expect(page.locator(".toast")).to_have_count(1)
    assert (
        page.locator(".issues").bounding_box()["y"]
        < page.locator(".bar").first.bounding_box()["y"]
    )
    page.set_viewport_size({"width": 390, "height": 600})
    page.evaluate("document.documentElement.style.fontSize='200%'")
    assert page.locator(".desk").evaluate("e=>e.scrollWidth<=e.clientWidth")
    page.evaluate("document.documentElement.style.fontSize=''")
    page.set_viewport_size({"width": 1440, "height": 900})
    expect(page.locator(".toast")).to_have_count(1)
    button(page, "关闭提示").click()

    report_keyboard(page)
    rows = page.locator(".finding")
    expect(rows).to_have_count(2)
    original = rows.first.locator("code").inner_text()
    rows.first.locator("strong").click()
    expect(button(page, "添加预览")).to_be_focused()
    page.keyboard.press("Escape")
    expect(button(rows.first, "补预览")).to_be_focused()
    page.keyboard.press("Enter")
    expect(button(page, "添加预览")).to_be_focused()
    page.locator(".drawer input[type=file]").set_input_files(root / "A/Iris.png")
    expect(page.locator(".hero img")).to_be_visible()
    expect(button(page, "添加预览")).to_be_enabled()
    page.keyboard.press("Escape")
    expect(rows).to_have_count(1)
    expect(rows.first).not_to_contain_text(original)
    expect(button(rows.first, "补预览")).to_be_focused()
    page.locator(".issues button", has_text="缺少信息").click()
    rows.first.locator("strong").click()
    expect(page.locator(".drawer")).to_have_count(0)
    for action, field in [("补触发词", "触发词"), ("补备注", "备注")]:
        target = button(rows.first, action)
        target.click()
        expect(page.get_by_label(field, exact=True)).to_be_focused()
        page.keyboard.press("Escape")
        expect(target).to_be_focused()

    page.route("**/health", held.append, times=1)
    with page.expect_request("**/health"):
        button(page, "重新扫描").click()
    expect(page.locator(".findings[inert]")).to_be_visible()
    held.pop().fulfill(status=503, json={"error": "Synthetic failure"})
    expect(page.get_by_role("alert")).to_contain_text("仍显示上次体检结果")
    button(page, "重试").click()
    expect(page.locator(".findings:not([inert])")).to_be_visible()
    button(page, "设置").click()
    page.locator(".setup input").fill(str(empty))
    page.route("**/scan-tasks", held.append, times=1)
    with page.expect_request("**/scan-tasks"):
        button(page, "切换目录").click()
    expect(page.locator(".scan-grid")).to_be_visible()
    expect(page.locator(".title b,.card,.report,.toast")).to_have_count(0)
    held.pop().fulfill(status=503, json={"error": "Synthetic failure"})
    expect(page.get_by_role("alert")).not_to_contain_text("仍显示")
    expect(page.locator(".empty,.card,.scan-grid")).to_have_count(0)
    button(page, "库体检").click()
    expect(page.locator(".desk")).to_contain_text("扫描失败")
    expect(page.locator(".report")).to_have_count(0)
    expect(page.get_by_text("本次扫描未发现这类问题")).to_have_count(0)
    page.set_viewport_size({"width": 390, "height": 600})
    page.evaluate("document.documentElement.style.fontSize='200%'")
    button(page, "重试").click()
    result = page.get_by_text("本次扫描未发现这类问题")
    expect(result).to_be_visible()
    expect(page.locator(".toast")).to_have_count(0)
    assert result.evaluate("""el=>{
        const r=el.getBoundingClientRect()
        return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===el
    }""")
    page.set_viewport_size({"width": 1440, "height": 900})
    health_scope(page, url, app, root, empty)
    page.emulate_media(reduced_motion="no-preference")
    print("PASS scan feedback, recovery, repair focus, narrow report and notices")


COSTUME_DRAFTS = (
    ("白昼 · 亚麻衬衫", "First draft"),
    ("暮色 · 绒面长风衣", "Second draft"),
)


def prepare_costume_drafts(page):
    prompt = page.get_by_label("服装词", exact=True)
    name = page.get_by_label("服装名称", exact=True)
    button(page, "添加服装").click()
    button(page, "从触发词生成默认项").click()
    expect(prompt).to_have_value("old_scope_token")
    button(page, "从备注追加 1 套").click()
    expect(prompt).to_have_value("old_scope_note")
    button(page, "取消修改").click()

    # Start fresh so both import actions would be available without the scope guard.
    button(page, "添加服装").click()
    for title, text in COSTUME_DRAFTS:
        button(page, "新增服装").click()
        name.fill(title)
        prompt.fill(text)
    expect(button(page, "从触发词生成默认项")).to_be_enabled()
    expect(button(page, "从备注追加 1 套")).to_be_enabled()
    return prompt


def check_costume_drafts(page, prompt):
    for action in (
        "新增服装",
        "从触发词生成默认项",
        "从备注追加 1 套",
        "上移",
        "下移",
        "移除此套",
    ):
        expect(button(page, action)).to_have_count(0)
    name = page.get_by_label("服装名称", exact=True)
    expect(name).not_to_be_editable()
    expect(prompt).not_to_be_editable()
    for i, (title, text) in enumerate(COSTUME_DRAFTS, 1):
        button(page, f"{i} · {title}").click()
        expect(name).to_have_value(title)
        expect(prompt).to_have_value(text)
        prompt.click()
        page.keyboard.press("Control+a")
        page.keyboard.press("Control+c")
        page.wait_for_function(
            "async value => await navigator.clipboard.readText() === value",
            arg=text,
        )


def check_costume_tab_hit(page, prompt):
    page.set_viewport_size({"width": 390, "height": 600})
    page.evaluate("document.documentElement.style.fontSize='200%'")
    first, second = COSTUME_DRAFTS
    button(page, f"1 · {first[0]}").click()
    for _ in range(3):  # second tab, name, prompt
        page.keyboard.press("Tab")
    expect(prompt).to_be_focused()
    page.keyboard.press("Control+a")
    tab = button(page, f"2 · {second[0]}")
    # Align the last glyph with the sticky close button even if the name wraps.
    x, y = tab.locator("span").evaluate("""span => {
        const text = span.firstChild
        const last = document.createRange()
        last.setStart(text, text.length - 1)
        last.setEnd(text, text.length)
        const drawer = span.closest("dialog")
        const close = drawer.querySelector(".close-detail").getBoundingClientRect()
        const rect = last.getBoundingClientRect()
        drawer.scrollTop += rect.y + rect.height / 2 - close.y - close.height / 2
        const hit = last.getBoundingClientRect()
        return [hit.x + hit.width / 2, hit.y + hit.height / 2]
    }""")
    if folder := os.getenv("SCOPE_SHOTS"):
        page.screenshot(path=Path(folder) / "last-glyph.png")
    page.mouse.click(x, y)
    expect(tab).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_label("服装名称", exact=True)).to_have_value(second[0])
    expect(prompt).to_have_value(second[1])
    expect(page.get_by_text("有未保存的修改", exact=True)).not_to_be_visible()
    if folder:
        page.screenshot(path=Path(folder) / "selected-costume.png")
    page.get_by_title("关闭详情").click()
    expect(page.get_by_text("有未保存的修改", exact=True)).to_be_visible()
    button(page, "继续编辑").click()
    expect(prompt).to_have_value(second[1])
    page.evaluate("document.documentElement.style.fontSize=''")
    page.set_viewport_size({"width": 1440, "height": 900})


def cross_scope(browser, url, app, root):
    fixture(root, "old", 4)
    empty = root.parent / "new-scope"
    empty.mkdir()
    recipe = root / "LoraCombine/old/config.json"
    recipe.parent.mkdir(parents=True)
    recipe.write_text(
        json.dumps(
            {
                "name": "Legacy",
                "loras": [
                    {
                        "name": "Mist Temple.safetensors",
                        "relative_path": "A",
                        "weight": 0.8,
                    },
                    {
                        "name": "Night Street.safetensors",
                        "relative_path": "",
                        "weight": 0.65,
                    },
                ],
            }
        )
    )
    page, other = [
        browser.new_page(
            viewport={"width": 1440, "height": 900},
            reduced_motion="reduce",
            permissions=["clipboard-read", "clipboard-write"],
        )
        for _ in range(2)
    ]
    page.set_default_timeout(4500)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        for scenario in (
            "detail",
            "edit",
            "costume",
            "save",
            "list",
            "drawer",
            "recipe",
            "weight",
            "costume-save",
            "late",
        ):
            costume_draft = scenario in ("costume", "costume-save")
            if scenario == "costume-save":
                side = root / "A/Mist Temple.json"
                side.write_text(
                    json.dumps(
                        {
                            "activation text": "old_scope_token",
                            "notes": "Rain: old_scope_note",
                        }
                    )
                )
                original = side.read_bytes()
            assert (
                app.test_client()
                .post("/config", json={"lora_path": str(root)})
                .status_code
                == 200
            )
            for window in (page, other):
                window.goto(url)
                expect(window.locator(".title b")).to_have_text("4")
            held = []
            endpoint = "**/health"
            if scenario in ("detail", "edit", "costume", "late"):
                button(page, "库体检").click()
                expect(page.locator(".report")).to_be_visible()
                page.route(endpoint, held.append, times=1)
                with page.expect_request(endpoint):
                    button(page, "重新扫描").click()
                button(page, "全部 LoRA").click()
            if costume_draft or scenario in ("detail", "edit", "save"):
                mist(page)
                expect(button(page, "编辑")).to_be_enabled()
                if scenario == "costume-save":
                    field = prepare_costume_drafts(page)
                    endpoint = "**/update-config"
                elif scenario == "costume":
                    button(page, "添加服装").click()
                    button(page, "新增服装").click()
                    field = page.get_by_label("服装词", exact=True)
                elif scenario != "detail":
                    button(page, "编辑").click()
                    field = page.get_by_label("备注", exact=True)
                    if scenario == "save":
                        endpoint = "**/update-config"
            if scenario == "list":
                endpoint = "**/lora-combinations"
            if scenario in ("drawer", "recipe"):
                button(page, "组合配方").click()
                endpoint = "**/combination-previews/**"
                page.route(endpoint, held.append, times=1)
                with page.expect_request(endpoint):
                    page.locator(".recipe-card").click()
                field = page.get_by_label("配方名称", exact=True)
            if scenario == "weight":
                button(page, "组合配方").click()
                with page.expect_response("**/combination-previews/**"):
                    page.locator(".recipe-card").click()
                field = page.get_by_label("Mist Temple 精调", exact=True)
                endpoint = "**/lora-combinations/*"
            recipe_draft = scenario in ("recipe", "weight")
            draft = recipe_draft or costume_draft or scenario in ("edit", "save")
            if draft:
                expected = "1.25" if scenario == "weight" else "Keep this draft"
                if scenario == "costume-save":
                    expected = COSTUME_DRAFTS[1][1]
                else:
                    field.fill(expected)
                if recipe_draft:
                    expect(button(page, "保存配方")).to_be_enabled()
                if scenario == "recipe":
                    button(page, "加入 LoRA").click()
                    expect(page.locator(".picker")).to_be_visible()
            button(other, "设置").click()
            other.locator(".setup input").fill(str(empty))
            button(other, "切换目录").click()
            expect(other.locator(".empty")).to_be_visible()
            if scenario == "late":
                button(page, "设置").click()
                button(page, "强制重扫").click()
                expect(page.locator(".title b")).to_have_text("0")
            with page.expect_response(endpoint) as response:
                if scenario == "list":
                    button(page, "组合配方").click()
                elif scenario == "save":
                    button(page, "保存").click()
                elif scenario == "costume-save":
                    button(page, "保存服装").click()
                elif scenario == "weight":
                    button(page, "保存配方").click()
                else:
                    held.pop().continue_()
            assert (
                response.value.status == 409
                and response.value.json()["error"] == "Library changed"
            )
            if scenario == "late":
                settle(page)
                expect(page.locator(".title b")).to_have_text("0")
                expect(page.locator(".banner")).to_have_count(0)
                continue
            alert = page.locator(".banner.danger")
            expect(alert).to_contain_text("其他窗口")
            if draft:
                page.bring_to_front()
                expect(page.locator(".drawer [role=alert]")).to_contain_text("其他窗口")
                expect(field).to_have_value(expected)
                expect(page.locator(".drawer [role=alert]")).to_be_in_viewport()
                expect(
                    page.locator(".card:visible,.recipe-card,.report")
                ).to_have_count(0)
                if folder := os.getenv("SCOPE_SHOTS"):
                    page.screenshot(path=Path(folder) / f"draft-{scenario}.png")
                page.evaluate("navigator.clipboard.writeText('before-copy')")
                if scenario == "weight":
                    assert response.value.request.method == "PUT"
                    expect(
                        page.locator(".member .member-actions,.member [type=range]")
                    ).to_have_count(0)
                    expect(
                        page.get_by_label("Night Street 精调", exact=True)
                    ).to_have_value("0.65")
                    expect(field).not_to_be_editable()
                    field.click()
                    expect(field).to_be_focused()
                    page.keyboard.press("ArrowUp")
                    page.keyboard.press("Control+a")
                else:
                    field.select_text()
                page.keyboard.press("Control+c")
                page.wait_for_function(
                    "async value => await navigator.clipboard.readText() === value",
                    arg=expected,
                )
                expect(page.locator(".drawer .copy,.picker,.effects")).to_have_count(0)
                action = (
                    "保存配方"
                    if recipe_draft
                    else ("保存服装" if costume_draft else "保存")
                )
                expect(button(page, action)).to_be_disabled()
                if recipe_draft:
                    expect(button(page, "删除配方")).to_be_disabled()
                if scenario == "costume-save":
                    check_costume_drafts(page, field)
                    check_costume_tab_hit(page, field)
                    assert side.read_bytes() == original
                if costume_draft:
                    expect(button(page, "上传服装图")).to_be_disabled()
                if scenario == "save" or recipe_draft:
                    page.get_by_title(
                        "关闭配方" if recipe_draft else "关闭详情"
                    ).click()
                    if scenario == "save":
                        expect(button(page, "保存并继续")).to_be_disabled()
                    button(page, "放弃修改").click()
                else:
                    button(page, "取消修改").click()
            expect(
                page.locator(
                    "dialog[open],.drawer,.image-flight,.card,.recipe-card,.empty,.toast"
                )
            ).to_have_count(0)
            with page.expect_response("**/config") as retry:
                button(alert, "重试").click()
            assert retry.value.request.method == "GET"
            expect(page.locator(".title b")).to_have_text("0")
            expect(alert).to_have_count(0)
            print("PASS cross-window library change", scenario)
        assert not errors, errors
        print("PASS late 409 after new scan")
    finally:
        page.close()
        other.close()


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
                motion_feedback(page, Path(tmp) / "library")
                retry_after_library_change(
                    page,
                    f"http://127.0.0.1:{server.server_port}",
                    app,
                    Path(tmp) / "original",
                )
                retry_directory_switch(
                    page,
                    f"http://127.0.0.1:{server.server_port}",
                    app,
                    Path(tmp) / "switch",
                )
                scan_feedback(
                    page,
                    f"http://127.0.0.1:{server.server_port}",
                    app,
                    Path(tmp) / "feedback",
                )
                assert not errors, errors
                cross_scope(
                    browser,
                    f"http://127.0.0.1:{server.server_port}",
                    app,
                    Path(tmp) / "cross",
                )
                deep_folder(
                    browser,
                    f"http://127.0.0.1:{server.server_port}",
                    app,
                    Path(tmp) / "deep",
                )
                for mode in ("no-preference", "reduce"):
                    with serve(Path(tmp) / f"state-{mode}") as url:
                        page.emulate_media(reduced_motion=mode)
                        narrow_scan_actions(page, url, Path(tmp) / mode)
                assert not errors, errors
                browser.close()
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    run()
