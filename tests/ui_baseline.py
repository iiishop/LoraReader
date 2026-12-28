"""Build the client first. Use separate output directories for before and after.

PYTHONPATH=. uv run --with playwright==1.66.1 python tests/ui_baseline.py \
    --label before --scope all --record-video --out-dir ../before
"""

import argparse
import json
import logging
import math
import os
import platform
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from costumes_browser import serve
from gallery_browser import button, choose, fixture, settle
from motion_baseline import library
from playwright.sync_api import expect, sync_playwright

DESKTOP = {"width": 1440, "height": 900}
SOURCE = '.card[title="A/Mist Temple.safetensors"]'
CENTER = ".fan-card[aria-current=true]"
THUMBS = ".model-detail .thumbnails button[title]"


def seed(root):
    fixture(root, "Cloud", 15)
    rows = []
    for i, name in enumerate(["晨雾", "月白", "暖砂", "银杏", "海风", "霜色", "夜幕"]):
        file = f"Mist Temple_{i + 1}.png"
        if 0 < i < 6:
            sample = ["", "Night Street", "A/Iris", "Frost", "A/Echo", "Foundry"][i]
            (root / "A" / file).write_bytes((root / f"{sample}.png").read_bytes())
        rows.append(
            {
                "name": name,
                "prompt": f"cape, silk {i}" if i < 6 else "",
                "previews": ["Mist Temple.png", file if i < 6 else "gone.png"],
                "main_preview_index": 1,
            }
        )
    (root / "A/Mist Temple.json").write_text(
        json.dumps({"activation text": "Cloud, cape", "costumes": rows})
    )
    for i, sample in enumerate(
        ["A/Autumn", "Frost", "A/Iris", "River", "A/Cove", "Lotus"]
    ):
        for suffix in (".safetensors", ".png"):
            (root / f"Study {i}{suffix}").write_bytes(
                (root / (sample + suffix)).read_bytes()
            )
    for path in root.rglob("*.safetensors"):
        os.utime(path, (1700000000, 1700000000))
    os.utime(root / "A/Mist Temple.safetensors", (1699999999, 1699999999))


def shot(page, out, name, panel, images=None, *, count=None, mask=None):
    """Wait for real content and the end of entry motion without disabling it."""
    settle(page)
    target = page.locator(panel)
    expect(target).to_be_visible()
    if images:
        pictures = page.locator(images)
        if count is not None:
            expect(pictures).to_have_count(count)
        expect(pictures.first).to_be_visible()
        page.wait_for_function(
            "s=>[...document.querySelectorAll(s)].every(i=>i.complete && i.naturalWidth)",
            arg=images,
        )
        pictures.evaluate_all("imgs=>Promise.all(imgs.map(i=>i.decode()))")
    # GSAP writes inline styles outside the Web Animations API. These entry
    # tweens clear both properties on completion. Do not flatten model tilt.
    if panel in {".fan-sheet", ".info", ".recipe-drawer"}:
        expect(target).to_have_css("opacity", "1")
        expect(target).to_have_css("transform", "none")
    # Sample the panel, its layout and image ancestors over consecutive frames.
    # Include opacity/transform because a fade can leave geometry unchanged.
    page.evaluate(
        """async ([panel, images])=>{
      const start=performance.now()
      let last, since, frames=0
      while(performance.now()-start<5000){
        const now=await new Promise(requestAnimationFrame)
        const root=document.querySelector(panel)
        const nodes=new Set([root,...root.querySelectorAll('*')])
        if(images) for(const img of document.querySelectorAll(images)){
          for(let e=img;e && e!==root;e=e.parentElement) nodes.add(e)
        }
        const state=JSON.stringify([...nodes].map(el=>{
          const r=el.getBoundingClientRect(), s=getComputedStyle(el)
          return [r.x,r.y,r.width,r.height,s.transform,s.opacity,s.visibility,
                  el.currentSrc,el.naturalWidth]
        }))
        if(state!==last){
          last=state
          since=now
          frames=0
        }else if(++frames>=4 && now-since>=150) return
      }
      throw Error('Unstable screenshot target: '+panel)
    }""",
        [panel, images],
    )
    expect(target).to_be_in_viewport()
    if count is not None:
        expect(pictures).to_have_count(count)
        for image in pictures.all():
            expect(image).to_be_visible()
            expect(image).to_be_in_viewport(ratio=0.99)
            expect(image).to_have_js_property("complete", True)
            expect(image).not_to_have_js_property("naturalWidth", 0)
    page.screenshot(path=out / f"{name}.png", mask=mask, mask_color="#343944")


