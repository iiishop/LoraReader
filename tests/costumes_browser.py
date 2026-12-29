"""Run against the production build and a fresh synthetic legacy library."""

import json
import logging
import os
import re
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from gallery_browser import button, choose, fixture, mist, settle
from PIL import Image
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from lora_reader import create_app


@contextmanager
def serve(state):
    with make_server("127.0.0.1", 0, create_app(state), threaded=True) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def capture(page, mode):
    if folder := os.environ.get("COSTUME_SHOTS"):
        for width, height in [(1440, 900), (390, 844)]:
            page.set_viewport_size({"width": width, "height": height})
            settle(page)
            page.locator(".costumes").evaluate(
                "el => el.scrollIntoView({block:'center'})"
            )
            assert page.locator(".drawer").evaluate(
                "el => el.scrollWidth <= el.clientWidth"
            )
            page.screenshot(path=Path(folder) / f"{mode}-{width}.png")
        page.set_viewport_size({"width": 1440, "height": 900})


def check(browser, root, state):
    fixture(root, "Cloud", 3)
    side = root / "A/Mist Temple.json"
    main = side.with_suffix(".png")
    before = main.read_bytes()
    trigger = "Cloud, cape"
    prompt = "cape, (cape:1.3), silk"
    record = {
        "activation text": trigger,
        "preferred weight": 0.7,
        "extra": 42,
        "notes": "冬装: coat\n冬装：scarf",
        "costumes": [
            {
                "name": "冬装",
                "prompt": prompt,
                "previews": [
                    "/preview?path=old&file=Mist%20Temple.png",
                    "Mist Temple_1.png",
                ],
                "main_preview_index": 1,
                "extra": {"id": 3},
            },
            {
                "name": "冬装",
                "prompt": "manual",
                "previews": ["../bad.png", "gone.png"],
            },
        ],
    }
    side.write_text(json.dumps(record))
    raw = side.read_bytes()
    page = browser.new_page(permissions=["clipboard-read", "clipboard-write"])
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def click(label):
        button(page, label).click()

    with serve(state) as url:
        page.goto(url)
        choose(page, root)
        mist(page)
        image = page.get_by_alt_text("服装预览")
        expect(image).to_have_attribute("src", re.compile("_1.png"))
        click("服装图 1")
        assert "_1.png" not in image.get_attribute("src")
        click("展开原始备注")
        expect(page.locator(".drawer")).to_contain_text("scarf")
        click("收起原始备注")
        for label, expected in [
            ("全部复制", trigger),
            ("仅复制服装词", prompt),
            ("复制完整词", "Cloud, cape, (cape:1.3), silk"),
        ]:
            page.get_by_text(label, exact=True).click()
            assert page.evaluate("navigator.clipboard.readText()") == expected
        page.locator(".fan-card[aria-current=true]").click()
        for label, expected in [
            ("复制本体＋服装", "Cloud, cape, (cape:1.3), silk"),
            ("仅复制服装词", prompt),
        ]:
            page.get_by_text(label, exact=True).click()
            assert page.evaluate("navigator.clipboard.readText()") == expected
        click("返回")
        assert side.read_bytes() == raw
        click("2 · 冬装")
        expect(image).to_have_count(0)
        expect(page.locator(".costume-fan")).to_be_visible()
        click("管理服装")
        expect(page.locator(".costume-fan")).to_have_count(0)
        expect(button(page, "保存服装")).to_be_disabled()
        for _ in range(2):
            button(page, "解绑").first.click()
        page.get_by_title("选用 Mist Temple.png", exact=True).click()
        click("上移")
        click("从备注追加 2 套")
        click("从触发词生成默认项")
        click("新增服装")
        click("移除此套")
        click("1 · 冬装")
        field = page.get_by_label("服装词", exact=True)
        field.fill("winter wool")
        page.locator(".costumes input[type=file]").set_input_files(
            [root / "Night Street.png", root / "A/Iris.png"]
        )
        expect(button(page, "解绑")).to_have_count(3)
        button(page, "设为封面").last.click()
        page.keyboard.press("Escape")
        click("继续编辑")
        page.route(
            "**/update-config", lambda r: r.fulfill(status=422, json={}), times=1
        )
        click("保存服装")
        expect(page.locator(".drawer [role=alert]")).to_contain_text("操作失败")
        expect(field).to_have_value("winter wool")
        click("保存服装")
        expect(button(page, "管理服装")).to_be_visible()
        saved = json.loads(side.read_text())
        rows = saved["costumes"]
        assert [r["prompt"] for r in rows] == [
            "winter wool",
            prompt,
            "coat",
            "scarf",
            trigger,
        ]
        assert rows[0]["main_preview_index"] == 2 and len(rows[0]["previews"]) == 3
        assert rows[1]["extra"] == {"id": 3} and rows[1]["previews"][0] == main.name
        assert saved["extra"] == 42 and saved["preferred weight"] == 0.7
        assert main.read_bytes() == before
        page.get_by_title("关闭详情").click()
        page.locator('button.card[title="Night Street.safetensors"]').click()
        expect(button(page, "添加服装")).to_be_visible()
        expect(image).to_have_count(0)
        click("添加服装")
        click("新增服装")
        field.fill("new outfit")
        page.get_by_label("服装名称").fill("night")

        def lose_response(route):
            assert route.request.post_data_json["expected"] == {"costumes": None}
            assert route.fetch().ok
            route.abort()

        page.route("**/update-config", lose_response, times=1)
        click("保存服装")
        click("刷新核对")
        expect(field).to_have_value("new outfit")
        click("保存服装")
        expect(button(page, "管理服装")).to_be_visible()
        assert (
            len(json.loads((root / "Night Street.json").read_text())["costumes"]) == 1
        )
    with serve(state) as url:
        page.goto(url)
        page.get_by_role("searchbox").fill("winter wool")
        expect(page.locator(".card")).to_have_count(1)
        mist(page)
        expect(image).to_be_visible()
        assert parse_qs(urlsplit(image.get_attribute("src")).query)["file"] == [
            rows[0]["previews"][2]
        ]
        capture(page, "preview")
        click("管理服装")
        capture(page, "edit")
        field.fill("draft")
        second = browser.new_page()
        second.goto(url)
        mist(second)
        button(second, "管理服装").click()
        second.get_by_label("服装词", exact=True).fill("other window")
        button(second, "保存服装").click()
        expect(button(second, "管理服装")).to_be_visible()
        click("保存服装")
        expect(page.locator(".costumes")).to_contain_text("草稿已保留")
        expect(field).to_have_value("draft")
        click("取消修改")
        expect(page.locator(".costumes")).to_contain_text("other window")
        second.close()
    assert not errors, errors
    page.close()


