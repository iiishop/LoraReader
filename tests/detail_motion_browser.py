"""Sample painted detail transitions against the production synthetic gallery."""

import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from costumes_browser import serve
from gallery_browser import choose, fixture, settle
from playwright.sync_api import expect, sync_playwright


def trace(page):
    page.evaluate("""()=>{
      window.motionFrames=[]
      const sample=()=>{
        const dialog=document.querySelector('.model-detail')
        const f=document.querySelector('.image-flight')
        const plate=dialog?.querySelector('.detail-plate')
        const hero=dialog?.querySelector('.hero')
        const rect=node=>{
          const r=node.getBoundingClientRect()
          return [r.x+r.width/2,r.y+r.height/2,r.width,r.height]
        }
        if(dialog && hero){
          const cards=[...dialog.querySelectorAll('.fan-slot:not([inert]) .fan-card')]
          const img=f||hero
          motionFrames.push({
            fly:!!f,open:dialog.open,
            plate:rect(plate),rail:rect(dialog.querySelector('.detail-rail-plane')),
            scroll:dialog.scrollTop,content:rect(dialog.querySelector(".detail-content")),
            angle:parseFloat(getComputedStyle(img).rotate)||0,
            back:parseFloat(getComputedStyle(plate||dialog).rotate)||0,
            box:rect(img),cards:cards.map(rect),
            shade:+getComputedStyle(document.querySelector('.detail-shade')).opacity
          })
        }
        window.tick=requestAnimationFrame(sample)
      }
      sample()
    }""")


def check(page):
    card = page.locator(".grid .card").nth(2)
    trace(page)
    card.click()
    expect(page.locator(".fan-card")).to_have_count(3)
    expect(page.locator(".image-flight")).to_have_count(0)
    expect(page.locator(".spreading")).to_have_count(0)
    settle(page)
    page.mouse.click(8, 8)
    expect(page.locator(".model-detail,.image-flight")).to_have_count(0)
    frames = page.evaluate("()=>{cancelAnimationFrame(tick);return motionFrames}")
    opening = [f for f in frames if f["open"] and f["fly"]]
    closing = [f for f in frames if not f["open"] and f["fly"]]
    rest = [f for f in frames if f["open"] and not f["fly"] and f["cards"]][-1]
    assert any(
        -1.95 < f["angle"] < -0.1 and -1.59 < f["back"] < 0 and 0 < f["shade"] < 1
        for f in opening
    ), opening
    assert len(rest["cards"]) == 3
    for seq in (opening, closing[::-1]):
        assert seq and abs(seq[-1]["angle"] + 2) < 0.1
        assert (
            max(abs(a - b) for a, b in zip(seq[-1]["box"], rest["box"], strict=True))
            < 4
        )
        start = next(f for f in seq if f["cards"])
        assert all(
            abs(c[axis] - start["box"][axis]) < 24
            for c in start["cards"]
            for axis in (0, 1)
        ), start
        for i, target in enumerate(rest["cards"]):
            distances = [
                abs(f["cards"][i][0] - f["box"][0])
                for f in seq
                if f["cards"] and f["cards"][i][2]
            ]
            span = abs(target[0] - rest["box"][0])
            assert (
                distances
                and min(distances) < span * 0.35
                and max(distances) > span * 0.85
            ), distances
    assert any(
        f["cards"]
        and f["cards"][0][2]
        and abs(f["cards"][0][0] - f["box"][0])
        > abs(f["cards"][2][0] - f["box"][0]) + 20
        for f in opening
    )
    print("PASS", len(opening), len(closing), "moving frames")


def opening_shade(page):
    card = page.locator(".grid .card").last
    card.scroll_into_view_if_needed()
    settle(page)
    trace(page)
    card.click()
    # Pick a point in the resting hero that is still above the moving plate.
    # The hit target is the result under test, never a precondition.
    x, y = page.wait_for_function("""()=>{
      const hero=document.querySelector('.hero')?.getBoundingClientRect()
      const plate=document.querySelector('.detail-plate')?.getBoundingClientRect()
      if(hero && plate && plate.top>hero.top+140)
        return [hero.left+60,hero.top+60]
    }""").json_value()
    page.mouse.click(x, y)
    expect(page.locator(".viewer")).to_have_count(0)
    expect(page.locator(".model-detail,.image-flight,.detail-shade")).to_have_count(0)
    expect(card).to_be_focused()
    frames = page.evaluate("()=>{cancelAnimationFrame(tick);return motionFrames}")
    closing = [f for f in frames if not f["open"]]
    assert closing and closing[0]["plate"][2] < 400
    assert abs(closing[-1]["plate"][2] - card.bounding_box()["width"]) <= 2
    card.click()
    # A visible title or close button must already fit on the moving skin.
    assert page.evaluate("""async ()=>{
      const plate=document.querySelector('.detail-plate')
      const controls=document.querySelectorAll('.model-detail .head,.close-detail')
      do {
        for(const el of controls){
          if(+getComputedStyle(el).opacity===0) continue
          const r=el.getBoundingClientRect()
          for(const x of [r.left+1,r.right-1])
            if(!document.elementsFromPoint(x,r.top+1).includes(plate)) return false
        }
        await new Promise(requestAnimationFrame)
      } while(plate.style.transform)
      return true
    }""")
    page.mouse.click(x, y)
    expect(page.locator(".viewer[open]")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".hero")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator(".model-detail")).to_have_count(0)
    print("PASS early shade reverses, same point opens settled hero")