def measure(page, selector, read):
    # Let Chromium intersect the viewport and all ancestor clips, including
    # nested horizontal strips. Edge contact alone can be isIntersecting.
    return page.locator(selector).evaluate_all(
        """async nodes=>{
          const clips=new Map()
          if(nodes.length) await new Promise(done=>{
            const observer=new IntersectionObserver(entries=>{
              for(const e of entries) clips.set(e.target,e.intersectionRect)
              if(clips.size===nodes.length){
                observer.disconnect()
                done()
              }
            })
            nodes.forEach(el=>observer.observe(el))
          })
          function visible(el){
            const r=clips.get(el)
            return r?.width>0 && r.height>0 && getComputedStyle(el).visibility==='visible'
          }
          """
        + read
        + "}"
    )


def gallery(page):
    # A partial card counts, but a counter below the scroll clip does not.
    cards = measure(
        page,
        ".scroll .card, .scroll .card *",
        r"""
      return nodes.filter(e=>e.matches('.card') && visible(e)).map(card=>{
        const walker=document.createTreeWalker(card,NodeFilter.SHOW_TEXT), texts=[]
        while(walker.nextNode()){
          const n=walker.currentNode, t=n.textContent.trim(), range=new Range()
          range.selectNodeContents(n)
          const parent=n.parentElement
          if(!t || !visible(parent)) continue
          const clip=clips.get(parent)
          if([...range.getClientRects()].some(r=>
            Math.min(r.right,clip.right)>Math.max(r.left,clip.left) &&
            Math.min(r.bottom,clip.bottom)>Math.max(r.top,clip.top))) texts.push(t)
        }
        return {model:card.title,texts,text_nodes:texts.length,
          badges:[...card.querySelectorAll('.badge')].filter(visible).length,
          counters:texts.filter(t=>/\d+\s*\/\s*\d+$/.test(t))}
      })
    """,
    )
    counts = [text for card in cards for text in card["counters"]]
    return {
        "visible_cards": len(cards),
        "cards": cards,
        "counter_nodes": len(counts),
        **{k: counts.count(k) for k in ("1 / 1", "0 / 0")},
    }


def position(page):
    return page.evaluate(
        """sel=>({
      scroll:document.querySelector('.scroll').scrollTop,
      preview:document.querySelector(sel+'[aria-pressed=true]')?.title,
      preview_index:[...document.querySelectorAll(sel)].findIndex(e=>e.ariaPressed==='true')+1,
      center:document.querySelector('.fan-card[aria-current=true] strong')?.textContent,
      focus:document.activeElement.getAttribute('aria-label')||document.activeElement.title||document.activeElement.tagName
    })""",
        THUMBS,
    )


def drag(page, card, dx):
    card.hover()
    box = card.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.down()
    page.mouse.move(x + dx, y, steps=10)
    page.wait_for_timeout(300)
    return x, y


