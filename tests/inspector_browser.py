"""Exercise the built inspector against real PNG and WebP metadata."""

import json
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from gallery_browser import button, choose, fixture, mist, settle
from PIL import Image, PngImagePlugin
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from lora_reader import create_app


def samples(root):
    fixture(root, "dawn", 3)
    (root / "B/Iris.safetensors").write_bytes(
        (root / "Night Street.safetensors").read_bytes()
    )
    base = root / "A/Mist Temple"
    pic = Image.open(base.with_suffix(".png")).copy()
    meta = PngImagePlugin.PngInfo()
    meta.add_text(
        "parameters",
        'dawn <lora:IRIS:0:0.5> <lora:Night Street:-0.3>\nSteps: 20, Lora hashes: "IRIS: ab12, Horizon: 1234"',
    )
    pic.save(base.with_suffix(".png"), pnginfo=meta)
    meta = PngImagePlugin.PngInfo()
    meta.add_text(
        "prompt",
        json.dumps(
            {
                "9": {"class_type": "Unknown", "inputs": {"text": "ignore"}},
                "2": {
                    "class_type": "LoraLoader",
                    "inputs": {"lora_name": "folder/Sky.pt", "strength_model": 0.7},
                },
            }
        ),
    )
    pic.save(str(base) + "_1.png", pnginfo=meta)
    pic.save(str(base) + "_2.png")
    exif = Image.Exif()
    exif[37510] = b"ASCII\0\0\0<lora:Cloud:0>"
    pic.save(str(base) + "_3.webp", exif=exif)


def inspect(page):
    page.locator(".hero").click()
    button(page, "生成参数").click()
    expect(page.locator(".lookup")).to_have_count(3)


def capture(page, label):
    if folder := os.getenv("INSPECTOR_SHOTS"):
        settle(page)
        page.screenshot(path=Path(folder) / f"{label}.png")