def repeat_escape(page):
    panel = page.locator(".model-detail")
    card = page.locator(".grid .card").first
    for depth, repeat in [(0, False), (2200, False), (2200, True)]:
        card.click()
        expect(panel.locator(".detail-plate")).to_have_css("transform", "none")
        panel.evaluate("(el,top)=>el.scrollTop=top", depth)
        expect(panel).to_have_js_property("scrollTop", depth)
        trace(page)
        page.keyboard.down("Escape")
        if not repeat:
            page.keyboard.up("Escape")
        # Sample a live return after native focus has left the dialog.
        page.wait_for_function(
            """threshold=>motionFrames.some(f=>!f.open && f.shade<threshold)""",
            arg=0.4 if repeat else 0.8,
        )
        expect(card).to_be_focused()
        assert panel.count() == 1
        page.keyboard.down("Escape")
        page.keyboard.up("Escape")
        expect(
            page.locator(".model-detail,.image-flight,.detail-shade,.detail-source")
        ).to_have_count(0)
        frames = page.evaluate("()=>{cancelAnimationFrame(tick);return motionFrames}")
        leaving = [f for f in frames if not f["open"]]
        assert abs(leaving[-1]["plate"][2] - card.bounding_box()["width"]) <= 2
        if not depth:
            assert (
                abs(
                    leaving[-1]["box"][2]
                    - card.locator(".cover").bounding_box()["width"]
                )
                <= 2
            )
    print("PASS double and auto-repeat Escape preserve the return")


def deep_return(page):
    card = page.locator(".grid .card").first
    panel = page.locator(".model-detail")
    for escape in (False, True):
        trace(page)
        card.click()
        expect(panel.locator(".detail-plate")).to_have_css("transform", "none")
        rail = panel.get_by_role("scrollbar", name="详情滚动条")
        expect(rail).to_be_visible()
        r = panel.bounding_box()
        # Inside the tilted left edge but outside the scrollport.
        page.mouse.click(r["x"] - 4, r["y"] + 70)
        expect(panel).to_have_js_property("open", True)
        thumb = rail.locator("span").bounding_box()
        page.mouse.move(
            thumb["x"] + thumb["width"] / 2, thumb["y"] + thumb["height"] / 2
        )
        page.mouse.down()
        page.mouse.move(r["x"] + r["width"] + 60, r["y"] + 700, steps=8)
        page.mouse.up()
        expect(panel).to_have_js_property("open", True)
        assert panel.evaluate("el=>el.scrollTop>500")
        rail.press("Home")
        expect(panel).to_have_js_property("scrollTop", 0)
        rail.hover()
        page.mouse.wheel(0, 180)
        expect(panel).to_have_js_property("scrollTop", 180)
        expect(rail).to_have_attribute("aria-valuenow", "180")
        rail.press("End")
        assert panel.evaluate("el=>el.scrollTop===el.scrollHeight-el.clientHeight")
        if escape:
            page.keyboard.press("Escape")
        else:
            # The upper right gray sliver was covered by the native bar.
            page.mouse.click(r["x"] + r["width"] - 3, r["y"] + 70)
        expect(
            page.locator(".model-detail,.detail-shade,.detail-source")
        ).to_have_count(0)
        expect(card).to_be_focused()
        frames = page.evaluate("()=>{cancelAnimationFrame(tick);return motionFrames}")
        assert all(f["plate"] == f["rail"] for f in frames)
        leaving = [f for f in frames if not f["open"]]
        assert len(leaving) >= 2 and not any(f["fly"] for f in leaving)
        assert all(c[1] > 0 for f in leaving for c in f["cards"])
        assert leaving[0]["plate"][2] > 400
        assert leaving[0]["scroll"] > 500
        assert all(f["scroll"] == leaving[0]["scroll"] for f in leaving)
        assert leaving[-1]["content"][2] < leaving[0]["content"][2] * 0.6
        target = card.bounding_box()
        assert abs(leaving[-1]["plate"][2] - target["width"]) <= 2
    print("PASS tilted rail, edges, deep mask and Escape return")


