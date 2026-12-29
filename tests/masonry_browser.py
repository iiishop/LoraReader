"""Production gallery with a large disposable library and delayed previews."""

import json
import os
import re
import time
from pathlib import Path
from threading import Lock

from gallery_browser import EXTENDED
from PIL import Image, ImageDraw
from playwright.sync_api import expect


def stalled_masonry(browser, url, settle):
    page = browser.new_page(
        viewport={"width": 1440, "height": 900}, reduced_motion="reduce"
    )
    page.add_init_script("localStorage.setItem('gallery.mode','masonry')")
    held = []
    holding = True

    def delay(route):
        if holding:
            held.append(route)
        else:
            route.continue_()

    page.route("**/preview?*", delay)
    page.goto(url, wait_until="domcontentloaded")
    expect(page.locator(".title b")).to_have_text("1200")
    expect(page.locator(".grid img")).to_have_count(6)
    page.wait_for_function("document.querySelector('.grid.masonry .card')")
    assert "加载中" not in page.locator(".grid").inner_text()
    expect(page.locator(".cover[aria-busy=true]").first).to_be_visible()
    first = page.locator('[data-card="0"]')
    first.focus()
    first.hover()
    settle_layout = """()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true))))"""
    page.evaluate(settle_layout)
    targets = """()=>Object.fromEntries([...document.querySelectorAll('article')].flatMap(el=>{
        const r=el.getBoundingClientRect()
        if(r.top>=innerHeight || r.bottom<=0)return []
        const b=el.querySelector('.quick .copy').getBoundingClientRect()
        return [[el.dataset.path,[r.left,r.top,r.height,b.left,b.top]]]
    }))"""
    before = page.evaluate(targets)
    assert len(before) > 6 and len(held) == 6
    holding = False
    for route in reversed(held):
        route.continue_()
    settle(page)
    expect(first).to_be_focused()
    assert page.evaluate(targets) == before
    expect(first.locator("img")).to_have_css("object-fit", "contain")
    # Returning to the same packing must not adopt late ratios under the cursor.
    page.get_by_title("网格", exact=True).click()
    settle(page)
    page.get_by_title("瀑布流").click()
    settle(page)
    assert page.evaluate(targets) == before
    # A new density explicitly requests a new layout.
    page.get_by_label("列密度").select_option("紧凑")
    settle(page)
    assert first.evaluate("""e=>{
      const box=e.querySelector('.cover').getBoundingClientRect(),i=e.querySelector('img')
      return Math.abs(box.height-box.width*i.naturalHeight/i.naturalWidth)<1
    }""")
    page.close()
    print("PASS cold masonry slots, delayed images and cached density reflow")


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

    def resize_return(mode):
        card = page.locator('[data-card="8"]')
        expect(card.locator("strong")).to_have_text("Dusk")
        card.click()
        expect(page.locator(".model-detail")).to_be_visible()
        page.keyboard.press("Escape")
        expect(card).to_be_focused()
        if EXTENDED:
            page.set_viewport_size({"width": 820, "height": 640})
        sample(mode + " after return")
        expect(card).to_be_focused()
        expect(card).to_be_in_viewport()
        if EXTENDED and mode == "masonry":
            page.set_viewport_size({"width": 640, "height": 640})
            sample("width only")
            expect(card).to_be_focused()
            expect(card).to_be_in_viewport()
        page.keyboard.press("Enter")
        expect(page.locator(".model-detail h2")).to_have_text("Dusk")
        page.keyboard.press("Escape")
        expect(card).to_be_focused()
        page.set_viewport_size({"width": 1440, "height": 900})
        page.locator(".sort button").focus()
        page.locator(".scroll").evaluate("el=>el.scrollTop=0")
        settle(page)
        expect(page.locator(".sort button")).to_be_focused()

    sample("grid")
    assert 1 < peak <= 6, peak
    print("first screen peak", peak)
    stalled_masonry(browser, url, settle)
    detail_positions(page, "grid")
    page.get_by_title("瀑布流").click()
    changes = page.evaluate("""async()=>{
      const grid=document.querySelector('.grid')
      const moving=()=>[...grid.querySelectorAll('article')].filter(el=>el.style.transform)
      const first=moving()
      const top=document.querySelector('header').getBoundingClientRect().bottom
      for(const el of first){
        if(el.offsetTop+grid.getBoundingClientRect().top>=innerHeight ||
          el.getBoundingClientRect().bottom<=top) throw Error('animated buffer')
      }
      const pixels=el=>{
        const img=el.querySelector('img'), f=img.parentElement.getBoundingClientRect()
        const r=img.getBoundingClientRect()
        if(Math.abs(r.width/r.height-img.naturalWidth/img.naturalHeight)>.002 ||
          r.width+2<f.width || r.height+2<f.height) throw Error('cropped before transform')
        return r
      }
      const images=new Map(first.map(el=>[el,pixels(el)]))
      const rects=new Map(first.map(el=>[el,el.querySelector('.cover').getBoundingClientRect()]))
      document.querySelector('[title="网格"]').click()
      for(let i=0;i<6;i++) await Promise.resolve()
      const reversed=moving().filter(el=>rects.has(el))
      for(const el of reversed){
        const old=images.get(el), now=pixels(el)
        if(Math.abs(old.width-now.width)>1 || Math.abs(old.height-now.height)>1)
          throw Error('image jumped during reversal')
      }
      const jump=Math.max(...reversed.map(el=>Math.abs(
        rects.get(el).top-el.querySelector('.cover').getBoundingClientRect().top)))
      document.querySelector('.scroll').scrollTop+=80
      await new Promise(requestAnimationFrame)
      return [first.length,reversed.length,jump,moving().length]
    }""")
    print("FLIP visible, reversed, jump, remaining", changes)
    assert changes[0] and changes[1] and changes[2] < 8 and not changes[3]
    page.locator(".scroll").evaluate("el=>el.scrollTop=0")
    settle(page)
    # The old origin is recycled before restore brings the card back.
    card = page.locator('[data-card="0"]')
    card.click()
    settle(page)
    page.locator(".scroll").evaluate("el=>el.scrollTop=el.scrollHeight/2")
    expect(card).to_have_count(0)
    page.locator(".close-detail").click()
    expect(card).to_be_focused()
    assert not page.locator("[popover], .image-flight").count()
    page.locator(".sort button").focus()
    page.locator(".scroll").evaluate("el=>el.scrollTop=0")
    settle(page)
    resize_return("grid")
    page.get_by_title("瀑布流").click()
    sample("masonry")
    detail_positions(page, "masonry")
    resize_return("masonry")
    expect(page.get_by_text("预览无法读取", exact=False).first).to_be_visible()
    broken = page.locator(".card", has_text="预览无法读取").first
    with page.expect_request("**/preview?*"):
        broken.locator("..").locator(".retry-cover").click()
    expect(page.locator(".model-detail")).to_have_count(0)
    expect(broken).to_be_focused()
    broken.locator("strong").click()
    expect(page.locator(".model-detail[open]")).to_be_visible()
    assert not page.locator(".image-flight").count()
    page.locator(".close-detail").click()
    expect(broken).to_be_focused()
    assert not page.locator("[popover], .image-flight").count()
    page.locator(".sort button").focus()
    page.locator(".scroll").evaluate("el=>el.scrollTop=0")
    settle(page)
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
    assert page.locator(".grid article[style*=transform]").count() > 0
    sample("compact")
    anchor = page.locator(f'[data-card="{before[2]}"]')
    expect(anchor).to_be_in_viewport()
    if EXTENDED:
        page.set_viewport_size({"width": 1280, "height": 800})
        sample("resize")
        assert not page.locator(".grid article[style*=transform]").count()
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
    expect(page.locator(".model-detail")).to_be_visible()
    page.keyboard.press("Escape")
    expect(focused).to_have_attribute("title", title)
    expect(focused).to_be_in_viewport()
    assert abs(focused.bounding_box()["y"] - y) < 2
    # A masonry anchor can land halfway through the first grid row.
    # Density must now retain the row's visible leader.
    page.get_by_title("网格", exact=True).click()
    leader = sample("grid before density")[2]
    page.get_by_label("列密度").select_option("标准")
    sample("standard after mode change")
    expect(page.locator(f'[data-card="{leader}"]')).to_be_in_viewport()
    page.get_by_label("列密度").select_option("紧凑")
    page.get_by_title("瀑布流").click()
    page.get_by_label("搜索", exact=True).fill("Study 0111")
    expect(page.locator(".card")).to_have_count(1)
    sample("filtered")
    if EXTENDED:
        page.set_viewport_size({"width": 390, "height": 844})
    page.reload()
    expect(page.locator(".title b")).to_have_text("1200")
    expect(page.get_by_title("瀑布流")).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_label("列密度")).to_have_value("紧凑")
    sample("reload")
    batch_refresh(page, root, settle)
    assert page.locator(".scroll").evaluate("s=>s.scrollWidth<=s.clientWidth")
    assert not errors, errors
    page.close()
    app.wsgi_app = original
    saved_anchor(browser, url, app, root.with_name("saved"), fixture, settle)


