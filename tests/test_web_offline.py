"""Gate D UI offline tests: zero external assets, live APIs, and network-blocked headless Edge."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
import uvicorn

EDGE_EXE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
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


@pytest.mark.skipif(not EDGE_EXE.exists(), reason="Local msedge.exe not available for headless test")
def test_headless_edge_network_blocked_mc_and_exports(tmp_path: Path) -> None:
    """Gate D: launch headless Edge with all external hosts blocked, run 5,000 MC + 5 exports."""
    base_url, server, thread = _start_live_server(tmp_path)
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