def check_preview_identity(browser, root, state):
    fixture(root, "Cloud", 3)
    side = root / "A/Mist Temple.json"
    main = side.with_suffix(".png")
    alt = side.parent / "Mist Temple_1.png"
    absent = side.parent / "Mist Temple_2.png"
    rows = [
        {
            "name": "冬装",
            "prompt": "silk",
            "previews": [main.name, alt.name],
            "main_preview_index": 1,
        },
        {
            "name": "夏装",
            "prompt": "linen",
            "previews": ["/preview?path=old&file=Mist%20Temple_2.png"],
        },
        {"name": "长名称测试服装系列" * 3, "prompt": "wool", "previews": []},
    ]
    side.write_text(json.dumps({"costumes": rows}))
    original = side.read_bytes()
    with serve(state) as url:
        a = browser.new_page(
            viewport={"width": 1080, "height": 680}, reduced_motion="reduce"
        )
        a.goto(url)
        choose(a, root)
        mist(a)
        settle(a)
        manage = button(a, "管理服装")
        for right in [True, False]:
            a.locator(".drawer").evaluate("el=>el.scrollTop=el.scrollHeight")
            box = manage.bounding_box()
            assert box["y"] >= 0
            a.mouse.click(
                box["x"] + (box["width"] - 5 if right else 5),
                box["y"] + box["height"] / 2,
            )
            button(a, "取消修改").press("Enter")
            expect(manage).to_be_focused()
        button(a, "服装图 2").focus()
        a.keyboard.press("Shift+Tab")
        expect(button(a, "服装图 1")).to_be_focused()
        expect(button(a, "服装图 1")).to_have_attribute("aria-pressed", "false")
        expect(button(a, "服装图 2")).to_have_attribute("aria-pressed", "true")
        button(a, "2 · 夏装").click()
        a.evaluate("document.documentElement.style.fontSize='32px'")
        for width in (390, 1080, 1440):
            a.set_viewport_size({"width": width, "height": 844})
            assert a.locator(".costumes .strip").evaluate("""e =>
                e.querySelector('small').getBoundingClientRect().top >=
                e.querySelector('span').getBoundingClientRect().bottom""")
        a.evaluate("document.documentElement.style.fontSize=''")
        a.locator(".costumes button", has_text="长名称").click()
        manage.click()
        a.locator(".costumes input[type=file]").set_input_files(root / "A/Iris.png")
        expect(button(a, "取消修改")).to_be_enabled()
        button(a, "取消修改").click()
        assert not absent.exists() and side.read_bytes() == original
        assert (side.parent / "Mist Temple_3.png").read_bytes() == (
            root / "A/Iris.png"
        ).read_bytes()
        button(a, "2 · 夏装").click()
        expect(a.locator(".costumes")).to_contain_text("预览缺失")
        # Neither selected image is referenced on disk, so the sidecar CAS alone passes.
        a.close()
        rows[0]["previews"] = []
        rows[0]["main_preview_index"] = 0
        side.write_text(json.dumps({"costumes": rows[:1]}))
        original = side.read_bytes()
        a, b = browser.new_page(), browser.new_page()
        for page in (a, b):
            page.goto(url)
            mist(page)
        button(a, "管理服装").click()
        a.get_by_title("选用 " + alt.name, exact=True).click()
        a.get_by_label("服装词", exact=True).fill("draft")
        picked = alt.read_bytes()
        b.locator(".drawer").get_by_title("下一张").click()
        button(b, "设为主图").click()
        expect(b.locator(".strip .on")).to_contain_text("主图")
        assert main.read_bytes() == picked
        with a.expect_response("**/update-config") as response:
            button(a, "保存服装").click()
        assert response.value.status == 409 and side.read_bytes() == original
        expect(a.locator(".costumes")).to_contain_text("草稿已保留")
        expect(a.get_by_label("服装词", exact=True)).to_have_value("draft")
        expect(button(a, "保存服装")).to_be_disabled()
        button(a, "解绑").click()
        a.get_by_title("选用 " + main.name, exact=True).click()
        button(a, "保存服装").click()
        expect(button(a, "管理服装")).to_be_visible()
        saved = json.loads(side.read_text())["costumes"][0]
        assert saved["previews"] == [main.name] and saved["prompt"] == "draft"
        a.close()
        b.close()