def batch_refresh(page, root, settle):
    page.locator(".scroll").evaluate("s=>s.scrollTop=8990")
    settle(page)
    page.wait_for_function("!document.querySelector('.grid [aria-busy=true]')")
    path = page.locator(".card[tabindex='0']").get_attribute("title")
    anchor = page.get_by_title(path, exact=True)
    y = anchor.bounding_box()["y"]
    for i in range(12):
        (root / f"Added{i}.safetensors").write_bytes(
            (root / "Study 0002.safetensors").read_bytes()
        )
    held = []
    holding = True

    def delay(route):
        if holding:
            held.append(route)
        else:
            route.continue_()

    page.route("**/preview?*", delay)
    page.get_by_title("设置", exact=True).click()
    with page.expect_request("**/preview?*"):
        page.get_by_role("button", name="强制重扫").click()
    expect(page.locator(".title b")).to_have_text("1212")
    expect(page.locator(".grid [aria-busy=true]").first).to_be_attached()
    assert held
    assert abs(anchor.bounding_box()["y"] - y) < 2
    assert page.evaluate("""()=>[...document.querySelectorAll('.grid img')].some(i=>{
      const r=i.getBoundingClientRect()
      return i.naturalWidth && getComputedStyle(i).visibility==='visible' &&
        r.bottom>document.querySelector('.scroll header').getBoundingClientRect().bottom && r.top<innerHeight
    })""")
    holding = False
    for route in held:
        route.continue_()
    page.wait_for_function("!document.querySelector('.grid [aria-busy=true]')")
    assert abs(anchor.bounding_box()["y"] - y) < 2
    print("PASS inserted batch, visible covers during delayed refresh and path anchor")


