"""Build LoraReader first, then run from the repository root:

PYTHONPATH=. uv run --with playwright==1.66.1 python tests/motion_baseline.py \
    --label before --record-video --out-dir /tmp/motion-before
Repeat with label after and a fresh output directory on the integrated build.
"""

import argparse
import json
import logging
import math
import os
import platform
import re
import subprocess
import time
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from gallery_browser import button, mist, settle
from legacy_integration_browser import legacy
from PIL import Image, ImageDraw, PngImagePlugin
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from lora_reader import create_app


def library(root):
    side, recipe = legacy(root)
    (root / "B/nested/Peak.safetensors").unlink()
    data = json.loads(side.read_text())
    data["costumes"].append(
        {
            "name": "Summer",
            "prompt": "linen",
            "previews": ["Mist Temple_1.png", "Mist Temple.png"],
        }
    )
    side.write_text(json.dumps(data))
    # Mirror masonry_browser.large_gallery (fixture and assertions are coupled
    # there). Keep the legacy PNG lookup metadata on both Mist Temple images.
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
        meta = PngImagePlugin.PngInfo()
        with Image.open(path) as original:
            for key, value in original.text.items():
                meta.add_text(key, value)
        img.save(path, pnginfo=meta)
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
    for i, name in enumerate(["A/Mist Temple", "Night Street", "A/Iris"]):
        (recipe.parent / f"{i}.png").write_bytes((root / f"{name}.png").read_bytes())


@contextmanager
def serve(tmp):
    root = tmp / "library"
    library(root)
    app = create_app(tmp / "state")
    response = app.test_client().post("/config", json={"lora_path": str(root)})
    assert response.status_code == 200
    original = app.wsgi_app

    def delayed(env, start):
        if env["PATH_INFO"].endswith("/preview"):
            time.sleep(0.18 if "Mist" in env["QUERY_STRING"] else 0.035)
        return original(env, start)

    app.wsgi_app = delayed
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with make_server("127.0.0.1", 0, app, threaded=True) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


PROBE = """() => {
  const entries = {}, observers = [], frames = []
  for (const type of ['long-animation-frame','longtask']) {
    if (!PerformanceObserver.supportedEntryTypes.includes(type)) continue
    entries[type] = []
    const receive = list => entries[type].push(...list)
    const observer = new PerformanceObserver(list => receive(list.getEntries()))
    observer.observe({type})
    observers.push(() => receive(observer.takeRecords()))
  }
  function tick(t) {
    frames.push(t)
    requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick)
  window.readMotion = (start, anchor) => {
    const end = performance.now()
    observers.forEach(drain => drain())
    // Include the interval spanning the first input, even if it blocks rendering.
    const times = frames.slice(Math.max(0, frames.findLastIndex(t => t < start)))
    const grid = document.querySelector('.grid')
    const top = document.querySelector('header')?.getBoundingClientRect().bottom ?? 0
    const cards = [...document.querySelectorAll('.grid article .card')]
    const visible = cards.filter(el => {
      const r = el.getBoundingClientRect()
      return r.bottom > top && r.top < innerHeight && r.right > 0 && r.left < innerWidth
    }).map(el => el.title)
    return {
      start, end, intervals: times.slice(1).map((t,i) => +(t-times[i]).toFixed(3)),
      events: Object.fromEntries(Object.entries(entries).map(([type,list]) =>
        [type,list.filter(e => e.startTime >= start && e.startTime < end).map(e => e.duration)])),
      visible: visible.length, first: visible[0] ?? null,
      anchor, retained: anchor ? visible.includes(anchor) : null,
      mounted: grid?.querySelectorAll('article').length ?? 0,
      elements: grid?.querySelectorAll('*').length ?? 0,
      popovers: document.querySelectorAll('[popover]').length,
      clones: document.querySelectorAll('img[aria-hidden=true], [aria-hidden=true] img').length
    }
  }
}"""


def summarize(row):
    frames = sorted(row["intervals"])
    assert frames
    for p in (50, 95, 100):
        row["max" if p == 100 else f"p{p}"] = round(
            frames[math.ceil(len(frames) * p / 100) - 1], 2
        )
    for limit in (16.7, 50):
        row[f">{limit}"] = sum(t > limit for t in frames)
    for key, values in row["events"].items():
        row[key] = f"{len(values)}/{max(values, default=0):.1f}"


