"""Stage 1 P1-A black-box stress, fuzz, cross-field validation, and unflyable pipeline tests."""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import openpyxl
import pytest

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"
EXCEL_ERROR_TOKENS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!")


def _base_spec():
    from vortra_core.schema.aircraft import AircraftSpec

    return AircraftSpec.from_yaml(FIXTURE_YAML)


def _assert_all_finite_obj(obj: Any, path: str = "root") -> None:
    """Recursively verify every float/int scalar or sequence entry is finite (no NaN/Inf)."""
    if isinstance(obj, bool) or obj is None or isinstance(obj, str):
        return
    if isinstance(obj, (int, float)):
        assert math.isfinite(float(obj)), f"Non-finite scalar at {path}: {obj!r}"
        return
    if isinstance(obj, np.ndarray):
        assert np.all(np.isfinite(obj)), f"Non-finite ndarray entries at {path}"
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            _assert_all_finite_obj(v, f"{path}.{k}")
        return
    if isinstance(obj, (list, tuple)):
        for idx, v in enumerate(obj):
            _assert_all_finite_obj(v, f"{path}[{idx}]")
        return
    if hasattr(obj, "model_dump"):
        _assert_all_finite_obj(obj.model_dump(mode="python"), path)


def _assert_all_5_exporters_clean(
    spec: Any,
    out_dir: Path,
    *,
    bundle: Any,
    matrix: Any = None,
    constraints: Any = None,
    mc_summary: Any = None,
    mc_samples: Any = None,
    tornado: Any = None,
    pareto: Any = None,
) -> None:
    from vortra_core.bridges.export_html import export_html
    from vortra_core.bridges.export_param import export_param
    from vortra_core.bridges.export_tex import export_tex
    from vortra_core.bridges.export_vspscript import export_vspscript
    from vortra_core.bridges.export_xlsx import export_xlsx

    out_dir.mkdir(parents=True, exist_ok=True)

    xlsx_path = out_dir / "report.xlsx"
    export_xlsx(
        spec,
        xlsx_path,
        bundle=bundle,
        matrix=matrix,
        mc_summary=mc_summary,
        mode="L1",
        caliber="limit",
    )
    assert xlsx_path.exists() and xlsx_path.stat().st_size > 1000
    wb = openpyxl.load_workbook(xlsx_path, data_only=False)
    for ws_name in wb.sheetnames:
        ws = wb[ws_name]
        for row in ws.iter_rows(values_only=True):
            for val in row:
                if isinstance(val, str):
                    for err in EXCEL_ERROR_TOKENS:
                        assert err not in val, f"Excel error {err} in {ws_name}: {val}"

    html_path = out_dir / "report.html"
    html_text = export_html(
        spec,
        html_path,
        bundle=bundle,
        matrix=matrix,
        constraint_diagram=constraints,
        mc_summary=mc_summary,
        mc_samples=mc_samples,
        tornado=tornado,
        pareto=pareto,
        mode="L1",
        caliber="limit",
    )
    assert html_path.exists() and len(html_text) > 1000
    assert '="NaN"' not in html_text and "NaN," not in html_text and ": NaN" not in html_text
    assert ": Infinity" not in html_text and ": -Infinity" not in html_text

    tex_path = out_dir / "manual.tex"
    tex_text = export_tex(
        spec,
        tex_path,
        bundle=bundle,
        matrix=matrix,
        mc_summary=mc_summary,
        mode="L1",
        caliber="limit",
    )
    assert tex_path.exists() and r"\begin{document}" in tex_text

    param_path = out_dir / "ardupilot.param"
    param_text = export_param(spec, param_path, bundle=bundle, mode="L1", caliber="limit")
    assert param_path.exists() and "ARSPD_FBW_MIN" in param_text

    vsp_path = out_dir / "aircraft.vspscript"
    vsp_text = export_vspscript(spec, vsp_path, bundle=bundle, mode="L1", caliber="limit")
    assert vsp_path.exists() and "WING" in vsp_text.upper()


# ---------------------------------------------------------------------------
# T-CROSS-01: Cross-field & NaN/Inf validation (Python + FastAPI HTTP 422)
# ---------------------------------------------------------------------------


