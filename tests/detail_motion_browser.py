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
        model.with_suffix(".json").write_text(json.dumps({"costumes": rows}))
    with serve(tmp / "state") as url:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(5000)
        page.goto(url)
        choose(page, root)
        settle(page)
        check(page)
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
        browser = pw.chromium.launch()
        run(browser, Path(tmp))
        browser.close()
