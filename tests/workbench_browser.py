"""Exercise recipes and diagnostics using the production bundle and synthetic data."""

import json
import os
from pathlib import Path

from gallery_browser import button, fixture, settle
from playwright.sync_api import expect


def capture(page, label):
    folder = os.getenv("WORKBENCH_SHOTS")
    if not folder:
        return
    for width, height in [
        (1440, 900),
        (1280, 760),
        (1080, 680),
        (720, 450),
        (640, 380),
        (540, 340),
    ]:
        page.set_viewport_size({"width": width, "height": height})
        settle(page)
        assert page.locator(".desk,dialog[open]").evaluate_all(
            "els=>els.every(e=>e.scrollWidth<=e.clientWidth+1)"
        ), (width, label)
        if width >= 960:
            page.screenshot(path=Path(folder) / f"{label}-{width}.png")
            page.evaluate("document.documentElement.style.fontSize='200%'")
            settle(page)
            assert page.locator(".desk,dialog[open]").evaluate_all(
                "els=>els.every(e=>e.scrollWidth<=e.clientWidth+1)"
            ), (width, label, "large text")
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
    (root / "Dusk.json").write_text(json.dumps({"activation text": ""}))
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
    page.goto(url)
    button(page, "组合配方").click()
    button(page, "新建配方").click()
    drawer = page.locator(".recipe-drawer")
    page.get_by_label("配方名称").fill("Blue Hour · 暮色街景")
    for name in ["A/Mist Temple", "Night Street"]:
        page.locator(".matches button", has_text=name).click()
    button(page, "完成").click()
    expect(drawer).to_contain_text("SDXL · 同系列")
    weight = page.get_by_label("Night Street 精调")
    slider = page.get_by_role("slider", name="Night Street 权重")
    slider.press("End")
    expect(weight).to_have_value("1.50")
    slider.press("ArrowLeft")
    expect(weight).to_have_value("1.45")
    box = slider.bounding_box()
    page.mouse.move(box["x"] + 30, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + 60, box["y"] + box["height"] / 2)
    page.keyboard.press("Escape")
    page.mouse.up()
    expect(weight).to_have_value("1.45")
    weight.fill("0.611")
    expect(page.locator(".output pre")).to_have_count(0)
    expect(button(page, "保存配方")).to_be_disabled()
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
            button(page, "ComfyUI 清单").click()
        assert page.locator(".output pre").text_content() == expected
        page.locator(".output .primary").dblclick()
        expect(page.locator(".output .primary")).to_contain_text("已复制")
        assert page.evaluate("navigator.clipboard.readText()") == expected
    button(page, "WebUI").click()

    def lose_receipt(route):
        assert route.request.method == "POST"
        assert route.fetch().ok
        route.abort()

    page.route("**/api/lora-combinations", lose_receipt, times=1)
    page.locator(".recipe-title .primary").dblclick()
    expect(drawer).to_contain_text("已保存")
    expect(page.locator(".drop-zone")).to_be_enabled()
    page.locator(".effects input").set_input_files([first, second, root / "A/Iris.png"])
    expect(page.locator(".effects-grid img")).to_have_count(3)
    expect(button(page, "对比 A / B")).to_be_enabled()
    page.get_by_label("配方名称").focus()
    capture(page, "recipe")
    button(page, "对比 A / B").click()
    page.locator(".compare button", has_text="+").first.click()
    expect(page.locator(".compare")).to_contain_text("125%")
    capture(page, "compare")
    page.keyboard.press("Escape")
    page.locator(".effects-grid button", has_text="删除").last.click()
    button(page, "取消").click()
    page.locator(".effects-grid button", has_text="删除").last.click()
    button(page, "确认删除").click()
    expect(page.locator(".effects-grid img")).to_have_count(2)
    button(page, "加入 LoRA").click()
    page.locator(".matches button", has_text="B/Mist Temple").click()
    button(page, "完成").click()
    expect(drawer).to_contain_text("SDXL 与 Flux 可能不兼容")
    button(page, "保存配方").click()
    expect(drawer).to_contain_text("已保存")
    page.get_by_title("关闭配方").click()
    expect(page.locator(".recipe-card")).to_have_count(2)
    capture(page, "cards")
    page.reload()
    button(page, "组合配方").click()
    page.locator(".recipe-card", has_text="Blue Hour").click()
    expect(weight).to_have_value("0.60")
    expect(page.locator(".effects-grid img")).to_have_count(2)
    other = browser.new_page()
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
    page.get_by_title("关闭配方").click()
    print(
        "PASS recipe outputs, shared image revision, compare, reload, 409 and legacy relink"
    )
    button(page, "库体检").click()
    page.locator(".issues button", has_text="疑似重复").click()
    expect(page.locator(".findings")).to_contain_text("B/Mist Temple")
    capture(page, "health")
    page.locator(".issues button", has_text="缺少信息").click()
    button(page, "补触发词").click()
    expect(page.get_by_label("触发词", exact=True)).to_be_focused()
    page.get_by_label("触发词", exact=True).fill("dusk")
    button(page, "保存").click()
    expect(button(page, "编辑")).to_be_enabled()
    page.keyboard.press("Escape")
    expect(button(page, "补触发词")).to_have_count(0)
    button(page, "补备注").first.click()
    expect(page.get_by_label("备注", exact=True)).to_be_focused()
    page.get_by_label("备注", exact=True).fill("checked")
    button(page, "保存").click()
    expect(button(page, "编辑")).to_be_enabled()
    expect(page.locator(".drawer")).to_contain_text("checked")
    page.keyboard.press("Escape")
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
