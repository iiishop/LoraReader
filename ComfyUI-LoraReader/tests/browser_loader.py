"""Run with Playwright against an isolated ComfyUI containing the no-image fixtures."""

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def exercise(page, port):
    page.goto(f"http://127.0.0.1:{port}")
    page.wait_for_function(
        "!!window.LiteGraph?.registered_node_types?.LoraReaderLoader && !!window.app?.graph"
    )
    page.get_by_role("button", name="Toggle properties panel").wait_for(
        state="attached"
    )
    page.keyboard.press("Escape")
    sample = Path(__file__).parents[1] / "fixtures/no_image_sample/words_only.json"
    workflow = json.loads(sample.read_text())
    widgets = workflow["nodes"][0]["widgets_values"]
    original = json.loads(widgets[0])
    first, _, replacement = original["rows"]
    initial = json.loads(widgets[0])
    original["rows"].pop()
    original["scene"] = "keep {a|b}"
    first.update(
        role="character",
        costume_words="old_outfit",
        costumes=[{"name": "old"}],
        extension={"keep": True},
    )
    widgets[0] = json.dumps(original)

    def load(graph):
        page.evaluate(
            """async w => {
          await app.loadGraphData(w)
          app.canvas.ds.scale=1
          window.loaderNode=app.graph._nodes.find(n=>n.type==='LoraReaderLoader')
        }""",
            graph,
        )
        expect(page.locator(".lr-row")).to_have_count(
            len(json.loads(graph["nodes"][0]["widgets_values"][0])["rows"])
        )

    def snapshot():
        return json.loads(page.evaluate("loaderNode.widgets[0].value"))

    def click(label):
        page.get_by_text(label, exact=True).click()

    def output():
        prompt = page.evaluate("async()=> (await app.graphToPrompt()).output")
        queued = page.request.post(
            f"http://127.0.0.1:{port}/api/prompt", data={"prompt": prompt}
        )
        assert queued.ok
        key = queued.json()["prompt_id"]
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            result = page.request.get(
                f"http://127.0.0.1:{port}/api/history/{key}"
            ).json()
            if key in result:
                history = result[key]
                break
            time.sleep(0.1)
        else:
            raise TimeoutError(key)
        return history["outputs"]["4"]["text"]

    load(workflow)
    # The host's Parameters view measures the same widget at sidebar width.
    page.mouse.click(380, 115)
    panel = page.get_by_role("button", name="Toggle properties panel")
    panel.click()
    parameters = page.get_by_text("Parameters", exact=True)
    expect(parameters).to_be_visible()
    parameters.click()
    expect(page.get_by_text("snapshot", exact=True)).to_be_visible()
    page.wait_for_timeout(600)  # Allow the sidebar resize animation to finish.
    panel.click()
    expect(parameters).not_to_be_visible()
    page.wait_for_timeout(400)
    for i in range(2):
        label = page.locator(".lr-name").nth(i)
        assert label.bounding_box()["width"] > 80
        assert label.locator("span").inner_text() in original["rows"][i]["name"]
        expect(label.locator("span")).to_be_visible()
    assert snapshot() == original
    expect(page.locator(".lr-name").last).to_be_disabled()
    toggle = page.locator(".lr-toggle").first
    toggle.click()
    page.locator(".lr-name").first.click()
    page.locator(".lr-dialog select").first.select_option(replacement["name"])
    click("应用到节点")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    row = snapshot()["rows"][0]
    assert row["sha256"] == replacement["sha256"] and not row["enabled"]
    assert row["row_id"] == first["row_id"] and row["extension"] == first["extension"]
    assert not row["trigger_words"] and row["role"] == first["role"]
    assert not row.get("costume_words") and not row.get("costumes")
    assert snapshot()["scene"] == original["scene"]
    load(page.evaluate("app.graph.serialize()"))
    # Hold the real file check until the host has serialized a quick submission.
    checks = []
    page.route("**/lorareader/v1/bind", lambda route: checks.append(route), times=1)
    with page.expect_request("**/lorareader/v1/bind"):
        toggle.click()
    expect(page.get_by_text("核对中", exact=False)).to_be_visible()
    with page.expect_request("**/api/prompt") as request:
        page.evaluate("async()=>await app.queuePrompt(0,1)")
    sent = request.value.post_data_json["prompt"]["1"]["inputs"]["snapshot"]
    assert not json.loads(sent)["rows"][0]["enabled"]
    checks[0].continue_()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_text("上次提交使用 Film Light", exact=True)).to_be_visible()
    assert output() == ["Film Light, keep {a|b}"]

    for width in (420, 560):
        page.evaluate("w=>loaderNode.setSize([w,loaderNode.size[1]])", width)
        for _ in range(2):
            page.locator(".lr-head button").click()
            for i, label in enumerate(("MODEL", "CLIP")):
                a = (
                    page.locator(".lr-head")
                    .get_by_text(label, exact=True)
                    .bounding_box()
                )
                b = page.locator(".lr-weight").nth(i).bounding_box()
                assert abs(a["x"] + a["width"] / 2 - b["x"] - b["width"] / 2) < 1
    click("▸ 提示词与其他端口")
    click("☑ 只取词（断开双路）")
    click("▾ 提示词与其他端口")
    warning = page.get_by_text("请接 MODEL 或 CLIP，或开启只取词", exact=True)
    expect(warning).to_be_visible()
    before = snapshot()
    page.evaluate("""()=>{
      const source=LiteGraph.createNode('CheckpointLoaderSimple')
      app.graph.add(source)
      source.connect(0,loaderNode,0)
    }""")
    expect(warning).to_have_count(0)
    assert snapshot() == before

    # DEA-1057: updating Watercolor must preserve manual words and split strengths.
    water = initial["rows"][2]
    digest = water["sha256"]
    water.update(
        sha256="a" * 64,
        trigger_words="琥珀水纹, ink glow",
        strength_model=0.38,
        strength_clip=0.72,
        reader_rel_path="old",
        extension={"future": True},
        role="style",
    )
    widgets[0] = json.dumps(initial)
    load(workflow)
    name = page.locator(".lr-name").last
    name.click()
    files = page.locator(".lr-dialog select").first
    weights = page.locator(".lr-dialog select").last
    words = page.locator(".lr-dialog textarea")
    expect(words).to_have_value(water["trigger_words"])
    expect(weights).to_have_value("keep")
    files.select_option(first["name"])
    expect(words).to_have_value("")
    expect(weights).to_have_value("new")
    files.select_option(water["name"])
    expect(words).to_have_value(water["trigger_words"])
    expect(weights).to_have_value("keep")
    page.once("dialog", lambda dialog: dialog.accept())
    click("应用到节点")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    load(page.evaluate("app.graph.serialize()"))
    assert snapshot()["rows"][2] == dict(water, sha256=digest, reader_rel_path=None)
    assert output() == ["Detail, Film Light, 琥珀水纹, ink glow"]
    # Textareas normalize line endings. An untouched Reader array must round-trip
    # even though a manual string would split and deduplicate the second "blue".
    multiline = snapshot()
    reader = multiline["rows"][2]
    reader.update(
        trigger_words=["琥珀水纹, amber", "ink glow\r\nblue"],
        trigger_source="reader",
        costume_words="blue",
        extra_triggers=["gold"],
    )
    widgets[0] = json.dumps(multiline)
    load(workflow)
    expected = output()
    assert expected[0].endswith("ink glow\r\nblue, blue, gold")

    def verify_reader():
        click("应用到节点")
        expect(page.locator(".lr-dialog")).to_have_count(0)
        load(page.evaluate("app.graph.serialize()"))
        assert snapshot()["rows"][2] == reader
        assert output() == expected

    def open_detail():
        page.locator('.lr-row [title="更多"]').last.click()
        click("触发词与用途")

    open_detail()
    verify_reader()
    open_detail()
    page.locator(".lr-dialog select").last.select_option("concept")
    reader["role"] = "concept"
    verify_reader()

    open_detail()
    baseline = words.input_value()
    words.fill("discard this edit")
    page.route(
        "**/lorareader/v1/bind", lambda route: route.fulfill(status=503), times=1
    )
    click("应用到节点")
    expect(page.locator(".lr-dialog .lr-warning").last).to_contain_text("文件核对失败")
    assert snapshot()["rows"][2] == reader
    words.fill(baseline)
    verify_reader()

    for switch_back in (False, True):
        stale = dict(
            multiline, rows=[*multiline["rows"][:2], dict(reader, sha256="c" * 64)]
        )
        widgets[0] = json.dumps(stale)
        load(workflow)
        name.click()
        expect(words).to_have_value(baseline)
        if switch_back:
            files.select_option(first["name"])
            expect(words).to_have_value("")
            files.select_option(reader["name"])
            expect(words).to_have_value(baseline)
        page.once("dialog", lambda dialog: dialog.accept())
        verify_reader()

    open_detail()
    words.fill("new manual words")
    click("应用到节点")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    assert snapshot()["rows"][2] == dict(
        reader, trigger_words="new manual words", trigger_source="manual"
    )

    water.update(sha256=digest, trigger_words=["one", "two"], trigger_source="reader")
    widgets[0] = json.dumps(initial)
    load(workflow)
    name.click()
    expect(words).to_have_value("one, two")
    words.fill("")
    weights.select_option("new")
    click("应用到节点")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    assert snapshot()["rows"][2] == dict(
        water,
        trigger_words="",
        trigger_source="manual",
        strength_model=0.8,
        strength_clip=0.8,
        linked=True,
    )

    # An explicit edit on an inactive row must survive reloading and enabling.
    water.update(enabled=False, sha256="a" * 64)
    widgets[0] = json.dumps(initial)
    load(workflow)
    name.click()
    expect(words).to_have_value("one, two")
    words.fill("edited")
    page.once("dialog", lambda dialog: dialog.accept())
    click("应用到节点")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    load(page.evaluate("app.graph.serialize()"))
    assert snapshot()["rows"][2] == dict(
        water,
        sha256=digest,
        reader_rel_path=None,
        trigger_words="edited",
        trigger_source="manual",
    )
    last_toggle = page.locator(".lr-toggle").last
    last_toggle.click()
    expect(last_toggle).to_have_attribute("aria-pressed", "true")
    assert output() == ["Detail, Film Light, edited"]

    # Two outdated bindings: repair one at a time, never adopt unsaved detail edits.
    initial["rows"][0]["sha256"] = "b" * 64
    water.update(enabled=True)
    widgets[0] = json.dumps(initial)
    load(workflow)
    pic = page.locator(".lr-pic")
    pic.last.click()
    words.fill("pending")
    page.once("dialog", lambda dialog: dialog.dismiss())
    click("复核文件")
    warning = page.locator(".lr-dialog .lr-warning").last
    expect(warning).to_have_text("已取消本次重绑，节点仍用原绑定")
    assert snapshot() == initial
    expect(words).to_have_value("pending")

    swapped = False
    changed_name = water["name"]

    def changed(route):
        nonlocal swapped
        if swapped and route.request.post_data_json["name"] == changed_name:
            swapped = False
            assert route.request.post_data_json["force"]
            route.fulfill(json={"sha256": "f" * 64})
        else:
            route.continue_()

    def swap_after_confirmation(dialog):
        nonlocal swapped
        swapped = True
        dialog.accept()

    page.route("**/lorareader/v1/bind", changed)
    page.once("dialog", swap_after_confirmation)
    click("复核文件")
    expect(warning).to_contain_text("确认后文件已变化")
    assert snapshot() == initial
    page.once("dialog", lambda dialog: dialog.accept())
    click("复核文件")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    assert snapshot()["rows"][2] == dict(water, sha256=digest, reader_rel_path=None)
    assert snapshot()["rows"][0] == initial["rows"][0]
    pic.first.click()
    page.once("dialog", lambda dialog: dialog.accept())
    click("复核文件")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    assert snapshot()["rows"][0]["sha256"] == first["sha256"]
    before = snapshot()
    pic.first.click()
    click("复核文件")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    assert snapshot() == before

    # Simulate a saved binding for older bytes at the same registered name.
    current_digest = first["sha256"]
    first.update(
        sha256=replacement["sha256"],
        strength_model=0.31,
        strength_clip=0.73,
        linked=False,
    )
    widgets[0] = json.dumps(original)
    load(workflow)
    click("配方 ▾")
    candidate = json.loads(json.dumps(original))
    candidate["rows"][0]["sha256"] = current_digest
    page.locator(".lr-dialog textarea").fill(json.dumps(candidate))
    page.once("dialog", lambda dialog: dialog.dismiss())
    click("应用到节点")
    expect(page.locator(".lr-dialog .lr-warning")).to_have_text(
        "已取消本次重绑，节点仍用原绑定"
    )
    assert snapshot() == original

    # A different digest on the post-confirmation read invalidates this choice.
    changed_name = first["name"]
    page.once("dialog", swap_after_confirmation)
    click("应用到节点")
    expect(page.locator(".lr-dialog .lr-warning")).to_contain_text("文件已变化")
    assert snapshot() == original
    page.once("dialog", lambda dialog: dialog.accept())
    click("应用到节点")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    load(page.evaluate("app.graph.serialize()"))
    assert snapshot()["rows"] == candidate["rows"]

    page.unroute("**/lorareader/v1/bind", changed)
    first.update(enabled=False, sha256=None)
    widgets[0] = json.dumps(original)
    load(workflow)
    messages = []

    def dismiss(dialog):
        messages.append(dialog.type)
        dialog.dismiss()

    page.on("dialog", dismiss)
    with page.expect_event("dialog"):
        toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    assert messages == ["confirm"]
    assert snapshot()["rows"][0]["sha256"] is None

    # A previous binding for another digest must not be silently rewritten.
    first["sha256"] = replacement["sha256"]
    widgets[0] = json.dumps(original)
    load(workflow)
    with page.expect_event("dialog"):
        toggle.click()
    assert messages == ["confirm", "alert"]
    assert snapshot() == original

    first.update(name="absent.safetensors", sha256=None)
    widgets[0] = json.dumps(original)
    load(workflow)
    click("配方 ▾")
    click("应用到节点")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    assert snapshot()["rows"][0] == first