def narrow(page, card, out):
    page.emulate_media(reduced_motion="reduce")
    card.press("End")
    expect(card.locator("strong")).to_have_text("夜幕")
    page.evaluate("document.documentElement.style.fontSize='200%'")
    results = {}
    for height in (600, 844):
        page.set_viewport_size({"width": 390, "height": height})
        settle(page)
        card.evaluate("el=>el.scrollIntoView({block:'center'})")
        x, y = drag(page, card, 80)
        # This evidence deliberately captures the live gesture before release.
        settle(page)
        name = "path1-narrow-200" if height == 600 else "path1-tall-200"
        page.screenshot(path=out / f"{name}.png")
        results[height] = card.evaluate("""card=>{
          const box=e=>e.getBoundingClientRect()
          const text=e=>{
            const r=new Range()
            r.selectNodeContents(e)
            return e.textContent.trim()?box(r):box(e)
          }
          const hint=document.querySelector('.fan-hint'), nav=box(document.querySelector('.fan-nav'))
          const h=hint && getComputedStyle(hint).opacity!=='0'?box(hint):null
          const missing=card.querySelector('svg')||card.querySelector('span'), name=card.querySelector('strong')
          const overlap=(a,b)=>Math.max(0,Math.min(a.right,b.right)-Math.max(a.left,b.left))*
            Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top))
          return {root_px:getComputedStyle(document.documentElement).fontSize,
            hint:h,nav,hint_nav_overlap_px2:h?overlap(h,nav):null,
            missing:text(missing),name:text(name),missing_name_gap_px:text(name).top-text(missing).bottom,
            element_gap_px:box(name).top-box(missing).bottom}
        }""")
        page.mouse.move(x, y, steps=5)
        page.mouse.up()
    page.evaluate("document.documentElement.style.fontSize=''")
    page.set_viewport_size(DESKTOP)
    settle(page)
    results["restored"] = position(page)
    results["reduced"] = page.evaluate(
        "matchMedia('(prefers-reduced-motion: reduce)').matches"
    )
    return results


def edit(page):
    field = page.get_by_label("备注", exact=True)
    button(page, "编辑").click()
    initial = field.input_value()
    field.fill("discard")
    button(page, "取消修改").click()
    button(page, "编辑").click()
    expect(field).to_have_value(initial)
    field.fill("saved note")
    button(page, "保存").click()
    expect(field).to_have_count(0)
    page.reload()
    locate_last(page)
    page.locator(SOURCE).click()
    button(page, "编辑").click()
    expect(field).to_have_value("saved note")
    return {"cancelled_to": initial, "reopened": field.input_value()}


def locate_last(page):
    page.locator(".card").first.wait_for()
    page.locator(".scroll").evaluate("el=>el.scrollTop=el.scrollHeight")
    expect(page.locator(SOURCE)).to_be_in_viewport()
    settle(page)