def saved_anchor(browser, url, app, root, fixture, settle):
    fixture(root, "anchor", 15)
    for image in root.rglob("*.png"):
        Image.new("RGB", (360, 120)).save(image)
    assert (
        app.test_client().post("/config", json={"lora_path": str(root)}).status_code
        == 200
    )
    page = browser.new_page(
        viewport={"width": 1440, "height": 900}, reduced_motion="reduce"
    )
    page.set_default_timeout(5000)
    page.goto(url)
    settle(page)
    page.get_by_title("瀑布流").click()
    settle(page)
    path = page.locator('[data-card="6"]').get_attribute("title")
    card = page.locator(f'.card[title="{path}"]')
    before = card.bounding_box()
    assert before["height"] < before["width"]
    writes = []
    page.on(
        "request",
        lambda r: writes.append(r) if r.url.endswith("/update-config") else None,
    )
    for i, height in enumerate([120, 360], 1):
        card.click()
        button = page.get_by_role("button", name="编辑", exact=True)
        button.click()
        page.get_by_label("备注", exact=True).fill(f"note {i}")
        if i == 2:
            # Same path, new pixels. Preserving geometry must not retain the old image.
            Image.new("RGB", (120, 360)).save((root / path).with_suffix(".png"))
        # Pause just this gallery cover, leaving detail requests free to finish.
        images = card.locator("img")
        expect(images).to_have_count(1)
        old_src = images.get_attribute("src")
        refresh = re.compile(re.escape(old_src.rsplit("&v=", 1)[0]) + r"&v=\d+$")
        held = []
        page.route(refresh, held.append, times=1)
        with page.expect_request(refresh) as request:
            page.get_by_role("button", name="保存", exact=True).evaluate(
                "e=>{e.click();e.click()}"
            )
        expect(button).to_be_enabled()
        assert len(writes) == i and card.bounding_box() == before
        page.keyboard.press("Escape")
        expect(card).to_be_focused()
        cover = card.locator(".cover")
        retained = cover.locator("img.retained")
        pending = cover.locator("img:not(.retained)")
        expect(cover).to_have_attribute("aria-busy", "true")
        expect(images).to_have_count(2)
        expect(retained).to_have_attribute("src", old_src)
        expect(retained).to_be_visible()
        expect(retained).to_have_js_property("naturalHeight", 120)
        new_src = request.value.url.removeprefix(url)
        assert new_src != old_src
        expect(pending).to_have_attribute("src", new_src)
        expect(pending).to_be_hidden()
        assert card.bounding_box() == before

        (route,) = held
        route.continue_()
        expect(cover).to_have_attribute("aria-busy", "false")
        expect(images).to_have_count(1)
        expect(retained).to_have_count(0)
        expect(images).to_have_attribute("src", new_src)
        expect(images).to_be_visible()
        expect(images).to_have_js_property("naturalHeight", height)
        expect(card).to_be_focused()
        assert len(writes) == i
        assert card.bounding_box() == before
    page.close()
    print("PASS masonry note save, same-name image refresh and return anchor", before)


