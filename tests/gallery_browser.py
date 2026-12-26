"""Run against the production Vue build and a temporary local Flask library."""

import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from lora_reader import create_app


def check_navigation(page, url, status, hold_root):
    page.goto(url)
    card = page.locator(".lora-item .name")
    expect(card).to_have_text("home")
    deferred = {}

    def hold(route):
        deferred[route.request.url] = route

    page.route("**/lora-files?path=A", hold)
    with page.expect_request("**/lora-files?path=A"):
        folder(page, "A").click()
    root_list = re.compile(r"/lora-files[?]path=%2F$")
    if hold_root:
        page.route(root_list, hold)
    with page.expect_request(root_list) as latest:
        page.locator(".back-item").click()
    if not hold_root:
        expect(card).to_have_text("home")
    expect(page.locator(".back-item")).to_have_count(0)
    route = deferred.pop(url + "/lora-files?path=A")
    response = route.fetch()
    assert response.json()["lora_files"][0]["name"] == "fox.safetensors"
    with page.expect_request_finished(lambda req: req.url.endswith("path=A")):
        route.fulfill(response=response, status=status)
    # Allow Vue to flush the completed response before observing the next state.
    page.evaluate(
        "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )
    if hold_root:
        expect(page.locator(".lora-viewer .loading")).to_be_visible()
        deferred.pop(latest.value.url).continue_()
    page.wait_for_load_state("networkidle")
    expect(page.locator(".lora-viewer .error")).to_have_count(0)
    expect(card).to_have_text("home")


def folder(page, name):
    return page.locator(".folder-item").filter(has_text=name)


def check_folder_mode(page, url, root, scenario):
    cards = page.locator(".lora-item .name")
    mode = page.locator(".view-all-btn")
    path = page.locator(".current-path")
    held = []
    initial = scenario == "first load"
    target = re.compile(
        r"/folders[?]path=(?:%2F)?$" if initial else r"/folders[?]path=A$"
    )
    if scenario != "settings":
        page.route(target, lambda route: held.append(route), times=1)
    if initial:
        with page.expect_request(target):
            page.goto(url)
    else:
        page.goto(url)
    expect(cards).to_have_text("home")
    if not initial and scenario != "settings":
        with page.expect_request(target):
            folder(page, "A").click()
    if scenario == "unmount":
        page.get_by_text("设置", exact=True).click()
        expect(mode).to_have_count(0)
        page.get_by_text("Lora 预览", exact=True).click()
        expect(folder(page, "B")).to_be_visible()
    elif scenario == "newer B":
        folder(page, "B").click()
        expect(cards).to_have_text("bee")
    else:
        mode.click()
        expect(cards).to_have_count(3)
        if scenario == "settings":
            page.get_by_text("设置", exact=True).click()
            expect(mode).to_have_count(0)
            page.get_by_text("Lora 预览", exact=True).click()
            expect(mode).to_have_text("返回文件夹视图")
            expect(cards).to_have_count(3)
        mode.click()
        expect(cards).to_have_text("home")
        expect(path).to_have_text("当前路径: /")
        if initial:
            expect(folder(page, "B")).to_be_visible()
    if scenario != "settings":
        assert len(held) == 1
        route = held.pop()
        missing = scenario == "late 404"
        if missing:
            (root / "A").rename(root / "C")
        try:
            response = route.fetch()
            assert response.status == (404 if missing else 200)
            with page.expect_request_finished(lambda req: req.url == route.request.url):
                route.fulfill(response=response)
            page.wait_for_load_state("networkidle")
        finally:
            if missing:
                (root / "C").rename(root / "A")
    expect(page.locator(".folder-list .error")).to_have_count(0)
    if scenario != "newer B":
        expect(path).to_have_text("当前路径: /")
        expect(cards).to_have_text("home")
        if scenario == "settings":
            folder(page, "A").click()
            expect(path).to_have_text("当前路径: A")
            expect(cards).to_have_text("fox")
            mode.click()
            expect(cards).to_have_count(3)
            mode.click()
            expect(cards).to_have_text("fox")
            page.locator(".back-item").click()
        folder(page, "B").click()
    expect(path).to_have_text("当前路径: B")
    expect(cards).to_have_text("bee")


def run():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "library"
        (root / "A").mkdir(parents=True)
        (root / "B").mkdir()
        for name in ["home", "A/fox", "B/bee"]:
            (root / (name + ".safetensors")).write_bytes(
                (8).to_bytes(8, "little") + b"{}      "
            )
        app = create_app(Path(tmp) / "state")
        assert (
            app.test_client().post("/config", json={"lora_path": str(root)}).status_code
            == 200
        )
        with make_server("127.0.0.1", 0, app, threaded=True) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
                for status, hold_root in [(200, False), (500, False), (200, True)]:
                    page = browser.new_page()
                    check_navigation(
                        page,
                        f"http://127.0.0.1:{server.server_port}",
                        status,
                        hold_root,
                    )
                    page.close()
                    print("PASS delayed response", status, "root pending", hold_root)
                failures = []
                for scenario in (
                    "late 200",
                    "late 404",
                    "first load",
                    "settings",
                    "newer B",
                    "unmount",
                ):
                    page = browser.new_page()
                    try:
                        check_folder_mode(
                            page,
                            f"http://127.0.0.1:{server.server_port}",
                            root,
                            scenario,
                        )
                        print("PASS", scenario)
                    except AssertionError as error:
                        print("FAIL", scenario, *str(error).splitlines()[:2])
                        failures.append(scenario)
                    finally:
                        page.close()
                browser.close()
                assert not failures, failures
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    run()