def path1(page, out):
    # The target has the oldest mtime so it may not be mounted yet.
    source = page.locator(SOURCE)
    card = page.locator(CENTER)
    expect(page.locator(".cover", has_text="加载中")).to_have_count(0)
    shot(page, out, "path1-gallery", ".scroll", ".cover img")
    result = {"gallery": gallery(page)}
    assert result["gallery"]["visible_cards"]
    actions = []
    locate_last(page)
    actions.append("scroll to Mist Temple")
    result["start"] = position(page)
    source.click()
    actions.append("open Mist Temple")
    expect(card).to_be_visible()
    shot(page, out, "path1-model", ".model-detail", ".hero img")
    result["model"] = measure(
        page,
        ".model-detail :is(h1,h2,h3,strong,button,pre,small,code,.badge)",
        """
        const active=nodes.filter(e=>!e.closest('[inert]'))
        return {dialogs:document.querySelectorAll('dialog[open]').length,
          thumbnail_widths_px:active.filter(e=>e.matches('.thumbnails button[title]'))
            .map(e=>clips.get(e).width),
          visible:active.filter(visible)
            .map(e=>e.title||e.innerText||e.getAttribute('aria-label')).filter(Boolean)}
        """,
    )
    # Cross-check both partial and fully clipped items without fixing the
    # thumbnail count to one version of the layout.
    for thumb in page.locator(THUMBS).all():
        if thumb.get_attribute("title") in result["model"]["visible"]:
            expect(thumb).to_be_in_viewport(ratio=1e-6)
        else:
            expect(thumb).not_to_be_in_viewport(ratio=1e-6)
    page.locator(THUMBS).nth(1).click()
    actions.append("preview 2")
    card.hover()
    page.mouse.wheel(0, 120)
    actions.append("wheel to 月白")
    expect(card.locator("strong")).to_have_text("月白")
    settle(page)
    result["selected"] = position(page)
    copies = {}
    # Observe calls without replacing clipboard storage. Equal values alone
    # cannot distinguish a cancelled gesture from a duplicate write.
    page.evaluate("""()=>{
      const write=navigator.clipboard.writeText.bind(navigator.clipboard)
      window.copyCount=0
      navigator.clipboard.writeText=t=>{window.copyCount++;return write(t)}
    }""")

    def read(action):
        page.wait_for_timeout(400)
        copies[action] = page.evaluate(
            "async()=>({text:await navigator.clipboard.readText(),writes:window.copyCount})"
        )
        actions.append(action)

    for action, dx in [("left", -85), ("right", 85), ("pull back", -85)]:
        x, y = drag(page, card, dx)
        if action == "pull back":
            page.mouse.move(x, y, steps=8)
        page.mouse.up()
        read(action)
    card.click()
    actions.append("open 月白")
    dialog = page.locator("dialog[open]").last
    full = (
        dialog.locator("button.copy")
        .filter(has_text=re.compile("复制完整词|复制本体＋服装"))
        .last
    )
    expect(full).to_be_visible()
    if dialog.locator(".fan-sheet").count():
        expect(dialog.locator("h2")).to_have_text("月白")
        shot(
            page, out, "path1-costume", ".fan-sheet", ".fan-sheet .outfit img", count=1
        )
    else:
        shot(page, out, "path1-costume", ".model-detail", ".hero img", count=1)
    result["costume_dialogs"] = page.locator("dialog[open]").count()
    full.click()
    read("explicit")
    word = dialog.locator("button.copy").filter(has_text="复制服装词").last
    # Follow the real tab order even if a future layout swaps the actions.
    direction = word.evaluate("e=>e.compareDocumentPosition(document.activeElement)&4")
    key = "Shift+Tab" if direction else "Tab"
    for _ in range(12):
        if word.evaluate("e=>document.activeElement===e"):
            break
        page.keyboard.press(key)
        actions.append(key)
    expect(word).to_be_focused()
    page.keyboard.press("Enter")
    read("keyboard Enter")
    page.keyboard.press("Escape")
    actions.append("back to model")
    settle(page)
    result["model_return"] = position(page)
    page.keyboard.press("Escape")
    actions.append("back to gallery")
    expect(page.locator(".model-detail")).to_have_count(0)
    settle(page)
    result.update(
        gallery_return=position(page),
        actions=actions,
        steps=len(actions),
        clipboard=copies,
    )
    return result


def states(page, empty):
    result = {}
    expect(page.locator(".setup h1")).to_have_text("选择 LoRA 文件夹")
    page.get_by_label("本机路径").fill(str(empty))
    page.locator(".setup .primary").click()
    expect(page.locator(".title b")).to_have_text("0")
    for title, endpoint, loading, ready in [
        ("组合配方", "lora-combinations", "正在读取配方", ".desk .empty"),
        ("库体检", "health", "正在读取体检", ".report"),
        ("设置", "scan-all-loras?force=1", "正在扫描", ".title b"),
    ]:
        # Hold only the first request. The retry must reach the real server.
        held = []
        page.route("**/" + endpoint, held.append, times=1)
        button(page, title).click()
        if title == "设置":
            button(page, "强制重扫").click()
        expect(page.get_by_text(loading, exact=False).first).to_be_visible()
        page.wait_for_timeout(100)
        held[0].fulfill(status=503, json={"error": "Synthetic failure"})
        alert = page.locator("[role=alert]")
        expect(alert).to_be_visible()
        result[title] = {
            "busy": loading,
            "injected": 503,
            "failure": alert.inner_text(),
        }
        button(page, "重试").click()
        expect(alert).to_have_count(0)
        expect(page.locator(ready)).to_be_visible()
        if title == "库体检":
            expect(page.get_by_text("未找到模型")).to_be_visible()
        result[title]["recovered_empty"] = page.locator(ready).inner_text()[:100]
    return result


