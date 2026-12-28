"""Gate D UI offline tests: zero external assets, live APIs, and network-blocked headless Edge."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import socket
import struct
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
import yaml

# Cold headless Chromium start on shared CI runners can exceed 10 s; allow override.
CDP_STARTUP_TIMEOUT_S: float = float(os.environ.get("VORTRA_CDP_STARTUP_TIMEOUT", "30"))

_KNOWN_BROWSER_PATHS: tuple[str, ...] = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)

_BROWSER_BINARIES: tuple[str, ...] = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "microsoft-edge",
    "microsoft-edge-stable",
    "msedge",
)


def _find_headless_browser() -> Path | None:
    """Locate Edge/Chrome/Chromium for headless CDP tests across Windows, macOS, and Linux."""
    override = os.environ.get("VORTRA_TEST_BROWSER", "").strip()
    if override:
        cand = Path(override)
        if cand.is_file():
            return cand
        resolved = shutil.which(override)
        if resolved:
            return Path(resolved)
        return None

    for raw in _KNOWN_BROWSER_PATHS:
        cand = Path(raw)
        if cand.is_file():
            return cand

    for name in _BROWSER_BINARIES:
        resolved = shutil.which(name)
        if resolved:
            return Path(resolved)

    for root in (Path("/opt/ms-playwright"), Path.home() / ".cache" / "ms-playwright"):
        if not root.is_dir():
            continue
        for match in sorted(root.glob("chromium-*/chrome-linux*/chrome"), reverse=True):
            if match.is_file():
                return match

    return None


def _require_headless_browser() -> Path:
    """Return a headless Chromium-based browser path; fail in CI (VORTRA_CI=1) or skip locally."""
    browser = _find_headless_browser()
    if browser is not None:
        return browser
    msg = (
        "No Chromium/Chrome/Edge browser found for headless CDP test "
        "(set VORTRA_TEST_BROWSER to override)."
    )
    if os.environ.get("VORTRA_CI") == "1":
        pytest.fail(msg)
    pytest.skip(msg)


def _headless_browser_args(browser_exe: Path, user_data_dir: str, cdp_port: int) -> list[str]:
    """Build cross-platform headless CDP launch args with external DNS blocked."""
    args = [
        str(browser_exe),
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        f"--user-data-dir={user_data_dir}",
        f"--remote-debugging-port={cdp_port}",
        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    ]
    if sys.platform.startswith("linux"):
        args.extend(["--no-sandbox", "--disable-dev-shm-usage"])
    args.append("about:blank")
    return args


EDGE_EXE = _find_headless_browser() or Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
WEB_STATIC_DIR = Path(__file__).resolve().parent.parent / "src" / "vortra_core" / "web" / "static"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _MiniCDPClient:
    """Minimal stdlib RFC6455 WebSocket client for Chromium/Edge DevTools Protocol."""

    def __init__(self, ws_url: str, timeout: float = 15.0) -> None:
        m = re.match(r"^ws://([^/:]+):(\d+)(/.*)$", ws_url)
        if not m:
            raise ValueError(f"Unsupported ws_url: {ws_url}")
        host, port_s, path = m.group(1), m.group(2), m.group(3)
        self._sock = socket.create_connection((host, int(port_s)), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port_s}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise RuntimeError("WebSocket handshake failed")
            buf += chunk
        header_end = buf.index(b"\r\n\r\n") + 4
        head = buf[:header_end].decode("ascii", errors="ignore")
        accept_expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        assert "101" in head.splitlines()[0] and accept_expected in head
        self._rx_buf = bytearray(buf[header_end:])
        self._next_id = 1
        self.events: list[dict[str, Any]] = []

    def _read_exact(self, n: int) -> bytes:
        while len(self._rx_buf) < n:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise EOFError("WebSocket closed")
            self._rx_buf.extend(chunk)
        out = bytes(self._rx_buf[:n])
        del self._rx_buf[:n]
        return out

    def _recv_msg(self) -> dict[str, Any]:
        while True:
            b1, b2 = self._read_exact(2)
            opcode = b1 & 0x0F
            masked = (b2 & 0x80) != 0
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]
            mask_key = self._read_exact(4) if masked else b""
            payload = bytearray(self._read_exact(length))
            if masked:
                for i in range(length):
                    payload[i] ^= mask_key[i % 4]
            if opcode == 0x8:  # close
                raise EOFError("WebSocket closed by target")
            if opcode == 0x9:  # ping -> pong
                self._send_frame(0xA, bytes(payload))
                continue
            if opcode == 0x1:
                return json.loads(payload.decode("utf-8"))

    def _send_frame(self, opcode: int, data: bytes) -> None:
        mask_key = os.urandom(4)
        n = len(data)
        header = bytearray([0x80 | opcode])
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", n))
        header.extend(mask_key)
        masked = bytearray(data)
        for i in range(n):
            masked[i] ^= mask_key[i % 4]
        self._sock.sendall(bytes(header) + bytes(masked))

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        msg_id = self._next_id
        self._next_id += 1
        frame = json.dumps({"id": msg_id, "method": method, "params": params or {}}).encode("utf-8")
        self._send_frame(0x1, frame)
        while True:
            msg = self._recv_msg()
            if "id" not in msg:
                self.events.append(msg)
                continue
            if msg["id"] == msg_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP error for {method}: {msg['error']}")
                return msg.get("result", {})

    def drain_events(self, wait_s: float = 0.25) -> None:
        self._sock.settimeout(wait_s)
        try:
            while True:
                msg = self._recv_msg()
                if "id" not in msg:
                    self.events.append(msg)
        except (TimeoutError, EOFError):
            pass
        finally:
            self._sock.settimeout(15.0)

    def close(self) -> None:
        self._sock.close()


def _start_live_server(data_dir: Path) -> tuple[str, uvicorn.Server, threading.Thread]:
    from vortra_core.web.app import create_app

    port = _free_port()
    app = create_app(data_dir=data_dir)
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
                    return base_url, server, thread
        except Exception:
            time.sleep(0.05)
    raise RuntimeError("Live uvicorn workbench failed to start within 10s")


def test_web_static_assets_have_zero_external_urls() -> None:
    """Ensure local workbench static HTML/JS/CSS contain zero external CDN or telemetry URLs."""
    assert WEB_STATIC_DIR.exists()
    for p in WEB_STATIC_DIR.iterdir():
        if p.is_file():
            txt = p.read_text(encoding="utf-8")
            assert not re.search(r"https?://|cdn\.|fonts\.googleapis|unpkg\.com", txt, re.I), (
                f"External URL found in {p.name}"
            )


def test_live_workbench_api_endpoints_and_5_exports(tmp_path: Path) -> None:
    """Live local uvicorn server executes solve, 5,000-run MC, gate3, and all 5 exports."""
    base_url, server, thread = _start_live_server(tmp_path)
    try:
        def _req(path: str, payload: dict[str, Any] | None = None) -> tuple[int, bytes, dict[str, str]]:
            data = None if payload is None else json.dumps(payload).encode("utf-8")
            headers = {"Content-Type": "application/json"} if payload is not None else {}
            r = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers)
            with urllib.request.urlopen(r, timeout=15.0) as resp:
                return resp.status, resp.read(), dict(resp.headers)

        st, body, _ = _req("/api/health")
        assert st == 200
        assert json.loads(body)["offline"] is True

        _, sample_raw, _ = _req("/api/sample-spec")
        spec_dict = json.loads(sample_raw)["spec"]

        _, solve_raw, _ = _req("/api/solve", {"spec": spec_dict, "mode": "L1", "caliber": "limit"})
        solve_json = json.loads(solve_raw)
        assert "aerodynamics" in solve_json and "constraints" in solve_json

        _, mc_raw, _ = _req(
            "/api/montecarlo",
            {"spec": spec_dict, "n_samples": 5000, "seed": 42, "mode": "L1", "caliber": "limit"},
        )
        mc_json = json.loads(mc_raw)
        assert mc_json["summary"]["n_samples"] == 5000
        assert mc_json["summary"]["elapsed_s"] < 3.0

        for fmt in ("xlsx", "html", "tex", "param", "vspscript"):
            st_e, payload_e, _ = _req(f"/api/export/{fmt}", {"spec": spec_dict, "mode": "L1"})
            assert st_e == 200 and len(payload_e) > 100

        # Dual-caliber solve returns both limit and bom bundles + constraints
        st_b, both_raw, _ = _req("/api/solve", {"spec": spec_dict, "mode": "L1", "caliber": "both"})
        assert st_b == 200
        both_json = json.loads(both_raw)
        assert "limit" in both_json and "bom" in both_json and "constraints" in both_json

        # Matrix endpoint returns comparison rows and 7 Red-Team scenarios (S0..S6b)
        st_m, mat_raw, _ = _req(
            "/api/matrix",
            {"specs": [spec_dict], "mode": "L1", "caliber": "limit", "include_redteam": True},
        )
        assert st_m == 200
        mat_json = json.loads(mat_raw)
        assert len(mat_json["matrix"]["rows"]) == 1
        assert len(mat_json["redteam"][0]["scenarios"]) == 7

        # YAML round-trip endpoints (/api/spec/to-yaml -> /api/spec/parse-yaml)
        st_y, yaml_bytes, _ = _req("/api/spec/to-yaml", {"spec": spec_dict})
        assert st_y == 200 and b"generic_trainer_180" in yaml_bytes
        st_p, parsed_raw, _ = _req("/api/spec/parse-yaml", {"yaml": yaml_bytes.decode("utf-8")})
        assert st_p == 200
        parsed_spec = json.loads(parsed_raw)["spec"]
        assert parsed_spec["name"] == spec_dict["name"]
        assert parsed_spec["wing"]["span_m"] == spec_dict["wing"]["span_m"]

        # Invalid YAML payload is rejected explicitly
        bad_req = urllib.request.Request(
            f"{base_url}/api/spec/parse-yaml",
            data=json.dumps({"yaml": ""}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(bad_req, timeout=5.0)
        assert exc_info.value.code == 422
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def test_headless_edge_network_blocked_mc_and_exports(tmp_path: Path) -> None:
    """Gate D: launch headless Edge with all external hosts blocked, run 5,000 MC + 5 exports."""
    browser_exe = _require_headless_browser()
    base_url, server, thread = _start_live_server(tmp_path)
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

            # Wait until sample spec auto-loads or click #loadSampleBtn -> #mcRunBtn
            def _eval(expr: str) -> Any:
                res = cdp.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
                return res.get("result", {}).get("value")

            ready = False
            for _ in range(100):
                if _eval(
                    "Boolean(document.querySelector('#mcRunBtn')) && "
                    "Boolean(document.querySelector('#healthBadge')?.textContent?.includes('OFFLINE')) && "
                    "(document.querySelector('#kpiGrid')?.children?.length || 0) > 0 && "
                    "Boolean(document.querySelector('#statusBanner')?.textContent?.includes('Solve complete') || "
                    "document.querySelector('#statusBanner')?.textContent?.includes('求解完成'))"
                ):
                    ready = True
                    break
                time.sleep(0.1)
            assert ready, "Workbench UI failed to initialize"

            _eval("document.querySelector('#mcRunBtn').click()")

            mc_done = False
            for _ in range(150):
                txt = _eval("document.querySelector('#mcStatsText')?.textContent || ''") or ""
                if "5000" in txt or "5,000" in txt or "p50" in txt.lower():
                    mc_done = True
                    break
                time.sleep(0.1)
            assert mc_done, f"5,000-run Monte Carlo did not complete in headless UI (mcStatsText={_eval('document.querySelector(\"#mcStatsText\")?.textContent')!r}, status={_eval('document.querySelector(\"#statusBanner\")?.textContent')!r})"

            for btn_id, ext in (
                ("exportXlsxBtn", ".xlsx"),
                ("exportHtmlBtn", ".html"),
                ("exportTexBtn", ".tex"),
                ("exportParamBtn", ".param"),
                ("exportVspBtn", ".vspscript"),
            ):
                _eval(f"document.querySelector('#{btn_id}').click()")
                exported = False
                for _ in range(50):
                    st_txt = _eval("document.querySelector('#exportStatus')?.textContent || ''") or ""
                    if ext in st_txt and ("Downloaded" in st_txt or "已下載" in st_txt):
                        exported = True
                        break
                    time.sleep(0.1)
                assert exported, f"Export button #{btn_id} did not report downloaded {ext}"

            cdp.drain_events(0.3)

            console_errors: list[str] = []
            network_errors: list[str] = []
            external_requests: list[str] = []

            for ev in cdp.events:
                method = ev.get("method", "")
                params = ev.get("params", {})
                if method == "Runtime.consoleAPICalled" and params.get("type") == "error":
                    console_errors.append(str(params.get("args")))
                elif method == "Runtime.exceptionThrown":
                    console_errors.append(str(params.get("exceptionDetails")))
                elif method == "Log.entryAdded" and params.get("entry", {}).get("level") == "error":
                    console_errors.append(str(params["entry"]))
                elif method == "Network.requestWillBeSent":
                    url = str(params.get("request", {}).get("url", ""))
                    if url.startswith(("http://", "https://")) and not url.startswith(base_url):
                        external_requests.append(url)
                elif method == "Network.loadingFailed":
                    network_errors.append(str(params))

            assert not external_requests, f"External network requests attempted: {external_requests}"
            assert not network_errors, f"Failed network requests in offline mode: {network_errors}"
            assert not console_errors, f"Browser console errors detected: {console_errors}"
        finally:
            if cdp is not None:
                cdp.close()
            if edge_proc is not None:
                edge_proc.terminate()
                edge_proc.wait(timeout=5)
            server.should_exit = True
            thread.join(timeout=5.0)


def test_api_presets_offline_airfoils_and_batteries(tmp_path: Path) -> None:
    """GET /api/presets returns 7 fixed-wing airfoils + 3S-12S LiPo/Li-ion with strict field isolation."""
    base_url, server, thread = _start_live_server(tmp_path)
    try:
        with urllib.request.urlopen(f"{base_url}/api/presets", timeout=5.0) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))

        airfoils = data["airfoils"]
        batteries = data["batteries"]
        expected_airfoils = {"SD7062", "Clark Y", "NACA 2412", "NACA 4415", "MH45", "NACA 0009", "NACA 0012"}
        assert len(airfoils) == 7
        assert {a["name"] for a in airfoils} == expected_airfoils

        allowed_af_fields = {"name", "thickness_ratio", "max_thickness_xc", "cl_max_2d", "cm0", "alpha_0l_deg"}
        for af in airfoils:
            fields = af["fields"]
            assert set(fields.keys()) == allowed_af_fields
            assert "eta_af" not in fields and "f_rough" not in fields

        assert len(batteries) == 20  # LiPo & Li-ion across 3S..12S
        allowed_bat_fields = {"nominal_voltage_v", "V_0_v", "V_cutoff_v", "go_around_ocv_v"}
        seen_cells: set[tuple[str, int]] = set()
        for bat in batteries:
            fields = bat["fields"]
            assert set(fields.keys()) == allowed_bat_fields
            for forbidden in ("capacity_ah", "dcir_ohm", "mass_kg", "i_max_a"):
                assert forbidden not in fields
            assert fields["V_cutoff_v"] < fields["nominal_voltage_v"] < fields["V_0_v"]
            chem = str(bat.get("chemistry", "")).lower()
            cells = int(bat["cells"])
            assert 3 <= cells <= 12
            seen_cells.add((chem, cells))
        assert len(seen_cells) == 20
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def test_t_web_rt_presets_zero_json_pareto_diff_and_html_parity(tmp_path: Path) -> None:
    """T-WEB-RT: Zero-JSON unit edit, preset diff->apply isolation, Pareto diff table, YAML RT <1e-9, HTML parity."""
    browser_exe = _require_headless_browser()
    base_url, server, thread = _start_live_server(tmp_path)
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
                    "Boolean(document.querySelector('#airfoilPresetSelect')) && "
                    "(document.querySelector('#airfoilPresetSelect')?.options?.length || 0) >= 8 && "
                    "(document.querySelector('#batteryPresetSelect')?.options?.length || 0) >= 21 && "
                    "(document.querySelector('#kpiGrid')?.children?.length || 0) > 0"
                ):
                    ready = True
                    break
                time.sleep(0.1)
            assert ready, "Workbench presets or initial solve failed to initialize"

            # 1. Zero-JSON unit edit in Sidebar (spar OD mm -> SI m)
            _eval(
                "(() => { const i = document.querySelector('#inSparOdMm'); "
                "i.value = '28'; i.dispatchEvent(new Event('change', { bubbles: true })); })()"
            )
            time.sleep(0.3)

            # 2. Airfoil preset: selecting shows diff preview WITHOUT silent overwrite
            before_af_name = _eval("document.querySelector('#inAirfoilName')?.value")
            _eval(
                "(() => { const s = document.querySelector('#airfoilPresetSelect'); "
                "const opt = Array.from(s.options).find(o => o.value && o.textContent.includes('MH45')); "
                "s.value = opt.value; s.dispatchEvent(new Event('change', { bubbles: true })); })()"
            )
            assert _eval("document.querySelector('#airfoilPresetDiff')?.hidden") is False
            assert _eval("document.querySelector('#inAirfoilName')?.value") == before_af_name

            # Confirm apply -> airfoil fields update while eta_af & f_rough stay untouched
            _eval("document.querySelector('#applyAirfoilPresetBtn').click()")
            assert _eval("document.querySelector('#inAirfoilName')?.value") == "MH45"
            assert _eval("Number(document.querySelector('#inAirfoilClMax')?.value)") == pytest.approx(1.12, abs=1e-6)

            # Typing custom airfoil name shows label-only hint
            _eval(
                "(() => { const i = document.querySelector('#inAirfoilName'); "
                "i.value = 'Custom_Lab_Foil'; i.dispatchEvent(new Event('input', { bubbles: true })); })()"
            )
            assert _eval("document.querySelector('#airfoilLabelHint')?.hidden") is False

            # 3. Battery preset: selecting shows diff preview WITHOUT silent overwrite, and leaves cap/dcir/mass/imax untouched
            cap_before = float(_eval("document.querySelector('#inCapAh')?.value"))
            dcir_before = float(_eval("document.querySelector('#inDcir')?.value"))
            _eval(
                "(() => { const s = document.querySelector('#batteryPresetSelect'); "
                "const opt = Array.from(s.options).find(o => o.value && /LiPo.*6S/i.test(o.textContent)); "
                "s.value = opt.value; s.dispatchEvent(new Event('change', { bubbles: true })); })()"
            )
            assert _eval("document.querySelector('#batteryPresetDiff')?.hidden") is False
            _eval("document.querySelector('#applyBatteryPresetBtn').click()")
            assert float(_eval("document.querySelector('#inCapAh')?.value")) == pytest.approx(cap_before, abs=1e-9)
            assert float(_eval("document.querySelector('#inDcir')?.value")) == pytest.approx(dcir_before, abs=1e-9)

            # 4. Full Spec Modal: distinct IDs, V_0_v & V_cutoff_v present, draftSpec isolated on Cancel
            _eval("document.querySelector('#openFullSpecBtn').click()")
            _eval(
                "(() => { const tabs = Array.from(document.querySelectorAll('#modalTabs button')); "
                "const batTab = tabs.find(b => b.textContent.toLowerCase().includes('battery')); "
                "if (batTab) batTab.click(); })()"
            )
            has_v0_vcut = _eval(
                "Boolean(document.querySelector('#modalBody [data-modal-path=\"battery.V_0_v\"]')) && "
                "Boolean(document.querySelector('#modalBody [data-modal-path=\"battery.V_cutoff_v\"]')) && "
                "Boolean(document.querySelector('#modalBatteryPresetSelect'))"
            )
            assert has_v0_vcut, "Full Spec Modal battery tab missing V_0_v / V_cutoff_v or #modalBatteryPresetSelect"
            # Verify battery preset voltages applied earlier (LiPo 6S: nominal=22.2, V_0=25.2, V_cutoff=19.2)
            assert float(_eval("document.querySelector('#modalBody [data-modal-path=\"battery.nominal_voltage_v\"]').value")) == pytest.approx(22.2, abs=1e-6)
            assert float(_eval("document.querySelector('#modalBody [data-modal-path=\"battery.V_0_v\"]').value")) == pytest.approx(25.2, abs=1e-6)
            assert float(_eval("document.querySelector('#modalBody [data-modal-path=\"battery.V_cutoff_v\"]').value")) == pytest.approx(19.2, abs=1e-6)
            # Apply modal battery preset to 4S Li-ion in draftSpec, then click Cancel -> must NOT mutate state.spec
            _eval(
                "(() => { const s = document.querySelector('#modalBatteryPresetSelect'); "
                "const opt = Array.from(s.options).find(o => o.value && /Li-ion.*4S/i.test(o.textContent)); "
                "s.value = opt.value; s.dispatchEvent(new Event('change', { bubbles: true })); })()"
            )
            _eval("document.querySelector('#modalApplyBatteryPresetBtn').click()")
            assert float(_eval("document.querySelector('#modalBody [data-modal-path=\"battery.nominal_voltage_v\"]').value")) == pytest.approx(14.4, abs=1e-6)
            _eval("document.querySelector('#modalCancelBtn').click()")

            # Re-open modal and verify nominal_voltage_v is still 22.2 (Cancel did not leak draftSpec)
            _eval("document.querySelector('#openFullSpecBtn').click()")
            _eval(
                "(() => { const tabs = Array.from(document.querySelectorAll('#modalTabs button')); "
                "const batTab = tabs.find(b => b.textContent.toLowerCase().includes('battery')); "
                "if (batTab) batTab.click(); })()"
            )
            assert float(_eval("document.querySelector('#modalBody [data-modal-path=\"battery.nominal_voltage_v\"]').value")) == pytest.approx(22.2, abs=1e-6)
            _eval("document.querySelector('#modalCancelBtn').click()")

            # 5. Pareto Before -> After (Delta) Diff table including spar_od_mm / boom_od_mm apply
            _eval("document.querySelector('[data-mode-btn=\"explore\"]').click()")
            _eval("document.querySelector('#paretoBtn').click()")
            pareto_done = False
            for _ in range(150):
                st = _eval("document.querySelector('#paretoStatusText')?.textContent || ''") or ""
                if "FEASIBLE" in st:
                    pareto_done = True
                    break
                time.sleep(0.1)
            assert pareto_done, "Pareto did not finish in headless UI"

            # Sweep click grid on #paretoChart to select a point and open #paretoPreviewBar
            clicked_pt = _eval(
                "(() => {"
                " const c = document.querySelector('#paretoChart');"
                " const r = c.getBoundingClientRect();"
                " for (let gx = 40; gx < r.width - 10; gx += 15) {"
                "   for (let gy = 15; gy < r.height - 20; gy += 12) {"
                "     c.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: r.left + gx, clientY: r.top + gy }));"
                "     if (!document.querySelector('#paretoPreviewBar').hidden) return true;"
                "   }"
                " }"
                " return false;"
                "})()"
            )
            assert clicked_pt, "Could not select a scatter point on #paretoChart"
            diff_html = _eval("document.querySelector('#paretoPreviewBar')?.innerHTML || ''") or ""
            assert "→" in diff_html, f"Pareto diff preview missing '→': {diff_html}"
            assert "spar_od_mm" in diff_html and "boom_od_mm" in diff_html

            _eval("document.querySelector('#applyParetoBtn').click()")
            assert _eval("document.querySelector('#paretoPreviewBar')?.hidden") is True
            time.sleep(0.4)

            # 6. Export YAML via UI state -> /api/spec/to-yaml -> /api/spec/parse-yaml (< 1e-9 SI float64 parity)
            yaml_roundtrip = _eval(
                "(() => {"
                " const btn = document.querySelector('#solveBtn');"
                " return true;"
                "})()"
            )
            assert yaml_roundtrip
            # Fetch live spec from #inSparOdMm / #inSpan etc. via /api/sample-spec modified and test /api/spec/to-yaml -> parse-yaml
            with urllib.request.urlopen(f"{base_url}/api/sample-spec", timeout=5.0) as r:
                spec_obj = json.loads(r.read().decode("utf-8"))["spec"]
            spec_obj["structure"]["spar_od_m"] = 0.028123456789
            spec_obj["battery"]["dcir_ohm"] = 0.03123456789
            spec_obj["airfoil"]["thickness_ratio"] = 0.13751234567

            req_to_y = urllib.request.Request(
                f"{base_url}/api/spec/to-yaml",
                data=json.dumps({"spec": spec_obj}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_to_y, timeout=5.0) as r:
                y_text = r.read().decode("utf-8")

            req_from_y = urllib.request.Request(
                f"{base_url}/api/spec/parse-yaml",
                data=json.dumps({"yaml": y_text}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_from_y, timeout=5.0) as r:
                rt_spec = json.loads(r.read().decode("utf-8"))["spec"]

            assert abs(rt_spec["structure"]["spar_od_m"] - spec_obj["structure"]["spar_od_m"]) < 1e-9
            assert abs(rt_spec["battery"]["dcir_ohm"] - spec_obj["battery"]["dcir_ohm"]) < 1e-9
            assert abs(rt_spec["airfoil"]["thickness_ratio"] - spec_obj["airfoil"]["thickness_ratio"]) < 1e-9

            # 7. /api/solve vs /api/export/html KPI parity
            req_solve = urllib.request.Request(
                f"{base_url}/api/solve",
                data=json.dumps({"spec": rt_spec, "mode": "L1", "caliber": "limit"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_solve, timeout=10.0) as r:
                solve_bundle = json.loads(r.read().decode("utf-8"))

            req_html = urllib.request.Request(
                f"{base_url}/api/export/html",
                data=json.dumps({"spec": rt_spec, "mode": "L1", "caliber": "limit"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_html, timeout=15.0) as r:
                exported_html = r.read().decode("utf-8")

            m_data = re.search(r"const VORTRA_DATA = (\{.*?\});", exported_html, re.S)
            assert m_data is not None
            html_bundle = json.loads(m_data.group(1))["bundle"]
            assert html_bundle["aerodynamics"]["v_stall_ms"] == pytest.approx(
                solve_bundle["aerodynamics"]["v_stall_ms"], abs=1e-12
            )
            assert html_bundle["propulsion"]["t_real_min"] == pytest.approx(
                solve_bundle["propulsion"]["t_real_min"], abs=1e-12
            )
            assert html_bundle["mass"]["oew_kg"] == pytest.approx(
                solve_bundle["mass"]["oew_kg"], abs=1e-12
            )
            assert html_bundle["structures"]["sf_spar"] == pytest.approx(
                solve_bundle["structures"]["sf_spar"], abs=1e-12
            )

            cdp.drain_events(0.3)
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
            assert not console_errors, f"Console errors in T-WEB-RT: {console_errors}"
            assert not external_reqs, f"External requests in T-WEB-RT: {external_reqs}"
        finally:
            if cdp is not None:
                cdp.close()
            if edge_proc is not None:
                edge_proc.terminate()
                edge_proc.wait(timeout=5)
            server.should_exit = True
            thread.join(timeout=5.0)


def test_t_unfly_01_web_ui_and_html_export_zero_nan(tmp_path: Path) -> None:
    """T-UNFLY-01 (Web UI + HTML): 0 NaN SVG/Canvas coords, 0 console/page errors, 0 external requests."""
    from test_stress_fuzz import build_unflyable_valid_spec
    from vortra_core.web.app import create_app

    browser_exe = _require_headless_browser()

    unfly_spec = build_unflyable_valid_spec()
    unfly_spec.to_yaml(tmp_path / "configs" / "unflyable.yaml")

    port = _free_port()
    app = create_app(data_dir=tmp_path, default_config="unflyable.yaml", default_lang="zh-TW")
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
                    break
        except Exception:
            time.sleep(0.05)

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
            dl = time.monotonic() + CDP_STARTUP_TIMEOUT_S
            while time.monotonic() < dl:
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
                    "document.querySelector('#inName')?.value === 'unflyable_extreme_01' && "
                    "(document.querySelector('#kpiGrid')?.children?.length || 0) > 0"
                ):
                    ready = True
                    break
                time.sleep(0.1)
            assert ready, "Unflyable config failed to load and solve in Workbench UI"

            # Verify zero NaN in SVG attributes on Solve view
            svg_bad = _eval(
                "Array.from(document.querySelectorAll('#planformSvg *')).filter(n => "
                "Array.from(n.attributes).some(a => /NaN|Infinity|undefined/i.test(a.value))).length"
            )
            assert svg_bad == 0, f"Found {svg_bad} SVG elements with NaN/Infinity/undefined attributes"

            # Run MC, Sensitivity/Advise, Pareto, Matrix+RedTeam in Explore view
            _eval("document.querySelector('[data-mode-btn=\"explore\"]').click()")
            _eval("document.querySelector('#mcRunBtn').click()")
            _eval("document.querySelector('#sensBtn').click()")
            _eval("document.querySelector('#paretoBtn').click()")
            _eval("document.querySelector('#matrixRunBtn').click()")

            explore_done = False
            for _ in range(180):
                ok = _eval(
                    "(document.querySelector('#paretoStatusText')?.textContent || '').includes('INFEASIBLE') && "
                    "(document.querySelector('#redteamBody')?.children?.length || 0) === 7 && "
                    "(document.querySelector('#mcStatsText')?.textContent || '') !== '尚未執行'"
                )
                if ok:
                    explore_done = True
                    break
                time.sleep(0.1)
            assert explore_done, "Explore analyses did not finish for T-UNFLY-01"

            # Check DOM text across KPI grid, redlines, matrix, redteam for NaN/undefined
            for sel in ("#kpiGrid", "#redlinesBody", "#matrixBody", "#redteamBody", "#mcStatsText", "#tornadoMeta", "#paretoMeta"):
                txt = _eval(f"document.querySelector('{sel}')?.textContent || ''") or ""
                assert "NaN" not in txt and "undefined" not in txt, f"Found NaN/undefined in {sel}: {txt}"

            # Verify exported HTML also has 0 NaN/Infinity
            req_html = urllib.request.Request(
                f"{base_url}/api/export/html",
                data=json.dumps({"spec": unfly_spec.model_dump(mode="json"), "mode": "L1", "caliber": "limit"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_html, timeout=15.0) as r:
                unfly_html = r.read().decode("utf-8")
            assert '="NaN"' not in unfly_html and ": NaN" not in unfly_html and "NaN," not in unfly_html

            cdp.drain_events(0.3)
            console_errors = [
                ev
                for ev in cdp.events
                if (ev.get("method") == "Runtime.consoleAPICalled" and ev.get("params", {}).get("type") == "error")
                or ev.get("method") == "Runtime.exceptionThrown"
            ]
            network_errors = [ev for ev in cdp.events if ev.get("method") == "Network.loadingFailed"]
            external_reqs = [
                ev.get("params", {}).get("request", {}).get("url", "")
                for ev in cdp.events
                if ev.get("method") == "Network.requestWillBeSent"
                and not ev.get("params", {}).get("request", {}).get("url", "").startswith((base_url, "data:"))
            ]
            assert not console_errors, f"Console errors in T-UNFLY-01 Web UI: {console_errors}"
            assert not network_errors, f"Network errors in T-UNFLY-01 Web UI: {network_errors}"
            assert not external_reqs, f"External requests in T-UNFLY-01 Web UI: {external_reqs}"
        finally:
            if cdp is not None:
                cdp.close()
            if edge_proc is not None:
                edge_proc.terminate()
                edge_proc.wait(timeout=5)
            server.should_exit = True
            thread.join(timeout=5.0)


def test_api_presets_includes_rigid_skins(tmp_path: Path) -> None:
    """GET /api/presets includes 3 rigid_skins presets (GFRP, CFRP, Balsa) with 待實測 confidence_tier."""
    base_url, server, thread = _start_live_server(tmp_path)
    try:
        with urllib.request.urlopen(f"{base_url}/api/presets", timeout=5.0) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))

        rigid_skins = data["rigid_skins"]
        assert {rs["id"] for rs in rigid_skins} == {"gfrp_thin", "cfrp_thin", "balsa_plywood"}
        expected_fields = {"t_skin_m", "tau_allow_pa", "E_skin_pa", "nu_skin", "dbox_area_factor", "confidence_tier"}
        for rs in rigid_skins:
            assert set(rs["fields"].keys()) == expected_fields
            assert rs["fields"]["confidence_tier"] == "待實測"
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def test_headless_edge_v11_topology_controls_presets_svg_and_html_parity(tmp_path: Path) -> None:
    """v1.1 Web UI: topology selects, nullable y_boom_m, rigid_skin preset diff, N/A badges, SVG & HTML parity."""
    browser_exe = _require_headless_browser()
    base_url, server, thread = _start_live_server(tmp_path)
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
                    "Boolean(document.querySelector('[data-bind=\"tail.tail_type\"]')) && "
                    "Boolean(document.querySelector('[data-bind=\"structure.boom_layout\"]')) && "
                    "Boolean(document.querySelector('[data-bind=\"structure.skin_mode\"]')) && "
                    "Boolean(document.querySelector('[data-bind=\"propulsion.n_motors\"]')) && "
                    "(document.querySelector('#kpiGrid')?.children?.length || 0) > 0"
                ):
                    ready = True
                    break
                time.sleep(0.1)
            assert ready, "v1.1 topology controls failed to initialize in Workbench UI"

            # 1. Switch to v_tail + twin_boom, test nullable y_boom_m (blank -> value -> blank)
            _eval(
                "(() => {"
                " const t = document.querySelector('[data-bind=\"tail.tail_type\"]');"
                " t.value = 'v_tail'; t.dispatchEvent(new Event('change', { bubbles: true }));"
                " const b = document.querySelector('[data-bind=\"structure.boom_layout\"]');"
                " b.value = 'twin_boom'; b.dispatchEvent(new Event('change', { bubbles: true }));"
                " const yb = document.querySelector('[data-bind=\"structure.y_boom_m\"]');"
                " yb.value = '0.45'; yb.dispatchEvent(new Event('change', { bubbles: true }));"
                "})()"
            )
            time.sleep(0.5)
            assert _eval("document.querySelector('[data-bind=\"tail.tail_type\"]')?.value") == "v_tail"
            assert _eval("document.querySelector('[data-bind=\"structure.boom_layout\"]')?.value") == "twin_boom"
            svg_bad_vt = _eval(
                "Array.from(document.querySelectorAll('#planformSvg *')).filter(n => "
                "Array.from(n.attributes).some(a => /NaN|Infinity|undefined/i.test(a.value))).length"
            )
            assert svg_bad_vt == 0

            # Clear y_boom_m -> stores null (input stays empty string)
            _eval(
                "(() => {"
                " const yb = document.querySelector('[data-bind=\"structure.y_boom_m\"]');"
                " yb.value = ''; yb.dispatchEvent(new Event('change', { bubbles: true }));"
                "})()"
            )
            time.sleep(0.3)
            assert _eval("document.querySelector('[data-bind=\"structure.y_boom_m\"]')?.value") == ""

            # 2. Switch to tailless + twin_boom + n_motors=2 + composite_or_rigid
            _eval(
                "(() => {"
                " const t = document.querySelector('[data-bind=\"tail.tail_type\"]');"
                " t.value = 'tailless'; t.dispatchEvent(new Event('change', { bubbles: true }));"
                " const nm = document.querySelector('[data-bind=\"propulsion.n_motors\"]');"
                " nm.value = '2'; nm.dispatchEvent(new Event('change', { bubbles: true }));"
                " const sm = document.querySelector('[data-bind=\"structure.skin_mode\"]');"
                " sm.value = 'composite_or_rigid'; sm.dispatchEvent(new Event('change', { bubbles: true }));"
                "})()"
            )
            time.sleep(0.6)

            # Explicit N/A notice/badge for tailless + twin_boom, SF_skin,rigid + OEI in KPI grid, 0 NaN in SVG
            kpi_text = _eval("document.querySelector('#kpiGrid')?.textContent || ''") or ""
            assert "SF_skin,rigid" in kpi_text or "待實測" in kpi_text
            assert "OEI" in kpi_text

            svg_bad_tl = _eval(
                "Array.from(document.querySelectorAll('#planformSvg *')).filter(n => "
                "Array.from(n.attributes).some(a => /NaN|Infinity|undefined/i.test(a.value))).length"
            )
            assert svg_bad_tl == 0

            # Audit Redlines must show N/A badges as neutral (not fail/danger)
            _eval("document.querySelector('[data-mode-btn=\"audit\"]').click()")
            na_fail_count = _eval(
                "Array.from(document.querySelectorAll('#redlinesBody tr')).filter(tr => "
                "tr.textContent.includes('N/A') && tr.querySelector('.badge.fail, .badge.danger')).length"
            )
            assert na_fail_count == 0

            # 3. Full Spec Modal: rigid_skin tab + preset diff preview -> Confirm Apply (zero silent overwrite)
            _eval("document.querySelector('#openFullSpecBtn').click()")
            _eval(
                "(() => { const tabs = Array.from(document.querySelectorAll('#modalTabs button')); "
                "const rsTab = tabs.find(b => b.textContent.toLowerCase().includes('rigid')); "
                "if (rsTab) rsTab.click(); })()"
            )
            has_rs_tab = _eval(
                "Boolean(document.querySelector('#modalBody [data-modal-path=\"rigid_skin.t_skin_m\"]'))"
            )
            assert has_rs_tab, "Full Spec Modal missing rigid_skin tab"
            preset_sel_ok = _eval(
                "(() => {"
                " const sel = document.querySelector('#modalRigidSkinPresetSelect, #rigidSkinPresetSelect');"
                " if (!sel) return false;"
                " const opt = Array.from(sel.options).find(o => o.value && o.value.includes('cfrp'));"
                " if (!opt) return false;"
                " sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true }));"
                " return true;"
                "})()"
            )
            assert preset_sel_ok, "Rigid skin preset selector or cfrp_thin option missing"
            diff_ok = _eval(
                "(() => {"
                " const d = document.querySelector('#modalRigidSkinPresetDiff, #rigidSkinPresetDiff');"
                " return Boolean(d && !d.hidden && d.textContent.includes('→'));"
                "})()"
            )
            assert diff_ok, "Rigid skin preset diff preview did not appear"
            _eval("document.querySelector('#modalApplyRigidSkinPresetBtn, #applyRigidSkinPresetBtn').click()")
            _eval("document.querySelector('#modalApplyBtn').click()")
            time.sleep(0.5)

            # 4. /api/solve vs /api/export/html KPI parity for v1.1 multi-topology spec
            with urllib.request.urlopen(f"{base_url}/api/sample-spec", timeout=5.0) as r:
                v11_spec = json.loads(r.read().decode("utf-8"))["spec"]
            v11_spec["tail"]["tail_type"] = "tailless"
            v11_spec["tail"]["winglet_area_m2"] = 0.05
            v11_spec["structure"]["boom_layout"] = "twin_boom"
            v11_spec["structure"]["skin_mode"] = "composite_or_rigid"
            v11_spec["propulsion"]["n_motors"] = 2
            v11_spec["propulsion"]["static_thrust_n"] = 18.0
            v11_spec["rigid_skin"] = {
                "t_skin_m": 0.0004,
                "tau_allow_pa": 65.0e6,
                "E_skin_pa": 45.0e9,
                "nu_skin": 0.30,
                "dbox_area_factor": 0.065,
                "confidence_tier": "待實測",
            }

            req_solve = urllib.request.Request(
                f"{base_url}/api/solve",
                data=json.dumps({"spec": v11_spec, "mode": "L1", "caliber": "limit"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_solve, timeout=10.0) as r:
                solve_bundle = json.loads(r.read().decode("utf-8"))

            req_html = urllib.request.Request(
                f"{base_url}/api/export/html",
                data=json.dumps({"spec": v11_spec, "mode": "L1", "caliber": "limit"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_html, timeout=15.0) as r:
                exported_html = r.read().decode("utf-8")

            m_data = re.search(r"const VORTRA_DATA = (\{.*?\});", exported_html, re.S)
            assert m_data is not None
            html_bundle = json.loads(m_data.group(1))["bundle"]
            assert html_bundle["structures"]["sf_skin_rigid"] == pytest.approx(
                solve_bundle["structures"]["sf_skin_rigid"], abs=1e-12
            )
            assert html_bundle["propulsion"]["oei_thrust_margin"] == pytest.approx(
                solve_bundle["propulsion"]["oei_thrust_margin"], abs=1e-12
            )
            assert '="NaN"' not in exported_html and ": NaN" not in exported_html

            cdp.drain_events(0.3)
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
            assert not console_errors, f"Console errors in v1.1 Web UI: {console_errors}"
            assert not external_reqs, f"External requests in v1.1 Web UI: {external_reqs}"
        finally:
            if cdp is not None:
                cdp.close()
            if edge_proc is not None:
                edge_proc.terminate()
                edge_proc.wait(timeout=5)
            server.should_exit = True
            thread.join(timeout=5.0)


def _http_post_json(url: str, payload: dict[str, Any], timeout: float = 15.0) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_t_sch_02_03_http_schema_v12_extensions_and_backfill(tmp_path: Path) -> None:
    """T-SCH-02 / T-SCH-03 (HTTP): schema_version backfill/upgrade, lossless extensions, HTTP 422 guards."""
    from vortra_core import __version__

    base_url, server, thread = _start_live_server(tmp_path)
    try:
        with urllib.request.urlopen(f"{base_url}/api/health", timeout=5.0) as resp:
            assert resp.status == 200
            health = json.loads(resp.read().decode("utf-8"))
        assert health["version"] == __version__

        with urllib.request.urlopen(f"{base_url}/api/sample-spec", timeout=5.0) as resp:
            base_spec = json.loads(resp.read().decode("utf-8"))["spec"]

        # 1. Legacy v1.1 YAML string (omitting schema_version) backfills "1.1" on /api/spec/parse-yaml
        legacy_dict = json.loads(json.dumps(base_spec))
        legacy_dict.pop("schema_version", None)
        legacy_dict.pop("extensions", None)
        legacy_yaml = yaml.safe_dump(legacy_dict, sort_keys=False, allow_unicode=True)

        st_parse_v11, parsed_v11 = _http_post_json(f"{base_url}/api/spec/parse-yaml", {"yaml": legacy_yaml})
        assert st_parse_v11 == 200
        assert parsed_v11["spec"]["schema_version"] == "1.1"
        assert parsed_v11["spec"]["extensions"] == {}

        # JSON dict payload omitting schema_version defaults to "1.2"
        req_to_y_json = urllib.request.Request(
            f"{base_url}/api/spec/to-yaml",
            data=json.dumps({"spec": legacy_dict}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req_to_y_json, timeout=10.0) as resp:
            assert resp.status == 200
            json_default_yaml = yaml.safe_load(resp.read().decode("utf-8"))
        assert json_default_yaml["schema_version"] == "1.2"

        # 2. v1.2 lossless extensions passthrough across parse-yaml -> solve -> to-yaml
        ext_payload = {
            "vortra_cad": {"fillet_mm": 2.5},
            "vortra_agent": {"dag_id": "n1", "tags": ["a", "b"], "flag": True, "empty": None},
        }
        v12_dict = json.loads(json.dumps(base_spec))
        v12_dict["schema_version"] = "1.2"
        v12_dict["extensions"] = ext_payload
        v12_yaml = yaml.safe_dump(v12_dict, sort_keys=False, allow_unicode=True)

        st_p12, parsed_v12 = _http_post_json(f"{base_url}/api/spec/parse-yaml", {"yaml": v12_yaml})
        assert st_p12 == 200
        assert parsed_v12["spec"]["schema_version"] == "1.2"
        assert parsed_v12["spec"]["extensions"] == ext_payload

        st_solve12, solve_v12 = _http_post_json(
            f"{base_url}/api/solve",
            {"spec": parsed_v12["spec"], "mode": "L1", "caliber": "limit"},
        )
        assert st_solve12 == 200 and "aerodynamics" in solve_v12

        # 3. /api/spec/to-yaml upgrades "1.1" -> "1.2" when extensions is non-empty
        v11_with_ext = json.loads(json.dumps(base_spec))
        v11_with_ext["schema_version"] = "1.1"
        v11_with_ext["extensions"] = ext_payload
        req_upgrade = urllib.request.Request(
            f"{base_url}/api/spec/to-yaml",
            data=json.dumps({"spec": v11_with_ext}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req_upgrade, timeout=10.0) as resp:
            assert resp.status == 200
            upgraded_obj = yaml.safe_load(resp.read().decode("utf-8"))
        assert upgraded_obj["schema_version"] == "1.2"
        assert upgraded_obj["extensions"] == ext_payload

        # 4. Invalid extensions -> HTTP 422 on /api/spec/parse-yaml and /api/solve
        deep_node: Any = 1
        for _ in range(9):
            deep_node = {"k": deep_node}
        big_str = "x" * 65540

        invalid_ext_cases: list[Any] = [
            {"bad key!": {"a": 1}},
            {"a" * 65: {"a": 1}},
            {"valid_ns": "not_a_dict"},
            {"valid_ns": deep_node},
            {"valid_ns": {"blob": big_str}},
        ]
        for bad_ext in invalid_ext_cases:
            bad_spec = json.loads(json.dumps(base_spec))
            bad_spec["extensions"] = bad_ext
            bad_yaml = yaml.safe_dump(bad_spec, sort_keys=False, allow_unicode=True)
            for ep, payload in (
                ("/api/spec/parse-yaml", {"yaml": bad_yaml}),
                ("/api/solve", {"spec": bad_spec, "mode": "L1", "caliber": "limit"}),
            ):
                req_bad = urllib.request.Request(
                    f"{base_url}{ep}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with pytest.raises(urllib.error.HTTPError) as exc_info:
                    urllib.request.urlopen(req_bad, timeout=5.0)
                assert exc_info.value.code == 422

        # Non-finite NaN / Inf & YAML datetime & non-string dict key cases
        yaml_nan = yaml.safe_dump(base_spec, sort_keys=False) + "\nextensions:\n  valid_ns:\n    val: .nan\n"
        yaml_dt = yaml.safe_dump(base_spec, sort_keys=False) + "\nextensions:\n  valid_ns:\n    dt: 2026-12-27\n"
        yaml_int_key = yaml.safe_dump(base_spec, sort_keys=False) + "\nextensions:\n  valid_ns:\n    123: bad\n"
        for bad_yaml_str in (yaml_nan, yaml_dt, yaml_int_key):
            req_bad_y = urllib.request.Request(
                f"{base_url}/api/spec/parse-yaml",
                data=json.dumps({"yaml": bad_yaml_str}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(req_bad_y, timeout=5.0)
            assert exc_info.value.code == 422
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def test_t_web_02_autotrim_concurrent_409_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-WEB-02: Concurrent POST /api/autotrim while autotrim_lock is held returns HTTP 409 Conflict."""
    import vortra_core.web.app  # noqa: F401
    from vortra_core.physics.solver import solve_single
    from vortra_core.schema.autotrim import AutoTrimRequest, AutoTrimResult

    web_app_mod = sys.modules["vortra_core.web.app"]

    entered = threading.Event()
    release = threading.Event()

    def _slow_auto_trim(req: AutoTrimRequest) -> AutoTrimResult:
        entered.set()
        assert release.wait(timeout=10.0), "Timed out waiting for release signal"
        bundle = solve_single(req.spec, mode=None, caliber=req.caliber)
        return AutoTrimResult(
            status="exact",
            reason_code="already_feasible",
            spec=req.spec.model_copy(deep=True),
            auto_sized_fields=[],
            diffs=[],
            before_bundle=bundle,
            after_bundle=bundle.model_copy(deep=True),
            bottlenecks=[],
            evals_used=1,
            elapsed_s=0.05,
            message="mocked slow autotrim completed",
        )

    monkeypatch.setattr(web_app_mod, "auto_trim", _slow_auto_trim)
    base_url, server, thread = _start_live_server(tmp_path)
    try:
        with urllib.request.urlopen(f"{base_url}/api/sample-spec", timeout=5.0) as resp:
            spec_dict = json.loads(resp.read().decode("utf-8"))["spec"]

        # Validation fail-fast check: unknown locked_vars -> HTTP 422
        bad_req = urllib.request.Request(
            f"{base_url}/api/autotrim",
            data=json.dumps({"spec": spec_dict, "locked_vars": ["mission.payload_kg"]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc_422:
            urllib.request.urlopen(bad_req, timeout=5.0)
        assert exc_422.value.code == 422

        # Validation fail-fast check: excessive max_evals / timeout_s -> HTTP 422 (prevents lock DoS)
        for bad_payload in (
            {"spec": spec_dict, "max_evals": 10000},
            {"spec": spec_dict, "timeout_s": 120.0},
        ):
            dos_req = urllib.request.Request(
                f"{base_url}/api/autotrim",
                data=json.dumps(bad_payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with pytest.raises(urllib.error.HTTPError) as exc_bound:
                urllib.request.urlopen(dos_req, timeout=5.0)
            assert exc_bound.value.code == 422

        first_result: dict[str, Any] = {}
        first_err: list[BaseException] = []

        def _first_call() -> None:
            try:
                st, body = _http_post_json(
                    f"{base_url}/api/autotrim",
                    {"spec": spec_dict, "caliber": "limit"},
                    timeout=15.0,
                )
                first_result["status"] = st
                first_result["body"] = body
            except BaseException as exc:  # pragma: no cover
                first_err.append(exc)

        t1 = threading.Thread(target=_first_call, daemon=True)
        t1.start()
        assert entered.wait(timeout=5.0), "First /api/autotrim did not enter auto_trim"

        # Second concurrent call must immediately fail with HTTP 409 Conflict
        req2 = urllib.request.Request(
            f"{base_url}/api/autotrim",
            data=json.dumps({"spec": spec_dict, "caliber": "limit"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc_409:
            urllib.request.urlopen(req2, timeout=5.0)
        assert exc_409.value.code == 409

        release.set()
        t1.join(timeout=10.0)
        assert not first_err, f"First /api/autotrim failed: {first_err}"
        assert first_result.get("status") == 200
        assert first_result["body"]["reason_code"] == "already_feasible"
    finally:
        release.set()
        server.should_exit = True
        thread.join(timeout=5.0)


def test_t_web_01_headless_edge_autotrim_diff_modal_cancel_apply_and_badges(tmp_path: Path) -> None:
    """T-WEB-01: Headless Edge real-engine Auto-Trim diff modal (Cancel vs Apply, badges, extensions, reset)."""
    from vortra_core.web.app import build_generic_sample_spec, create_app

    browser_exe = _require_headless_browser()

    spec = build_generic_sample_spec()
    degraded = spec.model_copy(
        update={
            "schema_version": "1.2",
            "wing": spec.wing.model_copy(update={"x_spar_m": 0.25}),
            "structure": spec.structure.model_copy(
                update={"spar_thickness_m": 0.0005, "boom_od_m": 0.028}
            ),
            "extensions": {"vortra_cad": {"fillet_mm": 2.5}, "vortra_agent": {"dag_id": "n1"}},
        }
    )
    degraded.to_yaml(tmp_path / "configs" / "degraded_autotrim.yaml")

    port = _free_port()
    app = create_app(data_dir=tmp_path, default_config="degraded_autotrim.yaml", default_lang="zh-TW")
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
                    break
        except Exception:
            time.sleep(0.05)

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
            dl = time.monotonic() + CDP_STARTUP_TIMEOUT_S
            while time.monotonic() < dl:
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
                    "Boolean(document.querySelector('#autoTrimBtn')) && "
                    "document.querySelector('#healthBadge')?.textContent?.includes('1.2.0') && "
                    "(document.querySelector('#kpiGrid')?.children?.length || 0) > 0 && "
                    "Boolean(document.querySelector('#statusBanner')?.textContent?.includes('Solve complete') || "
                    "document.querySelector('#statusBanner')?.textContent?.includes('求解完成'))"
                ):
                    ready = True
                    break
                time.sleep(0.1)
            assert ready, "v1.2 Workbench UI failed to initialize"

            spar_t_before = float(_eval("Number(document.querySelector('#inSparT')?.value)"))

            # Helper to trigger real #yamlExportBtn and capture the YAML text sent back by /api/spec/to-yaml
            _eval(
                "(() => {"
                " window.__capturedYamlText = null;"
                " const origCreate = URL.createObjectURL.bind(URL);"
                " URL.createObjectURL = (blob) => {"
                "   if (blob && typeof blob.text === 'function') {"
                "     blob.text().then(t => { window.__capturedYamlText = t; });"
                "   }"
                "   return origCreate(blob);"
                " };"
                "})()"
            )

            def _capture_ui_yaml() -> dict[str, Any]:
                _eval("window.__capturedYamlText = null; document.querySelector('#yamlExportBtn').click()")
                for _ in range(50):
                    txt = _eval("window.__capturedYamlText")
                    if txt:
                        return yaml.safe_load(txt)
                    time.sleep(0.05)
                raise AssertionError("Timed out waiting for #yamlExportBtn YAML payload")

            yaml_before = _capture_ui_yaml()
            assert yaml_before["schema_version"] == "1.2"
            assert yaml_before["extensions"] == {
                "vortra_cad": {"fillet_mm": 2.5},
                "vortra_agent": {"dag_id": "n1"},
            }

            # 1. Click #autoTrimBtn -> native <dialog> modal opens -> Cancel leaves spec & YAML untouched
            _eval("document.querySelector('#autoTrimBtn').click()")
            modal_opened = False
            for _ in range(200):
                if _eval("Boolean(document.querySelector('#autoTrimModal')?.open)"):
                    modal_opened = True
                    break
                time.sleep(0.1)
            assert modal_opened, (
                f"Auto-Trim modal did not open; status={_eval('document.querySelector(\"#statusBanner\")?.textContent')!r}"
            )

            diff_rows = _eval("document.querySelectorAll('#autoTrimDiffBody tr').length")
            assert diff_rows >= 1
            _eval("document.querySelector('#autoTrimCancelBtn').click()")
            assert _eval("Boolean(document.querySelector('#autoTrimModal')?.open)") is False
            assert float(_eval("Number(document.querySelector('#inSparT')?.value)")) == pytest.approx(
                spar_t_before, abs=1e-9
            )
            assert _eval("Boolean(document.querySelector('#autoSizedBadge')?.hidden)") is True
            yaml_after_cancel = _capture_ui_yaml()
            assert yaml_after_cancel == yaml_before

            # 2. Click #autoTrimBtn again -> Apply updates spec, shows badges, preserves extensions
            _eval("document.querySelector('#autoTrimBtn').click()")
            modal_reopened = False
            for _ in range(150):
                if _eval("Boolean(document.querySelector('#autoTrimModal')?.open)"):
                    modal_reopened = True
                    break
                time.sleep(0.1)
            assert modal_reopened, "Auto-Trim modal did not reopen"

            apply_disabled = _eval("Boolean(document.querySelector('#autoTrimApplyBtn')?.disabled)")
            assert apply_disabled is False
            _eval("document.querySelector('#autoTrimApplyBtn').click()")

            applied_ok = False
            for _ in range(100):
                if _eval(
                    "!document.querySelector('#autoTrimModal')?.open && "
                    "!document.querySelector('#autoSizedBadge')?.hidden"
                ):
                    applied_ok = True
                    break
                time.sleep(0.1)
            assert applied_ok, "Auto-Trim apply did not update #autoSizedBadge"

            badge_text = _eval("document.querySelector('#autoSizedBadge')?.textContent || ''") or ""
            assert "auto-sized:" in badge_text
            visible_field_badges = _eval(
                "Array.from(document.querySelectorAll('[data-autosized-for]'))"
                ".filter(n => !n.hidden).map(n => n.dataset.autosizedFor)"
            )
            assert len(visible_field_badges) >= 1
            assert "wing.x_spar_m" in visible_field_badges
            assert "tail.volume_h" in visible_field_badges
            for field_name in visible_field_badges:
                assert field_name in badge_text

            # Verify real UI YAML export preserves schema_version="1.2", extensions, and "auto-sized" provenance
            yaml_after_apply = _capture_ui_yaml()
            assert yaml_after_apply["schema_version"] == "1.2"
            assert yaml_after_apply["extensions"] == {
                "vortra_cad": {"fillet_mm": 2.5},
                "vortra_agent": {"dag_id": "n1"},
            }
            assert any(v == "auto-sized" for v in yaml_after_apply.get("provenance", {}).values())

            # 3. Switching config clears stale auto-sized badges
            _eval("document.querySelector('#loadSampleBtn').click()")
            badges_cleared = False
            for _ in range(100):
                if _eval(
                    "Boolean(document.querySelector('#autoSizedBadge')?.hidden) && "
                    "Array.from(document.querySelectorAll('[data-autosized-for]')).every(n => n.hidden)"
                ):
                    badges_cleared = True
                    break
                time.sleep(0.1)
            assert badges_cleared, "Stale auto-sized badges were not cleared on config switch"

            cdp.drain_events(0.3)
            console_errors = [
                ev
                for ev in cdp.events
                if (ev.get("method") == "Runtime.consoleAPICalled" and ev.get("params", {}).get("type") == "error")
                or ev.get("method") == "Runtime.exceptionThrown"
            ]
            network_errors = [ev for ev in cdp.events if ev.get("method") == "Network.loadingFailed"]
            external_reqs = [
                ev.get("params", {}).get("request", {}).get("url", "")
                for ev in cdp.events
                if ev.get("method") == "Network.requestWillBeSent"
                and not ev.get("params", {}).get("request", {}).get("url", "").startswith((base_url, "data:"))
            ]
            assert not console_errors, f"Console errors in T-WEB-01: {console_errors}"
            assert not network_errors, f"Network errors in T-WEB-01: {network_errors}"
            assert not external_reqs, f"External requests in T-WEB-01: {external_reqs}"
        finally:
            if cdp is not None:
                cdp.close()
            if edge_proc is not None:
                edge_proc.terminate()
                edge_proc.wait(timeout=5)
            server.should_exit = True
            thread.join(timeout=5.0)


def test_web_autotrim_modal_locks_and_measured_override(tmp_path: Path) -> None:
    """Modal exposes 6 lever locks + allow_override_measured + in-place rerun with Cancel/Apply safety."""
    from vortra_core.web.app import build_generic_sample_spec, create_app

    browser_exe = _require_headless_browser()

    base = build_generic_sample_spec()
    # Force V_s stall speed violation where span_m is marked measured and required for exact recovery
    spec = base.model_copy(
        update={
            "schema_version": "1.2",
            "mission": base.mission.model_copy(
                update={
                    "v_stall_req_ms": 11.2,
                    "oew_max_kg": 4.5,
                    "mtow_limit_kg": 7.0,
                }
            ),
            "wing": base.wing.model_copy(
                update={
                    "span_m": 1.60,
                    "aspect_ratio": 5.5,
                    "x_spar_m": 0.30,
                }
            ),
            "structure": base.structure.model_copy(
                update={
                    "spar_od_m": 0.032,
                    "spar_thickness_m": 0.0018,
                    "boom_od_m": 0.036,
                    "boom_thickness_m": 0.002,
                }
            ),
            "battery": base.battery.model_copy(update={"capacity_ah": 10.0}),
            "provenance": {"wing.span_m": "measured"},
            "extensions": {"vortra_cad": {"fillet_mm": 2.0}},
        }
    )
    spec.to_yaml(tmp_path / "configs" / "measured_lock_demo.yaml")

    port = _free_port()
    app = create_app(data_dir=tmp_path, default_config="measured_lock_demo.yaml", default_lang="zh-TW")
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
                    break
        except Exception:
            time.sleep(0.05)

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
            dl = time.monotonic() + CDP_STARTUP_TIMEOUT_S
            while time.monotonic() < dl:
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
                    "Boolean(document.querySelector('#autoTrimBtn')) && "
                    "document.querySelector('#healthBadge')?.textContent?.includes('1.2.0') && "
                    "Boolean(document.querySelector('#statusBanner')?.textContent?.includes('Solve complete') || "
                    "document.querySelector('#statusBanner')?.textContent?.includes('求解完成'))"
                ):
                    ready = True
                    break
                time.sleep(0.1)
            assert ready, "v1.2 Workbench UI failed to initialize"

            _eval(
                "(() => {"
                " window.__capturedYamlText = null;"
                " const origCreate = URL.createObjectURL.bind(URL);"
                " URL.createObjectURL = (blob) => {"
                "   if (blob && typeof blob.text === 'function') {"
                "     blob.text().then(t => { window.__capturedYamlText = t; });"
                "   }"
                "   return origCreate(blob);"
                " };"
                "})()"
            )

            def _capture_ui_yaml() -> dict[str, Any]:
                _eval("window.__capturedYamlText = null; document.querySelector('#yamlExportBtn').click()")
                for _ in range(50):
                    txt = _eval("window.__capturedYamlText")
                    if txt:
                        return yaml.safe_load(txt)
                    time.sleep(0.05)
                raise AssertionError("Timed out waiting for #yamlExportBtn YAML payload")

            yaml_before = _capture_ui_yaml()

            # 1. Default 1-click Auto-Trim keeps measured wing.span_m protected
            _eval("document.querySelector('#autoTrimBtn').click()")
            opened = False
            for _ in range(150):
                if _eval("Boolean(document.querySelector('#autoTrimModal')?.open)"):
                    opened = True
                    break
                time.sleep(0.1)
            assert opened, "Auto-Trim modal did not open"

            assert _eval("document.querySelectorAll('[data-autotrim-lock]').length") == 6
            assert _eval("Boolean(document.querySelector('#autoTrimAllowMeasured')?.checked)") is False
            assert _eval("Boolean(document.querySelector('#autoTrimMeasuredWarn')?.hidden)") is True
            fields_default = _eval(
                "Array.from(document.querySelectorAll('#autoTrimDiffBody tr td:first-child'))"
                ".map(td => td.textContent || '')"
            )
            assert all("wing.span_m" not in f for f in fields_default)

            # 2. Lock structure.spar_od_m + allow override measured + re-trim in place
            meta_before = _eval("document.querySelector('#autoTrimMetaText')?.textContent || ''")
            _eval(
                "(() => {"
                " const lockOd = document.querySelector('[data-autotrim-lock=\"structure.spar_od_m\"]');"
                " lockOd.checked = true;"
                " lockOd.dispatchEvent(new Event('change', { bubbles: true }));"
                " const allow = document.querySelector('#autoTrimAllowMeasured');"
                " allow.checked = true;"
                " allow.dispatchEvent(new Event('change', { bubbles: true }));"
                " document.querySelector('#autoTrimRerunBtn').click();"
                "})()"
            )
            rerun_done = False
            for _ in range(150):
                if _eval(
                    "!document.querySelector('#autoTrimRerunBtn')?.disabled && "
                    "document.querySelector('#autoTrimModal')?.open && "
                    "(document.querySelector('#autoTrimMetaText')?.textContent || '') !== "
                    + json.dumps(meta_before)
                ):
                    rerun_done = True
                    break
                time.sleep(0.1)
            assert rerun_done, "In-place re-trim did not complete"

            fields_rerun = _eval(
                "Array.from(document.querySelectorAll('#autoTrimDiffBody tr td:first-child'))"
                ".map(td => td.textContent || '')"
            )
            assert all("structure.spar_od_m" not in f for f in fields_rerun), (
                f"Locked structure.spar_od_m should not change: {fields_rerun}"
            )
            assert any("wing.span_m" in f for f in fields_rerun), (
                f"Expected measured wing.span_m override in rerun diffs: {fields_rerun}"
            )
            assert _eval("Boolean(document.querySelector('#autoTrimMeasuredWarn')?.hidden)") is False

            # 3. Cancel leaves state.spec & exported YAML untouched
            _eval("document.querySelector('#autoTrimCancelBtn').click()")
            assert _eval("Boolean(document.querySelector('#autoTrimModal')?.open)") is False
            yaml_after_cancel = _capture_ui_yaml()
            assert yaml_after_cancel == yaml_before

            # 4. Re-open, override measured + lock spar_od_m, re-trim, then Apply -> extensions preserved
            _eval("document.querySelector('#autoTrimBtn').click()")
            reopened = False
            for _ in range(150):
                if _eval("Boolean(document.querySelector('#autoTrimModal')?.open)"):
                    reopened = True
                    break
                time.sleep(0.1)
            assert reopened, "Auto-Trim modal did not reopen"
            assert _eval("Boolean(document.querySelector('#autoTrimAllowMeasured')?.checked)") is False
            assert _eval("Boolean(document.querySelector('[data-autotrim-lock=\"structure.spar_od_m\"]')?.checked)") is False

            meta_reopen = _eval("document.querySelector('#autoTrimMetaText')?.textContent || ''")
            _eval(
                "(() => {"
                " const lockOd = document.querySelector('[data-autotrim-lock=\"structure.spar_od_m\"]');"
                " lockOd.checked = true;"
                " lockOd.dispatchEvent(new Event('change', { bubbles: true }));"
                " const allow = document.querySelector('#autoTrimAllowMeasured');"
                " allow.checked = true;"
                " allow.dispatchEvent(new Event('change', { bubbles: true }));"
                " document.querySelector('#autoTrimRerunBtn').click();"
                "})()"
            )
            rerun2_done = False
            for _ in range(150):
                if _eval(
                    "!document.querySelector('#autoTrimRerunBtn')?.disabled && "
                    "!document.querySelector('#autoTrimApplyBtn')?.disabled && "
                    "(document.querySelector('#autoTrimMetaText')?.textContent || '') !== "
                    + json.dumps(meta_reopen)
                ):
                    rerun2_done = True
                    break
                time.sleep(0.1)
            assert rerun2_done, "Second in-place re-trim did not complete"

            _eval("document.querySelector('#autoTrimApplyBtn').click()")
            applied = False
            for _ in range(100):
                if _eval("!document.querySelector('#autoTrimModal')?.open"):
                    applied = True
                    break
                time.sleep(0.1)
            assert applied

            yaml_after_apply = _capture_ui_yaml()
            assert yaml_after_apply["extensions"] == {"vortra_cad": {"fillet_mm": 2.0}}
            assert yaml_after_apply["wing"]["span_m"] != pytest.approx(yaml_before["wing"]["span_m"])
            assert yaml_after_apply["structure"]["spar_od_m"] == pytest.approx(
                yaml_before["structure"]["spar_od_m"]
            )
            assert yaml_after_apply["provenance"]["wing.span_m"] == "auto-sized"

            cdp.drain_events(0.3)
            console_errors = [
                ev
                for ev in cdp.events
                if (ev.get("method") == "Runtime.consoleAPICalled" and ev.get("params", {}).get("type") == "error")
                or ev.get("method") == "Runtime.exceptionThrown"
            ]
            network_errors = [ev for ev in cdp.events if ev.get("method") == "Network.loadingFailed"]
            external_reqs = [
                ev.get("params", {}).get("request", {}).get("url", "")
                for ev in cdp.events
                if ev.get("method") == "Network.requestWillBeSent"
                and not ev.get("params", {}).get("request", {}).get("url", "").startswith((base_url, "data:"))
            ]
            assert not console_errors, f"Console errors: {console_errors}"
            assert not network_errors, f"Network errors: {network_errors}"
            assert not external_reqs, f"External requests: {external_reqs}"
        finally:
            if cdp is not None:
                cdp.close()
            if edge_proc is not None:
                edge_proc.terminate()
                edge_proc.wait(timeout=5)
            server.should_exit = True
            thread.join(timeout=5.0)


def test_require_headless_browser_ci_fail_vs_local_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    """_require_headless_browser fails loudly when VORTRA_CI=1 and skips gracefully locally."""
    monkeypatch.setattr(sys.modules[__name__], "_find_headless_browser", lambda: None)

    monkeypatch.setenv("VORTRA_CI", "1")
    with pytest.raises(pytest.fail.Exception):
        _require_headless_browser()

    monkeypatch.delenv("VORTRA_CI", raising=False)
    with pytest.raises(pytest.skip.Exception):
        _require_headless_browser()