def exercise(page, rows):
    page.evaluate(PROBE)
    pause = page.wait_for_timeout
    key = page.keyboard.press
    locate = page.locator

    def title(name):
        return page.get_by_title(name, exact=True)

    def click(name):
        button(page, name).click()
        pause(480)

    @contextmanager
    def stage(name, track=False):
        print(name, flush=True)
        anchor = page.evaluate("readMotion(0).first") if track else None
        if track:
            assert anchor
        start = page.evaluate("performance.now()")
        yield
        pause(620)
        row = page.evaluate(
            "([start,anchor])=>readMotion(start,anchor)", [start, anchor]
        )
        row["name"] = name
        summarize(row)
        rows.append(row)
        assert not row["clones"] and not row["popovers"], row["name"]

    def scroll():
        positions = locate(".scroll").evaluate("""async el => {
            const positions = [el.scrollTop]
            for (const step of [58, 64, -46]) {
              for(let i=0;i<32;i++){
                await new Promise(requestAnimationFrame)
                el.scrollBy(0, step)
              }
              positions.push(el.scrollTop)
            }
            return positions
        }""")
        assert (
            positions[0] < positions[1] < positions[2] and positions[3] < positions[2]
        )
        return positions

    def mode(name):
        title(name).click()
        expect(title(name)).to_have_attribute("aria-pressed", "true")

    def home():
        locate(".scroll").evaluate("el=>el.scrollTop=0")
        settle(page)

    expect(title("网格")).to_have_attribute("aria-pressed", "true")
    density = page.get_by_label("列密度")
    expect(density).to_have_value("标准")
    with stage("grid scroll"):
        positions = scroll()
    rows[-1]["scroll"] = positions
    with stage("to masonry", True):
        mode("瀑布流")
    with stage("masonry scroll"):
        positions = scroll()
    rows[-1]["scroll"] = positions
    with stage("to grid", True):
        mode("网格")
    for value in ["紧凑", "舒展", "标准"]:
        with stage(value, True):
            density.select_option(value)
            expect(density).to_have_value(value)
    home()
    with stage("detail"):
        mist(page)
        expect(locate(".drawer h2").first).to_have_text("Mist Temple")
    with stage("inspect"):
        locate(".hero").click()
        expect(locate(".canvas img")).to_be_visible()
    with stage("parameters"):
        click("生成参数")
        expect(locate(".used")).to_contain_text("Night Street")
        click("收起参数")
        expect(locate(".info")).to_be_hidden()
        click("生成参数")
    with stage("image step"):
        for direction, target in [
            ("ArrowRight", "Iris"),
            ("ArrowLeft", "Night Street"),
        ]:
            key(direction)
            expect(locate(".used")).to_contain_text(target)
            pause(550)
    with stage("lookup"):
        locate(".lookup", has_text="Night Street").click()
        expect(locate(".drawer[open] .head code")).to_have_text(
            "Night Street.safetensors"
        )
        pause(650)
        title("关闭详情").click()
        expect(locate("dialog[open]")).to_have_count(0)
    with stage("costumes"):
        mist(page)
        pause(600)
        click("2 · Summer")
        expect(locate(".outfit")).to_contain_text("linen")
        click("1 · Winter")
        click("服装图 2")
        expect(page.get_by_alt_text("服装预览")).to_have_attribute(
            "src", re.compile("_1.png")
        )
        click("服装图 1")
        click("展开原始备注")
        expect(page.get_by_text("archive note")).to_be_visible()
        click("收起原始备注")
        click("管理服装")
        click("设为封面")
        expect(button(page, "服装封面")).to_be_visible()
        click("取消修改")
        title("关闭详情").click()
    with stage("recipe"):
        click("组合配方")
        locate(".recipe-card").click()
        pause(600)
        click("加入 LoRA")
        page.get_by_label("搜索 LoRA").fill("Iris")
        locate(".matches button", has_text="Iris").click()
        click("完成")
        weight = locate(".weight input[inputmode]").first
        expect(locate(".weight")).to_have_count(2)
        weight.press("ArrowUp")
        expect(weight).to_have_value("0.85")
        pause(520)
        click("ComfyUI 清单")
        click("WebUI")
    with stage("compare"):
        click("对比 A / B")
        expect(locate(".pair img")).to_have_count(2)
        locate(".compare button", has_text="+").first.click()
        expect(locate(".compare")).to_contain_text("125%")
        pause(650)
        click("复位")
        key("Escape")
        expect(locate(".compare")).to_be_hidden()
        title("关闭配方").click()
        click("放弃修改")
        click("全部 LoRA")
    home()
    with stage("reverse + scroll"):
        mode("瀑布流")
        mode("网格")
        page.mouse.move(800, 550)
        page.mouse.wheel(0, 560)
        page.wait_for_function("document.querySelector('.scroll').scrollTop > 0")
        expect(locate(".grid.masonry")).to_have_count(0)
    home()
    with stage("escape"):
        mist(page)
        key("Escape")
        expect(locate("dialog[open]")).to_have_count(0)
    expect(locate("dialog[open]")).to_have_count(0)
    with stage("rapid step"):
        mist(page)
        pause(500)
        locate(".hero").click()
        expect(locate(".canvas img")).to_be_visible()
        for direction in ["ArrowRight", "ArrowLeft", "ArrowRight"]:
            key(direction)
        expect(locate(".canvas img")).to_have_attribute("alt", "Mist Temple_1.png")
        pause(600)
    with stage("return"):
        key("Escape")
        expect(locate(".canvas")).to_be_hidden()
        pause(450)
        title("关闭详情").click()
    expect(locate("dialog[open]")).to_have_count(0)
    expect(locate('button.card[title="A/Mist Temple.safetensors"]')).to_be_in_viewport()
    with stage("reduce", True):
        mode("瀑布流")
        page.emulate_media(reduced_motion="reduce")
        page.wait_for_function("matchMedia('(prefers-reduced-motion: reduce)').matches")
        expect(locate(".grid.masonry")).to_be_visible()
    assert rows[-1]["retained"]
    expect(locate("dialog[open]")).to_have_count(0)