def card_legibility(browser, url, app, root, fixture, settle):
    fixture(root, "legibility", 15)
    # Enough rows to scroll the first quick action fully behind the header.
    for i in range(36):
        (root / f"extra-{i}.safetensors").write_bytes(
            (root / "A/Mist Temple.safetensors").read_bytes()
        )
    stem = root / "A" / ("000-" + "LongName" * 14)
    for ext in [".safetensors", ".png", "_1.png"]:
        (root / "A" / ("Mist Temple" + ext)).rename(str(stem) + ext)
    stem.with_suffix(".json").write_text(
        json.dumps({"base_model": "Illustrious", "preferred_weight": 0})
    )
    Image.new("RGB", (320, 180), "#476487").save(stem.with_suffix(".png"))
    assert (
        app.test_client().post("/config", json={"lora_path": str(root)}).status_code
        == 200
    )
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(url)
    page.get_by_label("排序", exact=True).select_option("global_clicks")
    card = page.locator('[data-card="0"]')
    expect(card).to_contain_text("待核对")
    expect(card.locator(".badge")).to_have_text("Illustrious")
    errors = []
    for mode, density, size in [
        ("瀑布流", "标准", 16),
        ("网格", "紧凑", 16),
        ("瀑布流", "紧凑", 16),
        *([("瀑布流", "紧凑", 32)] if EXTENDED else []),
    ]:
        page.get_by_title(mode, exact=True).click()
        page.get_by_label("列密度").select_option(density)
        page.evaluate("size=>document.documentElement.style.fontSize=size+'px'", size)
        settle(page)
        page.locator(".sort button").focus()
        page.keyboard.press("Tab")
        expect(card).to_be_focused()
        expect(card.locator(".full-name")).to_have_text(
            "A/" + stem.name + ".safetensors"
        )
        if not card.evaluate("""el=>{
          const r=el.querySelector('.full-name').getBoundingClientRect()
          return r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight &&
            [...el.parentElement.querySelectorAll('.quick button')].every(b=>{
              const t=b.getBoundingClientRect()
              return t.bottom<=r.top || t.top>=r.bottom || t.right<=r.left || t.left>=r.right
            })
        }"""):
            errors.append((mode, density, size, "path"))
        if os.getenv("GALLERY_SHOTS") and mode == "瀑布流" and density == "紧凑":
            page.screenshot(path=Path(os.environ["GALLERY_SHOTS"]) / f"path-{size}.png")
        for _ in range(3):
            page.keyboard.press("Tab")
            expect(page.locator(".quick button:focus")).to_be_in_viewport()
            expect(card.locator(".full-name")).not_to_be_visible()
        for index in (2, 1):
            page.keyboard.press("Enter")
            settle(page)
            expect(card.locator(".last")).to_have_text(f"0 次 · {index} / 2")
            if not card.evaluate("""el=>{
              const r=el.getBoundingClientRect()
              return [...el.querySelectorAll('.row > *')].every(node=>
                node.scrollWidth<=node.clientWidth && node.getBoundingClientRect().right<=r.right+1) &&
                [...document.querySelectorAll('.card')].every(c=>{
                  const t=c.getBoundingClientRect()
                  return c===el || t.x!==r.x || t.top>=r.bottom
                })
            }"""):
                errors.append((mode, density, size, index, "metadata"))
            if (
                index == 2
                and density == "紧凑"
                and size == 16
                and os.getenv("GALLERY_SHOTS")
            ):
                page.screenshot(
                    path=Path(os.environ["GALLERY_SHOTS"]) / f"{mode}-2.png"
                )
    # A viewport intersection alone misses controls behind the sticky header.
    page.get_by_title("网格", exact=True).click()
    page.get_by_label("列密度").select_option("紧凑")
    page.evaluate("document.documentElement.style.fontSize=''")
    buttons = card.locator("..").locator(".quick button")
    page.locator(".scroll").evaluate("el=>el.scrollTop=0")
    settle(page)
    page.locator(".sort button").focus()
    page.keyboard.press("Tab")
    expect(card).to_be_focused()
    # Reverse into copy with just the outline clipped, then with the
    # whole button behind the toolbar while previous-image has focus.
    for key, order, scroll in [
        ("Tab", [0, 1, 2], 0),
        ("Shift+Tab", [1, 0], "outline"),
        ("Tab", [1], 0),
        ("Shift+Tab", [0], "button"),
    ]:
        for index in order:
            if scroll and index == 0:
                buttons.first.evaluate(
                    """(el, partial) => {
                    const rect = el.getBoundingClientRect()
                    const edge = document.querySelector('header').getBoundingClientRect().bottom
                    el.closest('.scroll').scrollTop += rect.top - edge - (partial ? 2 : -rect.height)
                }""",
                    scroll == "outline",
                )
                settle(page)
                before = focus_bounds(buttons.first)
                if scroll == "outline":
                    assert 1 <= before["top"] - before["toolbar"] <= 3
                else:
                    assert before["bottom"] <= before["toolbar"] + 0.5
            page.keyboard.press(key)
            button = buttons.nth(index)
            expect(button).to_be_focused()
            result = focus_bounds(button)
            if not result["center"] or not result["ring"]:
                errors.append((key, index, result))
            if index == 0:
                print("copy focus", key, result)
                if scroll == "outline":
                    assert 4 <= result["top"] - result["toolbar"] <= 6
                if scroll == "button":
                    assert 4 <= result["top"] - result["toolbar"] <= 8
                if os.getenv("GALLERY_SHOTS") and key == "Tab":
                    page.screenshot(
                        path=Path(os.environ["GALLERY_SHOTS"]) / "copy-900.png"
                    )
    page.close()
    assert not errors, errors
    print("PASS long path, quick buttons, heat count and preview index")

    for size, density, height in (
        [(16, "标准", 840), (32, "紧凑", 360)] if EXTENDED else [(16, "标准", 840)]
    ):
        Image.new("RGB", (120, height), "teal").save(str(stem) + "_1.png")
        tall_preview(browser, url, settle, size, density, height)


