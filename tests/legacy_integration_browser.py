"""Exercise one legacy library across two independent Flask processes."""

import json
import logging
import os
import re
from contextlib import contextmanager
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import get_ident

from gallery_browser import button, choose, fixture, mist, settle
from PIL import Image, PngImagePlugin
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from lora_reader import create_app, index, scan_tasks


def legacy(root):
    fixture(root, "Cloud", 15)
    side = root / "A/Mist Temple.json"
    side.write_text(
        json.dumps(
            {
                "activation text": "Cloud, cape",
                "preferred weight": 0.7,
                "notes": "archive note",
                "description": "Mountain study",
                "custom": {"id": 42},
                "costumes": [
                    {
                        "name": "Winter",
                        "prompt": "cape, (cape:1.3), silk",
                        "extra": 7,
                        "previews": [
                            "/preview?path=old&file=Mist%20Temple.png",
                            "Mist Temple_1.png",
                        ],
                    }
                ],
            }
        )
    )
    (root / "Night Street.json").write_text(
        json.dumps({"base_model": "SDXL-Illustrious"})
    )
    (root / "A/Iris.json").write_text(json.dumps({"works_in_illustrious": True}))
    (root / "B/nested/Peak.safetensors").write_bytes(
        side.with_suffix(".safetensors").read_bytes()
    )
    recipe = root / "LoraCombine/old/config.json"
    recipe.parent.mkdir(parents=True)
    recipe.write_text(
        json.dumps(
            {
                "name": "Moonrise",
                "loras": [
                    {
                        "relative_path": "A",
                        "name": "Mist Temple.safetensors",
                        "weight": 0.8,
                    }
                ],
            }
        )
    )
    with Image.open(side.with_suffix(".png")) as pic:
        meta = PngImagePlugin.PngInfo()
        meta.add_text("parameters", "dawn <lora:Night Street:-0.3>\nSteps: 20, Seed: 7")
        pic.resize((800, 300)).save(side.with_suffix(".png"), pnginfo=meta)
        meta = PngImagePlugin.PngInfo()
        meta.add_text(
            "prompt",
            json.dumps(
                {
                    "2": {
                        "class_type": "LoraLoader",
                        "inputs": {
                            "lora_name": "A/Iris.safetensors",
                            "strength_model": 0.7,
                        },
                    }
                }
            ),
        )
        pic.resize((300, 900)).save(side.with_name("Mist Temple_1.png"), pnginfo=meta)
    return side, recipe


def backend(state, pipe):
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    parse = index.parse
    run_task = scan_tasks.ScanTaskManager._run
    threads = []

    def counted(path):
        threads.append(get_ident())
        return parse(path)

    def measured_task(self, task):
        threads.clear()
        try:
            return run_task(self, task)
        finally:
            if task.status == "completed":
                pipe.send((len(threads), len(set(threads))))

    index.parse = counted
    scan_tasks.ScanTaskManager._run = measured_task
    with make_server("127.0.0.1", 0, create_app(state), threaded=True) as server:
        pipe.send(f"http://127.0.0.1:{server.server_port}")
        server.serve_forever()


@contextmanager
def session(browser, state):
    ctx = get_context("spawn")
    reader, writer = ctx.Pipe(False)
    process = ctx.Process(target=backend, args=(state, writer))
    process.start()
    writer.close()
    page = browser.new_page(
        viewport={"width": 1440, "height": 900},
        permissions=["clipboard-read", "clipboard-write"],
    )
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        assert reader.poll(15)
        page.goto(reader.recv())
        yield page, reader
        assert not errors, errors
    finally:
        page.close()
        process.terminate()
        process.join()
        reader.close()


def capture(page, name):
    settle(page)
    if folder := os.getenv("LEGACY_SHOTS"):
        page.screenshot(path=Path(folder) / f"{name}.png")


def compatible(page, total):
    button(page, "基模型").click()
    page.get_by_label("Illustrious", exact=True).check()
    button(page, "完成").click()
    expect(page.locator(".title b")).to_have_text(str(total))
    for name in ["Night Street", "Iris"]:
        expect(
            page.locator(f'button.card[title$="{name}.safetensors"]')
        ).to_be_visible()
    button(page, "清空筛选").click()


