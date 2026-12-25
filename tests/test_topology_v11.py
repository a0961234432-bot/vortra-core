"""Stage 2 (v1.1-General) black-box acceptance, Cartesian topology, RAG, and exporter tests."""

from __future__ import annotations

import itertools
import json
import math
import os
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


def _make_combo_spec(
    *,
    tail_type: str = "conventional",
    boom_layout: str = "single_boom",
    skin_mode: str = "corrugated_cardboard",
    n_motors: int = 1,
    v_tail_dihedral_deg: float = 35.0,
    winglet_area_m2: float = 0.0,
    y_boom_m: float | None = None,
    cm0: float | None = None,
    sweep_qc_deg: float | None = None,
    rh_pct: float | None = None,
):
    from vortra_core.schema.aircraft import AircraftSpec

    raw = _base_spec().model_dump(mode="python")
    raw["name"] = f"topo_{tail_type}_{boom_layout}_{skin_mode}_{n_motors}m"
    raw["bom_items"] = []
    raw["tail"]["tail_type"] = tail_type
    raw["tail"]["v_tail_dihedral_deg"] = v_tail_dihedral_deg
    raw["tail"]["winglet_area_m2"] = winglet_area_m2
    raw["structure"]["boom_layout"] = boom_layout
    raw["structure"]["y_boom_m"] = y_boom_m
    raw["structure"]["skin_mode"] = skin_mode
    raw["propulsion"]["n_motors"] = n_motors
    if n_motors > 1:
        raw["propulsion"]["static_thrust_n"] = raw["propulsion"]["static_thrust_n"] / float(n_motors)
    if cm0 is not None:
        raw["airfoil"]["cm0"] = cm0
    if sweep_qc_deg is not None:
        raw["wing"]["sweep_qc_deg"] = sweep_qc_deg
    if rh_pct is not None:
        raw["mission"]["relative_humidity_pct"] = rh_pct
    if tail_type == "tailless":
        # Center CG near wing MAC so flying wing sits near reasonable static margin
        raw["mission"]["payload_x_m"] = 0.37
        raw["wing"]["x_spar_m"] = 0.37
    return AircraftSpec.model_validate(raw)


# ---------------------------------------------------------------------------
# 1. v1.0 Backward Compatibility & Private Regression
# ---------------------------------------------------------------------------


def test_v10_backward_compatibility_zero_drift_and_defaults() -> None:
    """Omitting all v1.1 fields defaults strictly to v1.0 topology with < 1e-12 numerical drift."""
    from vortra_core.physics.solver import compute_taint_tracking, solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    spec_implicit = AircraftSpec.from_yaml(FIXTURE_YAML)
    assert spec_implicit.tail.tail_type == "conventional"
    assert spec_implicit.tail.v_tail_dihedral_deg == 35.0
    assert spec_implicit.tail.winglet_area_m2 == 0.0
    assert spec_implicit.structure.boom_layout == "single_boom"
    assert spec_implicit.structure.y_boom_m is None
    assert spec_implicit.structure.skin_mode == "corrugated_cardboard"
    assert spec_implicit.propulsion.n_motors == 1
    assert spec_implicit.rigid_skin.confidence_tier == "待實測"

    raw_explicit = spec_implicit.model_dump(mode="python")
    raw_explicit["tail"]["tail_type"] = "conventional"
    raw_explicit["structure"]["boom_layout"] = "single_boom"
    raw_explicit["structure"]["skin_mode"] = "corrugated_cardboard"
    raw_explicit["propulsion"]["n_motors"] = 1
    spec_explicit = AircraftSpec.model_validate(raw_explicit)

    b_imp = solve_single(spec_implicit, mode="L1", caliber="limit")
    b_exp = solve_single(spec_explicit, mode="L1", caliber="limit")

    assert b_imp.geometry.s_vtail_tot_m2 == 0.0
    assert b_imp.aerodynamics.cd0_boom == 0.0
    assert b_imp.propulsion.n_motors == 1
    assert b_imp.propulsion.oei_thrust_margin is None
    assert b_imp.loads.tail_gust_status == "active"
    assert b_imp.structures.sf_skin_rigid is None

    for sec in ("atmosphere", "geometry", "mass", "aerodynamics", "stability", "propulsion", "structures"):
        d_imp = getattr(b_imp, sec).model_dump()
        d_exp = getattr(b_exp, sec).model_dump()
        for k, v in d_imp.items():
            if isinstance(v, float):
                assert abs(v - float(d_exp[k])) < 1e-12, f"Drift on {sec}.{k}: {v} vs {d_exp[k]}"

    t_imp, _ = compute_taint_tracking(spec_implicit, b_imp)
    t_exp, _ = compute_taint_tracking(spec_explicit, b_exp)
    assert abs(t_imp - t_exp) < 1e-12

    # Optional private regression against VORTRA_DATA_DIR (a4.yaml & scale_model.yaml)
    data_dir_raw = os.environ.get("VORTRA_DATA_DIR")
    if data_dir_raw:
        data_dir = Path(data_dir_raw)
        for cfg_name in ("a4.yaml", "scale_model.yaml"):
            cfg_path = data_dir / "configs" / cfg_name
            if cfg_path.exists():
                p_spec = AircraftSpec.from_yaml(cfg_path)
                p_b = solve_single(p_spec, mode="L0", caliber="limit")
                _assert_all_finite_obj(p_b, path=cfg_name)


