"""Backend concurrency, cancellation, reconciliation and persistence tests for ScanTaskManager."""

from __future__ import annotations

import json
import logging
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image, PngImagePlugin
from werkzeug.serving import make_server

from lora_reader import create_app, index
from lora_reader.safetensors_meta import read_header as real_read_header


def _write_model(path: Path, family: str = "Flux", trigger: str = "mist") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = json.dumps(
        {
            "__metadata__": {
                "ss_base_model_version": family,
                "ss_trigger_words": trigger,
            }
        }
    ).encode()
    path.write_bytes(len(header).to_bytes(8, "little") + header)


def _write_preview(path: Path, text: str = "sunrise\nSteps: 20, Seed: 7") -> None:
    img = Image.new("RGB", (64, 80), color=(80, 120, 160))
    meta = PngImagePlugin.PngInfo()
    meta.add_text("parameters", text)
    img.save(path, pnginfo=meta)


def _build_library(root: Path, count: int, prefix: str = "Model") -> None:
    (root / "A").mkdir(parents=True, exist_ok=True)
    for i in range(count):
        folder = root / "A" if i % 2 == 0 else root
        stem = folder / f"{prefix}_{i:03d}"
        _write_model(stem.with_suffix(".safetensors"), trigger=f"{prefix}_tag_{i:03d}")
        if i < 4:
            _write_preview(stem.with_suffix(".png"))
    combo = root / "LoraCombine" / "c1"
    combo.mkdir(parents=True, exist_ok=True)
    (combo / "config.json").write_text(
        json.dumps(
            {
                "name": "Pair",
                "loras": [{"rel_path": f"A/{prefix}_000.safetensors", "weight": 0.8}],
            }
        )
    )
    _write_preview(combo / "preview.png")


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict | list]:
    data = json.dumps(body).encode() if body is not None else None
    req_headers = dict(headers or {})
    if data is not None:
        req_headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=req_headers, method=method)
    try:
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode())
    except HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


@contextmanager
def _live_server(state: Path):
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


def _wait_task(
    base_url: str, job_id: str, library_id: str, timeout: float = 10.0
) -> dict:
    deadline = time.monotonic() + timeout
    since = -1
    last: dict = {}
    while time.monotonic() < deadline:
        code, data = _http_json(
            f"{base_url}/api/scan-tasks/{job_id}?since={since}&wait=100",
            headers={"X-Library-Id": library_id},
        )
        assert code == 200 and isinstance(data, dict)
        last = data
        since = max(since, data["snapshot_version"])
        if data["status"] != "running":
            return data
    raise AssertionError(f"Task did not finish in {timeout}s: {last}")


def test_slow_scan_does_not_block_reads_clicks_recipes_or_detail(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    state = tmp_path / "state"
    _build_library(root, 140)

    def slow_read(path):
        time.sleep(0.015)
        return real_read_header(path)

    monkeypatch.setattr(index, "read_header", slow_read)

    with _live_server(state) as (url, _app):
        code, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        assert code == 200
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}

        code, started = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        assert code == 200 and started["status"] == "running"
        job_id = started["job_id"]

        # While the slow scan is actively running (~1.1s), interactive endpoints must
        # respond promptly without waiting behind library.lock.
        t0 = time.perf_counter()
        c_prev, prev_data = _http_json(
            f"{url}/api/previews?path=A&name=Model_000", headers=hdr
        )
        c_info, info_data = _http_json(
            f"{url}/api/png-info?path=A&file=Model_000.png", headers=hdr
        )
        c_click, click_data = _http_json(
            f"{url}/api/lora-click",
            method="POST",
            body={"lora_name": "Model_000.safetensors"},
            headers=hdr,
        )
        c_rec, rec_data = _http_json(f"{url}/api/lora-combinations", headers=hdr)
        c_dir, dir_data = _http_json(f"{url}/api/folders?path=", headers=hdr)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert c_prev == 200 and len(prev_data["items"]) == 1
        assert c_info == 200 and info_data["steps"] == 20
        assert c_click == 200 and click_data["global_clicks"] == 1
        assert c_rec == 200 and len(rec_data) == 1
        assert c_dir == 200 and "A" in dir_data["folders"]
        assert elapsed_ms < 450, (
            f"Interactive calls blocked during scan: {elapsed_ms}ms"
        )

        # Scan should still be running or finish with the recorded click intact.
        done = _wait_task(url, job_id, lib_id)
        assert done["status"] == "completed"
        assert done["ready_count"] == 140
        m0 = next(
            x for x in done["lora_files"] if x["rel_path"] == "A/Model_000.safetensors"
        )
        assert m0["global_clicks"] == 1
        assert m0["cover_stamps"]


