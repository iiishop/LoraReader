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
        page.locator(".folder-item").click()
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


def run():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "library"
        (root / "A").mkdir(parents=True)
        for name in ["home", "A/fox"]:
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
                browser.close()
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    run()
