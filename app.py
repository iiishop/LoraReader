import argparse
import threading
import webbrowser

from werkzeug.serving import make_server

from lora_reader import PROJECT, create_app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", action="store_true")
    args = parser.parse_args()
    if not (PROJECT / "LoraReader/dist/index.html").is_file():
        parser.error(
            "Build the Vue client first (npm ci && npm run build in LoraReader)"
        )
    app = create_app()
    url = "http://127.0.0.1:5000"
    with make_server("127.0.0.1", 5000, app, threaded=True) as server:
        if args.browser:
            print(url, flush=True)
            webbrowser.open(url)
            server.serve_forever()
            return
        import webview

        window = webview.create_window("LoraReader", url, width=1280, height=840)

        def pick():
            selected = window.create_file_dialog(webview.FileDialog.FOLDER)
            return selected[0] if selected else ""

        app.config["PICK_FOLDER"] = pick
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            webview.start()
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