def check_swap_slots(browser, root, state):
    fixture(root, "Cloud", 3)
    main = root / "A/Mist Temple.png"
    alt = main.with_name("Mist Temple_1.webp")
    main.with_name("Mist Temple_1.png").unlink()
    with Image.open(root / "Night Street.png") as pic:
        pic.save(alt)
    side = main.with_suffix(".json")
    rows = [
        {"name": "A", "prompt": "silk", "previews": ["Mist Temple.webp"]},
        {"name": "B", "prompt": "coat", "previews": [alt.name]},
    ]
    side.write_text(json.dumps({"costumes": rows}))
    before = [p.read_bytes() for p in (side, main, alt)]
    with serve(state) as url:
        a = browser.new_page()
        a.goto(url)
        choose(a, root)
        mist(a)
        expect(a.locator(".costumes")).to_contain_text("预览缺失")
        button(a, "全部").click()
        a.locator(".drawer").get_by_title("下一张").click()
        with a.expect_response("**/swap-preview") as response:
            button(a, "设为主图").click()
        assert response.value.status == 409
        expect(a.locator(".drawer [role=alert]")).to_contain_text("解绑缺图")
        expect(button(a, "管理服装")).to_be_enabled()
        expect(a.locator(".drawer [role=alert]")).to_be_in_viewport()
        assert before == [p.read_bytes() for p in (side, main, alt)]
        assert not main.with_suffix(".webp").exists()
        expect(a.locator(".costumes")).to_contain_text("预览缺失")
        a.close()


