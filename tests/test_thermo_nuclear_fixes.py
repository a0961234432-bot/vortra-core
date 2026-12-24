"""Fail-First regression tests for Thermo-Nuclear Review 8 verified defects.

Zero private paths or private project keywords are embedded in this file.
Optional private cross-check reads from VORTRA_DATA_DIR when explicitly set.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"


def _vortra_data_dir() -> Path | None:
    raw = os.environ.get("VORTRA_DATA_DIR")
    return Path(raw) if raw else None


def test_fix1_propulsion_eta_p_asymmetric_peak_and_batch_parity() -> None:
    """Fix 1: eta_p(J) asymmetric peak locked at j_peak = 0.72 * j0 with max == eta_p_nom."""
    from vortra_core.physics import propulsion, solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    d = spec.propulsion.diameter_m
    p = spec.propulsion.pitch_m
    rpm = spec.propulsion.rpm_nominal
    eta_nom = spec.propulsion.eta_p
    j0 = 1.15 * (p / d)
    j_peak = 0.72 * j0

    # Verify analytical fallback in PropellerJCurve
    ts = propulsion.PropellerJCurve(
        diameter_m=d,
        pitch_m=p,
        static_thrust_n=spec.propulsion.static_thrust_n,
        rpm_nominal=rpm,
        eta_p_nom=eta_nom,
    )
    j_grid = np.linspace(0.0, j0, 201, dtype=np.float64)
    v_grid = j_grid * (rpm / 60.0) * d
    res_grid = ts.eval_thrust_power(airspeed_ms=v_grid, rpm=rpm)
    eta_grid = np.asarray(res_grid["eta_p"], dtype=np.float64)

    assert np.all(np.isfinite(eta_grid))
    assert np.all(eta_grid >= 0.0)
    assert np.all(eta_grid <= eta_nom + 1e-12), f"eta_p exceeded eta_p_nom: max={eta_grid.max()}"
    assert float(eta_grid[0]) == pytest.approx(0.0, abs=1e-12)
    assert float(eta_grid[-1]) == pytest.approx(0.0, abs=1e-12)

    v_peak = j_peak * (rpm / 60.0) * d
    eta_at_peak = float(ts.eval_thrust_power(airspeed_ms=v_peak, rpm=rpm)["eta_p"])
    assert eta_at_peak == pytest.approx(eta_nom, rel=1e-12, abs=1e-12)

    # Also verify compute_propulsion_batch peak & scalar/batch parity across 5 cruise speeds
    v_sweep = np.linspace(0.55 * j0, 0.85 * j0, 5, dtype=np.float64) * (rpm / 60.0) * d
    v0_val = spec.battery.V_0_v if spec.battery.V_0_v is not None else spec.battery.nominal_voltage_v
    k1_val = spec.battery.k_1_v_per_ah if spec.battery.k_1_v_per_ah is not None else 0.30
    prop_kwargs: dict[str, Any] = {
        "w_act_kg": 4.0,
        "mtow_des_kg": 4.0,
        "drag_cruise_n": 6.0,
        "cd0": 0.03,
        "s_w_m2": 0.6,
        "span_m": spec.wing.span_m,
        "aspect_ratio": spec.wing.aspect_ratio,
        "oswald_e": 0.8,
        "cl_max_eff": 1.2,
        "v_lof_ms": 12.0,
        "rho_kg_m3": 1.184,
        "diameter_m": d,
        "pitch_m": p,
        "eta_p_nom": eta_nom,
        "eta_em": spec.propulsion.eta_em,
        "static_thrust_n": spec.propulsion.static_thrust_n,
        "rpm_nominal": rpm,
        "avionics_power_w": spec.propulsion.avionics_power_w,
        "servo_stall_power_w": spec.propulsion.servo_stall_power_w,
        "go_around_thrust_factor": spec.propulsion.go_around_thrust_factor,
        "mu_asphalt": spec.gear.mu_asphalt,
        "mu_grass": spec.gear.mu_grass,
        "z_cg_m": spec.gear.z_cg_m,
        "capacity_ah": spec.battery.capacity_ah,
        "nominal_voltage_v": spec.battery.nominal_voltage_v,
        "v0_v": v0_val,
        "k1_v_per_ah": k1_val,
        "v_cutoff_v": spec.battery.V_cutoff_v,
        "dcir_ohm": spec.battery.dcir_ohm,
        "peukert_n": spec.battery.peukert_n,
        "peukert_rt_h": spec.battery.peukert_rt_h,
        "dod": spec.battery.dod,
        "go_around_ocv_v": spec.battery.go_around_ocv_v,
        "fidelity": "L1",
    }
    prop_batch = propulsion.compute_propulsion_batch(v_cruise_ms=v_sweep, **prop_kwargs)
    eta_cr_batch = np.asarray(prop_batch["eta_p_cruise"], dtype=np.float64)
    assert np.all(eta_cr_batch <= eta_nom + 1e-12), (
        f"compute_propulsion_batch eta_p_cruise exceeded eta_p_nom: max={eta_cr_batch.max()}"
    )

    # Check peak directly in compute_propulsion_batch
    prop_peak = propulsion.compute_propulsion_batch(v_cruise_ms=v_peak, **prop_kwargs)
    assert float(prop_peak["eta_p_cruise"]) == pytest.approx(eta_nom, rel=1e-12, abs=1e-12)

    batch_s = solver.solve_batch(spec, {"v_cruise_ms": v_sweep}, mode="L1", caliber="limit")
    for idx, vc in enumerate(v_sweep):
        s_i = spec.model_copy(deep=True)
        s_i.mission.v_cruise_ms = float(vc)
        sc = solver.solve_single(s_i, mode="L1", caliber="limit")
        assert abs(float(batch_s["t_real_min"][idx]) - sc.propulsion.t_real_min) < 1e-12
        assert abs(float(batch_s["p_el_cruise_w"][idx]) - sc.propulsion.p_el_cruise_w) < 1e-12
        assert abs(float(batch_s["i_sag_pk_a"][idx]) - sc.propulsion.i_sag_pk_a) < 1e-12


def test_fix2_sf_joints_includes_sf_petg_z_scalar_batch_and_l3(tmp_path: Path) -> None:
    """Fix 2: sf_joints includes sf_petg_z in L1 scalar, batch, and L3 recalibration."""
    from vortra_core.calibration.store import CalibrationStore
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.joints.cfpetg_uts_z_pa = 8.0e6  # Force Z-interlayer to be governing joint mode
    b = solver.solve_single(spec, mode="L1", caliber="limit")
    assert b.structures.sf_petg_z < min(
        b.structures.sf_bear,
        b.structures.sf_shear_out,
        b.structures.sf_net_tension,
        b.structures.sf_petg_xy,
    )
    assert b.structures.sf_joints <= b.structures.sf_petg_z + 1e-12
    assert b.structures.sf_joints == pytest.approx(b.structures.sf_petg_z, rel=1e-12)

    batch = solver.solve_batch(spec, {"v_cruise_ms": np.array([spec.mission.v_cruise_ms])}, mode="L1", caliber="limit")
    assert abs(float(batch["sf_joints"][0]) - b.structures.sf_joints) < 1e-12

    # L3 recalibration of sf_bear must still keep sf_petg_z inside sf_joints min(...)
    store = CalibrationStore(tmp_path / "gate3_logs.jsonl")
    store.record(
        id="G3-JNT",
        config_id=spec.name,
        predicted=b.structures.sf_bear,
        measured=b.structures.sf_bear * 1.10,
        unit="-",
        status="GREEN",
        subsystem="joints",
        kpi="sf_bear",
    )
    provider = solver.CalibrationFidelityProvider(store=store, config_id=spec.name)
    spec_l3 = spec.model_copy(deep=True)
    spec_l3.fidelity.joints = "L3"
    b_l3 = solver.solve_single(spec_l3, mode=None, caliber="limit", provider=provider)
    assert b_l3.structures.sf_joints <= b_l3.structures.sf_petg_z + 1e-12

    data_dir = _vortra_data_dir()
    if data_dir is not None and (data_dir / "configs" / "a4.yaml").exists():
        a4 = AircraftSpec.from_yaml(data_dir / "configs" / "a4.yaml")
        b_a4 = solver.solve_single(a4, mode="L1", caliber="limit")
        assert b_a4.structures.sf_joints == pytest.approx(b_a4.structures.sf_petg_z, rel=1e-12)


def test_fix3_cardboard_seydel_bnt_and_garbowski_hygrothermal_coupling() -> None:
    """Fix 3: Seydel uses (BNT_MD * BNT_CD^3)^0.25 and Garbowski scales with (T, RH%)."""
    from vortra_core.physics import solver, structures
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.cardboard.coating_factor = 1.0
    spec.mission.temperature_c = 25.0
    flute = spec.cardboard.flute

    k_md_80 = float(structures.mrowczynski_knockdown(flute, "BNT_MD", 25.0, 80.0)["factor"])
    k_cd_80 = float(structures.mrowczynski_knockdown(flute, "BNT_CD", 25.0, 80.0)["factor"])
    k_sst_80 = float(structures.mrowczynski_knockdown(flute, "SST", 25.0, 80.0)["factor"])
    k_seydel_80 = (k_md_80 * (k_cd_80**3)) ** 0.25
    assert k_seydel_80 != pytest.approx(k_sst_80, rel=1e-3)

    k_md_90 = float(structures.mrowczynski_knockdown(flute, "BNT_MD", 25.0, 90.0)["factor"])
    k_cd_90 = float(structures.mrowczynski_knockdown(flute, "BNT_CD", 25.0, 90.0)["factor"])
    k_seydel_90 = (k_md_90 * (k_cd_90**3)) ** 0.25

    b = solver.solve_single(spec, mode="L1", caliber="limit")
    assert b.structures.k_hum_80 == pytest.approx(k_seydel_80, rel=1e-12)
    assert b.structures.k_hum_90 == pytest.approx(k_seydel_90, rel=1e-12)

    p_cr_vals = []
    for rh in (50.0, 65.0, 80.0, 90.0):
        s_rh = spec.model_copy(deep=True)
        s_rh.mission.relative_humidity_pct = rh
        b_rh = solver.solve_single(s_rh, mode="L1", caliber="limit")
        p_cr_vals.append(b_rh.structures.p_cr_garbowski_n_per_m)

    assert all(p_cr_vals[i] > p_cr_vals[i + 1] for i in range(len(p_cr_vals) - 1)), (
        f"p_cr_garbowski did not strictly decrease with RH%: {p_cr_vals}"
    )


def test_fix4_public_repo_hygiene_zero_private_paths_or_fromhex() -> None:
    """Fix 4: Always-on public repo hygiene check (zero private paths/repo names/fromhex)."""
    # Dynamically construct forbidden needles so this test file itself stays clean.
    forbidden = {
        "private_data_repo": "-".join(("pair", "uav", "data")),
        "local_drive_win": ":\\".join(("a", "gemini")),
        "local_drive_posix": ":/".join(("a", "gemini")),
        "hex_decoder": ".".join(("bytes", "fromhex")),
    }
    text_exts = {".py", ".yaml", ".yml", ".json", ".csv", ".md", ".toml", ".html", ".js", ".css", ".txt"}
    root_files = ("README.md", "AGY_IMPLEMENTATION_PLAN.md", "pyproject.toml", "LICENSE")

    targets: list[Path] = [REPO_ROOT / f for f in root_files if (REPO_ROOT / f).exists()]
    for sub in ("src", "tests"):
        root = REPO_ROOT / sub
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts or ".egg-info" in path.parts:
                continue
            if path.suffix.lower() in text_exts:
                targets.append(path)

    hits: list[str] = []
    for path in targets:
        rel = path.relative_to(REPO_ROOT).as_posix()
        content_lower = path.read_text(encoding="utf-8", errors="ignore").lower()
        for label, needle in forbidden.items():
            if needle in content_lower:
                hits.append(f"{rel}: [{label}]")

    assert not hits, f"Public repository hygiene violations detected: {hits}"


def test_fix5_openvsp_tail_quarter_chord_moment_arm() -> None:
    """Fix 5: OpenVSP H-Tail and V-Tail positions align quarter-chord to quarter-chord."""
    from vortra_core.bridges.export_vspscript import export_vspscript
    from vortra_core.physics.solver import solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    bundle = solve_single(spec, mode="L1", caliber="limit")
    vsp_text = export_vspscript(spec, bundle=bundle)

    def _extract_geom_val(id_var: str, parm_name: str) -> float:
        pat = rf'SetParmVal\({id_var},\s*"{parm_name}",\s*"[^"]+",\s*([0-9eE+\-\.]+)\);'
        m = re.search(pat, vsp_text)
        assert m is not None, f"Could not find {parm_name} for {id_var} in .vspscript"
        return float(m.group(1))

    x_wing_le = _extract_geom_val("wing_id", "X_Rel_Location")
    c_r_w = _extract_geom_val("wing_id", "Root_Chord")
    x_htail = _extract_geom_val("htail_id", "X_Rel_Location")
    c_r_h = _extract_geom_val("htail_id", "Root_Chord")
    x_vtail = _extract_geom_val("vtail_id", "X_Rel_Location")
    c_r_v = _extract_geom_val("vtail_id", "Root_Chord")

    l_v = spec.tail.arm_v_m if spec.tail.arm_v_m is not None else spec.tail.arm_h_m
    assert (x_htail + 0.25 * c_r_h) - (x_wing_le + 0.25 * c_r_w) == pytest.approx(spec.tail.arm_h_m, abs=1e-5)
    assert (x_vtail + 0.25 * c_r_v) - (x_wing_le + 0.25 * c_r_w) == pytest.approx(l_v, abs=1e-5)


def test_fix6_export_tex_traditional_chinese_cjk_and_pdflatex_fallback() -> None:
    """Fix 6: export_tex supports conditional xeCJK for CJK and ASCII fallback when cjk=False."""
    from vortra_core.bridges.export_tex import export_tex
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.description = "固定翼無人機濕熱耦合審計 (100% 離線 & #1)"

    tex_cjk = export_tex(spec)
    assert r"\ifdefined\XeTeXversion" in tex_cjk
    assert r"\usepackage{xeCJK}" in tex_cjk
    assert "固定翼無人機濕熱耦合審計" in tex_cjk
    assert r"100\%" in tex_cjk and r"\&" in tex_cjk and r"\#1" in tex_cjk

    # Check brace balance outside escaped braces
    stripped = re.sub(r"\\[{}]", "", tex_cjk)
    assert stripped.count("{") == stripped.count("}")

    tex_ascii = export_tex(spec, cjk=False)
    assert all(ord(ch) < 128 for ch in tex_ascii), "Non-ASCII character leaked in cjk=False mode"
    assert r"100\%" in tex_ascii and r"\&" in tex_ascii and r"\#1" in tex_ascii


def test_fix7_vn_envelope_vd_negative_load_factor() -> None:
    """Fix 7: V-n envelope at V_D uses min(0.0, n_gust_vd_neg) per ASTM F3116-24 / 14 CFR 23.333."""
    from vortra_core.physics.solver import solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    bundle = solve_single(spec, mode="L1", caliber="limit")
    vd_pt = next(p for p in bundle.loads.vn_points if p.label == "V_D")

    expected = min(0.0, bundle.loads.n_gust_vd_neg)
    assert vd_pt.n_limit_neg == pytest.approx(expected, rel=1e-12)
    assert abs(vd_pt.n_limit_neg) < abs(bundle.loads.n_gust_vc_neg)


def test_fix8_html_escaping_in_export_html_and_web_workbench(tmp_path: Path) -> None:
    """Fix 8: export_html and web workbench escape dynamic HTML strings against XSS."""
    from test_web_offline import EDGE_EXE, _free_port, _MiniCDPClient, _start_live_server
    from vortra_core.bridges.export_html import export_html
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.name = "<script>alert(1)</script>"
    spec.description = '<img src=x onerror="alert(2)">'

    html_doc = export_html(spec)
    assert "<script>alert(1)</script>" not in html_doc
    assert "<img src=x" not in html_doc
    assert "function escapeHtml(" in html_doc
    assert "escapeHtml(" in html_doc

    app_js = (REPO_ROOT / "src" / "vortra_core" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert "function escapeHtml(" in app_js
    assert "escapeHtml(e.notes" in app_js

    if not EDGE_EXE.exists():
        return

    base_url, server, thread = _start_live_server(tmp_path)
    cdp_port = _free_port()
    edge_proc: subprocess.Popen[str] | None = None
    cdp: _MiniCDPClient | None = None

    with tempfile.TemporaryDirectory() as user_data_dir:
        try:
            # Post a Gate 3 entry containing an XSS payload before opening the browser
            payload = json.dumps(
                {
                    "id": "G3-XSS",
                    "config_id": "<script>alert(1)</script>",
                    "predicted": 10.0,
                    "measured": 10.1,
                    "unit": "m/s",
                    "status": "GREEN",
                    "kpi": "v_stall_ms",
                    "notes": "<script>alert(1)</script>",
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{base_url}/api/gate3",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                assert resp.status in (200, 201)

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
            cdp.call("Page.enable")
            cdp.call("Page.navigate", {"url": base_url})

            def _eval(expr: str) -> Any:
                res = cdp.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
                return res.get("result", {}).get("value")

            loaded = False
            for _ in range(100):
                if _eval("(document.querySelector('#gate3Body')?.children?.length || 0) > 0"):
                    loaded = True
                    break
                time.sleep(0.1)
            assert loaded, "Gate 3 table did not populate in headless Edge"

            injected_scripts = _eval("document.querySelectorAll('#gate3Body script, #redlinesBody script').length")
            body_text = _eval("document.querySelector('#gate3Body')?.textContent || ''") or ""
            assert injected_scripts == 0, f"Unescaped script element injected into DOM: {injected_scripts}"
            assert "<script>alert(1)</script>" in body_text, f"Escaped note text missing from gate3Body: {body_text!r}"

            cdp.drain_events(0.2)
            console_errors = [
                ev
                for ev in cdp.events
                if (ev.get("method") == "Runtime.consoleAPICalled" and ev.get("params", {}).get("type") == "error")
                or ev.get("method") == "Runtime.exceptionThrown"
            ]
            assert not console_errors, f"Console errors during XSS test: {console_errors}"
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