def focus_bounds(button):
    return button.evaluate("""el=>{
        const r=el.getBoundingClientRect(), style=getComputedStyle(el)
        const edge=parseFloat(style.outlineWidth)+parseFloat(style.outlineOffset)
        const header=document.querySelector('header').getBoundingClientRect()
        const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)
        return {
          center:el.contains(hit),
          ring:el.matches(':focus-visible') && edge>0 &&
            r.top-edge>=header.bottom && r.bottom+edge<=innerHeight &&
            r.left-edge>=0 && r.right+edge<=innerWidth,
          top:r.top,bottom:r.bottom,toolbar:header.bottom
        }
      }""")


def tall_preview(browser, url, settle, size, density, height):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(5000)
    # Enable interception before navigation and keep it across reloads.
    # Enabling Fetch just before Enter can miss the renderer's image request.
    pattern = "**/preview?*file=*_1.png*"
    held = []
    hold_next = False

    def intercept_preview(route):
        nonlocal hold_next
        if hold_next:
            hold_next = False
            held.append(route)
        else:
            route.continue_()

    page.route(pattern, intercept_preview)
    page.goto(url)
    page.get_by_label("排序", exact=True).select_option("global_clicks")
    page.get_by_title("瀑布流").click()
    page.get_by_label("列密度").select_option(density)
    page.evaluate("size=>document.documentElement.style.fontSize=size+'px'", size)
    card = page.locator('[data-card="0"]')
    button = card.locator("..").get_by_title("下一张", exact=True)
    previous = card.locator("..").get_by_title("上一张", exact=True)
    sort = page.locator(".sort button")
    scroller = page.locator(".scroll")
    for move_focus in (False, True):
        if move_focus:
            page.reload()
            page.evaluate(
                "size=>document.documentElement.style.fontSize=size+'px'", size
            )
            page.get_by_label("排序", exact=True).select_option("global_clicks")
        settle(page)
        sort.focus()
        for _ in range(4):
            page.keyboard.press("Tab")
        expect(button).to_be_focused()
        # Hold the second preview until the placeholder has been laid out.
        hold_next = True
        with page.expect_request(pattern):
            page.keyboard.press("Enter")
        expect(card.locator(".last")).to_contain_text("2 / 2")
        if move_focus:
            sort.focus()
            scroller.evaluate("s=>s.scrollTop=24")
            page.evaluate("()=>new Promise(requestAnimationFrame)")
        before = scroller.evaluate("s=>s.scrollTop")
        frame = card.bounding_box()
        held.pop().continue_()
        page.wait_for_function(
            "h=>document.querySelector('.card img')?.naturalHeight===h", arg=height
        )
        settle(page)
        assert card.bounding_box() == frame
        if move_focus:
            expect(sort).to_be_focused()
            assert scroller.evaluate("s=>s.scrollTop") == before
            continue
        # Measured long image, return, cached long ratio, return again.
        for turn, index in enumerate((2, 1, 2, 1)):
            if turn == 2:
                page.keyboard.press("Shift+Tab")
            if turn:
                page.keyboard.press("Enter")
                settle(page)
            expect(card.locator(".last")).to_contain_text(f"{index} / 2")
            action = button if turn < 2 else previous
            expect(action).to_be_focused()
            result = focus_bounds(action)
            print("preview focus", size, index, result)
            assert result["center"] and result["ring"], result
            if turn == 0 and os.getenv("GALLERY_SHOTS"):
                page.screenshot(
                    path=Path(os.environ["GALLERY_SHOTS"]) / f"tall-{size}.png"
                )
    print("PASS delayed preview after focus moved", size)
    page.close()