def boxes(page):
    # Match by asset and action, never by the DOM slot reused by the grid.
    return measure(
        page,
        "body:not(:has(dialog[open])) :is(.card,.quick .copy), .model-detail button[title]",
        """
      const samples={}
      for(const el of nodes.filter(visible)){
        let key
        if(el.matches('.card')) key='card|'+el.title
        else if(el.matches('.quick .copy'))
          key='corner|'+el.closest('article').querySelector('.card').title
        else if(el.closest('.thumbnails')) key='thumb|'+el.title
        else if(['下一张','上一张','关闭详情','删除预览'].includes(el.title))
          key='detail|'+el.title
        if(key){
          const r=el.getBoundingClientRect()
          samples[key]=[r.x,r.y]
        }
      }
      return samples
    """,
    )


def shifts(samples):
    maxima = {}
    first = samples[0]
    peak = None
    for frame in samples[1:]:
        for key in first.keys() & frame.keys():
            kind = key.split("|")[0]
            distance = math.dist(first[key], frame[key])
            if distance > max(maxima.values(), default=0):
                peak = {"target": key, "from": first[key], "to": frame[key]}
            maxima[kind] = max(maxima.get(kind, 0), distance)
    assert maxima, "No matching buttons"
    return {
        "max_button_shift_px": max(maxima.values()),
        "by_target": maxima,
        "peak": peak,
        "frames": len(samples),
        "start_targets": len(first),
    }


class PreviewDelay:
    """Queue a batch without blocking Playwright or serializing network requests."""

    def __init__(self, page):
        self.pending = []
        self.holding = True
        page.route("**/preview?*", self.intercept)

    def intercept(self, route):
        if self.holding:
            self.pending.append(route)
        else:
            route.continue_()

    def release(self, missing=False):
        self.holding = False
        pending, self.pending = self.pending, []
        assert pending, "No preview requests intercepted"
        for i, route in enumerate(pending):
            if missing and i == 0:
                route.fulfill(status=404, body="")
            else:
                route.continue_()
        return len(pending)


def stability(page, root, delay):
    choose(page, root)
    expect(page.locator(".title b")).to_have_text("1200", timeout=15000)
    scroll = page.locator(".scroll")
    batches = {}
    initial = None
    for name, fraction in [("load", 0), ("middle", 0.5), ("end", 1), ("return", 0)]:
        delay.holding = True
        scroll.evaluate("(el,f)=>el.scrollTop=el.scrollHeight*f", fraction)
        page.wait_for_timeout(200)
        page.locator(".card:visible").evaluate_all("""cards=>{
          cards.find(c=>c.getBoundingClientRect().top>=200)?.focus({preventScroll:true})
        }""")
        page.wait_for_timeout(160)
        frames = [boxes(page)]
        if initial is None:
            initial = frames[0]
        page.wait_for_timeout(400)
        frames.append(boxes(page))
        delayed = delay.release(missing=True)
        for _ in range(8):
            page.wait_for_timeout(30)
            frames.append(boxes(page))
        settle(page)
        frames.append(boxes(page))
        batches[name] = {
            **shifts(frames),
            "delayed": delayed,
            "injected_404": 1,
            "scroll": scroll.evaluate("e=>e.scrollTop"),
            "mounted": page.locator(".card").count(),
        }
    batches["round_trip"] = shifts([initial, frames[-1]])
    return batches


