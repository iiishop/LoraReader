"""Run against an isolated ComfyUI with samples.py and the gallery extension.
A Note transports the draft for the contract test. Undo uses real host history.
"""

import json
import re
import sys
import time

from playwright.sync_api import expect, sync_playwright

SETUP = """()=>{
 app.graph.clear()
 const node=LiteGraph.createNode('Note')
 node.title='图库契约测试'
 node.pos=[450,280]
 node.size=[500,350]
 node.widgets[0].value=JSON.stringify({schema_version:1,scene:'手写保留',rows:[]})
 app.graph.add(node)
 window.testId=node.id
 window.snapshot=()=>JSON.parse(app.graph.getNodeById(testId).widgets[0].value)
 window.calls=0
 window.openDraft=(mode='add')=>{
  const node=app.graph.getNodeById(testId)
  const draft=snapshot()
  return !window.dispatchEvent(new CustomEvent('lorareader:open-library',{cancelable:true,detail:{
    node,draft,mode,rowId:mode==='replace'?draft.rows[0].row_id:null,
    apply:async value=>{
      calls++
      if(window.conflict)throw Error('节点已更改')
      app.graph.beforeChange()
      node.widgets[0].value=JSON.stringify(value)
      app.graph.afterChange()
      app.extensionManager.workflow.activeWorkflow.changeTracker.checkState()
    }
  }}))
 }
 app.extensionManager.workflow.activeWorkflow.changeTracker.checkState()
}"""


def run(browser, url, evidence=False):
    size = {"width": 1440, "height": 900}
    page = browser.new_page(
        viewport=size,
        **(
            {"record_video_dir": "videos", "record_video_size": size}
            if evidence
            else {}
        ),
    )
    page.set_default_timeout(6000)
    errors = []
    requests = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "request",
        lambda request: (
            requests.append(request.url)
            if "/lorareader/v1/gallery" in request.url
            else None
        ),
    )
    page.goto(url, timeout=60000)
    page.wait_for_function(
        "!!window.app?.extensionManager?.workflow?.activeWorkflow?.changeTracker",
        timeout=30000,
    )
    page.wait_for_timeout(1000)
    page.keyboard.press("Escape")
    page.evaluate(SETUP)
    page.evaluate(
        """()=>{window.heapSamples=[];setInterval(()=>heapSamples.push(performance.memory.usedJSHeapSize),25)}"""
    )
    dialog = page.locator('dialog[aria-label="添加 LoRA"]')
    find = dialog.locator

    def click(selector):
        find(selector).first.click()
        if evidence:
            page.wait_for_timeout(340)

    def shot(name):
        if evidence:
            page.screenshot(path=name + ".png")

    def show(mode="add"):
        requests.clear()
        page.evaluate("heapSamples.length=0")
        then = time.monotonic()
        assert page.evaluate("mode=>openDraft(mode)", mode)
        expect(find("article")).not_to_have_count(0)
        expect(find("article img[src]")).to_have_count(8)
        find("article img[src]").evaluate_all(
            "imgs=>Promise.all(imgs.map(i=>i.decode()))"
        )
        print(
            "open ms",
            round((time.monotonic() - then) * 1000),
            "requests",
            len(requests),
            "peak JS heap MiB",
            page.evaluate("Math.round(Math.max(...heapSamples)/1048576)"),
            "DOM cards",
            find("article").count(),
            flush=True,
        )
        assert find("article").count() < 24 and len(requests) < 16

    show()
    click("article:nth-child(2) .picture")
    expect(find("#apply")).to_be_disabled()
    click("article .add")
    click("article .check")
    expect(find(".located")).to_have_count(1)
    click("#cancel")
    assert not page.evaluate("calls")
    show()
    click("article .add")
    click("article:nth-child(2) .add")
    shot("gallery")
    click("#drawer")
    click('.member [aria-label="下移"]')
    shot("drawer")
    click("#apply")
    expect(dialog).to_have_count(0)
    initial = page.evaluate("snapshot()")
    assert initial["rows"][0]["name"].startswith("01") and page.evaluate("calls") == 1
    show("replace")
    click("article:nth-child(3) .picture")
    expect(find("#apply")).to_be_disabled()
    click("aside .action")
    shot("replacement")
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    assert page.evaluate("snapshot()") == initial
    show("replace")
    click("article:nth-child(3) .add")
    page.evaluate("window.conflict=true")
    click("#apply")
    expect(find("output")).to_have_text("节点已更改")
    page.evaluate("window.conflict=false")
    click("#apply")
    expect(dialog).to_have_count(0)
    changed = page.evaluate("snapshot()")
    assert (
        changed["rows"][0]["name"].startswith("02")
        and changed["scene"] == initial["scene"]
    )
    assert changed["rows"][0]["row_id"] == initial["rows"][0]["row_id"]
    page.evaluate("app.extensionManager.workflow.activeWorkflow.changeTracker.undo()")
    page.wait_for_function('()=>snapshot().rows[0]?.name.startsWith("01")')
    assert page.evaluate("snapshot()") == initial
    print("one host undo OK", flush=True)
    show()
    find("#viewport").evaluate("el=>el.scrollTop=6000")
    page.wait_for_timeout(200)
    y = find("#viewport").evaluate("el=>el.scrollTop")
    click("#drawer")
    click("#drawer")
    assert find("#viewport").evaluate("el=>el.scrollTop") == y
    click("#view")
    find("input[type=search]").fill("IL 光影 中文 + #%")
    expect(find("article").first).to_be_visible()
    assert all(
        "光影" in n
        for n in find("article").evaluate_all("els=>els.map(el=>el.dataset.name)")
    )
    assert sum(u.endswith("/models") for u in requests) == 1
    find("input[type=search]").fill("16 画风")
    click("article .add")
    expect(find("#apply")).to_be_enabled()
    click("#cancel")
    assert page.evaluate("snapshot()") == initial
    show()
    click(".star")
    click("nav button:nth-child(2)")
    expect(find("article")).to_have_count(1)
    click("nav button:nth-child(1)")
    click('[title="展开或收起 IL"]')
    click('[title="IL/光影"]')
    assert all(
        "IL/光影/" in n
        for n in find("article").evaluate_all("els=>els.map(el=>el.dataset.name)")
    )
    click("#recursive")
    expect(find("article")).to_have_count(0)
    click("#recursive")
    click(".edit")
    find('[name="base"]').fill("TestBase")
    find('[name="words"]').fill("ocean")
    find('[name="dim"]').fill("32")
    click("form button")
    click("#filters")
    find('#criteria select[aria-label="Dim"]').select_option("32")
    find("input[type=search]").fill("光影 ocean")
    expect(find("article")).to_have_count(1)
    click("#cancel")
    assert page.evaluate("snapshot()") == initial
    show()
    image = find("article .picture img").first
    old = image.get_attribute("src")
    find("article .picture").first.hover()
    expect(image).not_to_have_attribute("src", old)
    expect(image).to_have_attribute("src", re.compile("^blob:"))
    click("#drawer")
    find(".member input").first.check()
    click(".edit")
    expect(find(".member")).to_have_count(1)
    click("#cancel")
    assert page.evaluate("snapshot()") == initial
    if evidence:
        with open("host-note.json", "w", encoding="utf-8") as stream:
            json.dump(
                page.evaluate("app.graph.serialize()"), stream, ensure_ascii=False
            )
    assert not errors, errors
    page.context.close()


if __name__ == "__main__":
    with sync_playwright() as p:
        run(
            p.chromium.launch(args=["--enable-precise-memory-info"]),
            sys.argv[1],
            "--record" in sys.argv,
        )