def detail_positions(page, mode):
    dialog = page.locator(".model-detail[open]")
    scroll = page.locator(".scroll")
    cards = page.evaluate("""()=>{
      const top=document.querySelector("header").getBoundingClientRect().bottom
      return [...document.querySelectorAll('.card')].flatMap(el=>{
        const r=el.getBoundingClientRect()
        const y=Math.max(top,r.top), bottom=Math.min(innerHeight,r.bottom)
        if(bottom-y<26 || !el.querySelector('img'))return []
        return [{i:el.dataset.card,x:r.left+r.width/2,y:(y+bottom)/2}]
      })
    }""")
    positions = []
    for x, y in [(830, 470), (0, 0), (1440, 0), (0, 900), (1440, 900)]:
        c = min(cards, key=lambda a: (a["x"] - x) ** 2 + (a["y"] - y) ** 2)
        card = page.locator(f'[data-card="{c["i"]}"]')
        before = scroll.evaluate("e=>e.scrollTop")
        neighbor = page.locator(".grid article").first.bounding_box()
        page.mouse.click(c["x"], c["y"])
        expect(dialog).to_be_visible()
        expect(dialog.locator(".detail-plate")).to_have_css("transform", "none")
        expect(dialog.locator(".hero img")).to_be_visible()
        expect(page.locator(".detail-shade")).to_have_css(
            "background-color", "rgba(0, 0, 0, 0.48)"
        )
        r = dialog.bounding_box()
        assert r["width"] == 440 and r["height"] == 720, r
        assert abs(r["x"] - min(976, max(24, c["x"] - 220))) < 1, (r, c)
        assert abs(r["y"] - min(156, max(24, c["y"] - 360))) < 1, (r, c)
        assert dialog.evaluate("el=>el.scrollTop") == 0
        positions.append((round(r["x"]), round(r["y"])))
        # Read the actual bitmap, not just its crop. A wide image used to
        # lose both sides on the first contain -> cover return frame.
        expect(dialog.locator(".hero img")).to_have_js_property("complete", True)
        page.evaluate("""()=>{
          const hero=document.querySelector('.hero img')
          const scale=Math.min(hero.width/hero.naturalWidth,hero.height/hero.naturalHeight)
          window.returnPixels=null
          const observer=new MutationObserver(()=>{
            const copy=document.querySelector('.image-flight canvas')
            if(!copy)return
            // Compare bitmap dimensions in the crop's local axes. The screen
            // bounding box also includes the four corners of the rotation.
            const frame=copy.parentElement
            const angle=parseFloat(getComputedStyle(frame).rotate)
            const crop=new DOMMatrixReadOnly(getComputedStyle(frame).transform)
            const bitmap=new DOMMatrixReadOnly(getComputedStyle(copy).transform)
            const css=getComputedStyle(copy)
            window.returnPixels=[parseFloat(css.width)*crop.a*bitmap.a-hero.naturalWidth*scale,
              parseFloat(css.height)*crop.d*bitmap.d-hero.naturalHeight*scale,angle+2]
            observer.disconnect()
          })
          observer.observe(document.body,{childList:true})
        }""")
        page.mouse.move(8, 8)
        page.mouse.wheel(0, 380)
        page.mouse.click(1435 if x < 830 else 5, 893 if y == 0 else 6)
        expect(card).to_be_focused()
        expect(
            page.locator(".detail-shade,.detail-source,.image-flight")
        ).to_have_count(0)
        diff = page.evaluate("window.returnPixels")
        assert diff and max(map(abs, diff[:2])) < 2 and abs(diff[2]) < 0.01, (c, diff)
        assert scroll.evaluate("e=>e.scrollTop") == before
        assert page.locator(".grid article").first.bounding_box() == neighbor
    assert len(set(positions)) == 5
    print(mode, "center and corners", positions)
    page.locator(".sort button").focus()
