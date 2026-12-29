"""End-to-end Playwright suite for non-blocking background scan responsiveness (DEA-1012).

Covers:
1. Slow rescan continuous interaction: switch folder, search, open Detail (<500ms before scan
   finishes), scroll Detail, copy trigger word, close Detail, and pick a second model.
2. Active navigation away from Settings to Recipes stays on Recipes when scan completes.
3. Detail open across scan completion: preserves scroll, editor draft, focus, copy ability,
   and original card anchor / smooth return flight (DEA-1017 seam).
4. Cold empty library first scan: unrelated navigation works, clear progress shown,
   first progressive batch becomes interactive before full scan completes, scroll stays stable.
5. Duplicate launch deduplication, mid-scan library switch (no cross-library leak), late
   stale response rejection, and failure + retry recovery (cold & warm).
6. Close and reopen mid-scan: clean shutdown, fast cached reopen, incremental refresh without
   losing clicks or saved edits.
"""

from __future__ import annotations

import json
import logging
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from PIL import Image, ImageDraw, PngImagePlugin
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from lora_reader import create_app, index
from lora_reader.safetensors_meta import read_header as real_read_header

LONG_FOLDER = "SDXL 场景与光影练习 · Landscape"


def build_library(root: Path, count: int = 360, prefix: str = "Study") -> None:
    (root / "A").mkdir(parents=True, exist_ok=True)
    (root / "B" / "nested").mkdir(parents=True, exist_ok=True)
    (root / LONG_FOLDER).mkdir(parents=True, exist_ok=True)

    samples: list[bytes] = []
    for i in range(3):
        img = Image.new("RGB", (240, 300), color=(65 + i * 35, 95 + i * 25, 145))
        draw = ImageDraw.Draw(img)
        draw.ellipse((60, 50, 180, 170), fill=(245, 215, 155))
        meta = PngImagePlugin.PngInfo()
        meta.add_text(
            "parameters",
            f"mist_trigger\nNegative prompt: blur\nSteps: 20, Sampler: Euler, CFG scale: 6, Seed: {100 + i}, Model: base",
        )
        tmp_png = root / f"_sample_{i}.png"
        img.save(tmp_png, pnginfo=meta)
        samples.append(tmp_png.read_bytes())
        tmp_png.unlink()

    featured = [
        ("A", "Mist Temple", "Flux", "mist_temple_trigger, shrine"),
        ("", "Night Street", "SDXL", "night_street_trigger, neon"),
        ("A", "Iris", "MOSS", "iris_trigger, bloom"),
    ]
    for idx, (folder, name, family, triggers) in enumerate(featured):
        base = (root / folder / name) if folder else (root / name)
        header = json.dumps(
            {
                "__metadata__": {
                    "ss_base_model_version": family,
                    "ss_network_dim": "16",
                    "ss_network_alpha": "8",
                    "ss_trigger_words": triggers,
                    "ss_training_comment": f"Synthetic {name} " + ("detail text " * 30),
                }
            }
        ).encode()
        base.with_suffix(".safetensors").write_bytes(
            len(header).to_bytes(8, "little") + header
        )
        base.with_suffix(".png").write_bytes(samples[idx % len(samples)])
        if name == "Mist Temple":
            (base.parent / "Mist Temple_1.png").write_bytes(samples[1])
            (base.parent / "Mist Temple.json").write_text(
                json.dumps(
                    {
                        "activation text": triggers,
                        "preferred weight": 0.85,
                        "notes": "Long synthetic notes.\n"
                        + ("Scrollable note line.\n" * 40),
                        "costumes": [
                            {
                                "name": "Spring",
                                "prompt": "spring_outfit",
                                "previews": ["Mist Temple.png"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

    for i in range(max(0, count - len(featured))):
        folder = (
            "A"
            if i % 4 == 0
            else (LONG_FOLDER if i % 5 == 0 else ("B/nested" if i % 7 == 0 else ""))
        )
        stem = (
            (root / folder / f"{prefix} {i:04d}")
            if folder
            else (root / f"{prefix} {i:04d}")
        )
        header = json.dumps(
            {
                "__metadata__": {
                    "ss_base_model_version": ["Flux", "SDXL", "MOSS"][i % 3],
                    "ss_trigger_words": f"{prefix.lower()}_{i:04d}",
                }
            }
        ).encode()
        stem.with_suffix(".safetensors").write_bytes(
            len(header).to_bytes(8, "little") + header
        )
        if i % 3 != 0:
            stem.with_suffix(".png").write_bytes(samples[i % len(samples)])

    combo = root / "LoraCombine" / "recipe-1"
    combo.mkdir(parents=True, exist_ok=True)
    (combo / "config.json").write_text(
        json.dumps(
            {
                "name": "Shrine Combo",
                "positive_prompt": "masterpiece",
                "loras": [{"rel_path": "A/Mist Temple.safetensors", "weight": 0.8}],
            }
        ),
        encoding="utf-8",
    )
    (combo / "preview.png").write_bytes(samples[0])


def build_other_library(root: Path, count: int = 8) -> None:
    (root / "Beta").mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (200, 250), color=(90, 145, 110))
    p = root / "_tmp.png"
    img.save(p)
    sample = p.read_bytes()
    p.unlink()
    for i in range(count):
        stem = root / "Beta" / f"BetaItem {i:02d}"
        header = json.dumps(
            {
                "__metadata__": {
                    "ss_base_model_version": "Flux",
                    "ss_trigger_words": f"beta_{i:02d}",
                }
            }
        ).encode()
        stem.with_suffix(".safetensors").write_bytes(
            len(header).to_bytes(8, "little") + header
        )
        stem.with_suffix(".png").write_bytes(sample)


@contextmanager
def serve(state: Path, delay_ms: float = 0.0):
    original = index.read_header
    delay_sec = delay_ms / 1000.0

    def delayed_read(path):
        if delay_sec > 0:
            time.sleep(delay_sec)
        return real_read_header(path)

    index.read_header = delayed_read
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    app = create_app(state)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", app
    finally:
        app.extensions["scan_manager"].shutdown()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        index.read_header = original


def btn(page, name: str):
    return page.get_by_role("button", name=name, exact=True)


def wait_idle(page, timeout: int = 15000) -> None:
    page.wait_for_function(
        "() => !document.querySelector('header [role=status]')?.textContent?.match(/正在|扫描|更新/)",
        timeout=timeout,
    )


def run() -> None:
    with TemporaryDirectory() as td:
        tmp = Path(td)
        lib_a = tmp / "lib_a"
        lib_b = tmp / "lib_b"
        empty = tmp / "empty"
        empty.mkdir()
        state_warm = tmp / "state_warm"
        state_cold = tmp / "state_cold"
        build_library(lib_a, count=360)
        build_other_library(lib_b, count=8)

        # Warm index + snapshot quickly
        with serve(state_warm, delay_ms=0.0) as (_url0, app0):
            c = app0.test_client()
            r = c.post("/config", json={"lora_path": str(lib_a)})
            assert r.status_code == 200
            lib_id = r.json["library_id"]
            st = c.post(
                "/api/scan-tasks",
                json={"force": False},
                headers={"X-Library-Id": lib_id},
            ).json
            while st["status"] == "running":
                st = c.get(
                    f"/api/scan-tasks/{st['job_id']}?since=-1&wait=50",
                    headers={"X-Library-Id": lib_id},
                ).json
            assert st["status"] == "completed" and len(st["lora_files"]) == 360

        with sync_playwright() as pw:
            browser = pw.chromium.launch()

            # 1 & 2 & 3: Slow force rescan continuous workflow, active page stay, Detail across completion
            with serve(state_warm, delay_ms=12.0) as (url, _app):
                context = browser.new_context(
                    viewport={"width": 1440, "height": 900},
                    permissions=["clipboard-read", "clipboard-write"],
                )
                page = context.new_page()
                page.set_default_timeout(12000)
                errors: list[str] = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(url)
                expect(page.locator(".title b")).to_have_text("360")
                wait_idle(page)

                # --- Test 1: Continuous workflow during slow force rescan (Mika Case 1) ---
                btn(page, "设置").click()
                btn(page, "强制重扫").click()
                expect(page.locator(".setup")).to_contain_text("正在扫描")
                # Duplicate force rescan button is disabled while force scan is running.
                expect(
                    page.locator(".setup button", has_text="正在扫描")
                ).to_be_disabled()

                btn(page, "全部 LoRA").click()
                expect(page.locator("header [role=status]")).to_contain_text("正在更新")
                page.locator("aside .folder", has_text="A").first.click()
                expect(page.locator("header h1")).to_have_text("A")
                search = page.locator('input[type="search"]')
                search.fill("Mist Temple")
                expect(page.locator(".card")).to_have_count(1)

                t0 = time.perf_counter()
                page.locator('button.card[title="A/Mist Temple.safetensors"]').click()
                expect(page.locator(".model-detail[open]")).to_be_visible(timeout=500)
                open_ms = (time.perf_counter() - t0) * 1000.0
                assert open_ms < 500, f"Detail took {open_ms:.1f}ms during scan"
                expect(page.locator(".model-detail .hero img")).to_be_visible()
                # Scan must still be running while Detail is open!
                assert (
                    page.locator("header [role=status]")
                    .inner_text()
                    .startswith("正在更新")
                )

                # Scroll Detail & copy trigger word while scan is still running
                scrolled = page.evaluate(
                    "() => { const d = document.querySelector('.model-detail[open]'); d.scrollTop = 240; return d.scrollTop; }"
                )
                assert scrolled >= 200
                page.locator(".model-detail .copy").first.click()
                expect(page.locator(".model-detail")).to_contain_text("已复制")
                clip = page.evaluate("() => navigator.clipboard.readText()")
                assert "Mist Temple" in clip or "mist_temple_trigger" in clip

                # Close Detail and immediately pick a second model BEFORE scan finishes
                page.locator(".model-detail .close-detail").click()
                expect(page.locator(".model-detail[open]")).to_have_count(0)
                search.fill("Iris")
                expect(page.locator(".card")).to_have_count(1)
                page.locator('button.card[title="A/Iris.safetensors"]').click()
                expect(page.locator(".model-detail[open]")).to_be_visible(timeout=500)
                assert (
                    page.locator("header [role=status]")
                    .inner_text()
                    .startswith("正在更新")
                )
                page.locator(".model-detail .close-detail").click()
                expect(page.locator(".model-detail[open]")).to_have_count(0)
                wait_idle(page)
                print(
                    f"PASS Test 1 continuous workflow during scan (detail open {open_ms:.1f}ms)"
                )

                # --- Test 2: Stay on Recipes after force rescan (Mika Case 2) ---
                btn(page, "设置").click()
                btn(page, "强制重扫").click()
                expect(page.locator(".setup")).to_contain_text("正在扫描")
                btn(page, "组合配方").click()
                expect(page.locator(".recipe-card")).to_have_count(1, timeout=1000)
                expect(page.locator(".toast").last).to_contain_text(
                    "扫描完成", timeout=12000
                )
                page.wait_for_timeout(200)
                expect(page.locator("main h1").first).to_have_text("组合配方")
                print("PASS Test 2 stay on Recipes after force rescan completes")

                # --- Test 3: Detail open across scan completion (draft + scroll + copy + return flight) ---
                btn(page, "全部 LoRA").click()
                search.fill("Mist Temple")
                expect(page.locator(".card")).to_have_count(1)
                # Ensure card cover is decoded before opening Detail so flight activates.
                page.locator(
                    'button.card[title="A/Mist Temple.safetensors"] img'
                ).evaluate("async img => { if (!img.complete) await img.decode(); }")
                btn(page, "设置").click()
                btn(page, "强制重扫").click()
                btn(page, "全部 LoRA").click()
                expect(page.locator("header [role=status]")).to_contain_text("正在更新")

                page.evaluate(
                    """() => {
                      window.__flightCount = 0;
                      window.__flightObserver = new MutationObserver(recs => {
                        for (const r of recs) {
                          for (const n of r.addedNodes) {
                            if (n.matches?.('.image-flight')) window.__flightCount++;
                          }
                        }
                      });
                      window.__flightObserver.observe(document.body, { childList: true });
                    }"""
                )
                page.locator('button.card[title="A/Mist Temple.safetensors"]').click()
                expect(page.locator(".model-detail[open]")).to_be_visible()
                expect(page.locator(".model-detail .hero img")).to_be_visible()
                btn(page, "编辑").click()
                notes_field = page.get_by_label("备注", exact=True)
                notes_field.fill("unsaved draft across scan completion")
                notes_field.focus()
                # Scroll Detail AFTER entering edit mode (edit() resets scroll on open),
                # then verify scan completion does not jump Detail scroll or steal focus.
                scroll_before = page.evaluate(
                    """() => {
                      const d = document.querySelector('.model-detail[open]');
                      d.scrollTop = 200;
                      return d.scrollTop;
                    }"""
                )
                assert scroll_before >= 100, (
                    f"Expected scrollable detail, got {scroll_before}"
                )

                # Let the background force rescan finish while Detail + unsaved draft are open!
                wait_idle(page)
                expect(page.locator(".model-detail[open]")).to_be_visible()
                expect(notes_field).to_have_value(
                    "unsaved draft across scan completion"
                )
                expect(notes_field).to_be_focused()
                scroll_after = page.evaluate(
                    "() => document.querySelector('.model-detail[open]').scrollTop"
                )
                assert abs(scroll_after - scroll_before) < 2, (
                    f"Detail scroll jumped on scan completion: before={scroll_before}, after={scroll_after}"
                )

                # Cancel draft, verify Copy still works, and close Detail -> return flight runs!
                btn(page, "取消修改").click()
                page.locator(".model-detail .copy").first.click()
                expect(page.locator(".model-detail")).to_contain_text("已复制")
                before_close_flights = page.evaluate("() => window.__flightCount")
                page.locator(".model-detail .close-detail").click()
                expect(page.locator(".model-detail[open]")).to_have_count(0)
                after_close_flights = page.evaluate("() => window.__flightCount")
                assert after_close_flights > before_close_flights, (
                    f"Expected return flight after same-library rescan: before={before_close_flights}, after={after_close_flights}"
                )
                expect(
                    page.locator('button.card[title="A/Mist Temple.safetensors"]')
                ).to_be_focused()
                print(
                    "PASS Test 3 Detail across scan completion preserves draft, scroll, focus, copy & return flight"
                )

                # --- Test 3b: Long folder title row stability during & after rescan (<= 1px) ---
                search.fill("")
                btn(page, "设置").click()
                btn(page, "强制重扫").click()
                btn(page, "全部 LoRA").click()
                page.locator("aside .folder", has_text=LONG_FOLDER).click()
                expect(page.locator("header h1")).to_have_attribute(
                    "title", LONG_FOLDER
                )
                expect(page.locator(".card").first).to_be_visible()
                page.wait_for_function(
                    "() => /正在更新\\s+\\d+\\s*\\/\\s*360/.test(document.querySelector('header [role=status]')?.textContent || '')",
                    timeout=8000,
                )

                def title_metrics():
                    return page.evaluate(
                        """() => {
                          const y = (s) => document.querySelector(s).getBoundingClientRect().y;
                          const r = (s) => document.querySelector(s).getBoundingClientRect().right;
                          const st = document.querySelector('header [role=status]');
                          return {
                            searchY: y('.search'),
                            searchRight: r('.search'),
                            condY: y('.conditions'),
                            cardY: y('.card'),
                            statusClipped: st.scrollWidth > st.clientWidth,
                          };
                        }"""
                    )

                during_box = title_metrics()
                assert not during_box["statusClipped"], during_box
                wait_idle(page)
                after_box = title_metrics()
                assert abs(after_box["searchY"] - during_box["searchY"]) <= 1.0, (
                    during_box,
                    after_box,
                )
                assert (
                    abs(after_box["searchRight"] - during_box["searchRight"]) <= 1.0
                ), (during_box, after_box)
                assert abs(after_box["condY"] - during_box["condY"]) <= 1.0, (
                    during_box,
                    after_box,
                )
                assert abs(after_box["cardY"] - during_box["cardY"]) <= 1.0, (
                    during_box,
                    after_box,
                )
                print(
                    "PASS Test 3b long folder title bar has <=1px shift across scan completion"
                )

                # --- Test 5b: Mid-scan library switch + late stale response ---
                stale_polls = []
                btn(page, "设置").click()
                page.route("**/scan-tasks/*", stale_polls.append, times=1)
                with page.expect_request("**/scan-tasks/*"):
                    btn(page, "强制重扫").click()
                expect(page.locator(".setup")).to_contain_text("正在扫描")
                # Capture the real Library A poll response BEFORE switching to Library B,
                # then deliver it late AFTER Library B is active to prove zero cross-library leak.
                stale_route = stale_polls.pop()
                stale_resp = stale_route.fetch()
                # Input and switch button remain enabled during active scan!
                expect(page.locator(".setup input")).to_be_enabled()
                t_sw = time.perf_counter()
                page.locator(".setup input").fill(str(lib_b))
                page.locator(".setup .primary").click()
                expect(page.locator(".title b")).to_have_text("8", timeout=4000)
                sw_ms = (time.perf_counter() - t_sw) * 1000.0
                # Deliver the stale Library A response AFTER Library B is active.
                # If the client AbortController already aborted the in-flight poll on
                # switch, Playwright raises PlaywrightError — equally safe.
                with suppress(PlaywrightError):
                    stale_route.fulfill(response=stale_resp)
                page.wait_for_timeout(400)
                titles = page.locator(".card").evaluate_all(
                    "els => els.map(e => e.title)"
                )
                assert len(titles) == 8 and all(
                    t.startswith("Beta/BetaItem") for t in titles
                )
                print(
                    f"PASS Test 5b mid-scan library switch & late stale poll ({sw_ms:.1f}ms, zero leak)"
                )

                # --- Test 5c: Warm scan failure + retry recovery ---
                page.route(
                    "**/scan-tasks?force=1",
                    lambda r: r.fulfill(
                        status=503, json={"error": "Synthetic failure"}
                    ),
                    times=1,
                )
                btn(page, "设置").click()
                btn(page, "强制重扫").click()
                expect(page.locator(".banner.danger")).to_contain_text(
                    "仍显示上次扫描结果"
                )
                btn(page, "全部 LoRA").click()
                expect(page.locator(".card")).to_have_count(8)
                btn(page, "重试").click()
                expect(page.locator(".banner.danger")).to_have_count(0)
                expect(page.locator(".title b")).to_have_text("8")
                print("PASS Test 5c warm failure preserves gallery and retry recovers")
                assert not errors, errors
                context.close()

            # --- Test 4: Cold empty library first scan (progressive + unrelated nav + cold failure retry) ---
            with serve(state_cold, delay_ms=10.0) as (url, _app):
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(12000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(url)

                # First test cold scan failure -> no fake empty state, retry recovers!
                page.route(
                    "**/scan-tasks",
                    lambda r: r.fulfill(status=503, json={"error": "Cold fail"}),
                    times=1,
                )
                page.get_by_label("本机路径").fill(str(lib_a))
                page.locator(".setup .primary").click()
                expect(page.locator(".banner.danger")).to_be_visible()
                expect(page.locator(".empty")).to_have_count(0)

                # Retry cold scan -> progressive first batch appears BEFORE full completion!
                t0 = time.perf_counter()
                btn(page, "重试").click()
                page.locator(".card").first.wait_for(state="visible", timeout=5000)
                first_ms = (time.perf_counter() - t0) * 1000.0
                status_at_first = page.locator("header [role=status]").inner_text()
                assert "已就绪" in status_at_first or "后台扫描中" in status_at_first, (
                    status_at_first
                )
                expect(page.locator(".title-count")).to_contain_text("已载入")
                # User can navigate to unrelated Settings and back while cold scan runs!
                btn(page, "设置").click()
                expect(page.locator(".setup")).to_be_visible()
                btn(page, "全部 LoRA").click()
                # Open a card from the first progressive batch while scan is still running!
                page.locator(".card").first.click()
                expect(page.locator(".model-detail[open]")).to_be_visible(timeout=500)
                page.locator(".model-detail .close-detail").click()
                expect(page.locator(".model-detail[open]")).to_have_count(0)
                # Scroll down and ensure later progressive batches don't jump scroll to 0!
                page.locator(".scroll").evaluate("el => el.scrollTop = 320")
                wait_idle(page)
                expect(page.locator(".title b")).to_have_text("360")
                scroll_end = page.locator(".scroll").evaluate("el => el.scrollTop")
                assert scroll_end >= 200, (
                    f"Scroll jumped unexpectedly during progressive scan: {scroll_end}"
                )
                print(
                    f"PASS Test 4 cold empty library progressive scan (first batch {first_ms:.1f}ms)"
                )
                assert not errors, errors
                page.close()

            # --- Test 6: Close mid-scan & reopen with new files added on disk ---
            with serve(state_cold, delay_ms=10.0) as (url, _app):
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(12000)
                page.goto(url)
                expect(page.locator(".title b")).to_have_text("360")
                btn(page, "设置").click()
                btn(page, "强制重扫").click()
                expect(page.locator(".setup")).to_contain_text("正在扫描")
                page.close()
                # Context manager shuts down server right in the middle of force scan!

            # Add 20 new files while app is closed, then reopen with slow disk!
            for i in range(20):
                stem = lib_a / f"AddedAfterClose {i:02d}"
                hdr = json.dumps(
                    {"__metadata__": {"ss_base_model_version": "Flux"}}
                ).encode()
                stem.with_suffix(".safetensors").write_bytes(
                    len(hdr).to_bytes(8, "little") + hdr
                )

            with serve(state_cold, delay_ms=12.0) as (url, _app):
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(12000)
                t0 = time.perf_counter()
                page.goto(url)
                # Cached 360 models appear immediately before incremental 20-file scan finishes!
                page.locator(".card").first.wait_for(state="visible", timeout=3000)
                reopen_ms = (time.perf_counter() - t0) * 1000.0
                page.locator(".card").first.click()
                expect(page.locator(".model-detail[open]")).to_be_visible(timeout=500)
                page.locator(".model-detail .close-detail").click()
                expect(page.locator(".model-detail[open]")).to_have_count(0)
                wait_idle(page)
                expect(page.locator(".title b")).to_have_text("380")
                print(
                    f"PASS Test 6 close mid-scan & reopen cached-first ({reopen_ms:.1f}ms -> reconciled 380)"
                )
                page.close()

            # --- Test 7: Late completed scan response must NOT overwrite confirmed Detail edit/preview ---
            state_cons = tmp / "state_cons"
            lib_cons = tmp / "lib_cons"
            build_library(lib_cons, count=100)
            with serve(state_cons, delay_ms=8.0) as (url, app_cons):
                assert (
                    app_cons.test_client()
                    .post("/config", json={"lora_path": str(lib_cons)})
                    .status_code
                    == 200
                )
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(12000)
                page.goto(url)
                expect(page.locator(".title b")).to_have_text("100")
                wait_idle(page)

                held_done = []

                def hold_completed(route):
                    resp = route.fetch()
                    if not held_done and resp.json().get("status") == "completed":
                        held_done.append((route, resp))
                    else:
                        route.fulfill(response=resp)

                page.route("**/scan-tasks/*", hold_completed)
                btn(page, "设置").click()
                btn(page, "强制重扫").click()
                btn(page, "全部 LoRA").click()
                search_cons = page.locator("input[type=search]")
                search_cons.fill("Mist Temple")
                page.locator('button.card[title="A/Mist Temple.safetensors"]').click()
                btn(page, "编辑").click()
                for _ in range(120):
                    if held_done:
                        break
                    page.wait_for_timeout(50)
                assert held_done, "Expected completed scan response to be intercepted"

                # Save a confirmed trigger edit AFTER the scan already finished on the server.
                page.get_by_label("触发词", exact=True).fill("skylineQA")
                btn(page, "保存").click()
                expect(btn(page, "编辑")).to_be_visible()
                # Also swap preview while the stale completed scan response is still held!
                btn(page, "全部").click()
                page.locator(".drawer").get_by_title("下一张").click()
                btn(page, "设为主图").click()
                expect(page.locator(".strip .on[title]")).to_contain_text("主图")
                page.locator(".close-detail").click()
                search_cons.fill("skylineQA")
                expect(page.locator(".card")).to_have_count(1)
                active_img = page.locator(".card img:not(.retained)")
                expect(active_img).to_have_count(1)
                swapped_src_before = active_img.get_attribute("src")

                # Release the pre-edit completed scan response -> edit & preview swap must survive!
                held_done[0][0].fulfill(response=held_done[0][1])
                wait_idle(page)
                page.wait_for_timeout(300)
                expect(page.locator(".card")).to_have_count(1)
                assert active_img.get_attribute("src") == swapped_src_before
                print(
                    "PASS Test 7 stale completed scan preserves confirmed edit and preview swap"
                )
                page.close()

            # --- Test 8: Cross-window library switch during active long-poll (clean + draft protected) ---
            state_win = tmp / "state_win"
            with serve(state_win, delay_ms=10.0) as (url, app_win):
                assert (
                    app_win.test_client()
                    .post("/config", json={"lora_path": str(lib_cons)})
                    .status_code
                    == 200
                )
                win_a = browser.new_page(viewport={"width": 1440, "height": 900})
                win_b = browser.new_page(viewport={"width": 1440, "height": 900})
                win_a.set_default_timeout(12000)
                win_b.set_default_timeout(12000)
                win_a.goto(url)
                win_b.goto(url)
                expect(win_a.locator(".title b")).to_have_text("100")
                expect(win_b.locator(".title b")).to_have_text("100")
                wait_idle(win_a)
                wait_idle(win_b)

                # Sub-case A: Window A is scanning without draft -> Window B switches -> Window A gets 409 banner & clears old cards.
                btn(win_b, "设置").click()
                win_b.locator(".setup input").fill(str(lib_b))
                btn(win_a, "设置").click()
                poll_statuses = []
                win_a.on(
                    "response",
                    lambda r: (
                        poll_statuses.append(r.status)
                        if "/scan-tasks/" in r.url
                        else None
                    ),
                )
                btn(win_a, "强制重扫").click()
                btn(win_a, "全部 LoRA").click()
                expect(win_a.locator("header [role=status]")).to_contain_text(
                    "正在更新"
                )
                win_b.locator(".setup .primary").click()
                expect(win_b.locator(".title b")).to_have_text("8")
                expect(win_a.locator(".banner.danger")).to_contain_text("其他窗口")
                expect(win_a.locator(".card")).to_have_count(0)
                assert 409 in poll_statuses, poll_statuses

                # Window A clicks Retry -> cleanly adopts Library B (8 items).
                btn(win_a, "重试").click()
                expect(win_a.locator(".title b")).to_have_text("8")
                expect(win_a.locator(".banner.danger")).to_have_count(0)

                # Sub-case B: Switch both back to 100-model lib_cons so Window A's scan stays
                # active while holding an unsaved draft -> Window B switches to lib_b -> draft preserved!
                btn(win_b, "设置").click()
                win_b.locator(".setup input").fill(str(lib_cons))
                win_b.locator(".setup .primary").click()
                expect(win_b.locator(".title b")).to_have_text("100")
                wait_idle(win_b)
                win_a.goto(url)
                expect(win_a.locator(".title b")).to_have_text("100")
                wait_idle(win_a)

                btn(win_b, "设置").click()
                win_b.locator(".setup input").fill(str(lib_b))
                btn(win_a, "设置").click()
                btn(win_a, "强制重扫").click()
                btn(win_a, "全部 LoRA").click()
                win_a.locator(".card").first.click()
                btn(win_a, "编辑").click()
                draft_box = win_a.get_by_label("备注", exact=True)
                draft_box.fill("keep my draft on cross-window switch")
                win_b.locator(".setup .primary").click()
                expect(win_b.locator(".title b")).to_have_text("8")
                expect(win_a.locator(".banner.danger")).to_contain_text("其他窗口")
                expect(draft_box).to_have_value("keep my draft on cross-window switch")
                print(
                    "PASS Test 8 cross-window switch invalidates waiting poll (409) and protects drafts"
                )
                win_a.close()
                win_b.close()

            # --- Test 9: Move model while stale completed scan response is held in transit ---
            state_move = tmp / "state_move"
            lib_move = tmp / "lib_move"
            build_library(lib_move, count=100)
            with serve(state_move, delay_ms=8.0) as (url, app_move):
                assert (
                    app_move.test_client()
                    .post("/config", json={"lora_path": str(lib_move)})
                    .status_code
                    == 200
                )
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(12000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(url)
                expect(page.locator(".title b")).to_have_text("100")
                wait_idle(page)

                held_move = []

                def hold_move_completed(route):
                    resp = route.fetch()
                    if not held_move and resp.json().get("status") == "completed":
                        held_move.append((route, resp))
                    else:
                        route.fulfill(response=resp)

                page.route("**/scan-tasks/*", hold_move_completed)
                btn(page, "设置").click()
                btn(page, "强制重扫").click()
                btn(page, "全部 LoRA").click()
                search_move = page.locator("input[type=search]")
                search_move.fill("Mist Temple")
                page.locator('button.card[title="A/Mist Temple.safetensors"]').click()
                btn(page, "移动到").click()
                page.get_by_label("目标目录").select_option("B/nested")
                for _ in range(120):
                    if held_move:
                        break
                    page.wait_for_timeout(50)
                assert held_move, "Expected pre-move completed scan to be held"

                with page.expect_response("**/move-lora") as move_resp:
                    btn(page, "移动到此处").click()
                assert move_resp.value.status == 200
                dest_rel = "B/nested/Mist Temple.safetensors"
                assert (lib_move / dest_rel).exists() and not (
                    lib_move / "A/Mist Temple.safetensors"
                ).exists()
                expect(page.locator(".model-detail")).to_have_count(0)
                # Destination folder must immediately show the moved card (9 items, not 8).
                expect(page.locator(".title b")).to_have_text("9")
                expect(page.locator(f'button.card[title="{dest_rel}"]')).to_have_count(
                    1
                )

                # Release the delayed pre-move completed scan -> source must NOT resurrect!
                with suppress(PlaywrightError):
                    held_move[0][0].fulfill(response=held_move[0][1])
                wait_idle(page)
                page.wait_for_timeout(300)

                btn(page, "全部 LoRA").click()
                search_move.fill("Mist Temple")
                expect(page.locator(".card")).to_have_count(1)
                titles_move = page.locator(".card").evaluate_all(
                    "els => els.map(e => e.title)"
                )
                assert titles_move == [dest_rel], titles_move
                # Re-opening the moved card must load Detail cleanly from its new path.
                page.locator(f'button.card[title="{dest_rel}"]').click()
                expect(page.locator(".model-detail[open]")).to_be_visible()
                expect(page.locator(".model-detail")).to_contain_text("Mist Temple")
                page.locator(".model-detail .close-detail").click()
                expect(page.locator(".model-detail[open]")).to_have_count(0)
                assert not errors, errors
                print(
                    "PASS Test 9 move during held completed scan updates target folder, search & reopen cleanly"
                )
                page.close()

            # --- Test 10: Move model while a slow force rescan is actively running (before reading source) ---
            state_active = tmp / "state_active_move"
            lib_active = tmp / "lib_active_move"
            build_library(lib_active, count=100)
            with serve(state_active, delay_ms=45.0) as (url, app_active):
                assert (
                    app_active.test_client()
                    .post("/config", json={"lora_path": str(lib_active)})
                    .status_code
                    == 200
                )
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(15000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(url)
                expect(page.locator(".title b")).to_have_text("100", timeout=20000)
                wait_idle(page, timeout=20000)

                btn(page, "设置").click()
                btn(page, "强制重扫").click()
                btn(page, "全部 LoRA").click()
                search_active = page.locator("input[type=search]")
                search_active.fill("Mist Temple")
                page.locator('button.card[title="A/Mist Temple.safetensors"]').click()
                btn(page, "移动到").click()
                page.get_by_label("目标目录").select_option("B/nested")
                expect(page.locator("header [role=status]")).to_contain_text("正在更新")
                with page.expect_response("**/move-lora") as move_resp:
                    btn(page, "移动到此处").click()
                assert move_resp.value.status == 200
                dest_rel = "B/nested/Mist Temple.safetensors"
                assert (lib_active / dest_rel).exists() and not (
                    lib_active / "A/Mist Temple.safetensors"
                ).exists()
                wait_idle(page, timeout=25000)
                # Scan must complete without error and Detail must close automatically without manual recovery.
                expect(page.locator(".model-detail")).to_have_count(0)
                expect(page.locator(".banner.danger")).to_have_count(0)
                expect(page.locator(".title b")).to_have_text("9")
                expect(page.locator(f'button.card[title="{dest_rel}"]')).to_have_count(
                    1
                )

                btn(page, "全部 LoRA").click()
                search_active.fill("Mist Temple")
                expect(page.locator(".card")).to_have_count(1)
                titles_active = page.locator(".card").evaluate_all(
                    "els => els.map(e => e.title)"
                )
                assert titles_active == [dest_rel], titles_active
                page.locator(f'button.card[title="{dest_rel}"]').click()
                expect(page.locator(".model-detail[open] .hero img")).to_be_visible()
                expect(btn(page, "编辑")).to_be_enabled()
                page.locator(".model-detail .close-detail").click()
                expect(page.locator(".model-detail[open]")).to_have_count(0)
                assert not errors, errors
                print(
                    "PASS Test 10 move during active slow force scan completes cleanly without manual recovery"
                )
                page.close()

            browser.close()
    print("ALL DEA-1012 scan responsiveness browser checks PASSED")


if __name__ == "__main__":
    run()