def test_progressive_cold_scan_publishes_first_batch_before_completion(
    tmp_path, monkeypatch
):
    root = tmp_path / "cold"
    state = tmp_path / "state"
    _build_library(root, 150)

    def slow_read(path):
        time.sleep(0.012)
        return real_read_header(path)

    monkeypatch.setattr(index, "read_header", slow_read)

    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}
        _, started = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert started["has_cached"] is False
        job_id = started["job_id"]

        saw_partial = False
        since = started["snapshot_version"]
        deadline = time.monotonic() + 10.0
        final = None
        while time.monotonic() < deadline:
            code, data = _http_json(
                f"{url}/api/scan-tasks/{job_id}?since={since}&wait=50", headers=hdr
            )
            assert code == 200
            if data["snapshot_version"] > since:
                since = data["snapshot_version"]
                if data["status"] == "running" and data.get("lora_files"):
                    saw_partial = True
                    assert data["partial"] is True
                    assert 0 < len(data["lora_files"]) < 150
            if data["status"] != "running":
                final = data
                break
        assert saw_partial, "Expected progressive partial batch before full completion"
        assert final and final["status"] == "completed"
        assert final["partial"] is False
        assert len(final["lora_files"]) == 150


def test_duplicate_scan_deduplicates_and_force_supersedes(tmp_path, monkeypatch):
    root = tmp_path / "dup"
    state = tmp_path / "state"
    _build_library(root, 80)

    def slow_read(path):
        time.sleep(0.015)
        return real_read_header(path)

    monkeypatch.setattr(index, "read_header", slow_read)

    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}

        _, first = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        _, second = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert second["job_id"] == first["job_id"]

        # Explicit force scan cleanly supersedes non-force scan.
        _, forced = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        assert forced["job_id"] != first["job_id"]
        _, old_status = _http_json(
            f"{url}/api/scan-tasks/{first['job_id']}", headers=hdr
        )
        assert old_status["status"] == "cancelled"
        assert old_status.get("superseded_by") == forced["job_id"]

        # A duplicate force request attaches to the active force scan.
        _, forced_dup = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        assert forced_dup["job_id"] == forced["job_id"]

        done = _wait_task(url, forced["job_id"], lib_id)
        assert done["status"] == "completed"
        assert len({x["rel_path"] for x in done["lora_files"]}) == 80