def _make_invalid_payload(case_id: str) -> dict[str, Any]:
    raw = _base_spec().model_dump(mode="python")
    if case_id == "cutoff_eq_nominal":
        raw["battery"]["V_cutoff_v"] = raw["battery"]["nominal_voltage_v"]
    elif case_id == "cutoff_gt_nominal":
        raw["battery"]["V_cutoff_v"] = raw["battery"]["nominal_voltage_v"] + 0.5
    elif case_id == "cutoff_eq_v0":
        raw["battery"]["nominal_voltage_v"] = 18.0
        raw["battery"]["V_0_v"] = 16.4
        raw["battery"]["V_cutoff_v"] = 16.4
    elif case_id == "cutoff_gt_v0":
        raw["battery"]["nominal_voltage_v"] = 18.0
        raw["battery"]["V_0_v"] = 16.4
        raw["battery"]["V_cutoff_v"] = 17.0
    elif case_id == "vcruise_eq_vstall":
        raw["mission"]["v_cruise_ms"] = raw["mission"]["v_stall_req_ms"]
    elif case_id == "vcruise_lt_vstall":
        raw["mission"]["v_cruise_ms"] = raw["mission"]["v_stall_req_ms"] - 1.0
    elif case_id == "payload_eq_mtow":
        raw["mission"]["payload_kg"] = raw["mission"]["mtow_limit_kg"]
    elif case_id == "payload_gt_mtow":
        raw["mission"]["payload_kg"] = raw["mission"]["mtow_limit_kg"] + 0.25
    elif case_id == "oew_gt_mtow":
        raw["mission"]["oew_max_kg"] = raw["mission"]["mtow_limit_kg"] + 0.1
    elif case_id == "nan_mission_vcruise":
        raw["mission"]["v_cruise_ms"] = float("nan")
    elif case_id == "inf_battery_dcir":
        raw["battery"]["dcir_ohm"] = float("inf")
    elif case_id == "ninf_wing_span":
        raw["wing"]["span_m"] = float("-inf")
    elif case_id == "nan_l3_override":
        raw["fidelity"]["l3_overrides"] = {"cd0": float("nan")}
    elif case_id == "inf_k_cal_override":
        raw["fidelity"]["k_cal_overrides"] = {"aerodynamics.v_stall_ms": float("inf")}
    else:
        raise AssertionError(f"Unknown case_id: {case_id}")
    return raw


@pytest.mark.parametrize(
    "case_id",
    [
        "cutoff_eq_nominal",
        "cutoff_gt_nominal",
        "cutoff_eq_v0",
        "cutoff_gt_v0",
        "vcruise_eq_vstall",
        "vcruise_lt_vstall",
        "payload_eq_mtow",
        "payload_gt_mtow",
        "oew_gt_mtow",
        "nan_mission_vcruise",
        "inf_battery_dcir",
        "ninf_wing_span",
        "nan_l3_override",
        "inf_k_cal_override",
    ],
)
def test_t_cross_01_python_validation_rejects_invalid_specs(case_id: str) -> None:
    """T-CROSS-01 (Python): all 4 cross-field rules and NaN/Inf raise PhysicsValidationError."""
    from vortra_core.exceptions import PhysicsValidationError
    from vortra_core.schema.aircraft import AircraftSpec

    payload = _make_invalid_payload(case_id)
    with pytest.raises(PhysicsValidationError):
        AircraftSpec.model_validate(payload)