def interrupted(page):
    card = page.locator(".grid .card").first
    trace(page)
    card.click()
    page.wait_for_function("motionFrames.some(f=>f.angle < -0.6 && f.cards.length)")
    page.keyboard.press("Escape")
    page.wait_for_function("motionFrames.some(f=>!f.open && f.fly)", timeout=1500)
    frames = page.evaluate("()=>{cancelAnimationFrame(tick);return motionFrames}")
    last = [f for f in frames if f["open"]][-1]
    first = next(f for f in frames if not f["open"])
    assert -1.95 < first["angle"] < 0 and abs(last["angle"] - first["angle"]) < 0.5, (
        last,
        first,
    )
    assert (
        max(
            abs(a[0] - b[0]) for a, b in zip(last["cards"], first["cards"], strict=True)
        )
        < 95
    ), (last, first)
    other = page.locator(".grid .card").nth(2)
    other.click()
    expect(page.locator(".model-detail")).to_have_count(1)
    expect(page.locator(".hero img")).to_have_attribute(
        "alt",
        other.get_attribute("title").split("/")[-1].replace(".safetensors", ".png"),
    )
    expect(page.locator(".image-flight,.spreading")).to_have_count(0)
    page.mouse.click(8, 8)
    expect(
        page.locator(".model-detail,.detail-shade,.image-flight,.detail-source")
    ).to_have_count(0)
    print("PASS Escape reversal and switch", last["angle"], first["angle"])


def late(page):
    held = []
    page.route("**/previews?*", held.append, times=1)
    with page.expect_request("**/previews?*"):
        page.locator(".grid .card").first.click()
    expect(page.locator(".image-flight")).to_have_count(0)
    cover = page.locator(".hero[data-pending-hero] canvas")
    expect(cover).to_be_visible()
    assert cover.evaluate("""c => c.getContext('2d')
        .getImageData(c.width/2,c.height/2,1,1).data[3] === 255""")
    expect(page.locator(".costume-fan")).to_have_count(0)
    trace(page)
    held[0].continue_()
    expect(page.locator(".fan-card")).to_have_count(3)
    expect(page.locator(".spreading,.hero[data-pending-hero]")).to_have_count(0)
    frames = page.evaluate("()=>{cancelAnimationFrame(tick);return motionFrames}")
    distances = [f["cards"][0][0] - f["box"][0] for f in frames if f["cards"]]
    assert abs(distances[0]) < 35 and distances[-1] > 250, distances
    assert not any(f["fly"] for f in frames)
    page.mouse.click(8, 8)
    expect(page.locator(".model-detail")).to_have_count(0)
    print("PASS delayed fan from settled hero")


def run(browser, tmp):
    root = tmp / "gallery"
    fixture(root, "Cloud", 8)
    for model in root.rglob("*.safetensors"):
        rows = [
            {
                "name": name,
                "prompt": name,
                "previews": [model.stem + ".png"],
                "main_preview_index": 0,
            }
            for name in ("Cloud", "Night", "Frost")
        ]
        model.with_suffix(".json").write_text(
            json.dumps({"costumes": rows, "description": "long line\n" * 80})
        )
    with serve(tmp / "state") as url:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(5000)
        page.goto(url)
        choose(page, root)
        settle(page)
        check(page)
        opening_shade(page)
        repeat_escape(page)
        deep_return(page)
        interrupted(page)
        page.get_by_title("瀑布流").click()
        expect(page.locator(".grid article[style*=transform]")).to_have_count(0)
        late(page)
        page.emulate_media(reduced_motion="reduce")
        trace(page)
        page.locator(".grid .card").first.click()
        expect(page.locator(".hero img")).to_be_visible()
        settle(page)
        page.keyboard.press("Escape")
        expect(page.locator(".model-detail")).to_have_count(0)
        frames = page.evaluate("()=>{cancelAnimationFrame(tick);return motionFrames}")
        assert frames and all(not f["fly"] and f["shade"] == 1 for f in frames)
        print("PASS reduced motion")
        page.close()


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(ignore_default_args=["--hide-scrollbars"])
        run(browser, Path(tmp))
        browser.close()