def test_mid_scan_library_switch_cancels_old_and_prevents_leak(tmp_path, monkeypatch):
    lib_a = tmp_path / "lib_a"
    lib_b = tmp_path / "lib_b"
    state = tmp_path / "state"
    _build_library(lib_a, 140, prefix="Alpha")
    _build_library(lib_b, 6, prefix="Beta")

    def slow_read(path):
        time.sleep(0.02 if "Alpha" in path.name else 0.001)
        return real_read_header(path)

    monkeypatch.setattr(index, "read_header", slow_read)

    with _live_server(state) as (url, _app):
        _, cfg_a = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(lib_a)}
        )
        lib_a_id = cfg_a["library_id"]
        _, task_a = _http_json(
            f"{url}/api/scan-tasks",
            method="POST",
            body={"force": True},
            headers={"X-Library-Id": lib_a_id},
        )
        assert task_a["status"] == "running"

        # Switch to Library B while Library A is still mid-scan.
        t0 = time.perf_counter()
        code, cfg_b = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(lib_b)}
        )
        switch_ms = (time.perf_counter() - t0) * 1000.0
        assert code == 200 and switch_ms < 300
        lib_b_id = cfg_b["library_id"]

        # Polling Library A's task with old library header must return 409.
        c_stale, stale_body = _http_json(
            f"{url}/api/scan-tasks/{task_a['job_id']}",
            headers={"X-Library-Id": lib_a_id},
        )
        assert c_stale == 409 and stale_body["error"] == "Library changed"

        _, task_b = _http_json(
            f"{url}/api/scan-tasks",
            method="POST",
            body={"force": False},
            headers={"X-Library-Id": lib_b_id},
        )
        done_b = _wait_task(url, task_b["job_id"], lib_b_id)
        assert done_b["status"] == "completed"
        assert len(done_b["lora_files"]) == 6
        assert all("Beta_" in x["name"] for x in done_b["lora_files"])


def test_mutation_during_scan_is_reconciled_on_commit(tmp_path, monkeypatch):
    root = tmp_path / "mut"
    state = tmp_path / "state"
    _build_library(root, 100)

    def slow_read(path):
        time.sleep(0.012)
        return real_read_header(path)

    monkeypatch.setattr(index, "read_header", slow_read)

    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}
        _, task = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        # Wait until first batch (including A/Model_000) has already been prepared.
        time.sleep(0.2)
        c_upd, upd = _http_json(
            f"{url}/api/update-config",
            method="POST",
            body={
                "path": "A",
                "lora_name": "Model_000",
                "config": {"notes": "edited_mid_scan", "activation_text": "fresh_tag"},
                "expected": {"notes": None, "activation_text": "Model_tag_000"},
            },
            headers=hdr,
        )
        assert c_upd == 200 and upd["status"] == "success"

        done = _wait_task(url, task["job_id"], lib_id)
        assert done["status"] == "completed"
        m0 = next(
            x for x in done["lora_files"] if x["rel_path"] == "A/Model_000.safetensors"
        )
        assert m0["config"]["notes"] == "edited_mid_scan"
        assert m0["config"]["activation_text"] == "fresh_tag"

        # Verify SQLite FTS5 also indexed the reconciled edit.
        c_q, q_data = _http_json(
            f"{url}/api/scan-all-loras?q=edited_mid_scan", headers=hdr
        )
        assert c_q == 200 and len(q_data["lora_files"]) == 1


def test_scan_failure_preserves_index_and_recovers_on_retry(tmp_path, monkeypatch):
    root = tmp_path / "fail"
    state = tmp_path / "state"
    _build_library(root, 20)

    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}
        _, initial = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert _wait_task(url, initial["job_id"], lib_id)["status"] == "completed"

        def failing_read(path):
            if "Model_010" in path.name:
                raise OSError("synthetic disk error")
            return real_read_header(path)

        with monkeypatch.context() as m:
            m.setattr(index, "read_header", failing_read)
            _, failed_start = _http_json(
                f"{url}/api/scan-tasks",
                method="POST",
                body={"force": True},
                headers=hdr,
            )
            assert failed_start["has_cached"] is True
            assert len(failed_start["lora_files"]) == 20
            failed = _wait_task(url, failed_start["job_id"], lib_id)
            assert failed["status"] == "failed"
            assert failed["phase"] == "error"
            assert "File operation failed" in failed["error"]

        # Retry succeeds after fault clears and preserves all 20 items.
        _, retried = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        done = _wait_task(url, retried["job_id"], lib_id)
        assert done["status"] == "completed"
        assert len(done["lora_files"]) == 20