def check_detail_snapshot(browser, root, state):
    fixture(root, "Cloud", 3)
    main = root / "A/Mist Temple.png"
    alt = main.with_name("Mist Temple_1.png")
    alt.write_bytes((root / "Night Street.png").read_bytes())
    digest = sha256(alt.read_bytes()).hexdigest()
    side = main.with_suffix(".json")
    side.write_text(
        json.dumps(
            {"costumes": [{"name": "A", "prompt": "silk", "previews": [alt.name]}]}
        )
    )
    with serve(state) as url:
        a, b = browser.new_page(), browser.new_page()
        a.set_default_timeout(6000)
        a.goto(url)
        choose(a, root)
        mist(a)
        image = a.get_by_alt_text("服装预览")
        expect(image).to_have_attribute("src", re.compile(digest))
        a.get_by_title("关闭详情").click()
        stale = a.request.get(url + "/api/scan-all-loras")
        assert stale.ok
        b.goto(url)
        mist(b)
        button(b, "全部").click()
        b.locator(".drawer").get_by_title("下一张").click()
        button(b, "设为主图").click()
        expect(b.locator(".strip .on[title]")).to_contain_text("主图")
        assert sha256(main.read_bytes()).hexdigest() == digest
        b.close()

        held = []

        def release():
            held.pop().continue_()

        a.route("**/previews?*", held.append, times=1)
        mist(a)
        expect(a.get_by_text("正在读取预览")).to_be_visible()
        for name in ["编辑", "管理服装", "添加触发词", "补充链接"]:
            expect(button(a, name)).to_be_disabled()
        expect(image).to_have_count(0)
        expect(a.locator(".drawer")).not_to_contain_text("缺失")
        release()
        expect(image).to_have_attribute("src", re.compile(digest))
        button(a, "管理服装").click()
        field = a.get_by_label("服装词", exact=True)
        field.fill("winter")
        # A real upload refreshes pictures before its catalog response arrives.
        a.route("**/scan-all-loras", held.append, times=1)
        with a.expect_request("**/scan-all-loras"):
            a.locator(".costumes input[type=file]").set_input_files(root / "A/Iris.png")
        expect(a.locator(".costumes .swatch")).to_have_count(2)
        expect(field).to_have_value("winter")
        release()
        expect(field).to_be_enabled()
        expect(field).to_have_value("winter")
        # Fail only the read after a successful write. The editor must stay mounted.
        a.route("**/previews?*", lambda r: r.abort(), times=1)
        with a.expect_response("**/update-config") as saved:
            button(a, "保存服装").click()
        assert saved.value.ok
        expect(button(a, "刷新核对")).to_be_enabled()
        expect(field).to_be_enabled()
        expect(field).to_have_value("winter")
        expect(button(a, "取消修改")).to_be_enabled()
        expect(button(a, "保存服装")).to_be_disabled()
        expect(a.locator(".costumes")).not_to_contain_text("缺图")
        expect(a.locator(".hero")).to_have_text("预览未读取，请重试")
        expect(a.locator(".hero")).to_be_disabled()
        button(a, "重试").click()
        expect(button(a, "保存服装")).to_be_enabled()
        expect(field).to_have_value("winter")
        expect(a.locator(".costumes .swatch")).to_have_count(2)
        # A failed catalog refresh also keeps the original draft and CAS baseline.
        a.route("**/scan-all-loras", lambda r: r.abort(), times=1)
        button(a, "保存服装").click()
        expect(a.locator(".drawer [role=alert]")).to_contain_text("核对")
        expect(field).to_have_value("winter")
        # Deliver the real pre-swap catalog last. The saved detail must not regress.
        a.route("**/scan-all-loras", lambda r: r.fulfill(response=stale), times=1)
        button(a, "保存服装").click()
        expect(a.locator(".costumes pre")).to_have_text("winter")
        expect(image).to_have_attribute("src", re.compile(digest))
        button(a, "编辑").click()
        notes = a.get_by_label("备注", exact=True)
        notes.fill("regular draft")
        a.route("**/previews?*", lambda r: r.abort(), times=1)
        button(a, "保存").click()
        expect(button(a, "刷新核对")).to_be_enabled()
        expect(button(a, "保存")).to_be_disabled()
        expect(notes).to_have_value("regular draft")
        button(a, "刷新核对").click()
        expect(button(a, "保存")).to_be_enabled()
        expect(notes).to_have_value("regular draft")
        button(a, "取消修改").click()
        button(a, "展开原始备注").click()
        expect(a.locator(".drawer")).to_contain_text("regular draft")
        a.close()


