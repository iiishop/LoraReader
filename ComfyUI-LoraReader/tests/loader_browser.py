"""Check one keyboard Undo on an isolated ComfyUI with Loader and samples.py."""

import sys

from playwright.sync_api import sync_playwright


def verify(page):
    page.wait_for_function("!!window.app?.graph")
    page.keyboard.press("Escape")
    page.evaluate("""()=>{
        app.graph.clear()
        const node=LiteGraph.createNode('LoraReaderLoader')
        node.pos=[360,220]
        app.graph.add(node)
        app.canvas.centerOnNode(node)
        window.rows=()=>JSON.parse(app.graph.getNodeById(node.id).widgets.find(w=>w.name==='snapshot').value).rows
    }""")
    dialog = page.locator('dialog[aria-label="添加 LoRA"]')

    def click(selector):
        dialog.locator(selector).first.click()

    page.locator(".lr-action").filter(has_text="添加 LoRA").first.click()
    click("article .add")
    click("article:nth-child(2) .add")
    click("#apply")
    dialog.wait_for(state="hidden")
    initial = page.evaluate("rows()")
    assert len(initial) == 2 and all(row["sha256"] for row in initial)
    for keep, notes in [(False, False), (False, True), (True, False), (True, True)]:
        page.locator(".lr-name").nth(1).click()
        click("#drawer")
        click('.member:nth-child(3) [aria-label="上移"]')
        click("#drawer")
        click("article:nth-child(3) .add")
        assert "第 1 行" in dialog.locator("header strong").inner_text()
        click("aside .edit")
        for key, value in (("m", "0.37"), ("c", "0.61"), ("words", "blue_sky")):
            dialog.locator(f'[name="{key}"]').fill(value)
        click("form button")
        check = dialog.locator(".diff input")
        assert not check.is_checked()
        check.set_checked(keep)
        click("article:nth-child(4) .picture")
        assert not check.is_checked()
        check.check()
        if keep:
            check.uncheck()
        click("article:nth-child(3) .picture")
        if notes:
            click("aside .edit")
            dialog.locator("[name=notes]").fill(str(keep))
            click("form button")
        assert check.is_checked() == keep
        assert ("→ 1 / 1" if keep else "→ 0.37 / 0.61") in dialog.locator(
            ".diff"
        ).inner_text()
        if "--record" in sys.argv:
            page.screenshot(path="native-replace.png")
        click("#apply")
        dialog.wait_for(state="hidden")
        changed = page.evaluate("rows()")
        row = changed[0]
        assert row["name"].startswith("02") and row["row_id"] == initial[1]["row_id"]
        assert row["trigger_words"] == ["blue_sky"]
        assert (row["strength_model"], row["strength_clip"], row["linked"]) == (
            (1, 1, True) if keep else (0.37, 0.61, False)
        )
        assert row["sha256"] != initial[1]["sha256"]
        page.keyboard.press("Control+z")
        page.wait_for_function(
            "expected=>JSON.stringify(rows())===JSON.stringify(expected)", arg=initial
        )
    print(
        "Native Loader replacement, hash, words, weights and one keyboard Undo passed"
    )


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(sys.argv[1], timeout=60000)
        page.set_default_timeout(8000)
        verify(page)
        browser.close()
