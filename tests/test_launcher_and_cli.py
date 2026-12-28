"""Tests for one-click launcher helpers, /api/configs, matrix dir expansion, and bilingual UI."""

from __future__ import annotations

import json
import os
import shutil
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
    from test_web_offline import (
        CDP_STARTUP_TIMEOUT_S,
        _free_port,
        _headless_browser_args,
        _MiniCDPClient,
        _require_headless_browser,
    )

    browser_exe = _require_headless_browser()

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
                _headless_browser_args(browser_exe, user_data_dir, cdp_port),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            ws_url = ""
            deadline = time.monotonic() + CDP_STARTUP_TIMEOUT_S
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


def _run_vcore(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "vortra_core.cli", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def test_vcore_doctor_normal_json_and_config_diagnostics(tmp_path: Path) -> None:
    """vcore doctor passes normal/--json/--config stem and fails cleanly with zh-TW + 0 traceback on bad inputs."""
    # 1. Normal mode
    proc_ok = _run_vcore("doctor")
    assert proc_ok.returncode == 0, f"doctor failed: {proc_ok.stdout}\n{proc_ok.stderr}"
    assert "Traceback" not in proc_ok.stdout and "Traceback" not in proc_ok.stderr
    assert "[OK]" in proc_ok.stdout

    # 2. JSON mode
    proc_json = _run_vcore("doctor", "--json")
    assert proc_json.returncode == 0, f"doctor --json failed: {proc_json.stderr}"
    assert "Traceback" not in proc_json.stderr
    parsed = json.loads(proc_json.stdout)
    assert isinstance(parsed, dict)
    raw_dump = json.dumps(parsed, ensure_ascii=False)
    for required_check in ("python_env", "web_assets", "rag_data", "port"):
        assert required_check in raw_dump, f"Missing check '{required_check}' in doctor --json output"

    # 3. --data-dir + --config stem resolution (a4 -> a4.yaml)
    cfg_dir = tmp_path / "configs"
    _write_variant_yaml(cfg_dir / "a4.yaml", "a4_synthetic", 1.8)
    proc_stem = _run_vcore("doctor", "--data-dir", str(tmp_path), "--config", "a4")
    assert proc_stem.returncode == 0, f"doctor --config a4 failed: {proc_stem.stdout}\n{proc_stem.stderr}"
    assert "Traceback" not in proc_stem.stdout and "Traceback" not in proc_stem.stderr
    assert "[OK]" in proc_stem.stdout

    # 4. Missing config -> non-zero, friendly zh-TW message, 0 traceback
    proc_missing = _run_vcore("doctor", "--data-dir", str(tmp_path), "--config", "missing_cfg.yaml")
    assert proc_missing.returncode != 0
    combined_missing = proc_missing.stdout + "\n" + proc_missing.stderr
    assert "Traceback" not in combined_missing
    assert "[FAIL]" in combined_missing
    assert any("\u4e00" <= ch <= "\u9fff" for ch in combined_missing), (
        f"Expected friendly zh-TW error message for missing config, got: {combined_missing!r}"
    )

    # 5. Invalid config (cross-field violation + broken YAML) -> non-zero, friendly zh-TW, 0 traceback
    import yaml

    bad_cross = yaml.safe_load(FIXTURE_YAML.read_text(encoding="utf-8"))
    bad_cross["mission"]["v_cruise_ms"] = bad_cross["mission"]["v_stall_req_ms"] - 1.0
    (cfg_dir / "bad_cross.yaml").write_text(yaml.safe_dump(bad_cross, sort_keys=False), encoding="utf-8")
    proc_bad_cross = _run_vcore("doctor", "--data-dir", str(tmp_path), "--config", "bad_cross.yaml")
    assert proc_bad_cross.returncode != 0
    combined_bad = proc_bad_cross.stdout + "\n" + proc_bad_cross.stderr
    assert "Traceback" not in combined_bad
    assert "[FAIL]" in combined_bad
    assert any("\u4e00" <= ch <= "\u9fff" for ch in combined_bad)

    (cfg_dir / "broken.yaml").write_text("mission: [unclosed\n", encoding="utf-8")
    proc_broken = _run_vcore("doctor", "--data-dir", str(tmp_path), "--config", "broken.yaml")
    assert proc_broken.returncode != 0
    combined_broken = proc_broken.stdout + "\n" + proc_broken.stderr
    assert "Traceback" not in combined_broken
    assert "[FAIL]" in combined_broken
    assert any("\u4e00" <= ch <= "\u9fff" for ch in combined_broken)

    # 6. Non-existent --data-dir -> non-zero, friendly zh-TW, 0 traceback
    proc_nodir = _run_vcore("doctor", "--data-dir", str(tmp_path / "no_such_dir"))
    assert proc_nodir.returncode != 0
    combined_nodir = proc_nodir.stdout + "\n" + proc_nodir.stderr
    assert "Traceback" not in combined_nodir
    assert "[FAIL]" in combined_nodir
    assert any("\u4e00" <= ch <= "\u9fff" for ch in combined_nodir)


def test_launch_workbench_bat_offline_flags_and_ip_hygiene() -> None:
    """launch_workbench.bat exists, sets UTF-8 chcp 65001, uses --no-sync --offline, and has 0 forbidden tokens."""
    from test_compliance import _resolve_forbidden_tokens_file

    repo_root = Path(__file__).resolve().parent.parent
    bat_path = repo_root / "launch_workbench.bat"
    assert bat_path.exists(), f"Missing {bat_path}"

    txt = bat_path.read_text(encoding="utf-8")
    low = txt.lower()
    assert "chcp 65001" in low
    assert "--no-sync" in low and "--offline" in low
    assert "doctor" in low and "serve" in low

    # Public repo hygiene check
    for label, needle in {
        "private_data_repo": "-".join(("pair", "uav", "data")),
        "local_drive_win": ":\\".join(("a", "gemini")),
        "local_drive_posix": ":/".join(("a", "gemini")),
        "hex_decoder": ".".join(("bytes", "fromhex")),
    }.items():
        assert needle not in low, f"launch_workbench.bat leaked [{label}]"

    tokens_file = _resolve_forbidden_tokens_file()
    if tokens_file is not None and tokens_file.exists():
        raw_tokens = json.loads(tokens_file.read_text(encoding="utf-8"))
        for label, tok in raw_tokens.items():
            assert str(tok).lower() not in low, f"launch_workbench.bat matched forbidden token [{label}]"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows cmd.exe batch execution check")
def test_launch_workbench_bat_cmd_execution_no_syntax_error(tmp_path: Path) -> None:
    """launch_workbench.bat parses cleanly in cmd.exe (no unescaped parens) and propagates doctor failure."""
    repo_root = Path(__file__).resolve().parent.parent
    bat_path = repo_root / "launch_workbench.bat"
    raw_bytes = bat_path.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf"), "launch_workbench.bat must be UTF-8 without BOM"
    assert b"\r\n" in raw_bytes, "launch_workbench.bat must use CRLF line endings for cmd.exe"

    missing_dir = tmp_path / "nonexistent_data_dir"
    proc = subprocess.run(
        ["cmd.exe", "/c", str(bat_path), str(missing_dir)],
        input="\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
    )
    combined = proc.stdout + "\n" + proc.stderr
    assert proc.returncode != 0, f"Expected non-zero exit when doctor fails, got 0:\n{combined}"
    assert "was unexpected at this time" not in combined, f"cmd.exe syntax error:\n{combined}"
    assert "此時不應有" not in combined, f"cmd.exe syntax error:\n{combined}"
    assert "[FAIL]" in combined and "vcore doctor" in combined, f"Expected doctor failure message:\n{combined}"


def test_launch_workbench_sh_offline_flags_and_ip_hygiene() -> None:
    """launch_workbench.sh uses UTF-8 LF without BOM, is executable on POSIX, keeps offline flags, and has 0 forbidden tokens."""
    from test_compliance import _resolve_forbidden_tokens_file

    repo_root = Path(__file__).resolve().parent.parent
    sh_path = repo_root / "launch_workbench.sh"
    assert sh_path.exists(), f"Missing {sh_path}"

    raw_bytes = sh_path.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf"), "launch_workbench.sh must be UTF-8 without BOM"
    assert b"\r\n" not in raw_bytes, "launch_workbench.sh must use LF line endings"
    if os.name != "nt":
        assert os.access(sh_path, os.X_OK), "launch_workbench.sh must be executable on POSIX"

    txt = raw_bytes.decode("utf-8")
    low = txt.lower()
    for token in ("--no-sync", "--offline", "doctor", "serve", "--no-open"):
        assert token in low, f"Missing '{token}' in launch_workbench.sh"

    for label, needle in {
        "private_data_repo": "-".join(("pair", "uav", "data")),
        "local_drive_win": ":\\".join(("a", "gemini")),
        "local_drive_posix": ":/".join(("a", "gemini")),
        "hex_decoder": ".".join(("bytes", "fromhex")),
    }.items():
        assert needle not in low, f"launch_workbench.sh leaked [{label}]"

    tokens_file = _resolve_forbidden_tokens_file()
    if tokens_file is not None and tokens_file.exists():
        raw_tokens = json.loads(tokens_file.read_text(encoding="utf-8"))
        for label, tok in raw_tokens.items():
            assert str(tok).lower() not in low, f"launch_workbench.sh matched forbidden token [{label}]"


def test_launch_workbench_sh_syntax_help_and_doctor_failure(tmp_path: Path) -> None:
    """launch_workbench.sh passes bash -n, prints --help with --no-open, and propagates doctor failure."""
    bash_exe = shutil.which("bash")
    if bash_exe is None:
        pytest.skip("bash not available for launch_workbench.sh execution check")

    repo_root = Path(__file__).resolve().parent.parent
    sh_path = repo_root / "launch_workbench.sh"

    proc_syntax = subprocess.run(
        [bash_exe, "-n", str(sh_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
    )
    assert proc_syntax.returncode == 0, f"bash -n failed:\n{proc_syntax.stderr}"

    proc_help = subprocess.run(
        [bash_exe, str(sh_path), "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
    )
    assert proc_help.returncode == 0, f"--help failed:\n{proc_help.stdout}\n{proc_help.stderr}"
    assert "--no-open" in proc_help.stdout

    missing_dir = tmp_path / "nonexistent_data_dir"
    proc_fail = subprocess.run(
        [bash_exe, str(sh_path), str(missing_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
    )
    combined = proc_fail.stdout + "\n" + proc_fail.stderr
    assert proc_fail.returncode != 0, f"Expected non-zero exit when doctor fails, got 0:\n{combined}"
    assert "[FAIL]" in combined and "vcore doctor" in combined, f"Expected doctor failure message:\n{combined}"



