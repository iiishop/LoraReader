"""Replay the D1 drawer paths in Chromium with a synthetic no-image catalog."""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

WEB = Path(__file__).parents[1] / "web"
NAMES = ["01 水彩", "02 夏日", "03 细节", "04 胶片"]


def run(page, capture=False):
    def route(request):
        path = request.request.url.split("gallery.test/")[1]
        if not path:
            request.fulfill(
                content_type="text/html",
                body='<script type="module" src="/web/gallery.js"></script>',
            )
        elif path == "scripts/api.js":
            request.fulfill(
                content_type="text/javascript",
                body="export const api={fetchApi:window.fetch.bind(window)}",
            )
        elif path == "lorareader/v1/gallery/models":
            request.fulfill(
                json=[
                    {"name": name + ".safetensors", "key": str(i), "images": 0}
                    for i, name in enumerate(NAMES)
                ]
            )
        else:
            assert path in (
                "web/gallery.js",
                "web/lib/gallery-state.mjs",
                "web/gallery.css",
            )
            request.fulfill(path=WEB.parent / path)

    page.route("**/*", route)
    page.goto("https://gallery.test/")
    page.set_default_timeout(3000)
    page.evaluate(
        """names=>{
        window.start=mode=>{
            const rows=names.slice(0,2).map((name,i)=>({name:name+'.safetensors',row_id:'r'+i, trigger_source:'manual', trigger_mode:'both', trigger_words:[],enabled:true,strength_model:1,strength_clip:1}))
            window.dispatchEvent(new CustomEvent('lorareader:open-library',{cancelable:true,detail:{
                mode,rowId:mode==='replace'?'r1':null,draft:{rows},apply:d=>window.saved=d
            }}))
        }
    }""",
        NAMES,
    )
    find = page.locator
    click = page.click

    def shot(name):
        if capture:
            page.screenshot(path=name + ".png")

    page.evaluate("start('replace')")
    click("#drawer")
    click('.member:nth-child(3) [aria-label="上移"]')
    click("#drawer")
    click("article:nth-child(3) .add")
    shot("replace")
    title = find("header strong").inner_text()
    result = find("output").inner_text()
    click("#drawer")
    click('.member:nth-child(2) [aria-label="下移"]')
    moved = find("output").inner_text()
    click("#apply")
    assert page.evaluate(
        "saved.rows[1].row_id==='r1' && saved.rows[1].name.startsWith('03')"
    )
    page.evaluate("start('replace')")
    click("#drawer")
    click(".member:nth-child(3) input")
    click(".edit")
    click("#drawer")
    shot("removed")
    removed = (
        find("header strong").inner_text(),
        find(".diff").count(),
        find("output").inner_text(),
    )
    click("#cancel")
    page.evaluate("start('add')")
    find("input[type=search]").fill("safetensors")
    click("article:nth-child(4) .picture")
    click("#drawer")
    click(".member:nth-child(3) input")
    click(".member:nth-child(2) .grow")
    shot("focus")
    focused = find("article.focused").get_attribute("data-name")
    assert find("aside strong").inner_text() == NAMES[0]
    assert find("input[type=search]").input_value() == "safetensors"
    click("#drawer")
    assert find(".member:nth-child(3) input").is_checked()
    print(title, result, moved, removed, focused)
    assert "第 1 行" in title and NAMES[1] in title and "第 1 行" in result
    assert "第 2 行" in moved
    assert "移除" in removed[0] and removed[1] == 0 and "取消" in removed[2]
    assert focused == NAMES[0] + ".safetensors"
    click("#cancel")

    page.evaluate("start('replace')")
    assert find(".diff input").is_disabled()
    click("article:nth-child(1) .picture")
    assert find(".diff input").is_disabled()
    click("#cancel")
    for select_first, keep in [(True, False), (False, False), (True, True)]:
        page.evaluate("start('replace')")
        click("article:nth-child(3) " + (".add" if select_first else ".picture"))
        if keep:
            click(".diff input")
        click("aside .edit")
        find("[name=m]").fill("0.37")
        find("[name=c]").fill("0.61")
        find("[name=words]").fill("blue_sky")
        click("form button")
        if not select_first:
            assert find("#apply").is_disabled()
            click("aside .action")
        preview = find(".diff").inner_text()
        assert "blue_sky" in preview
        if select_first and not keep:
            shot("weights")
        click("#apply")
        row = page.evaluate("saved.rows[1]")
        assert row["trigger_words"] == ["blue_sky"]
        assert (row["strength_model"], row["strength_clip"]) == (
            (1, 1) if keep else (0.37, 0.61)
        )
        assert f"{row['strength_model']} / {row['strength_clip']}" in preview
        if not keep:
            assert row["linked"] is False

    for keep in (False, True):
        for notes in (False, True):
            page.evaluate("start('replace')")
            click("article:nth-child(3) .add")
            check = find(".diff input")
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
                find("[name=notes]").fill(str(keep))
                click("form button")
            assert check.is_checked() == keep
            assert ("→ 1 / 1" if keep else "→ 0.37 / 0.61") in find(
                ".diff"
            ).inner_text()
            if capture:
                shot("keep" if keep else "suggested")
            click("#apply")
            row = page.evaluate("saved.rows[1]")
            assert row["row_id"] == "r1" and row["name"].startswith("03")
            assert (row["strength_model"], row["strength_clip"]) == (
                (1, 1) if keep else (0.37, 0.61)
            )


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        run(
            browser.new_page(viewport={"width": 1440, "height": 900}),
            "--record" in sys.argv,
        )
        browser.close()
