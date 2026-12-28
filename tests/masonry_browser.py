"""Production gallery with a large disposable library and delayed previews."""

import json
import os
import re
import time
from pathlib import Path
from threading import Lock

from PIL import Image, ImageDraw
from playwright.sync_api import expect


def large_gallery(browser, url, app, root, fixture, settle):
    fixture(root, "gallery", 15)
    originals = sorted(root.rglob("*.png"))
    shapes = [(320, 180), (180, 320), (240, 240), (144, 432), (360, 240)]
    samples = []
    for i, path in enumerate(originals):
        w, h = shapes[i % len(shapes)]
        img = Image.new("RGB", (w, h))
        draw = ImageDraw.Draw(img)
        for y in range(h):
            light = int(110 * y / h)
            draw.line(
                (0, y, w, y),
                fill=(55 + i * 31 % 95 + light, 65 + i * 13 % 60 + light, 105 + light),
            )
        x, y, r = int(w * (0.3 + 0.1 * (i % 5))), h // 3, min(w, h) // 8
        draw.ellipse((x - r, y - r, x + r, y + r), fill="#ffdfac")
        for n, color in enumerate(["#52617a", "#31415b", "#18263a"]):
            ridge = int(h * (0.54 + n * 0.16))
            draw.polygon(
                [
                    (0, ridge),
                    (w // 4, ridge - h // 10),
                    (w // 2, ridge),
                    (3 * w // 4, ridge - h // 7),
                    (w, ridge),
                    (w, h),
                    (0, h),
                ],
                fill=color,
            )
        img.save(path)
        samples.append(path.read_bytes())
    header = json.dumps({"__metadata__": {"ss_base_model_version": "Flux"}}).encode()
    for i in range(1185):
        stem = root / f"Study {i:04d}"
        stem.with_suffix(".safetensors").write_bytes(
            len(header).to_bytes(8, "little") + header
        )
        if i % 17:
            stem.with_suffix(".png").write_bytes(samples[i % len(samples)])
    (root / "Study 0001.png").write_bytes(b"broken")
    for path in root.rglob("*.safetensors"):
        os.utime(path, (1700000000, 1700000000))
    assert (
        app.test_client().post("/config", json={"lora_path": str(root)}).status_code
        == 200
    )

    active = peak = 0
    lock = Lock()
    original = app.wsgi_app

    def delayed(environ, start_response):
        nonlocal active, peak
        if not environ["PATH_INFO"].endswith("/preview"):
            return original(environ, start_response)
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            time.sleep(0.18 if "Mist" in environ["QUERY_STRING"] else 0.035)
            return original(environ, start_response)
        finally:
            with lock:
                active -= 1

    app.wsgi_app = delayed
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(8000)
    page.goto(url)
    expect(page.locator(".title b")).to_have_text("1200")
    grid = page.locator(".grid")

    def sample(name):
        settle(page)
        # A completed batch can change column heights and admit more images.
        page.wait_for_function("""()=>{
          const grid=document.querySelector('.grid')
          const signature=[...grid.querySelectorAll('article')].map(el=>
            el.style.cssText+el.querySelector('.card').title).join('|')
          if(signature!==window.previousLayout || grid.innerText.includes('加载中') ||
            [...grid.querySelectorAll('img')].some(img=>!img.complete || !img.naturalWidth)){
            window.previousLayout=signature
            window.stableFrames=0
            return false
          }
          if(++window.stableFrames < 5) return false
          window.stableFrames=0
          return true
        }""")
        metrics = grid.evaluate("""el=>{
          const cards=[...el.querySelectorAll('.card')]
          const top=document.querySelector('header').getBoundingClientRect().bottom
          const rects=cards.map(c=>c.getBoundingClientRect())
          const visible=rects.filter(r=>r.bottom>top && r.top<innerHeight)
          for(const [i,r] of rects.entries()){
            if(rects.slice(i+1).some(t=>t.x===r.x && t.top<r.bottom)) throw Error('overlap')
            const img=cards[i].querySelector('img')
            if(!img) continue
            if(!img.naturalWidth) throw Error('pending')
            const file=new URL(img.src).searchParams.get('file')
            if(!file.startsWith(cards[i].title.split('/').pop().split('.')[0])) throw Error('wrong image')
            if(el.matches('.masonry') && Math.abs(img.height-img.width*img.naturalHeight/img.naturalWidth)>3)
              throw Error('cropped')
          }
          const first=visible[0]
          return [visible.length,cards.length,cards[rects.indexOf(first)].dataset.card,first.top-top]
        }""")
        print(name, metrics, flush=True)
        assert 0 < metrics[0] <= metrics[1] < 100
        if name in ("grid", "masonry") and os.getenv("GALLERY_SHOTS"):
            page.screenshot(path=Path(os.environ["GALLERY_SHOTS"]) / f"{name}.png")
        return metrics

    sample("grid")
    assert 1 < peak <= 6, peak
    print("first screen peak", peak)
    page.get_by_title("瀑布流").click()
    sample("masonry")
    expect(page.get_by_text("预览无法读取", exact=False).first).to_be_visible()
    mist = page.locator('[title="A/Mist Temple.safetensors"]').locator("..")
    mist.hover()
    mist.get_by_title("下一张").click()
    mist.get_by_title("上一张").click()
    sample("swap")
    expect(mist.locator("img")).to_have_attribute(
        "src", re.compile(r"Mist.*Temple\.png")
    )
    page.evaluate("""async()=>{
      for(const fraction of [.2,.8,.15,.99,.54]){
        const s=document.querySelector('.scroll')
        s.scrollTop=s.scrollHeight*fraction
        await new Promise(requestAnimationFrame)
      }
    }""")
    before = sample("scroll")
    assert int(before[2]) > 500
    page.get_by_label("列密度").select_option("紧凑")
    sample("compact")
    anchor = page.locator(f'[data-card="{before[2]}"]')
    expect(anchor).to_be_in_viewport()
    page.set_viewport_size({"width": 1280, "height": 800})
    sample("resize")
    page.get_by_title("折叠侧栏").click()
    sidebar = sample("sidebar")
    page.get_by_title("网格", exact=True).click()
    sample("grid again")
    page.get_by_title("瀑布流").click()
    restored = sample("restore masonry")
    assert restored[2] == sidebar[2] and abs(restored[3] - sidebar[3]) < 2
    expect(anchor).to_be_in_viewport()
    page.locator(".card[tabindex='0']").focus()
    page.keyboard.press("ArrowDown")
    focused = page.locator(".card:focus")
    title = focused.get_attribute("title")
    y = focused.bounding_box()["y"]
    page.keyboard.press("Enter")
    expect(page.locator(".drawer")).to_be_visible()
    page.keyboard.press("Escape")
    expect(focused).to_have_attribute("title", title)
    expect(focused).to_be_in_viewport()
    assert abs(focused.bounding_box()["y"] - y) < 2
    page.get_by_label("搜索", exact=True).fill("Study 0111")
    expect(page.locator(".card")).to_have_count(1)
    sample("filtered")
    page.set_viewport_size({"width": 390, "height": 844})
    page.reload()
    expect(page.locator(".title b")).to_have_text("1200")
    expect(page.get_by_title("瀑布流")).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_label("列密度")).to_have_value("紧凑")
    sample("narrow")
    assert page.locator(".scroll").evaluate("s=>s.scrollWidth<=s.clientWidth")
    assert not errors, errors
    page.close()
    app.wsgi_app = original