def test_shutdown_mid_scan_and_reopen_uses_cached_snapshot(tmp_path, monkeypatch):
    root = tmp_path / "reopen"
    state = tmp_path / "state"
    _build_library(root, 90)

    # First run builds SQLite + .snapshot.json cleanly.
    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}
        _, task = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert _wait_task(url, task["job_id"], lib_id)["status"] == "completed"

        # Start a slow force rescan and shut down the server mid-scan!
        def slow_read(path):
            time.sleep(0.02)
            return real_read_header(path)

        monkeypatch.setattr(index, "read_header", slow_read)
        _, running = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        assert running["status"] == "running"
        t_shut = time.perf_counter()
    shutdown_ms = (time.perf_counter() - t_shut) * 1000.0
    assert shutdown_ms < 2000, f"Shutdown hung during active scan: {shutdown_ms}ms"

    # Reopen a fresh server on the same state directory (still slow disk!).
    with _live_server(state) as (url, _app):
        _, cfg2 = _http_json(f"{url}/api/config")
        assert cfg2["lora_path"] == str(root)
        hdr2 = {"X-Library-Id": cfg2["library_id"]}
        t0 = time.perf_counter()
        code, reopened = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr2
        )
        reopen_ms = (time.perf_counter() - t0) * 1000.0
        assert code == 200
        assert reopen_ms < 300
        assert reopened["has_cached"] is True
        assert len(reopened["lora_files"]) == 90
        done = _wait_task(url, reopened["job_id"], cfg2["library_id"])
        assert done["status"] == "completed"
        assert len(done["lora_files"]) == 90


def test_long_poll_returns_409_when_another_window_switches_library(
    tmp_path, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor

    lib_a = tmp_path / "win_a"
    lib_b = tmp_path / "win_b"
    state = tmp_path / "state"
    _build_library(lib_a, 100, prefix="Alpha")
    _build_library(lib_b, 4, prefix="Beta")

    def slow_read(path):
        time.sleep(0.015 if "Alpha" in path.name else 0.001)
        return real_read_header(path)

    monkeypatch.setattr(index, "read_header", slow_read)

    with _live_server(state) as (url, _app):
        _, cfg_a = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(lib_a)}
        )
        lib_a_id = cfg_a["library_id"]
        _, started = _http_json(
            f"{url}/api/scan-tasks",
            method="POST",
            body={"force": True},
            headers={"X-Library-Id": lib_a_id},
        )
        job_id = started["job_id"]
        since = started["snapshot_version"]
        # Wait until discovery finishes and indexing begins so the next wait=250
        # long-poll blocks inside cond.wait() while Window B switches libraries.
        for _ in range(40):
            c_st, st = _http_json(
                f"{url}/api/scan-tasks/{job_id}?since={since}&wait=50",
                headers={"X-Library-Id": lib_a_id},
            )
            assert c_st == 200
            since = max(since, st["snapshot_version"])
            if st["phase"] == "indexing":
                break

        # Start a waiting long-poll from Window A, then switch libraries from Window B
        # while Window A is blocked inside cond.wait().
        with ThreadPoolExecutor(max_workers=1) as pool:
            poll_future = pool.submit(
                _http_json,
                f"{url}/api/scan-tasks/{job_id}?since={since}&wait=250",
                headers={"X-Library-Id": lib_a_id},
            )
            time.sleep(0.04)
            c_sw, _ = _http_json(
                f"{url}/api/config", method="POST", body={"lora_path": str(lib_b)}
            )
            assert c_sw == 200
            code, body = poll_future.result(timeout=5)
        assert code == 409 and body == {"error": "Library changed"}


