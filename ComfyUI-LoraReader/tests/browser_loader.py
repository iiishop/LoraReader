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
    original["rows"].pop()
    original["scene"] = "keep {a|b}"
    first.update(
        costume_words="old_outfit", costumes=[{"name": "old"}], extension={"keep": True}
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
        expect(page.locator(".lr-row")).to_have_count(2)

    def snapshot():
        return json.loads(page.evaluate("loaderNode.widgets[0].value"))

    def click(label):
        page.get_by_text(label, exact=True).click()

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
    prompt = page.evaluate("async()=> (await app.graphToPrompt()).output")
    queued = page.request.post(
        f"http://127.0.0.1:{port}/api/prompt", data={"prompt": prompt}
    )
    assert queued.ok
    key = queued.json()["prompt_id"]
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        result = page.request.get(f"http://127.0.0.1:{port}/api/history/{key}").json()
        if key in result:
            history = result[key]
            break
        time.sleep(0.1)
    else:
        raise TimeoutError(key)
    assert history["outputs"]["4"]["text"] == ["Film Light, keep {a|b}"]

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
    expect(page.locator(".lr-dialog .lr-warning")).to_have_text("已取消绑定")
    assert snapshot() == original

    # A different digest on the post-confirmation read invalidates this choice.
    def changed(route):
        if route.request.post_data_json["force"]:
            route.fulfill(json={"sha256": "f" * 64})
        else:
            route.continue_()

    page.route("**/lorareader/v1/bind", changed)
    page.once("dialog", lambda dialog: dialog.accept())
    click("应用到节点")
    expect(page.locator(".lr-dialog .lr-warning")).to_contain_text("文件已变化")
    assert snapshot() == original
    page.unroute("**/lorareader/v1/bind", changed)
    page.once("dialog", lambda dialog: dialog.accept())
    click("应用到节点")
    expect(page.locator(".lr-dialog")).to_have_count(0)
    load(page.evaluate("app.graph.serialize()"))
    assert snapshot()["rows"] == candidate["rows"]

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


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        exercise(
            browser.new_page(viewport={"width": 1440, "height": 900}), int(sys.argv[1])
        )
        browser.close()