def check_numbered_cover_and_plus(browser, root, state):
    fixture(root, "Cloud", 3)
    folder = root / "A"
    for p in folder.glob("Mist Temple*"):
        p.rename(folder / p.name.replace("Mist Temple", "Mist+Temple"))
    cover = folder / "Mist+Temple_4.png"
    (folder / "Mist+Temple_1.png").rename(cover)
    (folder / "Mist+Temple_9.png").write_bytes((root / "Night Street.png").read_bytes())
    digest = sha256(cover.read_bytes()).hexdigest()
    side = folder / "Mist+Temple.json"
    rows = [
        {"name": str(i), "prompt": "coat", "previews": ["/preview?path=A&file=" + name]}
        for i, name in enumerate(["Mist%2BTemple_4.png", cover.name])
    ]
    side.write_text(json.dumps({"costumes": rows}))
    original = side.read_bytes()
    with serve(state) as url:
        page = browser.new_page()
        page.set_default_timeout(6000)
        page.goto(url)
        choose(page, root)
        card = page.locator('button.card[title="A/Mist+Temple.safetensors"]')
        card.click()
        main = page.locator(".drawer .strip button[title]").filter(has_text="主图")
        expect(main).to_have_attribute("title", "Mist+Temple.png")
        page.get_by_title("删除预览").click()
        button(page, "确认删除").click()
        image = page.get_by_alt_text("服装预览")
        for save in (False, True):
            expect(main).to_have_attribute("title", cover.name)
            expect(image).to_have_attribute("src", re.compile(digest))
            button(page, "2 · 1").click()
            expect(image).to_have_attribute("src", re.compile(digest))
            assert side.read_bytes() == original
            button(page, "管理服装").click()
            upload = folder / "Iris.png"
            with page.expect_response("**/upload-preview") as result:
                page.locator(".costumes input[type=file]").set_input_files(upload)
            name = result.value.json()["filename"]
            expect(button(page, "解绑")).to_have_count(2)
            button(page, "保存服装" if save else "取消修改").click()
            expect(button(page, "管理服装")).to_be_enabled()
            assert (folder / name).read_bytes() == upload.read_bytes()
            if save:
                saved = json.loads(side.read_text())["costumes"]
                assert [row["previews"] for row in saved] == [
                    [cover.name],
                    [cover.name, name],
                ]
            else:
                assert side.read_bytes() == original
            page.reload()
            card.click()
            expect(main).to_have_attribute("title", cover.name)
            expect(main.locator("img")).to_have_attribute("src", re.compile(digest))
        page.close()


def check_wrapped_plate(browser, root, state):
    fixture(root, "Cloud", 3)
    outfits = [
        {"name": name, "prompt": name, "previews": ["Mist Temple.png"]}
        for name in ["冬装", "夏装", "秋装", "春装", "礼服"]
    ]
    (root / "A/Mist Temple.json").write_text(json.dumps({"costumes": outfits}))
    with serve(state) as url:
        page = browser.new_page(viewport={"width": 1080, "height": 680})
        page.set_default_timeout(5000)
        page.goto(url)
        choose(page, root)
        mist(page)
        page.evaluate("document.documentElement.style.fontSize='200%'")
        settle(page)
        tabs = page.locator(".outfit-tabs button")
        rows = tabs.evaluate_all("buttons=>buttons.map(b=>b.offsetTop)")
        assert rows[0] == rows[1] < rows[2] == rows[3] < rows[4], rows
        page.locator(".outfit-plate").evaluate("""plate=>{
            window.samples=[]
            new MutationObserver(()=>{
                const tab=plate.parentElement.querySelector('[aria-pressed=true]')
                const a=plate.getBoundingClientRect(), b=tab.getBoundingClientRect()
                samples.push([Math.abs(a.x-b.x),Math.abs(a.y-b.y)])
            }).observe(plate,{attributes:true,attributeFilter:['style']})
        }""")

        def select(number, *, slide=False, keyboard=False):
            tab = tabs.nth(number - 1)
            page.evaluate("samples.length=0")
            if keyboard:
                tab.press("Enter")
            else:
                tab.click()
            expect(tab).to_have_attribute("aria-pressed", "true")
            expect(page.locator(".outfit-plate")).to_have_css("transform", "none")
            x, y = page.evaluate("[0,1].map(i=>Math.max(...samples.map(s=>s[i])))")
            assert 0 <= y < 2 and (x > 10 if slide else x < 2), (number, x, y)
            return round(y, 2)

        offsets = [select(2, slide=True), select(5), select(1), select(4)]
        select(3, keyboard=True)
        page.emulate_media(reduced_motion="reduce")
        select(4)
        page.emulate_media(reduced_motion="no-preference")
        # Interrupt a same-row slide, then reflow the selected last tab.
        tabs.evaluate_all("""async buttons=>{
            buttons[2].click()
            await Promise.resolve()
            const plate=document.querySelector('.outfit-plate')
            if (!plate.style.transform) throw Error('Expected a slide before reflow')
            buttons[4].click()
            await Promise.resolve()
            if (plate.style.transform) throw Error('Slide survived row change')
            await Promise.resolve()
            samples.length=0
            document.documentElement.style.fontSize='100%'
        }""")
        page.wait_for_function("""()=> {
            const plate=document.querySelector('.outfit-plate')
            const tab=document.querySelector('.outfit-tabs [aria-pressed=true]')
            return tab.offsetTop<100 && plate.offsetTop===tab.offsetTop &&
                plate.offsetLeft===tab.offsetLeft && plate.offsetWidth===tab.offsetWidth
        }""")
        expect(page.locator(".outfit-plate")).to_have_css("transform", "none")
        assert page.evaluate("samples.length>0 && samples.every(([x,y])=>x<2 && y<2)")
        print("PASS wrapped plate peak vertical offsets", offsets)
        page.close()