def report(rows):
    keys = [
        "name",
        "p50",
        "p95",
        "max",
        ">16.7",
        ">50",
        "long-animation-frame",
        "longtask",
        "visible",
        "mounted",
        "elements",
        "retained",
        "popovers",
        "clones",
    ]
    lines = [
        (
            "Frame intervals in ms. Observer cells show count/max ms. "
            "Visibility uses card geometry below the header at stage end, including behind dialogs. "
            "Retention tracks the first intersecting card by relative path."
        ),
        "",
        "| " + " | ".join(keys) + " |",
        "|" + "---|" * len(keys),
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(row.get(k, "n/a")) for k in keys) + " |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--record-video", action="store_true")
    parser.add_argument("--viewport", default="1440x900")
    parser.add_argument("--label", choices=("before", "after"), required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[1-9]\d*x[1-9]\d*", args.viewport):
        parser.error("expected WIDTHxHEIGHT")
    w, h = map(int, args.viewport.split("x"))
    viewport = {"width": w, "height": h}
    out = args.out_dir.resolve()
    if out.is_relative_to(Path(__file__).resolve().parents[1]):
        parser.error("choose an output directory outside the repository")
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    errors = []
    with (
        TemporaryDirectory() as folder,
        sync_playwright() as pw,
        serve(Path(folder)) as url,
    ):
        browser = pw.chromium.launch(channel="chromium")
        options = (
            {"record_video_dir": folder, "record_video_size": viewport}
            if args.record_video
            else {}
        )
        context = browser.new_context(viewport=viewport, **options)
        page = context.new_page()
        page.set_default_timeout(6000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        expect(page.locator(".title b")).to_have_text("1200", timeout=15000)
        settle(page)
        gpu = browser.new_browser_cdp_session().send("SystemInfo.getInfo")["gpu"]
        executable = Path(pw.chromium.executable_path)
        info = {
            "label": args.label,
            "viewport": viewport,
            "recorded": args.record_video,
            "revision": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True
            ).strip(),
            "os": platform.freedesktop_os_release()["PRETTY_NAME"],
            "kernel": platform.release(),
            "playwright": version("playwright"),
            "chromium": browser.version,
            "executable": "~/" + str(executable.relative_to(Path.home()))
            if executable.is_relative_to(Path.home())
            else str(executable),
            "renderer": gpu["auxAttributes"]["glRenderer"],
            "features": gpu["featureStatus"],
            "stages": rows,
        }
        exercise(page, rows)
        assert not errors, errors
        context.close()
        browser.close()
        if args.record_video:
            subprocess.run(
                [
                    "/usr/bin/ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-i",
                    page.video.path(),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-crf",
                    "18",
                    "-movflags",
                    "+faststart",
                    out / f"{args.label}.mp4",
                ],
                check=True,
            )
    (out / "metrics.json").write_text(
        json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    table = report(rows)
    (out / "summary.md").write_text(table, encoding="utf-8")
    print(table)


if __name__ == "__main__":
    main()
