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

    def delay(route):
        held.append((route, route.fetch()))

    page.route("**/previews?*", delay, times=1)
    mist(page)
    expect(page.get_by_text("正在读取预览")).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_title("设置", exact=True).click()
    choose(page, other)
    mist(page)
    expect(page.locator(".hero img")).to_be_visible()
    route, response = held.pop()
    assert (
        response.json()["items"][0]["url"]
        != page.locator(".hero img")
        .get_attribute("src")
        .removeprefix("/api")
        .split("&library_id")[0]
    )
    selected = page.locator(".hero img").get_attribute("src")
    route.fulfill(response=response)
    settle(page)
    expect(page.locator(".hero img")).to_have_attribute("src", selected)
    expect(page.locator(".drawer")).to_contain_text("second")
    expect(page.locator(".drawer")).not_to_contain_text("first")
    print("PASS same relative path across libraries")
    page.route("**/png-info?*", delay, times=1)
    page.locator(".hero").click()
    button(page, "生成参数").click()
    expect(page.get_by_text("正在读取参数")).to_be_visible()
    page.keyboard.press("ArrowRight")
    expect(page.locator(".info")).to_contain_text("evening")
    route, response = held.pop()
    assert response.json()["positive"] == "second morning"
    route.fulfill(response=response)
    settle(page)
    expect(page.locator(".info")).not_to_contain_text("morning")
    expect(page.locator(".info")).to_contain_text("evening")
    print("PASS late PNG info")
    page.keyboard.press("Escape")
    page.get_by_title("删除预览").click()
    window = browser.new_page()
    window.goto(url)
    mist(window)
    window.locator(".drawer").get_by_title("下一张").click()
    button(window, "设为主图").click()
    expect(window.locator(".strip .on")).to_contain_text("主图")
    with page.expect_response(lambda r: r.request.method == "DELETE") as result:
        button(page, "确认删除").click()
    assert result.value.status == 409
    expect(page.locator(".drawer")).to_contain_text("重新确认")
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
        page.locator(".menu").get_by_text(value, exact=True).click()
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
    page.keyboard.press("Escape")
    button(page, "继续编辑").click()
    page.route(
        "**/update-config",
        lambda r: r.fulfill(status=422, json={"error": "Invalid library data"}),
        times=1,
    )
    button(page, "保存").click()
    expect(page.locator(".drawer [role=alert]")).to_contain_text("操作失败")
    expect(page.get_by_label("备注", exact=True)).to_have_value("mountain")
    button(page, "保存").click()
    expect(page.locator(".drawer")).to_contain_text("mountain")
    page.reload()
    page.get_by_role("searchbox").fill("mountain")
    mist(page)
    expect(page.locator(".drawer")).to_contain_text("0.65")
    expect(page.locator(".drawer")).to_contain_text("fog")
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
    expect(page.locator(".drawer")).to_have_count(0)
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


def run():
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
                browser.close()
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    run()