def test_mutation_seq_advances_across_edits_and_snapshots(tmp_path):
    root = tmp_path / "seq"
    state = tmp_path / "state"
    _build_library(root, 6)

    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}
        _, t1 = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        done1 = _wait_task(url, t1["job_id"], lib_id)
        assert done1["mutation_seq"] == 0

        req = Request(
            f"{url}/api/update-config",
            data=json.dumps(
                {
                    "path": "A",
                    "lora_name": "Model_000",
                    "config": {"activation_text": "skylineQA"},
                    "expected": {"activation_text": "Model_tag_000"},
                }
            ).encode(),
            headers={**hdr, "Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            assert resp.headers.get("X-Mutation-Seq") == "1"

        c_prev, snap = _http_json(
            f"{url}/api/previews?path=A&name=Model_000", headers=hdr
        )
        assert c_prev == 200 and snap["mutation_seq"] == 1

        # A scan started after an unpersisted edit skips the stale pre-edit cached snapshot.
        _, t2 = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert t2["has_cached"] is False
        assert "lora_files" not in t2
        assert t2["mutation_seq"] == 1
        done2 = _wait_task(url, t2["job_id"], lib_id)
        assert done2["mutation_seq"] == 1

        # Once committed, the persisted snapshot matches mutation_seq=1 and is served warm.
        _, t3 = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert t3["has_cached"] is True
        assert t3["mutation_seq"] == 1
        assert _wait_task(url, t3["job_id"], lib_id)["mutation_seq"] == 1


def test_fresh_scan_after_move_and_external_change(tmp_path, monkeypatch):
    root = tmp_path / "fresh"
    state = tmp_path / "state"
    _build_library(root, 80)
    (root / "B" / "nested").mkdir(parents=True, exist_ok=True)

    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}
        _, init = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert _wait_task(url, init["job_id"], lib_id)["status"] == "completed"

        # Case 1: Move model and request fresh refresh with min_mutation_seq.
        move_req = Request(
            f"{url}/api/move-lora",
            data=json.dumps(
                {
                    "sourcePath": "A",
                    "targetPath": "B/nested",
                    "loraName": "Model_000",
                }
            ).encode(),
            headers={**hdr, "Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(move_req, timeout=5) as resp:
            assert resp.status == 200
            move_seq = int(resp.headers["X-Mutation-Seq"])
            assert move_seq >= 2

        _, fresh_task = _http_json(
            f"{url}/api/scan-tasks",
            method="POST",
            body={"force": False, "fresh": True, "min_mutation_seq": move_seq},
            headers=hdr,
        )
        assert fresh_task["has_cached"] is False
        assert fresh_task["partial"] is False
        assert "lora_files" not in fresh_task
        done_move = _wait_task(url, fresh_task["job_id"], lib_id)
        assert done_move["status"] == "completed"
        assert done_move["mutation_seq"] >= move_seq
        rels = {x["rel_path"] for x in done_move["lora_files"]}
        assert "B/nested/Model_000.safetensors" in rels
        assert "A/Model_000.safetensors" not in rels

        # Case 2: External file addition while a scan is active -> fresh=True without
        # min_mutation_seq supersedes the running scan and discovers the new file.
        def slow_read(path):
            time.sleep(0.015)
            return real_read_header(path)

        monkeypatch.setattr(index, "read_header", slow_read)
        _, running = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        time.sleep(0.15)
        _write_model(root / "B" / "nested" / "ExternalNew.safetensors", trigger="ext")
        _, ext_fresh = _http_json(
            f"{url}/api/scan-tasks",
            method="POST",
            body={"force": False, "fresh": True},
            headers=hdr,
        )
        assert ext_fresh["job_id"] != running["job_id"]
        assert ext_fresh["force"] is True
        done_ext = _wait_task(url, ext_fresh["job_id"], lib_id)
        assert done_ext["status"] == "completed"
        assert any(
            x["rel_path"] == "B/nested/ExternalNew.safetensors"
            for x in done_ext["lora_files"]
        )


def _post_move(url: str, hdr: dict[str, str], src: str, dst: str, name: str) -> int:
    req = Request(
        f"{url}/api/move-lora",
        data=json.dumps(
            {"sourcePath": src, "targetPath": dst, "loraName": name}
        ).encode(),
        headers={**hdr, "Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=5) as resp:
        assert resp.status == 200
        return int(resp.headers["X-Mutation-Seq"])


def test_move_during_walk_stage_reconciles_cleanly(tmp_path, monkeypatch):
    """Stage 1 (walking): file disappears after os.walk lists it, before lstat()."""
    from lora_reader import scan_tasks as scan_tasks_mod

    root = tmp_path / "walk_move"
    state = tmp_path / "state"
    _build_library(root, 40)
    (root / "B" / "nested").mkdir(parents=True, exist_ok=True)

    real_walk = scan_tasks_mod.os.walk
    entered_a = Event()
    move_done = Event()
    intercept = {"active": False}

    def gated_walk(top, *args, **kwargs):
        for current_dir, dirs, names in real_walk(top, *args, **kwargs):
            if (
                intercept["active"]
                and Path(current_dir) == root / "A"
                and "Model_000.safetensors" in names
            ):
                entered_a.set()
                assert move_done.wait(timeout=5.0)
            yield current_dir, dirs, names

    monkeypatch.setattr(scan_tasks_mod.os, "walk", gated_walk)

    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}
        _, init = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert _wait_task(url, init["job_id"], lib_id)["status"] == "completed"

        intercept["active"] = True
        _, running = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        assert entered_a.wait(timeout=5.0)
        move_seq = _post_move(url, hdr, "A", "B/nested", "Model_000")
        _, attached = _http_json(
            f"{url}/api/scan-tasks",
            method="POST",
            body={"force": False, "fresh": True, "min_mutation_seq": move_seq},
            headers=hdr,
        )
        assert attached["job_id"] == running["job_id"]
        move_done.set()
        done = _wait_task(url, attached["job_id"], lib_id)
        assert done["status"] == "completed"
        assert done["mutation_seq"] >= move_seq
        rels = {x["rel_path"] for x in done["lora_files"]}
        assert len(rels) == 40
        assert "B/nested/Model_000.safetensors" in rels
        assert "A/Model_000.safetensors" not in rels


def test_move_before_source_read_and_mid_chunk_race_reconciles_cleanly(
    tmp_path, monkeypatch
):
    """Stage 2 (before reading source): both proactive skip and exact mid-chunk FileNotFoundError."""
    root = tmp_path / "unread_move"
    state = tmp_path / "state"
    # 120 models -> root has 60 models (first batch 48 + second batch 12), A/ has 60 models
    # so A/Model_000 is queued in a later chunk (shallow-first) and A/Model_002 can be paused mid-chunk.
    _build_library(root, 120)
    (root / "B" / "nested").mkdir(parents=True, exist_ok=True)

    pause_root = Event()
    release_root = Event()
    pause_mid_chunk = Event()
    release_mid_chunk = Event()
    stage = {"mode": "idle"}

    def controlled_read(path: Path):
        if (
            stage["mode"] == "proactive"
            and path.parent == root
            and not pause_root.is_set()
        ):
            pause_root.set()
            assert release_root.wait(timeout=5.0)
        elif (
            stage["mode"] == "mid_chunk"
            and path.parent == root / "A"
            and path.name == "Model_002.safetensors"
            and not pause_mid_chunk.is_set()
        ):
            pause_mid_chunk.set()
            assert release_mid_chunk.wait(timeout=5.0)
        return real_read_header(path)

    monkeypatch.setattr(index, "read_header", controlled_read)

    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}
        _, init = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert _wait_task(url, init["job_id"], lib_id)["status"] == "completed"

        # Subcase A: move A/Model_000 while Phase 2 is still reading root chunk (before A/ chunk starts).
        stage["mode"] = "proactive"
        _, run_a = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        assert pause_root.wait(timeout=5.0)
        seq_a = _post_move(url, hdr, "A", "B/nested", "Model_000")
        _, attached_a = _http_json(
            f"{url}/api/scan-tasks",
            method="POST",
            body={"force": False, "fresh": True, "min_mutation_seq": seq_a},
            headers=hdr,
        )
        assert attached_a["job_id"] == run_a["job_id"]
        assert "lora_files" not in attached_a
        release_root.set()
        done_a = _wait_task(url, attached_a["job_id"], lib_id)
        assert done_a["status"] == "completed"
        assert done_a["mutation_seq"] >= seq_a
        rels_a = {x["rel_path"] for x in done_a["lora_files"]}
        assert len(rels_a) == 120
        assert "B/nested/Model_000.safetensors" in rels_a
        assert "A/Model_000.safetensors" not in rels_a

        # Subcase B: move A/Model_002 AFTER active_chunk passed exists() and entered index.prepare_all().
        stage["mode"] = "mid_chunk"
        _, run_b = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        assert pause_mid_chunk.wait(timeout=5.0)
        seq_b = _post_move(url, hdr, "A", "B/nested", "Model_002")
        _, attached_b = _http_json(
            f"{url}/api/scan-tasks",
            method="POST",
            body={"force": False, "fresh": True, "min_mutation_seq": seq_b},
            headers=hdr,
        )
        assert attached_b["job_id"] == run_b["job_id"]
        assert "lora_files" not in attached_b
        release_mid_chunk.set()
        done_b = _wait_task(url, attached_b["job_id"], lib_id)
        assert done_b["status"] == "completed"
        assert done_b["mutation_seq"] >= seq_b
        rels_b = {x["rel_path"] for x in done_b["lora_files"]}
        assert len(rels_b) == 120
        assert "B/nested/Model_002.safetensors" in rels_b
        assert "A/Model_002.safetensors" not in rels_b


def test_move_after_source_already_read_reconciles_without_reparsing_folder(
    tmp_path, monkeypatch
):
    """Stage 3 (after source read): removes stale prepared entry and reuses fresh headers in Phase 3."""
    root = tmp_path / "post_read_move"
    state = tmp_path / "state"
    _build_library(root, 40)
    (root / "B" / "nested").mkdir(parents=True, exist_ok=True)
    # Place a sentinel file deeper so Phase 2 pauses AFTER A/Model_000 & A/Model_002 are read.
    _write_model(root / "B" / "nested" / "Z_Last.safetensors", trigger="z_last")

    source_read = Event()
    pause_last = Event()
    release_last = Event()
    reads: dict[str, int] = {}
    armed = {"on": False}

    def tracking_read(path: Path):
        rel = path.relative_to(root).as_posix()
        if armed["on"]:
            reads[rel] = reads.get(rel, 0) + 1
            if rel == "B/nested/Z_Last.safetensors" and not pause_last.is_set():
                assert source_read.wait(timeout=5.0)
                pause_last.set()
                assert release_last.wait(timeout=5.0)
        result = real_read_header(path)
        if armed["on"] and rel == "A/Model_000.safetensors":
            source_read.set()
        return result

    monkeypatch.setattr(index, "read_header", tracking_read)

    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}
        _, init = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert _wait_task(url, init["job_id"], lib_id)["status"] == "completed"

        armed["on"] = True
        _, run = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        assert pause_last.wait(timeout=5.0)
        move_seq = _post_move(url, hdr, "A", "B/nested", "Model_000")
        release_last.set()

        done = _wait_task(url, run["job_id"], lib_id)
        assert done["status"] == "completed"
        assert done["mutation_seq"] >= move_seq
        rels = {x["rel_path"] for x in done["lora_files"]}
        assert len(rels) == 41
        assert "B/nested/Model_000.safetensors" in rels
        assert "A/Model_000.safetensors" not in rels
        # Surviving sibling in A/ was already force-parsed in Phase 2 and must not be re-parsed in Phase 3.
        assert reads.get("A/Model_002.safetensors") == 1


def test_genuine_disk_errors_still_fail_scan_and_are_not_masked(tmp_path, monkeypatch):
    """Real PermissionError or unmutated/existing FileNotFoundError must still fail the scan."""
    root = tmp_path / "real_errors"
    state = tmp_path / "state"
    _build_library(root, 12)
    (root / "B" / "nested").mkdir(parents=True, exist_ok=True)

    with _live_server(state) as (url, _app):
        _, cfg = _http_json(
            f"{url}/api/config", method="POST", body={"lora_path": str(root)}
        )
        lib_id = cfg["library_id"]
        hdr = {"X-Library-Id": lib_id}
        _, init = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": False}, headers=hdr
        )
        assert _wait_task(url, init["job_id"], lib_id)["status"] == "completed"

        # Case 1: PermissionError fails scan cleanly.
        def perm_error(path: Path):
            if path.name == "Model_004.safetensors":
                raise PermissionError("access denied")
            return real_read_header(path)

        monkeypatch.setattr(index, "read_header", perm_error)
        _, t_perm = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        failed_perm = _wait_task(url, t_perm["job_id"], lib_id)
        assert failed_perm["status"] == "failed"
        assert "File operation failed" in failed_perm["error"]

        # Case 2: Unmutated FileNotFoundError (no concurrent mutation) fails scan cleanly.
        def bogus_fnf(path: Path):
            if path.name == "Model_004.safetensors":
                raise FileNotFoundError("unexpected read failure")
            return real_read_header(path)

        monkeypatch.setattr(index, "read_header", bogus_fnf)
        _, t_fnf = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        failed_fnf = _wait_task(url, t_fnf["job_id"], lib_id)
        assert failed_fnf["status"] == "failed"
        assert "File operation failed" in failed_fnf["error"]

        # Case 3: Even after an unrelated move in folder A/, a synthetic FileNotFoundError
        # on an existing file must NOT be masked because path.exists() is still True.
        pause_a = Event()
        release_a = Event()

        def existing_fnf_after_move(path: Path):
            if path.name == "Model_004.safetensors":
                if not pause_a.is_set():
                    pause_a.set()
                    assert release_a.wait(timeout=5.0)
                raise FileNotFoundError("existing file read error")
            return real_read_header(path)

        monkeypatch.setattr(index, "read_header", existing_fnf_after_move)
        _, t_existing = _http_json(
            f"{url}/api/scan-tasks", method="POST", body={"force": True}, headers=hdr
        )
        assert pause_a.wait(timeout=5.0)
        _post_move(url, hdr, "A", "B/nested", "Model_000")
        release_a.set()
        failed_existing = _wait_task(url, t_existing["job_id"], lib_id)
        assert failed_existing["status"] == "failed"
        assert "File operation failed" in failed_existing["error"]


def test_first_snapshot_includes_default_gallery_head(tmp_path, monkeypatch):
    """A folder at the end of discovery can own the whole first viewport."""
    import os

    root = tmp_path / "models"
    _build_library(root, 120)
    newest = set()
    for i in range(24):
        path = root / "Z" / f"recent{i:02}.safetensors"
        _write_model(path)
        os.utime(path, (2000000000 + i,) * 2)
        newest.add(path.name)

    release = Event()

    def pause_in_tail(path):
        if path.name == "Model_118.safetensors":
            assert release.wait(5)
        return real_read_header(path)

    monkeypatch.setattr(index, "read_header", pause_in_tail)
    app = create_app(tmp_path / "state")
    client = app.test_client()
    client.post("/api/config", json={"lora_path": str(root)})
    task = client.post("/api/scan-tasks", json={}).get_json()
    route = "/api/scan-tasks/" + task["job_id"]
    try:
        deadline = time.monotonic() + 4
        while True:
            snapshot = client.get(route + "?since=0&wait=250").get_json()
            if snapshot["snapshot_version"] or time.monotonic() >= deadline:
                break
        assert snapshot["partial"] and snapshot["snapshot_version"] == 1
        assert newest <= {item["name"] for item in snapshot["lora_files"]}
        assert any(not item["relative_path"] for item in snapshot["lora_files"])
    finally:
        release.set()
        app.extensions["scan_manager"].shutdown()