def exercise_recipe_history(page, port):
    """A17: recipe application must not consume the preceding text edit."""
    page.goto(f"http://127.0.0.1:{port}")
    page.wait_for_function(
        "!!window.LiteGraph?.registered_node_types?.LoraReaderLoader && !!window.app?.graph"
    )
    page.get_by_role("button", name="Toggle properties panel").wait_for(
        state="attached"
    )
    page.keyboard.press("Escape")
    workflow = json.loads(
        (
            Path(__file__).parents[1] / "fixtures/no_image_sample/words_only.json"
        ).read_text()
    )
    widgets = workflow["nodes"][0]["widgets_values"]
    doc = json.loads(widgets[0])
    doc.update(scene="rainy alley", negative="", seed="481516")
    character, light, style = doc["rows"]
    character.update(role="character", locked=True)
    light.update(role="lighting", locked=False)

    def load():
        widgets[0] = json.dumps(doc)
        page.evaluate(
            "async w=>{await app.loadGraphData(w);app.canvas.ds.scale=1;app.canvas.ds.offset=[0,0]}",
            workflow,
        )
        expect(page.locator(".lr-row")).to_have_count(len(doc["rows"]))

    def click(label):
        page.get_by_role("button", name=label, exact=True).click()

    value = "app.graph.getNodeById(1).widgets[0].value"

    def snapshot():
        return json.loads(page.evaluate(value))

    def undo(expected):
        page.keyboard.press("Control+z")
        page.wait_for_function(
            "id=>JSON.parse(app.graph.getNodeById(1)?.widgets[0]?.value || '{}').snapshot_id===id",
            arg=expected["snapshot_id"],
        )
        assert snapshot() == expected

    load()
    click("局部 / Naiba")
    choices = page.locator(".lr-dialog input[type=checkbox]")
    choices.nth(2).check()
    page.get_by_placeholder("局部配方名称").fill("A17")
    click("另存选择")
    expect(page.get_by_text("追加 / 替换", exact=True)).to_be_visible()
    click("关闭")
    doc["rows"].pop()
    for key, label, text in [
        ("scene", "场景原文", "misty beach"),
        ("negative", "负向原文", "blur"),
    ]:
        for replace in (False, True):
            load()
            click("▸ 提示词与其他端口")
            page.get_by_placeholder(label, exact=True).fill(text)
            page.mouse.click(170, 570)
            before = snapshot()
            assert before[key] == text
            click("局部 / Naiba")
            click("追加 / 替换")
            if replace:
                choices.nth(1).check()
            click("预览差异")
            click("应用到节点")
            expect(page.locator(".lr-dialog")).to_have_count(0)
            after = snapshot()
            assert after[key] == text and after["rows"][0] == character
            assert len(after["rows"]) == (2 if replace else 3)
            assert after["rows"][-1]["name"] == style["name"]
            undo(before)
            undo(doc)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        exercise(
            browser.new_page(viewport={"width": 1440, "height": 900}), int(sys.argv[1])
        )
        exercise_recipe_history(
            browser.new_page(viewport={"width": 1440, "height": 900}), int(sys.argv[1])
        )
        browser.close()
