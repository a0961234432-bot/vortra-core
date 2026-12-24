"""Tests for one-click launcher helpers, /api/configs, matrix dir expansion, and bilingual UI."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
import uvicorn

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"


def _write_variant_yaml(dest: Path, name: str, span_m: float) -> Path:
    import yaml

    data = yaml.safe_load(FIXTURE_YAML.read_text(encoding="utf-8"))
    data["name"] = name
    data["wing"]["span_m"] = span_m
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return dest


def _start_server_with_opts(
    data_dir: Path,
    *,
    default_config: str | None = None,
    default_lang: str = "zh-TW",
) -> tuple[str, int, uvicorn.Server, threading.Thread]:
    from test_web_offline import _free_port
    from vortra_core.web.app import create_app

    port = _free_port()
    app = create_app(data_dir=data_dir, default_config=default_config, default_lang=default_lang)  # type: ignore[arg-type]
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return base_url, port, server, thread
        except Exception:
            time.sleep(0.05)
    raise RuntimeError("Live uvicorn server failed to start within 10s")


def test_api_configs_list_load_and_path_traversal_blocked(tmp_path: Path) -> None:
    """GET /api/configs lists YAML files safely and blocks path traversal attempts."""
    cfg_dir = tmp_path / "configs"
    _write_variant_yaml(cfg_dir / "alpha.yaml", "alpha", 1.8)
    _write_variant_yaml(cfg_dir / "beta.yaml", "beta", 2.1)
    # Place a secret YAML outside configs/ to prove traversal cannot read it
    _write_variant_yaml(tmp_path / "secret.yaml", "secret", 9.9)
    # Place a nested file inside configs/sub/
    _write_variant_yaml(cfg_dir / "sub" / "nested.yaml", "nested", 3.0)

    base_url, _port, server, thread = _start_server_with_opts(
        tmp_path, default_config="alpha.yaml", default_lang="zh-TW"
    )
    try:
        with urllib.request.urlopen(f"{base_url}/api/configs", timeout=5.0) as resp:
            listing = json.loads(resp.read().decode("utf-8"))
        assert listing["default_config"] == "alpha.yaml"
        assert listing["default_lang"] == "zh-TW"
        assert [c["filename"] for c in listing["configs"]] == ["alpha.yaml", "beta.yaml"]

        with urllib.request.urlopen(f"{base_url}/api/configs/beta.yaml", timeout=5.0) as resp:
            loaded = json.loads(resp.read().decode("utf-8"))
        assert loaded["filename"] == "beta.yaml"
        assert loaded["spec"]["name"] == "beta"
        assert loaded["spec"]["wing"]["span_m"] == pytest.approx(2.1)

        # Path traversal and invalid extension MUST be rejected with 400/404
        for bad in ("../secret.yaml", "..%2Fsecret.yaml", "sub/nested.yaml", "bad.txt", "missing.yaml"):
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(f"{base_url}/api/configs/{bad}", timeout=5.0)
            assert exc_info.value.code in (400, 404), f"Unexpected status for {bad}: {exc_info.value.code}"
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def test_serve_port_reuse_and_auto_fallback(tmp_path: Path) -> None:
    """_resolve_serve_port reuses running Vortra instances and skips non-Vortra busy ports."""
    from vortra_core.bridges.cli_commands import _resolve_serve_port

    _base_url, vortra_port, server, thread = _start_server_with_opts(tmp_path)
    try:
        chosen, health = _resolve_serve_port("127.0.0.1", vortra_port)
        assert chosen == vortra_port
        assert health is not None and health.get("offline") is True
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)

    # Occupy a port with a non-Vortra TCP listener -> must auto-fallback to a higher free port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as dummy:
        dummy.bind(("127.0.0.1", 0))
        dummy.listen(1)
        busy_port = int(dummy.getsockname()[1])
        fallback_port, fallback_health = _resolve_serve_port("127.0.0.1", busy_port)
        assert fallback_health is None
        assert fallback_port > busy_port


def test_vcore_matrix_directory_expansion_and_empty_dir_error(tmp_path: Path) -> None:
    """vcore matrix expands *.yaml in a directory and fails cleanly on an empty directory."""
    cfg_dir = tmp_path / "configs"
    _write_variant_yaml(cfg_dir / "alpha.yaml", "alpha", 1.8)
    _write_variant_yaml(cfg_dir / "beta.yaml", "beta", 2.2)

    proc_ok = subprocess.run(
        [sys.executable, "-m", "vortra_core.cli", "matrix", str(cfg_dir), "--mode", "L1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr
    assert "alpha" in proc_ok.stdout and "beta" in proc_ok.stdout

    empty_dir = tmp_path / "empty_configs"
    empty_dir.mkdir()
    proc_empty = subprocess.run(
        [sys.executable, "-m", "vortra_core.cli", "matrix", str(empty_dir), "--mode", "L1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_empty.returncode != 0
    assert "PermissionError" not in proc_empty.stderr
    assert "No .yaml/.yml configs found" in proc_empty.stderr


def test_export_html_bilingual_default_zhtw_and_en_and_xss() -> None:
    """Standalone HTML defaults to zh-TW, supports en toggle, and escapes XSS in both."""
    from vortra_core.bridges.export_html import export_html
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.name = "<script>alert(1)</script>"
    spec.description = '<img src=x onerror="alert(2)">'

    zh_html = export_html(spec)
    assert 'lang="zh-Hant"' in zh_html
    assert "離線稽核報告" in zh_html
    assert 'id="langToggleBtn"' in zh_html
    assert '"initial_lang": "zh-TW"' in zh_html
    assert "<script>alert(1)</script>" not in zh_html
    assert "<img src=x" not in zh_html

    en_html = export_html(spec, lang="en")
    assert 'lang="en"' in en_html
    assert '"initial_lang": "en"' in en_html
    assert "vortra-core Offline Report" in en_html
    assert "<script>alert(1)</script>" not in en_html
    assert "<img src=x" not in en_html


def test_headless_edge_config_switcher_and_bilingual_toggle(tmp_path: Path) -> None:
    """Headless Edge opens in zh-TW with default config, switches config, and toggles zh-TW/en."""
    from test_web_offline import EDGE_EXE, _free_port, _MiniCDPClient

    if not EDGE_EXE.exists():
        pytest.skip("Local msedge.exe not available for headless test")

    cfg_dir = tmp_path / "configs"
    _write_variant_yaml(cfg_dir / "alpha.yaml", "alpha", 1.8)
    _write_variant_yaml(cfg_dir / "beta.yaml", "beta", 2.2)

    base_url, _port, server, thread = _start_server_with_opts(
        tmp_path, default_config="alpha.yaml", default_lang="zh-TW"
    )
    cdp_port = _free_port()
    edge_proc: subprocess.Popen[str] | None = None
    cdp: _MiniCDPClient | None = None

    with tempfile.TemporaryDirectory() as user_data_dir:
        try:
            edge_proc = subprocess.Popen(
                [
                    str(EDGE_EXE),
                    "--headless=new",
                    "--disable-gpu",
                    "--no-first-run",
                    "--no-default-browser-check",
                    f"--user-data-dir={user_data_dir}",
                    f"--remote-debugging-port={cdp_port}",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                    "about:blank",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            ws_url = ""
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/list", timeout=1.0) as r:
                        targets = json.loads(r.read().decode("utf-8"))
                        pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
                        if pages:
                            ws_url = pages[0]["webSocketDebuggerUrl"]
                            break
                except Exception:
                    time.sleep(0.1)
            assert ws_url, "Headless Edge CDP target did not start"

            cdp = _MiniCDPClient(ws_url)
            cdp.call("Runtime.enable")
            cdp.call("Log.enable")
            cdp.call("Network.enable")
            cdp.call("Page.enable")
            cdp.call("Page.navigate", {"url": base_url})

            def _eval(expr: str) -> Any:
                res = cdp.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
                return res.get("result", {}).get("value")

            ready = False
            for _ in range(100):
                if _eval(
                    "document.querySelector('#inName')?.value === 'alpha' && "
                    "document.querySelector('#solveBtn')?.textContent === '執行求解'"
                ):
                    ready = True
                    break
                time.sleep(0.1)
            assert ready, "Workbench failed to auto-load alpha.yaml in zh-TW"

            # Switch config dropdown from alpha.yaml to beta.yaml
            _eval(
                "(() => { const s = document.querySelector('#configSelect'); "
                "s.value = 'beta.yaml'; s.dispatchEvent(new Event('change')); })()"
            )
            switched = False
            for _ in range(100):
                if _eval("document.querySelector('#inName')?.value === 'beta'"):
                    switched = True
                    break
                time.sleep(0.1)
            assert switched, "Config dropdown did not load beta.yaml"

            # Toggle language zh-TW -> en -> zh-TW
            _eval("document.querySelector('#langToggleBtn').click()")
            assert _eval("document.querySelector('#solveBtn')?.textContent") == "Run Solve"
            assert _eval("document.documentElement.lang") == "en"

            _eval("document.querySelector('#langToggleBtn').click()")
            assert _eval("document.querySelector('#solveBtn')?.textContent") == "執行求解"
            assert _eval("document.documentElement.lang") == "zh-Hant"

            cdp.drain_events(0.2)
            console_errors = [
                ev
                for ev in cdp.events
                if (ev.get("method") == "Runtime.consoleAPICalled" and ev.get("params", {}).get("type") == "error")
                or ev.get("method") == "Runtime.exceptionThrown"
            ]
            external_reqs = [
                ev.get("params", {}).get("request", {}).get("url", "")
                for ev in cdp.events
                if ev.get("method") == "Network.requestWillBeSent"
                and not ev.get("params", {}).get("request", {}).get("url", "").startswith((base_url, "data:"))
            ]
            assert not console_errors, f"Console errors: {console_errors}"
            assert not external_reqs, f"External requests blocked: {external_reqs}"
        finally:
            if cdp is not None:
                cdp.close()
            if edge_proc is not None:
                edge_proc.terminate()
                try:
                    edge_proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    edge_proc.kill()
            server.should_exit = True
            thread.join(timeout=5.0)