# ---------------------------------------------------------------------------
# 2. Schema Cross-Field & Bounds Validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mutator_id", "mutator"),
    [
        ("vtail_dihedral_zero", lambda r: r["tail"].__setitem__("v_tail_dihedral_deg", 0.0)),
        ("vtail_dihedral_neg", lambda r: r["tail"].__setitem__("v_tail_dihedral_deg", -10.0)),
        ("vtail_dihedral_85", lambda r: r["tail"].__setitem__("v_tail_dihedral_deg", 85.0)),
        ("vtail_dihedral_95", lambda r: r["tail"].__setitem__("v_tail_dihedral_deg", 95.0)),
        ("winglet_neg", lambda r: r["tail"].__setitem__("winglet_area_m2", -0.01)),
        ("y_boom_zero", lambda r: r["structure"].__setitem__("y_boom_m", 0.0)),
        ("y_boom_neg", lambda r: r["structure"].__setitem__("y_boom_m", -0.2)),
        ("y_boom_eq_half_span", lambda r: r["structure"].__setitem__("y_boom_m", 0.5 * r["wing"]["span_m"])),
        ("y_boom_gt_half_span", lambda r: r["structure"].__setitem__("y_boom_m", 0.6 * r["wing"]["span_m"])),
        ("n_motors_zero", lambda r: r["propulsion"].__setitem__("n_motors", 0)),
        ("n_motors_neg", lambda r: r["propulsion"].__setitem__("n_motors", -2)),
        ("n_motors_bool_true", lambda r: r["propulsion"].__setitem__("n_motors", True)),
        ("n_motors_bool_false", lambda r: r["propulsion"].__setitem__("n_motors", False)),
        ("rigid_t_skin_zero", lambda r: r["rigid_skin"].__setitem__("t_skin_m", 0.0)),
        ("rigid_tau_neg", lambda r: r["rigid_skin"].__setitem__("tau_allow_pa", -1.0)),
        ("rigid_nu_05", lambda r: r["rigid_skin"].__setitem__("nu_skin", 0.5)),
    ],
)
def test_v11_schema_validation_rejects_invalid_and_http_422(tmp_path: Path, mutator_id: str, mutator: Any) -> None:
    """Invalid v1.1 fields raise PhysicsValidationError and FastAPI /api/solve returns HTTP 422."""
    from test_web_offline import _start_live_server
    from vortra_core.exceptions import PhysicsValidationError
    from vortra_core.schema.aircraft import AircraftSpec, RigidSkinSpec

    raw = _base_spec().model_dump(mode="python")
    raw.setdefault("rigid_skin", RigidSkinSpec().model_dump(mode="python"))
    mutator(raw)

    with pytest.raises(PhysicsValidationError):
        AircraftSpec.model_validate(raw)

    # Also spot-check FastAPI /api/solve returns HTTP 422 (never 500) on a representative subset
    if mutator_id in {"vtail_dihedral_85", "y_boom_eq_half_span", "n_motors_zero", "n_motors_bool_true", "winglet_neg"}:
        base_url, server, thread = _start_live_server(tmp_path)
        try:
            req = urllib.request.Request(
                f"{base_url}/api/solve",
                data=json.dumps({"spec": raw, "mode": "L1", "caliber": "limit"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(req, timeout=10.0)
            assert exc_info.value.code == 422, f"{mutator_id} returned {exc_info.value.code}"
        finally:
            server.should_exit = True
            thread.join(timeout=5.0)


def test_v11_assignment_cross_check_y_boom_vs_span() -> None:
    """Shrinking wing.span_m below 2*y_boom_m on validated spec raises PhysicsValidationError."""
    from vortra_core.exceptions import PhysicsValidationError
    from vortra_core.schema.aircraft import AircraftSpec

    spec = _make_combo_spec(boom_layout="twin_boom", y_boom_m=0.6)
    with pytest.raises(PhysicsValidationError):
        spec.wing = spec.wing.model_copy(update={"span_m": 1.0})  # 0.5 * 1.0 = 0.5 <= 0.6

    raw = spec.model_dump(mode="python")
    raw["wing"]["span_m"] = 1.0
    with pytest.raises(PhysicsValidationError):
        AircraftSpec.model_validate(raw)


# ---------------------------------------------------------------------------
# 3. T-TOPO-01: tailless + n_motors=2 + composite_or_rigid
# ---------------------------------------------------------------------------


def test_t_topo_01_tailless_twin_motor_rigid_skin_end_to_end(tmp_path: Path) -> None:
    """T-TOPO-01: flying wing + 2 motors + composite_or_rigid across all 7 layers & exporters."""
    from vortra_core.analysis.advise import advise
    from vortra_core.analysis.matrix import (
        compare_configs,
        compute_tw_ws_constraints,
        run_redteam_scenarios,
    )
    from vortra_core.analysis.montecarlo import run_monte_carlo
    from vortra_core.analysis.pareto import default_design_variables, run_pareto_nsga2
    from vortra_core.analysis.sensitivity import run_tornado_sensitivity
    from vortra_core.bridges.export_html import export_html
    from vortra_core.bridges.export_param import export_param
    from vortra_core.bridges.export_tex import export_tex
    from vortra_core.bridges.export_vspscript import export_vspscript
    from vortra_core.bridges.export_xlsx import export_xlsx
    from vortra_core.physics.solver import compute_taint_tracking, solve_single

    spec = _make_combo_spec(
        tail_type="tailless",
        boom_layout="single_boom",
        skin_mode="composite_or_rigid",
        n_motors=2,
        winglet_area_m2=0.0,
        cm0=0.015,
        sweep_qc_deg=18.0,
        rh_pct=100.0,
    )
    bundle = solve_single(spec, mode="L1", caliber="limit")
    _assert_all_finite_obj(bundle, path="t_topo_01.bundle")

    # Tailless loads & redlines
    assert bundle.loads.delta_l_ht_n == 0.0
    assert bundle.loads.l_vt_n == 0.0
    assert bundle.loads.tail_gust_status == "N/A (tailless)"
    assert bundle.structures.theta_boom_deg == 0.0
    assert bundle.structures.sf_boom == 0.0

    by_sym = {c.symbol: c for c in (*bundle.redlines.hard_checks, *bundle.redlines.diagnostic_checks)}
    assert by_sym["theta_boom"].status == "N/A" and by_sym["theta_boom"].passed is True
    assert by_sym["SF_boom"].status == "N/A" and by_sym["SF_boom"].passed is True
    assert by_sym["SF_skin,90"].status == "N/A" and by_sym["SF_skin,90"].passed is True
    assert "SF_skin,rigid" in by_sym
    assert by_sym["SM_C1"].threshold == "[0.05, 0.12]"
    assert by_sym["SM_C3"].threshold == "[0.05, 0.15]"
    assert "OEI_margin" in by_sym
    assert bundle.propulsion.oei_thrust_margin is not None and bundle.propulsion.oei_thrust_margin > 0.0

    # Rigid skin bypasses Mrowczynski at RH=100% (0 cardboard EXTRAPOLATION_WARN)
    assert bundle.structures.k_hum_80 == pytest.approx(1.0)
    assert bundle.structures.k_hum_90 == pytest.approx(1.0)
    assert bundle.structures.sf_skin_rigid is not None
    assert bundle.structures.sf_skin_80 == pytest.approx(bundle.structures.sf_skin_rigid)
    assert bundle.structures.sf_skin_90 == pytest.approx(bundle.structures.sf_skin_rigid)
    assert not any(
        w.code == "EXTRAPOLATION_WARN" and w.subsystem == "cardboard" for w in bundle.warnings
    ), f"Unexpected cardboard RH warning under rigid skin: {bundle.warnings}"

    # Honest c_n_beta (unclamped; straight wing with winglet_area=0 gives negative c_n_beta)
    spec_straight = _make_combo_spec(
        tail_type="tailless",
        skin_mode="composite_or_rigid",
        n_motors=2,
        winglet_area_m2=0.0,
        cm0=0.015,
        sweep_qc_deg=0.0,
    )
    b_straight = solve_single(spec_straight, mode="L1", caliber="limit")
    assert b_straight.stability.c_n_beta < 0.0

    # Negative cm0 on tailless emits TAILLESS_REFLEX_WARN
    spec_neg_cm0 = _make_combo_spec(
        tail_type="tailless",
        skin_mode="composite_or_rigid",
        n_motors=1,
        cm0=-0.05,
        sweep_qc_deg=15.0,
    )
    b_neg = solve_single(spec_neg_cm0, mode="L1", caliber="limit")
    assert any(w.code == "TAILLESS_REFLEX_WARN" for w in b_neg.warnings)

    # Multi-motor decoupling: 2xT_each vs 1x(2*T_each)
    spec_single_equiv = _make_combo_spec(
        tail_type="tailless",
        skin_mode="composite_or_rigid",
        n_motors=1,
        winglet_area_m2=0.0,
        cm0=0.015,
        sweep_qc_deg=18.0,
        rh_pct=100.0,
    )
    b_single_equiv = solve_single(spec_single_equiv, mode="L1", caliber="limit")
    assert bundle.propulsion.p_el_cruise_w == pytest.approx(b_single_equiv.propulsion.p_el_cruise_w, rel=1e-12)
    assert bundle.propulsion.i_cruise_a == pytest.approx(b_single_equiv.propulsion.i_cruise_a, rel=1e-12)
    assert bundle.propulsion.t_real_min == pytest.approx(b_single_equiv.propulsion.t_real_min, rel=1e-12)
    assert bundle.propulsion.i_sag_pk_a == pytest.approx(b_single_equiv.propulsion.i_sag_pk_a, rel=1e-12)
    assert bundle.propulsion.esc_min_a < b_single_equiv.propulsion.esc_min_a

    # Pareto omits boom_od_mm & volume_h for tailless
    dv_names = {dv.name for dv in default_design_variables(spec)}
    assert "boom_od_mm" not in dv_names and "volume_h" not in dv_names

    # Taint tracking swaps cardboard inputs for rigid_skin under composite_or_rigid
    taint_pct, taint_bd = compute_taint_tracking(spec, bundle)
    assert math.isfinite(taint_pct) and 0.0 <= taint_pct <= 100.0
    assert "input.rigid_skin.t_skin_m" in taint_bd and "input.rigid_skin.tau_allow_pa" in taint_bd
    assert "input.cardboard.d11_nm" not in taint_bd

    # Exporters (.param, .vspscript with & without winglets, .xlsx, .tex, .html)
    param_txt = export_param(spec, bundle=bundle)
    assert "SERVO1_FUNCTION,77" in param_txt and "SERVO2_FUNCTION,78" in param_txt

    vsp_no_wl = export_vspscript(spec, bundle=bundle)
    assert "H_Tail" not in vsp_no_wl and "V_Tail" not in vsp_no_wl

    spec_wl = _make_combo_spec(
        tail_type="tailless",
        skin_mode="composite_or_rigid",
        n_motors=2,
        winglet_area_m2=0.06,
        cm0=0.015,
        sweep_qc_deg=18.0,
    )
    vsp_wl = export_vspscript(spec_wl)
    assert "H_Tail" not in vsp_wl and "V_Tail" not in vsp_wl
    assert "Winglet" in vsp_wl or "85" in vsp_wl

    mat = compare_configs([spec], mode="L1", caliber="limit")
    rt = run_redteam_scenarios(spec, mode="L1")
    tw = compute_tw_ws_constraints(spec, n_points=20, mode="L1", caliber="limit")
    mc_sum, mc_samp = run_monte_carlo(spec, n_samples=200, seed=42, mode="L1", caliber="limit", return_samples=True)
    tor = run_tornado_sensitivity(spec, mode="L1", caliber="limit")
    par = run_pareto_nsga2(spec, pop_size=12, n_generations=3, seed=42)
    adv = advise(spec, bundle, tornado=tor)
    _assert_all_finite_obj(mat)
    _assert_all_finite_obj(rt)
    _assert_all_finite_obj(tw)
    _assert_all_finite_obj(adv)

    xlsx_path = tmp_path / "topo1.xlsx"
    export_xlsx(spec, xlsx_path, bundle=bundle, matrix=mat, mc_summary=mc_sum)
    wb = openpyxl.load_workbook(xlsx_path, data_only=False)
    ws_kpi = wb["01_KPI_Summary"]
    na_rows = [row[8] for row in ws_kpi.iter_rows(min_row=8, max_row=35, values_only=True) if row[1] in ("theta_boom", "SF_boom", "SF_skin,90")]
    assert na_rows == ["N/A", "N/A", "N/A"]

    tex_txt = export_tex(spec, bundle=bundle, matrix=mat, mc_summary=mc_sum)
    assert "tailless" in tex_txt
    html_txt = export_html(
        spec,
        bundle=bundle,
        matrix=mat,
        constraint_diagram=tw,
        mc_summary=mc_sum,
        mc_samples=mc_samp,
        tornado=tor,
        pareto=par,
    )
    assert '="NaN"' not in html_txt and ": NaN" not in html_txt


# ---------------------------------------------------------------------------
# 4. T-TOPO-02: v_tail + twin_boom
# ---------------------------------------------------------------------------


def test_t_topo_02_v_tail_twin_boom_physics_and_exporters(tmp_path: Path) -> None:
    """T-TOPO-02: V-tail area projection, 2.04*S_v_tot drag, twin-boom mass/drag/0.60 share & exporters."""
    from vortra_core.bridges.export_param import export_param
    from vortra_core.bridges.export_vspscript import export_vspscript
    from vortra_core.physics.solver import solve_single

    gamma_deg = 35.0
    spec_vt_tb = _make_combo_spec(
        tail_type="v_tail",
        boom_layout="twin_boom",
        v_tail_dihedral_deg=gamma_deg,
        y_boom_m=0.45,
    )
    spec_vt_sb = _make_combo_spec(
        tail_type="v_tail",
        boom_layout="single_boom",
        v_tail_dihedral_deg=gamma_deg,
    )

    b_tb = solve_single(spec_vt_tb, mode="L1", caliber="limit")
    b_sb = solve_single(spec_vt_sb, mode="L1", caliber="limit")

    # V-tail projection & 2.04 * S_v_tot drag
    cos2 = math.cos(math.radians(gamma_deg)) ** 2
    sin2 = math.sin(math.radians(gamma_deg)) ** 2
    assert b_tb.geometry.s_vtail_tot_m2 > 0.0
    assert b_tb.geometry.s_h_m2 == pytest.approx(b_tb.geometry.s_vtail_tot_m2 * cos2, rel=1e-12)
    assert b_tb.geometry.s_v_m2 == pytest.approx(b_tb.geometry.s_vtail_tot_m2 * sin2, rel=1e-12)
    expected_cd0_t = (
        spec_vt_tb.tail.cd_t * 1.25 * 1.05 * (2.04 * b_tb.geometry.s_vtail_tot_m2) / b_tb.geometry.s_w_m2
    )
    assert b_tb.aerodynamics.cd0_t == pytest.approx(expected_cd0_t, rel=1e-12)

    # Twin-boom mass (2x) and boom drag (> 0)
    assert b_tb.mass.m_boom_kg == pytest.approx(2.0 * b_sb.mass.m_boom_kg, rel=1e-12)
    assert b_sb.aerodynamics.cd0_boom == 0.0
    assert b_tb.aerodynamics.cd0_boom > 0.0
    re_boom = b_tb.atmosphere.rho_kg_m3 * spec_vt_tb.mission.v_cruise_ms * spec_vt_tb.structure.boom_length_m / b_tb.atmosphere.mu_pa_s
    cf_boom = 0.455 / (math.log10(max(re_boom, 10.0)) ** 2.58)
    s_wet_booms = 2.0 * math.pi * spec_vt_tb.structure.boom_od_m * spec_vt_tb.structure.boom_length_m
    expected_cd0_boom = cf_boom * 1.05 * s_wet_booms / b_tb.geometry.s_w_m2
    assert b_tb.aerodynamics.cd0_boom == pytest.approx(expected_cd0_boom, rel=1e-12)

    # Twin-boom 0.60 load share + differential bending
    assert b_tb.structures.t_boom_ult_nm == pytest.approx(0.60 * 0.5 * b_sb.structures.t_boom_ult_nm, rel=1e-9)
    expected_m_boom_tb = 0.60 * b_sb.structures.m_boom_ult_nm + (
        b_sb.structures.t_boom_ult_nm / (2.0 * 0.45)
    ) * spec_vt_tb.structure.boom_length_m
    assert b_tb.structures.m_boom_ult_nm == pytest.approx(expected_m_boom_tb, rel=1e-6)

    # Exporters (.param & .vspscript)
    param_txt = export_param(spec_vt_tb, bundle=b_tb)
    assert "VTAIL_OUTPUT,1" in param_txt

    vsp_txt = export_vspscript(spec_vt_tb, bundle=b_tb)
    assert "V_Tail" in vsp_txt and '"Dihedral"' in vsp_txt and "35" in vsp_txt
    assert "Boom" in vsp_txt and "0.45" in vsp_txt and "SYM_XZ" in vsp_txt


# ---------------------------------------------------------------------------
# 5. tailless + twin_boom Graceful N/A (including BOM measured boom item)
# ---------------------------------------------------------------------------


def test_tailless_plus_twin_boom_graceful_na_and_http_200(tmp_path: Path) -> None:
    """tailless + twin_boom returns HTTP 200, keeps boom_layout, zeroes boom mass/drag/twist/SF even with BOM boom."""
    from test_web_offline import _start_live_server
    from vortra_core.physics.solver import solve_batch, solve_single
    from vortra_core.schema.aircraft import BomItem

    spec = _make_combo_spec(
        tail_type="tailless",
        boom_layout="twin_boom",
        skin_mode="composite_or_rigid",
        y_boom_m=0.45,
        cm0=0.015,
        sweep_qc_deg=18.0,
    )
    # Attach a measured BOM boom item alongside standard airframe items -> MUST still resolve to 0.0 kg under tailless!
    spec = spec.model_copy(
        update={
            "bom_items": [
                *_base_spec().bom_items,
                BomItem(
                    item_id="B-BOOM",
                    category="structure",
                    name="tail_booms",
                    est_mass_kg=0.35,
                    measured_mass_kg=0.25,
                    x_arm_m=0.75,
                    formula_rule="boom",
                    provenance="measured",
                ),
            ]
        }
    )
    assert spec.structure.boom_layout == "twin_boom"

    b_lim = solve_single(spec, mode="L1", caliber="limit")
    b_bom = solve_single(spec, mode="L1", caliber="bom")
    for b in (b_lim, b_bom):
        assert b.mass.m_boom_kg == 0.0
        assert b.aerodynamics.cd0_boom == 0.0
        assert b.structures.theta_boom_deg == 0.0
        assert b.structures.sf_boom == 0.0
        by_sym = {c.symbol: c for c in b.redlines.hard_checks}
        assert by_sym["theta_boom"].status == "N/A" and by_sym["theta_boom"].note == "N/A (tailless)"
        assert by_sym["SF_boom"].status == "N/A" and by_sym["SF_boom"].note == "N/A (tailless)"

    # Batch parity when BOM has measured boom under tailless
    batch_bom = solve_batch(spec, {"temperature_c": np.array([25.0])}, mode="L1", caliber="bom")
    assert float(batch_bom["oew_kg"][0]) == pytest.approx(b_bom.mass.oew_kg, abs=1e-12)

    base_url, server, thread = _start_live_server(tmp_path)
    try:
        req = urllib.request.Request(
            f"{base_url}/api/solve",
            data=json.dumps({"spec": spec.model_dump(mode="json"), "mode": "L1", "caliber": "limit"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            assert resp.status == 200
            solved = json.loads(resp.read().decode("utf-8"))
        assert solved["mass"]["m_boom_kg"] == 0.0
        assert solved["aerodynamics"]["cd0_boom"] == 0.0
        assert solved["structures"]["theta_boom_deg"] == 0.0
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


# ---------------------------------------------------------------------------
# 6. Cartesian 24-Combo Matrix + Parity + L0 + 5 Exporters + 5000 MC
# ---------------------------------------------------------------------------


_ALL_24_COMBOS = list(
    itertools.product(
        ("conventional", "v_tail", "tailless"),
        ("single_boom", "twin_boom"),
        ("corrugated_cardboard", "composite_or_rigid"),
        (1, 2),
    )
)


@pytest.mark.parametrize(
    ("tail_type", "boom_layout", "skin_mode", "n_motors"),
    _ALL_24_COMBOS,
)
def test_cartesian_24_combos_l0_l1_batch_parity_and_5_exporters(
    tmp_path: Path,
    tail_type: str,
    boom_layout: str,
    skin_mode: str,
    n_motors: int,
) -> None:
    """All 24 topology combos pass L0/L1 solve_single, solve_batch (<1e-12 parity), analyses, and 5 exporters."""
    from vortra_core.analysis.matrix import (
        compare_configs,
        compute_tw_ws_constraints,
        run_redteam_scenarios,
    )
    from vortra_core.analysis.montecarlo import run_monte_carlo
    from vortra_core.analysis.pareto import run_pareto_nsga2
    from vortra_core.analysis.sensitivity import run_tornado_sensitivity
    from vortra_core.bridges.export_html import export_html
    from vortra_core.bridges.export_param import export_param
    from vortra_core.bridges.export_tex import export_tex
    from vortra_core.bridges.export_vspscript import export_vspscript
    from vortra_core.bridges.export_xlsx import export_xlsx
    from vortra_core.physics.solver import solve_batch, solve_single

    spec = _make_combo_spec(
        tail_type=tail_type,
        boom_layout=boom_layout,
        skin_mode=skin_mode,
        n_motors=n_motors,
        y_boom_m=None,  # exercise dynamic 0.25 * span_m default
        cm0=0.015 if tail_type == "tailless" else None,
        sweep_qc_deg=18.0 if tail_type == "tailless" else None,
    )

    b_l1 = solve_single(spec, mode="L1", caliber="limit")
    b_l0 = solve_single(spec, mode="L0", caliber="limit")
    _assert_all_finite_obj(b_l1, path=f"{spec.name}.L1")
    _assert_all_finite_obj(b_l0, path=f"{spec.name}.L0")

    # Vectorized solve_batch parity (< 1e-12) including varying span_m (checks dynamic y_boom = 0.25 * span_m)
    spans = np.array([spec.wing.span_m * 0.95, spec.wing.span_m, spec.wing.span_m * 1.05], dtype=np.float64)
    batch = solve_batch(spec, {"span_m": spans}, mode="L1", caliber="limit")
    for idx, sp in enumerate(spans):
        s_i = spec.model_copy(deep=True)
        s_i.wing.span_m = float(sp)
        sc = solve_single(s_i, mode="L1", caliber="limit")
        assert abs(float(batch["v_stall_ms"][idx]) - sc.aerodynamics.v_stall_ms) < 1e-12
        assert abs(float(batch["t_real_min"][idx]) - sc.propulsion.t_real_min) < 1e-12
        assert abs(float(batch["sf_spar"][idx]) - sc.structures.sf_spar) < 1e-12
        assert abs(float(batch["sf_boom"][idx]) - sc.structures.sf_boom) < 1e-12
        assert abs(float(batch["sf_skin_80"][idx]) - sc.structures.sf_skin_80) < 1e-12
        assert abs(float(batch["sm_c1"][idx]) - sc.stability.sm_c1) < 1e-12

    mat = compare_configs([spec], mode="L1", caliber="limit")
    rt = run_redteam_scenarios(spec, mode="L1")
    tw = compute_tw_ws_constraints(spec, n_points=15, mode="L1", caliber="limit")
    mc_sum, mc_samp = run_monte_carlo(spec, n_samples=100, seed=42, mode="L1", caliber="limit", return_samples=True)
    tor = run_tornado_sensitivity(spec, mode="L1", caliber="limit")
    par = run_pareto_nsga2(spec, pop_size=12, n_generations=3, seed=42)
    _assert_all_finite_obj(mat)
    _assert_all_finite_obj(rt)
    _assert_all_finite_obj(tw)
    assert len(par.frontier) > 0

    xlsx_path = tmp_path / f"{spec.name}.xlsx"
    export_xlsx(spec, xlsx_path, bundle=b_l1, matrix=mat, mc_summary=mc_sum)
    wb = openpyxl.load_workbook(xlsx_path, data_only=False)
    for ws_name in wb.sheetnames:
        for row in wb[ws_name].iter_rows(values_only=True):
            for cell in row:
                if isinstance(cell, str):
                    for err in EXCEL_ERROR_TOKENS:
                        assert err not in cell, f"Excel error {err} in {ws_name}: {cell}"

    html_txt = export_html(
        spec,
        bundle=b_l1,
        matrix=mat,
        constraint_diagram=tw,
        mc_summary=mc_sum,
        mc_samples=mc_samp,
        tornado=tor,
        pareto=par,
    )
    assert '="NaN"' not in html_txt and ": NaN" not in html_txt
    tex_txt = export_tex(spec, bundle=b_l1, matrix=mat, mc_summary=mc_sum)
    assert r"\begin{document}" in tex_txt
    param_txt = export_param(spec, bundle=b_l1)
    assert "ARSPD_FBW_MIN" in param_txt
    vsp_txt = export_vspscript(spec, bundle=b_l1)
    assert "WING" in vsp_txt.upper()


@pytest.mark.parametrize(
    ("tail_type", "boom_layout", "skin_mode", "n_motors"),
    [
        ("tailless", "twin_boom", "composite_or_rigid", 2),
        ("v_tail", "twin_boom", "corrugated_cardboard", 1),
        ("v_tail", "single_boom", "composite_or_rigid", 2),
        ("conventional", "twin_boom", "composite_or_rigid", 2),
    ],
)
def test_v11_5000_run_monte_carlo_performance_and_parity(
    tail_type: str,
    boom_layout: str,
    skin_mode: str,
    n_motors: int,
) -> None:
    """Representative v1.1 topologies finish 5,000-run MC < 3.0 s with < 1e-12 scalar parity."""
    from vortra_core.analysis.montecarlo import DistributionSpec, run_monte_carlo
    from vortra_core.physics.solver import solve_single

    spec = _make_combo_spec(
        tail_type=tail_type,
        boom_layout=boom_layout,
        skin_mode=skin_mode,
        n_motors=n_motors,
        cm0=0.015 if tail_type == "tailless" else None,
        sweep_qc_deg=18.0 if tail_type == "tailless" else None,
    )
    summary = run_monte_carlo(spec, n_samples=5000, seed=42, mode="L1", caliber="limit")
    assert summary.n_samples == 5000
    assert summary.elapsed_s < 3.0, f"5,000-run MC took {summary.elapsed_s:.3f}s"

    dists = [
        DistributionSpec(parameter="temperature_c", dist_type="uniform", low=15.0, high=35.0),
        DistributionSpec(parameter="span_m", dist_type="uniform", low=spec.wing.span_m * 0.95, high=spec.wing.span_m * 1.05),
    ]
    _, samples = run_monte_carlo(spec, n_samples=8, seed=99, mode="L1", caliber="limit", distributions=dists, return_samples=True)
    rng = np.random.Generator(np.random.PCG64(99))
    temps = rng.uniform(15.0, 35.0, size=8)
    spans = rng.uniform(spec.wing.span_m * 0.95, spec.wing.span_m * 1.05, size=8)
    for i in range(3):
        s_i = spec.model_copy(deep=True)
        s_i.mission.temperature_c = float(temps[i])
        s_i.wing.span_m = float(spans[i])
        sc = solve_single(s_i, mode="L1", caliber="limit")
        assert abs(float(samples["v_stall_ms"][i]) - sc.aerodynamics.v_stall_ms) < 1e-12
        assert abs(float(samples["t_real_min"][i]) - sc.propulsion.t_real_min) < 1e-12
        assert abs(float(samples["sf_skin_80"][i]) - sc.structures.sf_skin_80) < 1e-12


# ---------------------------------------------------------------------------
# 7. RAG Registry: 5 v1.1 Equations & OOB EXTRAPOLATION_WARN
# ---------------------------------------------------------------------------


def test_v11_rag_registry_entries_and_oob_extrapolation_warnings() -> None:
    """All 5 v1.1 eq_ids are registered with exact metadata and emit EXTRAPOLATION_WARN outside bounds."""
    from vortra_core.physics.solver import solve_single
    from vortra_core.rag.registry import get_equation

    expected = {
        "L1_VTAIL_PROJECTION": ("Raymer_1989_C16 / Gudmundsson_2014", "v_tail_dihedral_deg", (15.0, 60.0), "經驗公式估算"),
        "L1_TAILLESS_STAB": ("Raymer_1989_C16 / Roskam_PtVI", "sweep_qc_deg", (0.0, 45.0), "經驗公式估算"),
        "L1_TWIN_BOOM_LOADS": ("Raymer_1989_C15 / Bruhn_1973", "y_boom_ratio", (0.10, 0.45), "經驗公式估算"),
        "L1_MULTI_MOTOR_COUPLED": ("Traub_2011_JAir", "n_motors", (1.0, 8.0), "經驗公式估算"),
        "L1_RIGID_SKIN_SHEAR": ("Bruhn_1973 / Megson_2017", "t_skin_m", (1.0e-4, 1.0e-2), "待實測"),
    }
    for eq_id, (bibkey, param, bounds, tier) in expected.items():
        meta = get_equation(eq_id)
        assert meta.bibkey == bibkey
        assert meta.validity_bounds[param] == bounds
        assert meta.confidence_tier == tier

    # Verify live EXTRAPOLATION_WARN emission across all 5 bounds
    b_vt = solve_single(_make_combo_spec(tail_type="v_tail", v_tail_dihedral_deg=10.0), mode="L1")
    assert any(w.code == "EXTRAPOLATION_WARN" and w.parameter == "v_tail_dihedral_deg" for w in b_vt.warnings)

    b_tl = solve_single(_make_combo_spec(tail_type="tailless", cm0=0.015, sweep_qc_deg=-5.0), mode="L1")
    assert any(w.code == "EXTRAPOLATION_WARN" and w.parameter == "sweep_qc_deg" for w in b_tl.warnings)

    spec_tb = _make_combo_spec(boom_layout="twin_boom")
    spec_tb = spec_tb.model_copy(update={"structure": spec_tb.structure.model_copy(update={"y_boom_m": 0.05 * spec_tb.wing.span_m})})
    b_tb = solve_single(spec_tb, mode="L1")
    assert any(w.code == "EXTRAPOLATION_WARN" and w.parameter == "y_boom_ratio" for w in b_tb.warnings)

    b_mm = solve_single(_make_combo_spec(n_motors=10), mode="L1")
    assert any(w.code == "EXTRAPOLATION_WARN" and w.parameter == "n_motors" for w in b_mm.warnings)

    spec_rs = _make_combo_spec(skin_mode="composite_or_rigid")
    spec_rs = spec_rs.model_copy(update={"rigid_skin": spec_rs.rigid_skin.model_copy(update={"t_skin_m": 0.02})})
    b_rs = solve_single(spec_rs, mode="L1")
    assert any(w.code == "EXTRAPOLATION_WARN" and w.parameter == "t_skin_m" for w in b_rs.warnings)
