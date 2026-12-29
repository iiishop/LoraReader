"""Run with the isolated Comfy interpreter: replacement_words.py URL HOST BASE.

Requires the native Loader, gallery and samples.py. No inference.
"""

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def verify(page, loader):
    page.wait_for_function(
        "!!window.app?.graph && !!LiteGraph.registered_node_types.LoraReaderLoader"
    )
    page.keyboard.press("Escape")
    page.evaluate("""()=>{
        app.graph.clear()
        const node=LiteGraph.createNode("LoraReaderLoader")
        node.pos=[360,220]
        app.graph.add(node)
        app.canvas.centerOnNode(node)
        window.widget=()=>app.graph.getNodeById(node.id).widgets.find(w=>w.name==="snapshot")
        window.snapshot=()=>JSON.parse(widget().value)
    }""")
    dialog = page.locator('dialog[aria-label="添加 LoRA"]')

    def click(selector):
        dialog.locator(selector).first.click()

    page.locator(".lr-action").filter(has_text="添加 LoRA").first.click()
    click("article .add")
    click("#apply")
    dialog.wait_for(state="hidden")
    base = page.evaluate("snapshot()")
    for word, fields in [
        (
            "old_outfit",
            {"costume_words": "old_outfit", "costumes": [{"name": "old_list"}]},
        ),
        ("old_copy", {"copied_costume": {"prompt": "old_copy"}}),
    ]:
        page.evaluate(
            """([doc,fields])=>{
            Object.assign(doc.rows[0],fields,{trigger_words:["old_core"],extra_triggers:["old_extra"],extension:{keep:true}})
            doc.words_only=true
            doc.scene="handwritten"
            widget().value=JSON.stringify(doc)
            app.extensionManager.workflow.activeWorkflow.changeTracker.checkState()
        }""",
            [base, fields],
        )
        original = page.evaluate("snapshot()")
        for action in ("cancel", "apply"):
            page.locator(".lr-name").first.click()
            click("article:nth-child(2) .add")
            click("aside .edit")
            dialog.locator('[name="words"]').fill("new_core")
            click("form button")
            preview = dialog.locator(".diff").inner_text()
            for token in ("− old_core", "＋ new_core", "− " + word, "− old_extra"):
                assert token in preview, preview
            if "costumes" in fields:
                assert "old_list" in preview
            click("#" + action)
            dialog.wait_for(state="hidden")
            if action == "cancel":
                assert page.evaluate("snapshot()") == original
                continue
            result = page.evaluate("snapshot()")
            row = result["rows"][0]
            assert (
                row["name"].startswith("01")
                and row["row_id"] == original["rows"][0]["row_id"]
            )
            assert row["extension"] == {"keep": True}
            assert result["scene"] == "handwritten"
            assert not (
                {
                    "costume",
                    "costume_words",
                    "costumes",
                    "copied_costume",
                    "extra_triggers",
                }
                & row.keys()
            )
            triggers, positive, negative = loader.load(json.dumps(result))[5:8]
            assert (triggers, positive, negative) == (
                "new_core",
                "new_core, handwritten",
                "",
            )
            page.keyboard.press("Control+z")
            page.wait_for_function(
                "doc=>JSON.stringify(snapshot())===JSON.stringify(doc)", arg=original
            )
            print(word, positive, "cancel and one Undo passed")


def main(url, host, base):
    sys.path[:0] = [str(base / "custom_nodes" / "ComfyUI-LoraReader"), str(host)]
    sys.argv = ["check", "--cpu", "--base-directory", str(base)]
    import comfy.options

    comfy.options.enable_args_parsing()
    import folder_paths

    assert (
        Path(folder_paths.get_folder_paths("loras")[0]).resolve()
        == (base / "models/loras").resolve()
    )
    from loader import LoraReaderLoader

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(url, timeout=60000)
        page.set_default_timeout(10000)
        verify(page, LoraReaderLoader())
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