def test_t_cross_01_http_422_and_oew_eq_mtow_zero_payload(tmp_path: Path) -> None:
    """T-CROSS-01 (FastAPI): invalid payloads return HTTP 422 (never 500); oew==mtow & payload==0 passes."""
    from test_web_offline import _start_live_server

    base_url, server, thread = _start_live_server(tmp_path)
    try:
        cases = [
            "cutoff_eq_nominal",
            "cutoff_gt_v0",
            "vcruise_eq_vstall",
            "payload_eq_mtow",
            "oew_gt_mtow",
            "nan_mission_vcruise",
            "inf_battery_dcir",
            "nan_l3_override",
            "inf_k_cal_override",
        ]
        for case_id in cases:
            payload = _make_invalid_payload(case_id)
            body = json.dumps({"spec": payload, "mode": "L1", "caliber": "limit"}, allow_nan=True).encode("utf-8")
            req = urllib.request.Request(
                f"{base_url}/api/solve",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(req, timeout=10.0)
            assert exc_info.value.code == 422, f"{case_id} returned HTTP {exc_info.value.code} instead of 422"

        # Valid boundary case: oew_max_kg == mtow_limit_kg with payload_kg == 0.0
        valid_raw = _base_spec().model_dump(mode="python")
        valid_raw["mission"]["mtow_limit_kg"] = 1.0
        valid_raw["mission"]["oew_max_kg"] = 1.0
        valid_raw["mission"]["payload_kg"] = 0.0
        valid_raw["bom_items"] = []

        from vortra_core.schema.aircraft import AircraftSpec

        accepted = AircraftSpec.model_validate(valid_raw)
        assert accepted.mission.oew_max_kg == 1.0
        assert accepted.mission.payload_kg == 0.0

        req_ok = urllib.request.Request(
            f"{base_url}/api/solve",
            data=json.dumps({"spec": valid_raw, "mode": "L1", "caliber": "limit"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_ok, timeout=10.0) as resp:
            assert resp.status == 200
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


# ---------------------------------------------------------------------------
# T-FUZZ-100: 100 PCG64 valid configs + 10 stratified extreme corners
# ---------------------------------------------------------------------------


def _build_fuzz_spec(rng: np.random.Generator, idx: int):
    from vortra_core.schema.aircraft import AircraftSpec

    base = _base_spec()
    span_m = float(rng.uniform(0.8, 5.0))
    ar = float(rng.uniform(4.0, 12.0))
    taper = float(rng.uniform(0.4, 1.0))
    sweep = float(rng.uniform(-15.0, 25.0))
    rh = float(rng.uniform(0.0, 100.0))
    temp_c = float(rng.uniform(-5.0, 45.0))
    alt_m = float(rng.uniform(0.0, 3000.0))

    v_stall_req = float(rng.uniform(8.0, 14.0))
    v_cruise = float(rng.uniform(max(1.25 * v_stall_req, 13.0), 30.0))
    payload_kg = float(rng.uniform(0.0, 2.5))

    # Battery 3S-12S LiPo or Li-ion
    cells = int(rng.integers(3, 13))
    is_lipo = bool(rng.integers(0, 2))
    v_nom = round((3.7 if is_lipo else 3.6) * cells, 2)
    v_0 = round((4.2 if is_lipo else 4.15) * cells, 2)
    v_cut = round((3.2 if is_lipo else 3.0) * cells, 2)
    v_ga = round((3.6 if is_lipo else 3.5) * cells, 2)
    cap_ah = float(rng.uniform(4.0, 20.0))
    dcir_ohm = float(rng.uniform(0.01, 0.05))
    batt_mass_kg = float(0.10 * cells * (cap_ah / 5.0))

    # Fuselage coupling: d_f / span_m < 0.50
    max_fw = min(0.35, 0.25 * span_m)
    f_w = float(rng.uniform(0.06, max(0.07, max_fw)))
    f_h = float(rng.uniform(0.06, max(0.07, max_fw)))
    f_len = float(rng.uniform(max(0.65, 3.0 * f_w), max(0.9, 0.9 * span_m)))

    # Propeller & thrust coupling: eta_p > 0 (v_cruise < 0.80 * 1.15 * pitch_m * (rpm / 60))
    diam_m = float(rng.uniform(0.22, min(0.65, 0.35 * span_m)))
    pitch_m = float(rng.uniform(0.14, 0.35))
    min_rpm = (v_cruise / (0.70 * 1.15 * pitch_m)) * 60.0
    rpm = float(max(min_rpm * 1.15, rng.uniform(5500.0, 12000.0)))

    mtow_limit_kg = max(2.0, payload_kg + 1.5 + batt_mass_kg + 0.35 * span_m)
    oew_max_kg = max(1.2, mtow_limit_kg - payload_kg)
    static_thrust_n = float(max(20.0, 0.75 * mtow_limit_kg * 9.81))

    s_w = (span_m ** 2) / ar
    c_mac = span_m / ar
    arm_h = float(max(0.45, 0.45 * f_len))

    raw = base.model_dump(mode="python")
    raw["name"] = f"fuzz_{idx:03d}"
    raw["bom_items"] = []
    raw["mission"].update(
        {
            "v_stall_req_ms": v_stall_req,
            "v_cruise_ms": v_cruise,
            "oew_max_kg": oew_max_kg,
            "mtow_limit_kg": mtow_limit_kg,
            "payload_kg": payload_kg,
            "payload_x_m": 0.35 * f_len,
            "temperature_c": temp_c,
            "altitude_m": alt_m,
            "relative_humidity_pct": rh,
        }
    )
    raw["wing"].update(
        {
            "span_m": span_m,
            "aspect_ratio": ar,
            "taper_ratio": taper,
            "sweep_qc_deg": sweep,
            "eff_mask_m": min(f_w, 0.25 * span_m),
            "x_spar_m": 0.35 * f_len,
            "y_batt_m": 0.0,
            "wing_mass_override_kg": max(0.15, 0.60 * s_w),
        }
    )
    raw["fuselage"].update(
        {
            "width_m": f_w,
            "height_m": f_h,
            "length_m": f_len,
            "swet_l0_m2": 2.2 * (f_w + f_h) * f_len * 0.75,
            "x_w_root_qc_m": 0.30 * f_len,
        }
    )
    raw["tail"].update(
        {
            "arm_h_m": arm_h,
            "arm_v_m": arm_h,
            "volume_h": float(rng.uniform(0.35, 0.70)),
            "volume_v": float(rng.uniform(0.03, 0.07)),
        }
    )
    # Gear = 0 (hand-launch)
    raw["gear"].update(
        {
            "name": "hand_launch",
            "dq_m2": 0.0,
            "mass_kg": 0.0,
            "mu_asphalt": 0.0,
            "mu_grass": 0.0,
            "x_main_m": 0.35 * f_len,
            "z_cg_m": max(0.12, 0.5 * f_h + 0.05),
        }
    )
    raw["propulsion"].update(
        {
            "diameter_m": diam_m,
            "pitch_m": pitch_m,
            "static_thrust_n": static_thrust_n,
            "rpm_nominal": rpm,
        }
    )
    raw["battery"].update(
        {
            "name": f"{'lipo' if is_lipo else 'liion'}_{cells}s",
            "capacity_ah": cap_ah,
            "nominal_voltage_v": v_nom,
            "V_0_v": v_0,
            "V_cutoff_v": v_cut,
            "go_around_ocv_v": v_ga,
            "mass_kg": batt_mass_kg,
            "dcir_ohm": dcir_ohm,
            "i_max_a": 120.0,
        }
    )
    raw["structure"].update(
        {
            "boom_length_m": arm_h,
            "spar_od_m": max(0.012, min(0.05, 0.08 * c_mac)),
            "spar_thickness_m": 0.001,
            "boom_od_m": max(0.012, min(0.045, 0.07 * c_mac)),
            "boom_thickness_m": 0.0012,
        }
    )
    return AircraftSpec.model_validate(raw)


def test_t_fuzz_100_random_valid_configs_and_5_exporters(tmp_path: Path) -> None:
    """T-FUZZ-100: 100 PCG64 valid configs solve cleanly, flag OOB truthfully, and export all 5 formats."""
    from vortra_core.analysis.advise import advise
    from vortra_core.analysis.matrix import compare_configs, run_redteam_scenarios
    from vortra_core.physics.solver import solve_single

    rng = np.random.Generator(np.random.PCG64(20261225))
    specs = [_build_fuzz_spec(rng, i) for i in range(100)]

    oob_count = 0
    for idx, spec in enumerate(specs):
        bundle = solve_single(spec, mode="L1", caliber="limit")
        _assert_all_finite_obj(bundle, path=f"fuzz[{idx}].bundle")

        if any(w.code == "EXTRAPOLATION_WARN" for w in bundle.warnings):
            oob_count += 1

        mat = compare_configs([spec], mode="L1", caliber="limit")
        _assert_all_finite_obj(mat, path=f"fuzz[{idx}].matrix")

        rt = run_redteam_scenarios(spec, mode="L1")
        assert len(rt.scenarios) == 7
        _assert_all_finite_obj(rt, path=f"fuzz[{idx}].redteam")

        adv = advise(spec, bundle)
        _assert_all_finite_obj(adv, path=f"fuzz[{idx}].advise")

        _assert_all_5_exporters_clean(
            spec,
            tmp_path / f"fuzz_{idx:03d}",
            bundle=bundle,
            matrix=mat,
        )

    assert oob_count > 0, "Expected at least one fuzz config to legitimately trigger EXTRAPOLATION_WARN"


def _build_stratified_extreme_corners() -> list[Any]:
    """10 stratified extreme valid corners spanning span, RH, cells, gear=0, sweep, AR, altitude, 0-payload."""
    rng = np.random.Generator(np.random.PCG64(990011))
    specs = []
    corner_patches: list[dict[str, Any]] = [
        {"span_m": 0.80, "cells": 3, "rh": 0.0, "ar": 4.2, "sweep": 0.0, "alt": 0.0, "zero_pl": False},
        {"span_m": 5.00, "cells": 12, "rh": 100.0, "ar": 11.5, "sweep": 0.0, "alt": 0.0, "zero_pl": False},
        {"span_m": 1.00, "cells": 3, "rh": 100.0, "ar": 4.5, "sweep": 25.0, "alt": 1500.0, "zero_pl": True},
        {"span_m": 4.50, "cells": 10, "rh": 0.0, "ar": 10.5, "sweep": -15.0, "alt": 2500.0, "zero_pl": False},
        {"span_m": 2.40, "cells": 6, "rh": 90.0, "ar": 6.0, "sweep": 30.0, "alt": 500.0, "zero_pl": False},
        {"span_m": 1.50, "cells": 4, "rh": 50.0, "ar": 3.8, "sweep": 5.0, "alt": 3500.0, "zero_pl": True},
        {"span_m": 3.80, "cells": 8, "rh": 10.0, "ar": 12.0, "sweep": 10.0, "alt": 0.0, "zero_pl": False},
        {"span_m": 1.20, "cells": 5, "rh": 95.0, "ar": 5.5, "sweep": -10.0, "alt": 1000.0, "zero_pl": False},
        {"span_m": 3.20, "cells": 9, "rh": 80.0, "ar": 8.0, "sweep": 20.0, "alt": 2000.0, "zero_pl": True},
        {"span_m": 4.80, "cells": 12, "rh": 20.0, "ar": 9.5, "sweep": 15.0, "alt": 3000.0, "zero_pl": False},
    ]
    for i, c in enumerate(corner_patches):
        s = _build_fuzz_spec(rng, 1000 + i)
        raw = s.model_dump(mode="python")
        span_m = float(c["span_m"])
        cells = int(c["cells"])
        raw["name"] = f"corner_{i:02d}"
        raw["wing"]["span_m"] = span_m
        raw["wing"]["aspect_ratio"] = float(c["ar"])
        raw["wing"]["sweep_qc_deg"] = float(c["sweep"])
        raw["wing"]["eff_mask_m"] = min(raw["fuselage"]["width_m"], 0.20 * span_m)
        raw["wing"]["y_batt_m"] = 0.0
        raw["mission"]["relative_humidity_pct"] = float(c["rh"])
        raw["mission"]["altitude_m"] = float(c["alt"])
        raw["battery"]["nominal_voltage_v"] = round(3.7 * cells, 2)
        raw["battery"]["V_0_v"] = round(4.2 * cells, 2)
        raw["battery"]["V_cutoff_v"] = round(3.2 * cells, 2)
        raw["battery"]["go_around_ocv_v"] = round(3.6 * cells, 2)
        raw["battery"]["mass_kg"] = 0.08 * cells
        raw["propulsion"]["diameter_m"] = min(0.55, 0.30 * span_m)
        raw["propulsion"]["static_thrust_n"] = max(25.0, 0.9 * raw["mission"]["mtow_limit_kg"] * 9.81)
        if c["zero_pl"]:
            raw["mission"]["payload_kg"] = 0.0
            raw["mission"]["oew_max_kg"] = raw["mission"]["mtow_limit_kg"]
        from vortra_core.schema.aircraft import AircraftSpec

        specs.append(AircraftSpec.model_validate(raw))
    return specs


def test_t_fuzz_10_stratified_corners_mc_tornado_pareto() -> None:
    """T-FUZZ-100 (corners): 10 extreme corners pass 5,000-run MC (<3s, <1e-12 parity), Tornado, and Pareto."""
    from vortra_core.analysis.montecarlo import DistributionSpec, run_monte_carlo
    from vortra_core.analysis.pareto import run_pareto_nsga2
    from vortra_core.analysis.sensitivity import run_tornado_sensitivity
    from vortra_core.physics.solver import solve_single

    corners = _build_stratified_extreme_corners()
    assert len(corners) == 10

    for idx, spec in enumerate(corners):
        summary, _ = run_monte_carlo(
            spec,
            n_samples=5000,
            seed=42 + idx,
            mode="L1",
            caliber="limit",
            return_samples=True,
        )
        assert summary.n_samples == 5000
        assert summary.elapsed_s < 3.0, f"Corner {idx} 5,000-run MC took {summary.elapsed_s:.3f}s"

        # Scalar parity < 1e-12 against solve_single() on sampled realizations
        parity_dists = [
            DistributionSpec(parameter="temperature_c", dist_type="uniform", low=10.0, high=35.0),
            DistributionSpec(parameter="relative_humidity_pct", dist_type="uniform", low=10.0, high=95.0),
        ]
        _, parity_samples = run_monte_carlo(
            spec,
            n_samples=8,
            seed=77 + idx,
            mode="L1",
            caliber="limit",
            distributions=parity_dists,
            return_samples=True,
        )
        rng_draw = np.random.Generator(np.random.PCG64(77 + idx))
        temps = rng_draw.uniform(10.0, 35.0, size=8)
        rhs = rng_draw.uniform(10.0, 95.0, size=8)
        for j in range(3):
            s_j = spec.model_copy(deep=True)
            s_j.mission.temperature_c = float(temps[j])
            s_j.mission.relative_humidity_pct = float(rhs[j])
            scalar = solve_single(s_j, mode="L1", caliber="limit")
            assert abs(float(parity_samples["v_stall_ms"][j]) - scalar.aerodynamics.v_stall_ms) < 1e-12
            if not scalar.propulsion.voltage_collapse and math.isfinite(float(parity_samples["t_real_min"][j])):
                assert abs(float(parity_samples["t_real_min"][j]) - scalar.propulsion.t_real_min) < 1e-12
            assert abs(float(parity_samples["sf_spar"][j]) - scalar.structures.sf_spar) < 1e-12

        tor = run_tornado_sensitivity(spec, mode="L1", caliber="limit")
        for bar in tor.bars:
            assert math.isfinite(bar.swing) and math.isfinite(bar.sensitivity_slope)

        par = run_pareto_nsga2(spec, pop_size=16, n_generations=5, seed=42 + idx)
        assert len(par.frontier) > 0
        for pt in par.frontier:
            assert math.isfinite(pt.total_violation) and math.isfinite(pt.crowding_distance)
            assert math.isfinite(pt.kpis["oew_kg"]) and math.isfinite(pt.kpis["sf_spar"])
            if pt.kpis.get("voltage_collapse", 0.0) == 0.0:
                assert math.isfinite(pt.kpis["t_real_min"])


# ---------------------------------------------------------------------------
# T-UNFLY-01: Extreme unflyable-but-valid config across full pipeline
# ---------------------------------------------------------------------------


def build_unflyable_valid_spec():
    """Construct a valid AircraftSpec with SM < 0, insufficient T/W, voltage collapse, and impossible redlines."""
    from vortra_core.schema.aircraft import AircraftSpec

    raw = _base_spec().model_dump(mode="python")
    raw["name"] = "unflyable_extreme_01"
    raw["bom_items"] = []
    # Impossible mission redlines & heavy payload
    raw["mission"].update(
        {
            "v_stall_req_ms": 5.0,
            "v_cruise_ms": 14.0,
            "oew_max_kg": 0.5,
            "mtow_limit_kg": 2.0,
            "payload_kg": 1.4,
            "payload_x_m": 0.90,  # aft CG -> SM < 0
            "endurance_req_min": 120.0,
            "roc_target_ms": 8.0,
            "relative_humidity_pct": 95.0,
        }
    )
    # Minimal tail -> SM < 0
    raw["tail"].update(
        {
            "arm_h_m": 0.30,
            "volume_h": 0.05,
            "volume_v": 0.01,
        }
    )
    # Insufficient T/W -> takeoff net_force <= 0 and climb failure
    raw["gear"].update(
        {
            "mu_asphalt": 0.12,
            "mu_grass": 0.18,
        }
    )
    raw["propulsion"].update(
        {
            "static_thrust_n": 2.5,
            "avionics_power_w": 120.0,
            "servo_stall_power_w": 120.0,
        }
    )
    # High-DCIR / tight cutoff -> 60s / t=0 voltage collapse
    raw["battery"].update(
        {
            "capacity_ah": 0.6,
            "nominal_voltage_v": 14.8,
            "V_0_v": 15.0,
            "V_cutoff_v": 14.4,
            "go_around_ocv_v": 14.6,
            "dcir_ohm": 1.8,
            "i_max_a": 25.0,
        }
    )
    # Weak structure -> redline failures
    raw["structure"].update(
        {
            "spar_od_m": 0.008,
            "spar_thickness_m": 0.0005,
            "boom_od_m": 0.008,
            "boom_thickness_m": 0.0005,
            "boom_length_m": 0.90,
        }
    )
    return AircraftSpec.model_validate(raw)


def test_t_unfly_01_extreme_unflyable_full_pipeline_and_exporters(tmp_path: Path) -> None:
    """T-UNFLY-01: extreme unflyable config runs full pipeline & 5 exporters with 0 tracebacks and 0 NaN/Inf."""
    from vortra_core.analysis.advise import advise
    from vortra_core.analysis.matrix import (
        compare_configs,
        compute_tw_ws_constraints,
        run_redteam_scenarios,
    )
    from vortra_core.analysis.montecarlo import run_monte_carlo
    from vortra_core.analysis.pareto import run_pareto_nsga2
    from vortra_core.analysis.sensitivity import run_tornado_sensitivity
    from vortra_core.physics.solver import solve_single

    spec = build_unflyable_valid_spec()

    bundle = solve_single(spec, mode="L1", caliber="limit")
    assert bundle.redlines.hard_passed is False
    assert bundle.propulsion.voltage_collapse is True
    assert bundle.stability.sm_c1 < 0.0
    assert bundle.propulsion.s_g_asph_m >= 9999.0
    _assert_all_finite_obj(bundle, path="unfly.bundle")

    mat = compare_configs([spec], mode="L1", caliber="limit")
    _assert_all_finite_obj(mat, path="unfly.matrix")

    rt = run_redteam_scenarios(spec, mode="L1")
    assert len(rt.scenarios) == 7
    _assert_all_finite_obj(rt, path="unfly.redteam")

    tw = compute_tw_ws_constraints(spec, n_points=25, mode="L1", caliber="limit")
    _assert_all_finite_obj(tw, path="unfly.tw_ws")

    mc_summary, mc_samples = run_monte_carlo(
        spec, n_samples=200, seed=42, mode="L1", caliber="limit", return_samples=True
    )
    assert mc_summary.n_samples == 200
    assert mc_summary.voltage_collapse_count > 0
    assert math.isfinite(mc_summary.elapsed_s)
    assert math.isfinite(mc_summary.redline_pass_rate)
    assert math.isfinite(mc_summary.voltage_collapse_rate)
    for kpi_name, q in mc_summary.kpis.items():
        if q.valid_count > 0:
            _assert_all_finite_obj(q, path=f"unfly.mc_summary.kpis[{kpi_name}]")

    tor = run_tornado_sensitivity(spec, mode="L1", caliber="limit")
    for bar in tor.bars:
        assert math.isfinite(bar.swing) and math.isfinite(bar.sensitivity_slope)
    tor_spar = run_tornado_sensitivity(spec, target_kpi="sf_spar", mode="L1", caliber="limit")
    _assert_all_finite_obj(tor_spar, path="unfly.tornado_spar")

    par = run_pareto_nsga2(spec, pop_size=16, n_generations=5, seed=42)
    assert par.status == "INFEASIBLE"
    assert len(par.frontier) > 0
    viols = [pt.total_violation for pt in par.frontier]
    assert viols == sorted(viols), "INFEASIBLE frontier must be sorted by ascending total_violation"
    _assert_all_finite_obj(par.constraint_violation_summary, path="unfly.pareto.viol_summary")
    for pt in par.frontier:
        assert math.isfinite(pt.total_violation) and math.isfinite(pt.crowding_distance)
        _assert_all_finite_obj(pt.design_vars, path="unfly.pareto.design_vars")
        assert math.isfinite(pt.kpis["oew_kg"]) and math.isfinite(pt.kpis["sf_spar"])

    adv = advise(spec, bundle, tornado=tor)
    assert adv.overall_status == "FAIL"
    assert any(item.id == "ADV-VOLT-COLLAPSE" for item in adv.items)
    _assert_all_finite_obj(adv, path="unfly.advise")

    _assert_all_5_exporters_clean(
        spec,
        tmp_path / "unfly_exports",
        bundle=bundle,
        matrix=mat,
        constraints=tw,
        mc_summary=mc_summary,
        mc_samples=mc_samples,
        tornado=tor,
        pareto=par,
    )
