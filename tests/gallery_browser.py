"""Production client against disposable Flask libraries on a random port."""

import json
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from PIL import Image, ImageDraw, PngImagePlugin
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from lora_reader import create_app

# CI and local runs use the same desktop profile. Keep legacy scenarios opt-in.
EXTENDED = os.getenv("GALLERY_EXTENDED") == "1"


def fixture(root, label, count):
    (root / "A").mkdir(parents=True)
    (root / "B" / "nested").mkdir(parents=True)
    for i in range(count):
        name = [
            "Mist Temple",
            "Night Street",
            "Iris",
            "Frost",
            "Echo",
            "Foundry",
            "Autumn",
            "River",
            "Valley",
            "Dusk",
            "Dune",
            "Lotus",
            "Orbit",
            "Snow",
            "Cove",
        ][i]
        base = root / ("A" if i % 2 == 0 else "") / name
        family = ["Flux", "SDXL", "MOSS", "Pony"][i % 4]
        header = json.dumps(
            {
                "__metadata__": {
                    "ss_base_model_version": family,
                    "ss_network_dim": str(8 * (1 + i % 3)),
                    "ss_network_alpha": "4",
                    "ss_trigger_words": label,
                }
            }
        ).encode()
        base.with_suffix(".safetensors").write_bytes(
            len(header).to_bytes(8, "little") + header
        )
        if i == 9:
            continue
        pic = Image.new("RGB", (400, 500))
        draw = ImageDraw.Draw(pic)
        for y in range(500):
            draw.line(
                (0, y, 400, y),
                fill=(40 + (i * 27) % 110 + y // 5, 55 + i * 5 + y // 6, 105 + y // 6),
            )
        x = 70 + i * 41 % 260
        draw.ellipse((x - 58, 70, x + 58, 186), fill="#ffdcaa")
        for j, color in enumerate(["#546177", "#283b52", "#162437"]):
            h = 245 + j * 83
            draw.polygon(
                [
                    (0, h),
                    (90, h - 80 + i * 6),
                    (160, h - 10),
                    (280, h - 105 + i * 3),
                    (400, h - 40),
                    (400, 500),
                    (0, 500),
                ],
                fill=color,
            )
        meta = PngImagePlugin.PngInfo()
        meta.add_text(
            "parameters",
            label
            + " morning\nNegative prompt: fog\nSteps: 20, Sampler: Euler, CFG scale: 5, Seed: 18446744073709551615, Model: sun",
        )
        pic.save(base.with_suffix(".png"), pnginfo=meta)
        if i == 0:
            graph = {
                "1": {
                    "class_type": "KSampler",
                    "inputs": {"positive": ["2", 0], "seed": 42, "steps": 22},
                },
                "2": {"inputs": {"text": "evening"}},
            }
            meta = PngImagePlugin.PngInfo()
            meta.add_text("prompt", json.dumps(graph))
            pic.transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(
                str(base) + "_1.png", pnginfo=meta
            )


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def choose(page, root):
    page.get_by_label("本机路径").fill(str(root))
    page.locator(".setup .primary").click()
    expect(page.locator(".card")).not_to_have_count(0)


def mist(page):
    page.locator('button.card[title="A/Mist Temple.safetensors"]').click()


def settle(page):
    page.wait_for_load_state("networkidle")
    page.evaluate(
        "() => new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))"
    )


def races(browser, url, root, other):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(4500)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    choose(page, root)
    held = []

    settle(page)
    # The application can finish a flight while Playwright is checking the
    # loading label. Count mutations in order, including same-task removals.
    page.evaluate("""()=>{
      const trace=window.flights={starts:[],peak:0,live:0,released:false,reverse:[]}
      const sources=new WeakMap()
      const draw=CanvasRenderingContext2D.prototype.drawImage
      CanvasRenderingContext2D.prototype.drawImage=function(source,...args){
        sources.set(this.canvas,source.currentSrc)
        return draw.call(this,source,...args)
      }
      window.restoreDraw=()=>{CanvasRenderingContext2D.prototype.drawImage=draw}
      window.flightObserver=new MutationObserver(records=>{
        for(const record of records){
          for(const node of record.removedNodes){
            if(node.matches?.('.image-flight')) trace.live--
          }
          for(const node of record.addedNodes){
            if(!node.matches?.('.image-flight')) continue
            const images=node.querySelectorAll('img,canvas')
            trace.starts.push({
              src:sources.get(images[0]) ?? images[0]?.src,
              count:images.length,
              hidden:node.getAttribute('aria-hidden'),
              pointer:getComputedStyle(node).pointerEvents,
              released:trace.released
            })
            trace.peak=Math.max(trace.peak,++trace.live)
          }
        }
      })
      flightObserver.observe(document.body,{childList:true})
    }""")

    def expected_flight():
        src = page.locator('.card[title="A/Mist Temple.safetensors"] img').evaluate(
            "async img=>{await img.decode();return img.src}"
        )
        return {
            "src": src,
            "count": 1,
            "hidden": "true",
            "pointer": "none",
            "released": False,
        }

    first = expected_flight()
    reloads = []
    page.route(lambda url: url == first["src"], reloads.append)
    page.route("**/previews?*", held.append, times=1)
    with page.expect_request("**/previews?*"):
        mist(page)
    expect(page.get_by_text("正在读取预览")).to_be_visible()
    # Escape must reverse the decoded gallery cover even before the snapshot
    # mounts a detail image. Record painted angles, not just DOM insertions.
    page.wait_for_function("""()=>{
      const flight=document.querySelector('.image-flight')
      return flight && parseFloat(getComputedStyle(flight).rotate)<-0.55
    }""")
    page.evaluate("""()=>{
      const cover=document.querySelector('.image-flight canvas')
      flights.continuous=true
      function sample(){
        const frame=document.querySelector('.image-flight')
        if(!frame)return
        // A replacement image can leave a blank frame despite a continuous angle.
        flights.continuous &&= !!cover && frame.firstElementChild===cover &&
          cover.checkVisibility({opacityProperty:true,visibilityProperty:true}) &&
          cover.getContext('2d').getImageData(cover.width/2,cover.height/2,1,1).data[3]===255
        const angle=parseFloat(getComputedStyle(frame).rotate)
        if(document.querySelector('.model-detail[open]')) flights.last=angle
        else flights.reverse.push(angle)
        requestAnimationFrame(sample)
      }
      sample()
    }""")
    page.keyboard.press("Escape")
    expect(
        page.locator(
            ".model-detail,[popover],.image-flight,.flight-target,.detail-shade,.detail-source"
        )
    ).to_have_count(0)
    trace = page.evaluate("flights")
    reverse = trace["reverse"]
    assert not reloads, "The decoded cover should not require a second request"
    assert trace["continuous"], trace
    assert trace["starts"] == [first] and trace["peak"] == 1 and trace["live"] == 0
    assert len(reverse) >= 2 and abs(reverse[0] - trace["last"]) < 0.5, trace
    assert reverse[0] < -0.25 and abs(reverse[-1]) < 0.1, reverse
    assert reverse == sorted(reverse), reverse
    # Fetch from the original library before switching, but only deliver the
    # response to the browser once the second detail is displaying its hero.
    assert len(held) == 1
    route = held.pop()
    response = route.fetch()
    page.get_by_title("设置", exact=True).click()
    choose(page, other)
    # The previous gallery stays mounted until the new scan commits.
    expect(page.locator(".title b")).to_have_text("1")
    expect(page.locator(".card")).to_have_count(1)
    second = expected_flight()
    assert first["src"] != second["src"]
    mist(page)
    expect(page.locator(".hero img")).to_be_visible()
    assert (
        response.json()["items"][0]["url"]
        != page.locator(".hero img")
        .get_attribute("src")
        .removeprefix("/api")
        .split("&library_id")[0]
    )
    selected = page.locator(".hero img").get_attribute("src")
    page.evaluate("flights.released=true")
    with page.expect_event(
        "requestfinished", predicate=lambda req: req == route.request
    ):
        route.fulfill(response=response)
    settle(page)
    expect(page.locator("[popover],.image-flight,.flight-target")).to_have_count(0)
    trace = page.evaluate(
        "()=>{flightObserver.disconnect();restoreDraw();return flights}"
    )
    assert trace["starts"] == [first, second]
    assert trace["peak"] == 1 and trace["live"] == 0
    print("PASS pending Escape reversal, peak 1, cleanup, no late replay", len(reverse))
    expect(page.locator(".hero img")).to_have_attribute("src", selected)
    expect(page.locator(".model-detail")).to_contain_text("second")
    expect(page.locator(".model-detail")).not_to_contain_text("first")
    print("PASS same relative path across libraries")
    page.route("**/png-info?*", held.append, times=1)
    page.locator(".hero").click()
    with page.expect_request("**/png-info?*"):
        button(page, "生成参数").click()
    expect(page.get_by_text("正在读取参数")).to_be_visible()
    route = held.pop()
    response = route.fetch()
    page.keyboard.press("ArrowRight")
    expect(page.locator(".info")).to_contain_text("evening")
    assert response.json()["positive"] == "second morning"
    route.fulfill(response=response)
    settle(page)
    expect(page.locator(".info")).not_to_contain_text("morning")
    expect(page.locator(".info")).to_contain_text("evening")
    print("PASS late PNG info")
    page.keyboard.press("Escape")
    page.get_by_title("删除预览").click()
    window = browser.new_page(
        viewport={"width": 1440, "height": 900},
    )
    window.goto(url)
    mist(window)
    window.locator(".model-detail").get_by_title("下一张").click()
    button(window, "设为主图").click()
    expect(window.locator(".strip .on")).to_contain_text("主图")
    with page.expect_response(lambda r: r.request.method == "DELETE") as result:
        button(page, "确认删除").click()
    assert result.value.status == 409
    expect(page.locator(".model-detail")).to_contain_text("重新确认")
    expect(page.locator(".strip button")).to_have_count(2)
    assert len(list(other.rglob("*.png"))) == 2
    assert not errors, errors
    print("PASS two windows, stale delete rejected")
    window.close()
    page.close()


def check_workflow(browser, url, root):
    page = browser.new_page(
        viewport={"width": 1440, "height": 900},
        permissions=["clipboard-read", "clipboard-write"],
    )
    page.set_default_timeout(5000)
    failures = []
    page.on("pageerror", lambda e: failures.append(str(e)))
    page.goto(url)
    page.get_by_title("设置", exact=True).click()
    choose(page, root)
    expect(page.locator(".card")).to_have_count(15)
    for family in ["Flux", "MOSS", "SDXL", "Pony"]:
        expect(page.locator(".badge", has_text=family).first).to_be_visible()
    page.locator(".folder", has_text="A").click()
    expect(page.locator(".card")).to_have_count(8)
    page.get_by_title("设置", exact=True).click()
    page.get_by_title("全部 LoRA", exact=True).click()
    expect(page.locator(".card")).to_have_count(15)
    page.locator(".folder", has_text="B").click()
    expect(page.get_by_text("没有匹配项")).to_be_visible()
    page.locator(".folder", has_text="A").click()
    page.get_by_role("searchbox").fill("first mist")
    page.keyboard.press("Enter")
    for key, value in [("基模型", "Flux"), ("Dim", "8"), ("Alpha", "4")]:
        button(page, key).click()
        menu = page.locator(".menu")
        expect(menu).to_have_css("transform", "none")
        assert abs(menu.bounding_box()["x"] - button(page, key).bounding_box()["x"]) < 2
        menu.get_by_text(value, exact=True).click()
        page.keyboard.press("Escape")
    expect(page.locator(".card")).to_have_count(1)
    page.locator(".card").hover()
    page.locator(".quick .copy").dblclick()
    expect(page.locator(".quick")).to_contain_text("已复制")
    assert page.evaluate("navigator.clipboard.readText()") == "<lora:Mist Temple:0.8>"
    mist(page)
    button(page, "编辑").click()
    page.get_by_label("触发词", exact=True).fill("mist, fog")
    page.get_by_label("备注", exact=True).fill("mountain")
    page.get_by_label("推荐权重").fill("0.65")
    page.mouse.click(5, 5)
    button(page, "继续编辑").click()
    expect(page.get_by_label("备注", exact=True)).to_have_value("mountain")
    page.keyboard.press("Escape")
    button(page, "继续编辑").click()
    page.route(
        "**/update-config",
        lambda r: r.fulfill(status=422, json={"error": "Invalid library data"}),
        times=1,
    )
    button(page, "保存").click()
    expect(page.locator(".model-detail [role=alert]")).to_contain_text("操作失败")
    expect(page.get_by_label("备注", exact=True)).to_have_value("mountain")
    button(page, "保存").click()
    expect(page.locator(".model-detail")).to_contain_text("mountain")
    page.reload()
    page.get_by_role("searchbox").fill("mountain")
    mist(page)
    expect(page.locator(".model-detail")).to_contain_text("0.65")
    expect(page.locator(".model-detail")).to_contain_text("fog")
    page.locator(".hero").click()
    button(page, "生成参数").click()
    expect(page.locator(".info")).to_contain_text("18446744073709551615")
    page.locator(".info .copy").first.click()
    assert page.evaluate("navigator.clipboard.readText()") == "first morning"
    page.keyboard.press("ArrowRight")
    expect(page.locator(".info")).to_contain_text("evening")
    page.go_back()
    expect(page.locator(".viewer")).to_have_count(0)
    expect(page.locator(".strip .on")).to_have_attribute("title", "Mist Temple_1.png")
    page.locator("input[type=file]").set_input_files(str(root / "Night Street.png"))
    expect(page.locator(".strip .on")).to_have_attribute("title", "Mist Temple_2.png")
    button(page, "设为主图").click()
    expect(page.locator(".strip .on")).to_contain_text("主图")
    assert (root / "A" / "Mist Temple.png").read_bytes() == (
        root / "Night Street.png"
    ).read_bytes()
    page.get_by_title("删除预览").click()
    button(page, "取消").click()
    page.get_by_title("删除预览").click()
    button(page, "确认删除").click()
    expect(page.locator(".strip button")).to_have_count(2)
    button(page, "移动到").click()
    page.get_by_label("目标目录").select_option("B/nested")
    button(page, "移动到此处").click()
    expect(page.locator(".model-detail")).to_have_count(0)
    expect(page.locator(".card")).to_have_attribute(
        "title", "B/nested/Mist Temple.safetensors"
    )
    page.get_by_title("折叠侧栏").click()
    page.locator("aside").get_by_title("展开侧栏").click()
    page.reload()
    expect(page.locator('[title="B/nested/Mist Temple.safetensors"]')).to_have_count(1)
    assert (root / "B/nested/Mist Temple.json").is_file()
    assert not failures, failures
    print(
        "PASS filters, clipboard, unsaved dialog, persistence, upload, swap, delete, move, reopen"
    )
    page.close()


def check_concurrent_edit(a, b, root, conflict):
    def save(page):
        # The current weight can already be visible while the draft is open.
        with page.expect_response("**/update-config") as response:
            button(page, "保存").click()
        assert response.value.status == 200
        expect(page.get_by_label("备注", exact=True)).to_have_count(0)
        return response.value.request

    button(a, "编辑").click()
    expect(a.get_by_label("推荐权重")).to_have_value("0.61")
    a.get_by_label("备注", exact=True).fill("updated")
    button(b, "编辑").click()
    b.get_by_label("推荐权重").fill("0.92")
    save(b)
    expect(b.locator(".model-detail")).to_contain_text("0.92")
    if conflict:
        a.get_by_title("删除预览").click()
        b.locator(".model-detail").get_by_title("下一张").click()
        button(b, "设为主图").click()
        expect(b.locator(".strip .on")).to_contain_text("主图")
        with a.expect_response(lambda r: r.request.method == "DELETE") as deleted:
            button(a, "确认删除").click()
        assert deleted.value.status == 409
    else:
        a.locator("input[type=file]").set_input_files(root / "Night Street.png")
        expect(a.locator(".strip button")).to_have_count(3)
    patch = save(a).post_data_json["config"]
    assert patch == {"notes": "updated"}, patch
    expect(a.locator(".model-detail")).to_contain_text("0.92")
    saved = json.loads((root / "A/Mist Temple.json").read_text())
    assert saved["preferred weight"] == 0.92 and saved["notes"] == "updated"


def check_stale_swap(a, b, root):
    for page in [a, b]:
        page.locator(".model-detail").get_by_title("下一张").click()
    b.get_by_title("删除预览").click()
    button(b, "确认删除").click()
    expect(b.locator(".strip button")).to_have_count(1)
    with a.expect_response("**/swap-preview") as swap:
        button(a, "设为主图").click()
    assert swap.value.status == 409, swap.value.status
    expect(a.locator(".strip button")).to_have_count(1)
    expect(a.locator(".model-detail")).to_contain_text("重新确认")
    expect(button(a, "设为主图")).to_have_count(0)
    assert (root / "A/Mist Temple.png").exists()


def check_interrupted_batch(a, root, persisted):
    sent = []

    a.on(
        "request",
        lambda r: sent.append(r) if r.url.endswith("/upload-preview") else None,
    )
    # Simulate either side of the write boundary without mocking the gallery.
    if persisted:
        a.evaluate("""() => {
          const send = window.fetch
          let drop = true
          window.fetch = async (...args) => {
            const result = await send(...args)
            if (drop && result.ok && result.url.endsWith('/upload-preview')) {
              drop = false
              throw new TypeError('response lost')
            }
            return result
          }
        }""")
    else:
        a.route("**/upload-preview", lambda route: route.abort(), times=1)
    files = [root / "Night Street.png", root / "A/Iris.png"]
    a.locator("input[type=file]").set_input_files(files)
    button(a, "刷新核对").click()
    expect(a.locator(".strip button")).to_have_count(3 if persisted else 2)
    resume = button(a, "继续上传剩余文件")
    expect(resume).to_be_enabled(timeout=2000)
    expect(a.locator(".model-detail")).to_contain_text("已核对")
    resume.click()
    expect(a.locator(".strip button")).to_have_count(4 if persisted else 3)
    expect(resume).to_have_count(0)
    assert len(sent) == 2
    if not persisted:
        assert (root / "A/Mist Temple_2.png").read_bytes() == files[1].read_bytes()
        button(a, "重试失败文件").click()
        expect(a.locator(".strip button")).to_have_count(4)
        assert len(sent) == 3
        files.reverse()
    expect(button(a, "重试失败文件")).to_have_count(0)
    for i, file in enumerate(files, 2):
        assert (root / f"A/Mist Temple_{i}.png").read_bytes() == file.read_bytes()


def recovery(browser, url, app, folder, case):
    root = folder / case
    fixture(root, "recovery", 3)
    (root / "A/Mist Temple.json").write_text('{"preferred weight":0.61}')
    assert (
        app.test_client().post("/config", json={"lora_path": str(root)}).status_code
        == 200
    )
    with browser.new_context(
        viewport={"width": 1440, "height": 900},
    ) as context:

        def window():
            page = context.new_page()
            page.set_default_timeout(6000)
            page.goto(url)
            mist(page)
            expect(page.locator(".strip button")).to_have_count(2)
            return page

        a = window()
        if case.startswith("batch"):
            check_interrupted_batch(a, root, case == "batch lost response")
        elif case == "stale swap":
            check_stale_swap(a, window(), root)
        else:
            check_concurrent_edit(a, window(), root, case == "edit after conflict")
        print("PASS", case)


def keyboard_layout(browser, url, app, root):
    fixture(root, "focus", 2)
    folder = "Winter_Railway_Illustrations_Lighting_Collection" * 2
    (root / "A").rename(root / folder)
    for i in range(16):
        (root / f"Zone{i}").mkdir()
    long = "L" * 112
    for ext in [".png", ".safetensors"]:
        (root / ("Night Street" + ext)).rename(root / (long + ext))
    assert (
        app.test_client().post("/config", json={"lora_path": str(root)}).status_code
        == 200
    )
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(5000)
    page.goto(url)
    expect(page.locator(".card")).to_have_count(2)
    page.locator(".sort button").focus()
    page.keyboard.press("Tab")
    errors = []

    def hit(selector):
        node = page.locator(selector)
        expect(node).to_be_visible()
        actual = node.evaluate("""el=>{
          const r=el.getBoundingClientRect()
          const target=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)
          return el.contains(target)?'ok':target?.tagName||'offscreen'
        }""")
        if actual != "ok":
            errors.append((selector, actual))

    for i in range(2):
        if i:
            page.keyboard.press("ArrowRight")
        hit(".card:focus .badge")
        expect(page.locator(".card:focus .badge")).to_have_css(
            "background-color", "rgba(0, 0, 0, 0)"
        )
        if page.locator(".card:focus").locator("..").get_by_title("下一张").count():
            hit(".card:focus .last")
        else:
            expect(page.locator(".card:focus .last")).to_have_count(0)
    page.evaluate("""()=>{
        window.moved=0
        const sample=()=>{
          if (document.querySelector('.image-flight,img[aria-hidden=true]') ||
              [...document.querySelectorAll('.model-detail')].some(el=>getComputedStyle(el).transform!=='none'))
              window.moved++
          requestAnimationFrame(sample)
        }
        sample()
    }""")
    page.keyboard.press("Enter")
    expect(page.locator(".hero img")).to_be_visible()
    settle(page)
    page.keyboard.press("Tab")
    expect(page.locator(".hero")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator(".viewer")).to_be_visible()
    settle(page)
    assert page.evaluate("window.moved") == 0, "Keyboard entry must stay immediate"
    page.keyboard.press("Escape")
    expect(page.locator(".hero")).to_be_focused()
    expect(page.locator(".image-flight")).to_have_count(0)
    assert page.evaluate("window.moved") > 0, "Viewer lost its Escape return"
    page.evaluate("window.moved=0")
    page.keyboard.press("Escape")
    expect(page.locator(".model-detail")).to_have_count(0)
    hit(".card:focus .badge")
    assert page.evaluate("window.moved") > 0, "Detail lost its Escape return"
    page.evaluate("window.moved=0")
    page.locator(".card").first.click()
    expect(page.locator(".hero img")).to_be_visible()
    settle(page)
    assert page.evaluate("window.moved") > 0, "Pointer entry lost its transition"
    page.keyboard.press("Escape")
    expect(page.locator(".model-detail")).to_have_count(0)
    for w, h in [(1440, 900), (1280, 760), (1080, 680)] if EXTENDED else [(1440, 900)]:
        page.set_viewport_size({"width": w, "height": h})
        if EXTENDED:
            page.evaluate("document.documentElement.style.fontSize='32px'")
        if page.locator(".search kbd").is_visible() and page.locator(
            ".search"
        ).evaluate(
            """el=>el.querySelector('input').getBoundingClientRect().right>el.querySelector('kbd').getBoundingClientRect().left"""
        ):
            errors.append(("search overlap", w))
        page.locator(".card", has_text=long).focus()
        page.keyboard.press("Enter")
        expect(page.locator(".hero img")).to_be_visible()
        settle(page)
        assert page.locator(".model-head summary").bounding_box()["height"] >= 36
        for key in ["Tab", "Tab", "Tab", "Shift+Tab", "Shift+Tab"]:
            page.keyboard.press(key)
            hit(".model-detail button:focus")
        marker = page.locator(".strip small").first
        assert marker.evaluate(
            "el=>el.scrollWidth<=el.clientWidth && el.offsetHeight<=el.parentElement.clientHeight"
        )
        page.keyboard.press("Enter")
        button(page, "生成参数").click()
        title = page.locator(".field strong").first
        expect(title).to_have_text("Prompt")
        if title.evaluate(
            "el=>el.offsetHeight>parseFloat(getComputedStyle(el).lineHeight)*1.5"
        ):
            errors.append(("wrapped Prompt", w))
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        expect(page.locator(".model-detail")).to_have_count(0)

    def positions():
        return [page.locator(s).first.bounding_box()["y"] for s in (".search", ".card")]

    before = positions()
    item = page.locator(f'.folder[title="{folder}"]')
    item.click()
    expect(page.locator(".card")).to_have_count(1)
    expect(page.locator(".title h1")).to_have_text(folder)
    settle(page)
    assert positions() == before

    def check_plate(selected):
        page.evaluate(
            "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        expect(selected).to_have_attribute("aria-current", "page")
        row = selected.bounding_box()
        plate = page.locator(".tree > .plate").bounding_box()
        assert abs(row["y"] - plate["y"]) <= 1, (row, plate)
        assert abs(row["y"] + row["height"] - plate["y"] - plate["height"]) <= 1, (
            row,
            plate,
        )

    page.locator(".toast").wait_for(state="hidden", timeout=9000)
    page.locator('.folder[title="B"]').press("ArrowDown")
    expect(item.locator(".folder-path")).to_be_visible()
    check_plate(item)
    # Expanding the preceding path moves the selection without resizing it.
    next_folder = page.locator('.folder[title="Zone0"]')
    # A pointer press must not collapse the path before the click lands.
    next_folder.click()
    expect(next_folder).to_be_focused()
    expect(next_folder).to_have_attribute("aria-current", "page")
    expect(page.locator(".tree > .plate")).to_have_css("transform", "none")
    check_plate(next_folder)
    next_folder.press("ArrowUp")
    expect(item.locator(".folder-path")).to_be_visible()
    check_plate(next_folder)
    item.press("Enter")
    check_plate(item)
    page.keyboard.press("Control+k")
    expect(page.get_by_role("searchbox")).to_be_focused()
    expect(item.locator(".folder-path")).to_be_hidden()
    check_plate(item)
    page.keyboard.type("Mist")
    check_plate(item)
    page.close()
    assert not errors, errors
    print("PASS keyboard motion, focus hit testing and long folder layout")


def detail_edges(browser, url, app, root):
    fixture(root, "edges", 15)
    # Heat counts are global across libraries. Keep this fixture independent
    # of the existing sorting and card-legibility scenarios.
    for path in list(root.rglob("*")):
        if path.is_file():
            path.rename(path.with_name("Edge-" + path.name))
    Image.new("RGB", (800, 320), "teal").save(root / "A/Edge-Valley.png")
    assert (
        app.test_client().post("/config", json={"lora_path": str(root)}).status_code
        == 200
    )
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(5000)
    page.goto(url)
    settle(page)
    valley = page.locator('.card[title="A/Edge-Valley.safetensors"]')
    # Sample in one browser task so no animation frame can run between the
    # click and the Vue commit. Compare both the crop and the bitmap inside.
    for change in ["density", "mode"]:
        deltas = valley.evaluate(
            """async (card,change)=>{
          const rect=el=>{
            const r=el.getBoundingClientRect()
            return [r.left,r.top,r.width,r.height]
          }
          const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve()}
          const copy=()=>document.querySelector('.image-flight')
          const detail=()=>document.querySelector('.model-detail')
          const shellBox=()=>rect(detail().querySelector('.detail-plate'))
          if(change==='density'){
            const density=document.querySelector('[aria-label="列密度"]')
            density.value='紧凑'
            density.dispatchEvent(new Event('change',{bubbles:true}))
          }else document.querySelector('[title="瀑布流"]').click()
          await flush()
          const crop=card.querySelector('.cover')
          if(!crop.style.transform) throw Error('not in FLIP')
          const start=rect(crop),pixels=rect(crop.querySelector('img'))
          card.click()
          await flush()
          const delta=(a,b)=>Math.max(...a.map((n,i)=>Math.abs(n-b[i])))
          const entry=[delta(start,rect(copy())),delta(pixels,rect(copy().firstChild)),
            delta(start.slice(0,3),shellBox())]
          await new Promise(requestAnimationFrame)
          const midway=rect(copy()),shell=shellBox()
          detail().querySelector('.close-detail').click()
          await flush()
          return [...entry,delta(midway,rect(copy())),delta(shell,shellBox())]
        }""",
            change,
        )
        print("moving cover, bitmap, shell, reverse cover and shell", change, deltas)
        assert max(deltas) < 2
        expect(valley).to_be_focused()
        expect(page.locator(".detail-shade,.image-flight")).to_have_count(0)
        settle(page)
    page.get_by_title("网格", exact=True).click()
    page.get_by_label("列密度").select_option("标准")
    expect(page.locator(".grid article[style*=transform]")).to_have_count(0)
    card = page.locator('[data-card="10"]')
    panel = page.locator(".model-detail[open]")
    for hidden in (False, True):
        card.click()
        expect(panel.locator(".detail-plate")).to_have_css("transform", "none")
        expect(panel.locator(".hero img")).to_have_js_property("complete", True)
        if hidden:
            button(page, "编辑").click()
            panel.evaluate("el=>el.scrollTop=el.scrollHeight")
        else:
            panel.evaluate("el=>el.scrollTop=180")
        visible = panel.evaluate("""el=>{
          const h=el.querySelector('.hero img').getBoundingClientRect()
          const r=el.getBoundingClientRect()
          window.flights=[]
          window.probe=new MutationObserver(()=>{
            const copy=document.querySelector('.image-flight')
            if(!copy)return
            const box=copy.getBoundingClientRect(),img=copy.firstChild.getBoundingClientRect()
            flights.push([box.top,box.height,img.top+img.height/2])
          })
          probe.observe(document.body,{childList:true})
          return [r.top,h.bottom-r.top,h.top+h.height/2,h.height]
        }""")
        page.mouse.click(8, 8)
        expect(card).to_be_focused()
        expect(page.locator(".detail-shade,.image-flight")).to_have_count(0)
        flights = page.evaluate("()=>{probe.disconnect();return flights}")
        if hidden:
            assert visible[1] <= 0 and not flights, (visible, flights)
        else:
            assert 0 < visible[1] < visible[3] and flights, (visible, flights)
            assert all(
                abs(a - b) < 2 for a, b in zip(visible[:3], flights[0], strict=True)
            )
        print("hero visible height and return frames", max(0, visible[1]), flights)
    assert not errors, errors
    page.close()


def run():
    from masonry_browser import card_legibility, large_gallery
    from workbench_browser import check_compare_exit, workbench

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "library"
        other = Path(tmp) / "other"
        fixture(root, "first", 15)
        fixture(other, "second", 1)
        app = create_app(Path(tmp) / "state")
        with make_server("127.0.0.1", 0, app, threaded=True) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
                url = f"http://127.0.0.1:{server.server_port}"
                races(browser, url, root, other)
                check_workflow(browser, url, root)
                for case in [
                    "edit after upload",
                    "edit after conflict",
                    "stale swap",
                    "batch lost response",
                    "batch offline",
                ]:
                    recovery(browser, url, app, Path(tmp), case)
                detail_edges(browser, url, app, Path(tmp) / "edges")
                keyboard_layout(browser, url, app, Path(tmp) / "layout")
                workbench(browser, url, app, Path(tmp) / "workbench")
                card_legibility(
                    browser, url, app, Path(tmp) / "legibility", fixture, settle
                )
                large_gallery(browser, url, app, Path(tmp) / "large", fixture, settle)
                check_compare_exit(browser, url, app, Path(tmp) / "compare-exit")
                browser.close()
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    run()