def check_motion(browser, root, state):
    fixture(root, "Cloud", 3)
    side = root / "A/Mist Temple.json"
    side.write_text(
        json.dumps(
            {
                "notes": "original",
                "costumes": [
                    {
                        "name": "A",
                        "prompt": "silk",
                        "previews": ["Mist Temple.png", "Mist Temple_1.png"],
                    },
                    {"name": "B", "prompt": "linen", "previews": ["Mist Temple_1.png"]},
                ],
            }
        )
    )
    with serve(state) as url:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(5000)
        page.goto(url)
        choose(page, root)
        mist(page)
        settle(page)
        page.evaluate("""() => {
          window.moves = []
          document.addEventListener('transitionrun', e => {
            if(e.propertyName === 'transform') moves.push(e.target.className)
          })
          new MutationObserver(records => {
            for(const {target} of records)
              if(target.style.transform) moves.push(target.className)
          }).observe(document.querySelector('.model-detail'),
            {subtree:true, attributes:true, attributeFilter:['style']})
        }""")

        def moved(name):
            page.wait_for_function(
                "name=>moves.some(c=>String(c).includes(name))", arg=name
            )

        hero = page.locator(".hero")
        files = page.evaluate_handle("""() => { const d = new DataTransfer()
          d.items.add(new File(["x"], "preview.png", {type:"image/png"})); return d }""")
        hero.dispatch_event("dragover", {"dataTransfer": files})
        expect(page.locator(".drop")).to_have_count(1)
        hero.dispatch_event("dragleave")
        expect(page.locator(".drop")).to_have_count(0)
        page.get_by_title("下一张", exact=True).last.click()
        moved("thumbnail-ring")
        held = []
        page.route("**/previews?*", held.append, times=1)
        with page.expect_request("**/previews?*"):
            button(page, "设为主图").click()
        expect(page.locator(".strip .on")).to_have_attribute(
            "title", "Mist Temple_1.png"
        )
        held.pop().continue_()
        moved("swap-move")
        expect(page.locator(".strip .on")).to_contain_text("主图")
        expect(button(page, "管理服装")).to_be_enabled()
        # The leaving panel still occupies space after the save unlocks.
        # Establish a visible source ring before measuring a separate motion.
        expect(
            page.locator(".model-detail .swap-move, .model-detail .reveal-leave-active")
        ).to_have_count(0)
        first = button(page, "服装图 1")
        expect(first).to_have_attribute("aria-pressed", "true")
        first.scroll_into_view_if_needed()
        expect(first).to_be_in_viewport(ratio=1)
        page.evaluate("moves.length=0")
        second = button(page, "服装图 2")
        second.click()
        expect(second).to_have_attribute("aria-pressed", "true")
        moved("thumbnail-ring")
        button(page, "2 · B").click()
        moved("outfit-plate")
        expect(page.locator(".outfit pre")).to_have_text("linen")
        expect(page.locator(".costumes .strip button")).to_have_count(1)
        expect(page.get_by_alt_text("服装预览")).to_have_attribute(
            "src", re.compile(sha256(side.with_suffix(".png").read_bytes()).hexdigest())
        )
        page.emulate_media(reduced_motion="reduce")
        expect(page.locator(".outfit-plate")).to_have_css("transform", "none")
        page.emulate_media(reduced_motion="no-preference")
        button(page, "管理服装").click()
        page.get_by_title("选用 Mist Temple_1.png", exact=True).click()
        moved("swatch")
        expect(button(page, "解绑")).to_have_count(2)
        button(page, "解绑").first.click()
        expect(button(page, "解绑")).to_be_focused()
        tab = button(page, "2 · B").element_handle()
        button(page, "上移").click()
        moved("draft-move")
        assert tab.evaluate(
            "el=>el===document.activeElement && el.textContent.includes('1 · B')"
        )
        button(page, "下移").click()
        expect(button(page, "2 · B")).to_be_focused()
        button(page, "移除此套").click()
        expect(button(page, "1 · A")).to_be_focused()
        button(page, "移除此套").click()
        expect(button(page, "新增服装")).to_be_focused()
        button(page, "取消修改").click()
        expect(button(page, "管理服装")).to_be_focused()
        button(page, "展开原始备注").click()
        moved("reveal-enter-active")
        button(page, "收起原始备注").click()
        moved("reveal-leave-active")
        expect(button(page, "展开原始备注")).to_be_focused()
        summary = page.get_by_text("训练详情", exact=True)
        page.evaluate("moves.length=0")
        summary.click()
        moved("reveal-enter-active")
        expect(page.locator("details[open]")).to_contain_text("大小")
        summary.click()
        moved("reveal-leave-active")
        expect(summary).to_be_focused()
        expect(page.locator("details[open]")).to_have_count(0)
        page.evaluate("moves.length=0")
        button(page, "编辑").click()
        moved("reveal-enter-active")
        expect(page.locator("form textarea").first).to_be_focused()
        button(page, "取消修改").click()
        moved("reveal-leave-active")
        expect(button(page, "编辑")).to_be_focused()
        requests = []
        page.route("**/upload-preview", requests.append)
        files = [
            {"name": "same.png", "mimeType": "image/png", "buffer": p.read_bytes()}
            for p in [root / "Night Street.png", root / "A/Iris.png"]
        ]
        with page.expect_request("**/upload-preview"):
            page.locator(".model-detail input[type=file]").set_input_files(files)
        slots = page.locator(".upload-slot")
        expect(slots).to_have_text(["same.png · 上传中", "same.png · 等待"])
        nodes = slots.element_handles()
        with page.expect_request("**/upload-preview"):
            requests[0].continue_()
        expect(slots).to_have_text(["same.png · 完成", "same.png · 上传中"])
        requests[1].fulfill(status=422, json={})
        retry = button(page, "重试失败文件")
        expect(retry).to_be_enabled()
        expect(slots.first.locator("svg")).to_have_count(1)
        with page.expect_request("**/upload-preview"):
            retry.click()
        expect(slots).to_have_text(["same.png · 完成", "same.png · 上传中"])
        assert files[1]["buffer"] in requests[2].request.post_data_buffer
        requests[2].continue_()
        expect(slots).to_have_text(["same.png · 完成"] * 2)
        expect(button(page, "添加预览")).to_be_enabled()
        assert len(requests) == 3
        assert all(node.evaluate("el=>el.isConnected") for node in nodes)
        page.close()


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
        check_wrapped_plate(browser, Path(tmp) / "wrap", Path(tmp) / "wrap-state")
        check_motion(browser, Path(tmp) / "motion", Path(tmp) / "motion-state")
        print("PASS detail motion, focus, ordered uploads and retry")
        check(browser, Path(tmp) / "library", Path(tmp) / "state")
        check_preview_identity(
            browser, Path(tmp) / "identity", Path(tmp) / "identity-state"
        )
        check_swap_slots(browser, Path(tmp) / "slots", Path(tmp) / "slots-state")
        check_detail_snapshot(
            browser, Path(tmp) / "snapshot", Path(tmp) / "snapshot-state"
        )
        print("PASS swap slots, atomic reopen, delayed reads, refresh retries")
        check_numbered_cover_and_plus(
            browser, Path(tmp) / "numbered", Path(tmp) / "numbered-state"
        )
        print("PASS numbered cover after cancel and save, legacy + and %2B")
        browser.close()
        print("PASS legacy costumes, uploads, restart, conflict")