def check(page):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.get_by_role("searchbox").fill("Mist Temple")
    page.keyboard.press("Enter")
    expect(page.locator(".card")).to_have_count(1)
    settle(page)
    mist(page)
    settle(page)
    flight = page.locator(".image-flight")
    page.locator(".hero").click()
    expect(flight).to_have_count(1)
    button(page, "返回").click()
    expect(page.locator(".hero.flight-target, .hero .flight-target")).to_have_count(1)
    expect(flight).to_have_count(1)
    page.locator(".close-detail").click()
    expect(page.locator(".card .flight-target")).to_have_count(1)
    expect(page.locator(".model-detail[inert] .hero img")).to_have_css("opacity", "0")
    expect(flight).to_have_count(1)
    page.emulate_media(reduced_motion="reduce")
    expect(page.locator("[popover],.flight-target")).to_have_count(0)
    expect(page.locator(".card")).to_be_focused()
    expect(page.locator(".detail-shade,.detail-source")).to_have_count(0)
    page.emulate_media(reduced_motion="no-preference")
    mist(page)
    detail = page.locator(".model-detail[open]")
    expect(detail).to_have_css("transform", "none")
    box = detail.bounding_box()
    page.locator(".hero").click()
    page.locator(".viewer").get_by_title("下一张").click()
    expect(page.locator(".canvas img")).to_have_attribute("alt", "Mist Temple_1.png")
    settle(page)
    button(page, "返回").click()
    assert detail.bounding_box() == box
    expect(page.locator(".hero img")).to_have_attribute("alt", "Mist Temple_1.png")
    page.locator(".close-detail").click()
    expect(page.locator(".card img.flight-target")).to_have_count(1)
    expect(page.locator(".card .last")).to_contain_text("2 / 4")
    expect(page.locator(".detail-shade")).to_have_count(0)
    mist(page)
    page.set_viewport_size({"width": 390, "height": 480})
    expect(detail).to_have_css("width", "366px")
    expect(detail).to_have_css("height", "456px")
    expect(detail).to_have_css("left", "12px")
    delete = detail.get_by_title("删除预览")
    start = delete.bounding_box()
    detail.get_by_title("下一张").click()
    assert delete.bounding_box() == start
    detail.get_by_title("上一张").click()
    expect(detail).to_have_css("top", "12px")
    detail.get_by_title("上一张").click()
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 1440, "height": 900})
    expect(page.locator(".card")).to_be_focused()
    mist(page)
    inspect(page)
    expect(page.locator(".tools > *")).to_have_count(3)
    expect(page.locator(".tools")).to_have_css("gap", "16px")
    expect(page.locator(".tools > .row").first).to_have_css("gap", "8px")
    expect(page.locator(".info")).to_have_accessible_name("生成参数")
    expect(page.locator(".info h2")).to_have_text("Mist Temple.png")
    expect(page.locator(".info")).to_contain_text("A1111")
    expect(page.locator(".field .copy").first).to_have_text("复制 Prompt")
    button(page, "收起参数").click()
    expect(page.locator(".info.leaving[inert]")).to_have_count(1)
    button(page, "生成参数").click()
    expect(page.locator(".info")).to_be_focused()
    expect(page.locator(".lookup")).to_have_count(3)
    used = page.locator(".used")
    expect(used).to_contain_text("CLIP 0.5")
    expect(used).to_contain_text("ab12")
    page.get_by_role("button", name="复制标签 <lora:IRIS:0>").click()
    assert page.evaluate("navigator.clipboard.readText()") == "<lora:IRIS:0>"
    used.locator(".copy").first.click()
    assert (
        page.evaluate("navigator.clipboard.readText()")
        == "<lora:IRIS:0> <lora:Night Street:-0.3> <lora:Horizon:1>"
    )
    page.evaluate("""() => {
        window.choiceMotion = []
        document.addEventListener('transitionrun', e => {
            if(e.target.matches('.choices') && e.propertyName==='transform')
                choiceMotion.push(e.target.className)
        })
    }""")
    first = page.locator(".lookup").first
    first.click()
    page.wait_for_function("choiceMotion.some(c=>c.includes('enter-active'))")
    first.click()
    page.wait_for_function("choiceMotion.some(c=>c.includes('leave-active'))")
    expect(page.locator(".choices")).to_have_count(0)
    first.click()
    expect(page.locator(".choices .badge")).to_have_count(2)
    held = []
    page.route(
        "**/png-info?*", lambda route: held.append((route, route.fetch())), times=1
    )
    page.keyboard.press("ArrowRight")
    expect(page.locator(".info")).to_contain_text("正在读取参数")
    expect(used).to_have_count(0)
    expect(page.locator(".info")).to_be_focused()
    page.keyboard.press("ArrowRight")
    expect(page.locator(".info")).to_contain_text("这张图没有生成参数")
    route, response = held.pop()
    assert response.json()["loras"][0]["name"] == "Sky"
    route.fulfill(response=response)
    settle(page)
    expect(used).to_have_count(0)
    page.keyboard.press("ArrowLeft")
    expect(used).to_contain_text("Sky")
    expect(page.locator(".lookup")).to_have_count(1)
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    expect(used).to_contain_text("Cloud")
    page.keyboard.press("ArrowRight")
    expect(page.locator(".choices")).to_have_count(0)
    page.locator(".lookup", has_text="IRIS").click()
    capture(page, "candidates")
    page.locator(".choices button", has_text="B/Iris").click()
    settle(page)
    expect(page.locator(".model-detail[open] .head code")).to_have_text(
        "B/Iris.safetensors"
    )
    page.go_back()
    expect(page.locator(".model-detail[open]")).to_have_count(0)
    assert flight.count() == 0
    mist(page)
    button(page, "编辑").click()
    page.get_by_label("触发词", exact=True).fill("dawn, cloud")
    inspect(page)
    page.locator(".lookup", has_text="Night Street").click()
    settle(page)
    button(page, "继续编辑").click()
    expect(page.get_by_label("触发词", exact=True)).to_have_value("dawn, cloud")
    inspect(page)
    page.locator(".lookup", has_text="Night Street").click()
    button(page, "保存并继续").click()
    expect(page.locator(".model-detail[open] .head code")).to_have_text(
        "Night Street.safetensors"
    )
    page.keyboard.press("Escape")
    mist(page)
    page.set_viewport_size({"width": 800, "height": 720})
    inspect(page)
    page.keyboard.press("Escape")
    expect(page.locator(".info")).to_have_count(0)
    expect(button(page, "生成参数")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator(".hero")).to_be_focused()
    inspect(page)
    page.locator(".lookup", has_text="Horizon").click()
    expect(page.locator(".choices")).to_contain_text("当前库未找到")
    page.locator(".info").evaluate("el=>el.scrollTop=0")
    capture(page, "missing")
    button(page, "填入画廊搜索").click()
    expect(page.get_by_role("searchbox")).to_have_value("Horizon")
    expect(page.get_by_role("searchbox")).to_be_focused()
    expect(page.locator(".card")).to_have_count(0)
    assert not errors, errors
    print("PASS copy, delayed switch, PNG/WebP, duplicates, dirty navigation, search")


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "library"
        samples(root)
        app = create_app(Path(tmp) / "state")
        with make_server("127.0.0.1", 0, app, threaded=True) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
                page = browser.new_page(
                    viewport={"width": 1440, "height": 900},
                    permissions=["clipboard-read", "clipboard-write"],
                )
                page.set_default_timeout(4500)
                page.goto(f"http://127.0.0.1:{server.server_port}")
                choose(page, root)
                check(page)
                browser.close()
            finally:
                server.shutdown()
                thread.join()