def explore(page, out, delay):
    folder = page.locator('.folder[title="A"]')
    geometry = folder.evaluate("""el=>{
      const row=el.closest('.row').getBoundingClientRect(), hits=[]
      for(let x=Math.ceil(row.left);x<row.right;x++)
        if(el.contains(document.elementFromPoint(x,row.top+row.height/2))) hits.push(x)
      return {row,button:el.getBoundingClientRect(),hit_width_px:hits.length}
    }""")
    folder.click()
    page.get_by_role("searchbox").fill("Mist")
    page.keyboard.press("Enter")
    button(page, "基模型").click()
    page.locator(".menu").get_by_text("Flux", exact=True).click()
    expect(page.locator(".card")).to_have_count(1)
    shot(page, out, "path2-sidebar-toolbar", ".menu", ".card .cover img", count=1)
    page.keyboard.press("Escape")
    delay.holding = True
    page.locator(SOURCE).click()
    expect(page.locator(THUMBS)).to_have_count(2)
    page.wait_for_timeout(350)
    frames = [boxes(page)]
    for i in [1, 0, 1, 0]:
        page.locator(THUMBS).nth(i).click()
        frames.append(boxes(page))
    page.wait_for_timeout(400)
    frames.append(boxes(page))
    delayed = delay.release()
    settle(page)
    frames.append(boxes(page))
    page.locator(".hero").click()
    button(page, "生成参数").click()
    expect(page.locator(".info")).to_contain_text("dawn")
    shot(page, out, "path2-inspector", ".info", ".canvas img", count=1)
    page.keyboard.press("Escape")
    expect(page.locator(".stage")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator(".model-detail")).to_have_count(0)
    button(page, "组合配方").click()
    page.locator(".recipe-card").click()
    expect(page.get_by_label("配方名称")).to_be_visible()
    expect(button(page, "对比 A / B")).to_be_visible()
    expect(button(page, "对比 A / B")).to_be_in_viewport(ratio=0.99)
    shot(page, out, "path3-recipes", ".recipe-drawer", ".effects-grid img", count=3)
    page.get_by_title("关闭配方").click()
    button(page, "库体检").click()
    expect(page.locator(".report")).to_be_visible()
    shot(page, out, "path4-diagnostics", ".report")
    button(page, "设置").click()
    expect(page.locator(".setup")).to_be_visible()
    shot(
        page,
        out,
        "path4-settings",
        ".setup",
        mask=[page.locator(".setup code,.setup input")],
    )
    return {
        "folder": geometry,
        "switch": {
            **shifts(frames),
            "delayed": delayed,
            "load_only": shifts(frames[-2:]),
        },
    }


def extended(new_page, tmp, out):
    empty = tmp / "empty"
    empty.mkdir()
    root = tmp / "large"
    library(root)
    with serve(tmp / "extended") as url:
        page = new_page(url)
        result = {"states": states(page, empty), "assets": 1200, "delay_floor_ms": 400}
        button(page, "设置").click()
        delay = PreviewDelay(page)
        result["grid"] = stability(page, root, delay)
        result.update(explore(page, out, delay))
        result["max_button_shift_px"] = max(
            b["max_button_shift_px"]
            for b in [*result["grid"].values(), result["switch"]]
        )
        page.close()
        return result


def collect(browser, tmp, args):
    out = args.out_dir
    root = tmp / "gallery"
    seed(root)
    errors = []

    def new_page(url, video=False):
        page = browser.new_page(
            viewport=DESKTOP,
            permissions=["clipboard-read", "clipboard-write"],
            record_video_dir=tmp if video else None,
            record_video_size=DESKTOP if video else None,
        )
        page.set_default_timeout(6000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        return page

    with serve(tmp / "state") as url:
        setup = new_page(url)
        choose(setup, root)
        setup.close()
        page = new_page(url, args.record_video)
        page.locator(".card").first.wait_for()
        metrics = path1(page, out)
        page.close()
        if args.record_video:
            subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    page.video.path(),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    out / f"path1-{args.label}.mp4",
                ],
                check=True,
            )
        page = new_page(url)
        locate_last(page)
        page.locator(SOURCE).click()
        card = page.locator(CENTER)
        expect(card).to_be_visible()
        settle(page)
        metrics["narrow"] = narrow(page, card, out)
        metrics["edit"] = edit(page)
        page.close()
    if args.scope == "all":
        metrics["extended"] = extended(new_page, tmp, out)
    assert not errors, errors
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", choices=["before", "after"], required=True)
    parser.add_argument("--scope", choices=["path1", "all"], required=True)
    parser.add_argument("--record-video", action="store_true")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
        metrics = collect(browser, Path(tmp), args)
        metrics.update(
            label=args.label,
            scope=args.scope,
            platform=platform.system(),
            chromium=browser.version,
            viewport=DESKTOP,
            commit=subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True
            ).strip(),
        )
        browser.close()
    (args.out_dir / f"{args.label}-metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