def browse(page, root, scans):
    choose(page, root)
    assert scans.poll(5) and scans.recv() == (16, 2)
    page.reload()
    count = page.locator(".title b")
    expect(count).to_have_text("16")
    assert scans.poll(5) and scans.recv() == (0, 0)
    scope = page.get_by_label("目录范围")
    scope.select_option(label="仅当前目录")
    expect(count).to_have_text("7")
    page.locator('.folder[title="B"]').click()
    expect(count).to_have_text("0")
    scope.select_option(label="包含子目录")
    expect(count).to_have_text("1")
    button(page, "全部 LoRA").click()
    compatible(page, 2)
    search = page.get_by_role("searchbox")
    search.fill("silk")
    page.keyboard.press("Enter")
    expect(count).to_have_text("1")
    expect(page.locator(".card")).to_have_attribute(
        "title", "A/Mist Temple.safetensors"
    )
    search.fill("")
    page.keyboard.press("Enter")
    expect(count).to_have_text("16")
    for title in ["瀑布流", "网格", "瀑布流"]:
        toggle = page.get_by_title(title, exact=True)
        toggle.click()
        expect(toggle).to_have_attribute("aria-pressed", "true")
    page.get_by_label("列密度").select_option("紧凑")
    capture(page, "gallery")
    frame = page.locator('button.card[title="A/Mist Temple.safetensors"]').locator("..")
    frame.hover()
    for width, height, action in [(800, 300, "下一张"), (300, 900, "上一张")]:
        settle(page)
        assert frame.locator("img").evaluate(
            """(img, [w,h]) => img.naturalWidth===w && img.naturalHeight===h
            && Math.abs(img.height-img.width*h/w)<3""",
            [width, height],
        )
        frame.get_by_title(action).click()
    settle(page)
    page.locator(".scroll").evaluate("el=>el.scrollTop=el.scrollHeight")
    settle(page)
    card = page.locator("button.card").last
    card.scroll_into_view_if_needed()
    title = card.get_attribute("title")
    card.click()
    page.get_by_title("关闭详情").click()
    settle(page)
    expect(page.get_by_title(title, exact=True)).to_be_in_viewport()
    mist(page)


def edit(page, side):
    raw = side.read_bytes()
    expect(page.get_by_text("Mountain study")).to_be_visible()
    expect(page.get_by_text("archive note")).to_have_count(0)
    button(page, "展开原始备注").click()
    expect(page.get_by_text("archive note")).to_be_visible()
    button(page, "收起原始备注").click()
    page.get_by_text("复制完整词", exact=True).click()
    assert (
        page.evaluate("navigator.clipboard.readText()")
        == "Cloud, cape, (cape:1.3), silk"
    )
    assert side.read_bytes() == raw
    button(page, "管理服装").click()
    field = page.get_by_label("服装词", exact=True)
    field.fill("silver silk")
    button(page, "设为封面").last.click()
    button(page, "新增服装").click()
    page.get_by_label("服装名称").fill("Summer")
    field.fill("linen")
    button(page, "上移").click()
    button(page, "保存服装").click()
    expect(button(page, "管理服装")).to_be_visible()
    button(page, "编辑").click()
    page.get_by_label("可用于 Illustrious").check()
    button(page, "保存").click()
    expect(page.get_by_text("兼容备注 · 可用于 Illustrious")).to_be_visible()
    settle(page)


def reopen(page, side, recipe):
    expect(page.locator(".title b")).to_have_text("16")
    compatible(page, 3)
    mist(page)
    expect(page.get_by_text("兼容备注 · 可用于 Illustrious")).to_be_visible()
    button(page, "2 · Winter").click()
    expect(page.locator(".costumes")).to_contain_text("silver silk")
    expect(page.get_by_alt_text("服装预览")).to_have_attribute(
        "src", re.compile("_1.png")
    )
    capture(page, "detail")
    saved = json.loads(side.read_text())
    first, second = saved["costumes"]
    assert first["name"] == "Summer" and first["prompt"] == "linen"
    assert second["extra"] == 7 and second["main_preview_index"] == 1
    assert saved["custom"] == {"id": 42} and saved["preferred weight"] == 0.7
    assert saved["works_in_illustrious"] is True
    page.get_by_title("关闭详情").click()
    button(page, "组合配方").click()
    card = page.locator(".recipe-card")
    card.click()
    page.locator(".output .primary").click()
    assert "<lora:Mist Temple:0.8>" in page.evaluate("navigator.clipboard.readText()")
    button(page, "删除配方").click()
    button(page, "取消").click()
    assert recipe.exists()
    button(page, "删除配方").click()
    button(page, "确认删除").click()
    expect(card).to_have_count(0)
    assert not recipe.parent.exists()
    button(page, "全部 LoRA").click()
    mist(page)
    page.locator(".hero").click()
    button(page, "生成参数").click()
    expect(page.locator(".used")).to_contain_text("Night Street")
    page.keyboard.press("ArrowRight")
    expect(page.locator(".used")).to_contain_text("Iris")
    capture(page, "inspector")
    page.locator(".lookup", has_text="Iris").click()
    expect(page.locator(".drawer[open] .head code")).to_have_text("A/Iris.safetensors")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root, state = Path(tmp) / "library", Path(tmp) / "state"
        side, recipe = legacy(root)
        raw = side.read_bytes()
        originals = {path: path.read_bytes() for path in root.rglob("*.png")}
        browser = pw.chromium.launch()
        with session(browser, state) as (page, scans):
            browse(page, root, scans)
            assert side.read_bytes() == raw
            edit(page, side)
        with session(browser, state) as (page, scans):
            reopen(page, side, recipe)
        assert all(path.read_bytes() == data for path, data in originals.items())
        browser.close()
        print("PASS legacy library across backend restart")
