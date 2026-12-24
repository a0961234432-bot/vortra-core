"""Black-box L1 physics verification tests across all 9 RAG upgrades and domain guards."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"
VALID_CONFIDENCE_TIERS = {"經驗公式估算", "數值模擬", "實測", "待實測"}


def _has_warning(bundle_or_warnings: Any, token: str) -> bool:
    warnings = getattr(bundle_or_warnings, "warnings", bundle_or_warnings)
    if not warnings:
        return False
    return any(token in str(getattr(w, "code", "")) or token in str(w) for w in warnings)


def test_rag_registry_metadata_and_confidence_tiers() -> None:
    """Every L1 equation registers bibkey, eq_ref, validity_bounds, and 4-tier tag."""
    from vortra_core.rag import registry

    entries = registry.get_registry().list_all()
    assert len(entries) >= 9
    for meta in entries:
        assert meta.bibkey
        assert meta.eq_ref
        assert isinstance(meta.validity_bounds, dict)
        assert meta.confidence_tier in VALID_CONFIDENCE_TIERS


def test_gap1_tail_trim_download_and_extrapolation_warn() -> None:
    """Gap 1: nose-down cm0 reduces cl_max_eff via tail trim download; extreme sweep warns."""
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec_zero_cm = spec.model_copy(deep=True)
    spec_zero_cm.airfoil.cm0 = 0.0

    b_neg = solver.solve_single(spec, mode="L1", caliber="limit")
    b_zero = solver.solve_single(spec_zero_cm, mode="L1", caliber="limit")
    assert b_neg.aerodynamics.delta_cl_trim < 0.0
    assert b_neg.aerodynamics.cl_max_eff < b_zero.aerodynamics.cl_max_eff

    spec_high_sweep = spec.model_copy(deep=True)
    spec_high_sweep.wing.sweep_qc_deg = 42.0  # > 35 deg bound
    b_warn = solver.solve_single(spec_high_sweep, mode="L1", caliber="limit")
    assert _has_warning(b_warn, "EXTRAPOLATION_WARN")


def test_gap2_dynamic_fuselage_wet_area_and_fineness_warn() -> None:
    """Gap 2: fuselage swet_f and FF vary dynamically with L_f; f < 3.0 warns."""
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec_long = spec.model_copy(deep=True)
    spec_long.fuselage.length_m *= 1.5

    b_base = solver.solve_single(spec, mode="L1", caliber="limit")
    b_long = solver.solve_single(spec_long, mode="L1", caliber="limit")
    assert b_long.aerodynamics.swet_f_m2 > b_base.aerodynamics.swet_f_m2
    assert b_long.aerodynamics.cd0 != pytest.approx(b_base.aerodynamics.cd0)

    spec_stubby = spec.model_copy(deep=True)
    spec_stubby.fuselage.length_m = 0.25  # fineness f < 3.0
    b_warn = solver.solve_single(spec_stubby, mode="L1", caliber="limit")
    assert _has_warning(b_warn, "EXTRAPOLATION_WARN")


def test_gap3_nita_scholz_oswald_equations_35_to_42() -> None:
    """Gap 3: Nita & Scholz Eq. 35-42 exact analytical match & AR out-of-bounds warning."""
    from vortra_core.physics import aerodynamics

    ar, lam, sweep_deg, df_b, cd0, mach = 8.0, 0.45, 0.0, 0.114, 0.025, 0.05
    lam_opt = 0.45 * math.exp(-0.0375 * abs(sweep_deg))
    d_lam = -0.357 + lam_opt
    u = lam - d_lam
    f_u = 0.0524 * u**4 - 0.15 * u**3 + 0.1659 * u**2 - 0.0706 * u + 0.0119
    e_theo = 1.0 / (1.0 + f_u * ar)
    k_ef = 1.0 - 2.0 * (df_b**2)  # 0.974008 per Table 3 check
    q_val = 1.0 / (e_theo * k_ef)
    p_val = 0.38 * cd0
    e_expected = 1.0 / (q_val + p_val * math.pi * ar)

    res = aerodynamics.compute_oswald_nita_scholz(
        aspect_ratio=ar,
        taper_ratio=lam,
        sweep_qc_deg=sweep_deg,
        df_over_b=df_b,
        mach=mach,
        cd0=cd0,
    )
    assert math.isclose(float(res["e"]), e_expected, rel_tol=1e-9, abs_tol=1e-9)
    assert math.isclose(float(res["k_ef"]), 0.974008, rel_tol=1e-6)
    assert not _has_warning(res["warnings"], "EXTRAPOLATION_WARN")

    res_oob = aerodynamics.compute_oswald_nita_scholz(
        aspect_ratio=25.0,  # > 20.0 validity bound
        taper_ratio=lam,
        sweep_qc_deg=sweep_deg,
        df_over_b=df_b,
        mach=mach,
        cd0=cd0,
    )
    assert _has_warning(res_oob["warnings"], "EXTRAPOLATION_WARN")


def test_gap4_stability_derivatives_analytical() -> None:
    """Gap 4: downwash d_eps/d_alpha, fuselage shift, c_n_beta, and analytical c_mq < 0."""
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    b = solver.solve_single(spec, mode="L1", caliber="limit")

    assert 0.0 < b.stability.d_eps_d_alpha < 0.8
    assert b.stability.delta_xnp_fus < 0.0
    assert b.stability.c_n_beta > 0.0
    assert b.stability.c_mq < 0.0
    assert b.stability.c_mq != pytest.approx(-12.0)


def test_gap5_brandt_selig_j_curve_and_traub_discharge() -> None:
    """Gap 5: J-curve propulsion and Traub Eq. 21-25 coupled Peukert discharge."""
    from vortra_core.exceptions import PhysicsDomainError
    from vortra_core.physics import battery, solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    b_base = solver.solve_single(spec, mode="L1", caliber="limit")
    assert b_base.propulsion.t_real_min > 0.0
    assert 0.0 < b_base.propulsion.advance_ratio_j < 2.0

    spec_high_r = spec.model_copy(deep=True)
    spec_high_r.battery.dcir_ohm *= 2.5
    b_high_r = solver.solve_single(spec_high_r, mode="L1", caliber="limit")
    assert b_high_r.propulsion.t_real_min < b_base.propulsion.t_real_min

    with pytest.raises(PhysicsDomainError):
        battery.traub_coupled_stepping(
            v0_v=14.8,
            k1_v_per_ah=0.3,
            v_cutoff_v=10.0,
            r_dcir_ohm=0.5,
            p_req_w=2000.0,
            capacity_ah=5.0,
            peukert_n=1.1,
            peukert_rt_h=1.0,
            dod=0.8,
            raise_on_collapse=True,
        )


def test_gap6_schrenk_10_station_trapezoid_vs_simpson() -> None:
    """Gap 6: Schrenk 10-station output, <0.5% Trap vs Simpson residual, mass relief & twist."""
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    b = solver.solve_single(spec, mode="L1", caliber="limit")
    res = b.loads.schrenk

    assert len(res.y_stations_m) == 11  # 10 panels => 11 nodes 0..10
    assert res.moment_nm[0] > res.moment_nm[-1] >= 0.0
    assert res.wing_twist_deg != 0.0

    trap_vs_simpson_rel = abs(res.moment_trapz_nm - res.moment_simpson_nm) / res.moment_simpson_nm
    assert trap_vs_simpson_rel < 0.005  # < 0.5% Gate B requirement
    assert res.quadrature_diff_pct < 0.5

    # Moving battery onto wing (y_batt_m > 0) relieves root bending moment
    spec_relief = spec.model_copy(deep=True)
    spec_relief.wing.y_batt_m = 0.45
    b_relief = solver.solve_single(spec_relief, mode="L1", caliber="limit")
    assert b_relief.loads.schrenk.moment_simpson_nm < res.moment_simpson_nm


def test_gap7_astm_f3116_gust_vn_and_tail_gust() -> None:
    """Gap 7: ASTM F3116-24 gust V-n envelope and horizontal/vertical tail gust loads."""
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    b = solver.solve_single(spec, mode="L1", caliber="limit")
    env = b.loads

    assert env.n_gust_vc_pos > 1.0
    assert env.n_gust_vc_neg < 1.0
    assert (
        env.n_design_ult_pos
        >= max(spec.structure.n_lim_pos, env.n_gust_vc_pos) * spec.structure.sf_ult - 1e-9
    )
    assert env.delta_l_ht_n > 0.0
    assert env.l_vt_n > 0.0


def test_gap8_garbowski_and_mrowczynski_6prop_pchip_rh95_warn() -> None:
    """Gap 8: Garbowski buckling & Mrowczynski 6-property 2D PCHIP; RH=95% triggers warn."""
    from vortra_core.physics import solver, structures
    from vortra_core.schema.aircraft import AircraftSpec

    expected_props = ("ECT", "SST", "TST_CD", "TST_MD", "BNT_CD", "BNT_MD")
    for prop in expected_props:
        res = structures.mrowczynski_knockdown(
            flute="B",
            prop=prop,
            temperature_c=25.0,
            relative_humidity_pct=60.0,
        )
        assert 0.0 < float(res["factor"]) <= 1.2
        assert not _has_warning(res["warnings"], "EXTRAPOLATION_WARN")

    buck = structures.garbowski_panel_buckling(
        a_m=0.15,
        b_m=0.25,
        d11_nm=3.269,
        d22_nm=1.785,
        d12_nm=0.7175,
        d66_nm=0.6022,
        a44_n_per_m=16.81e3,
        a55_n_per_m=54.77e3,
        ect_n_per_m=5.72e3,
    )
    assert float(buck["p_cr_n_per_m"]) > 0.0
    assert float(buck["p_f_n_per_m"]) > 0.0
    assert float(buck["n_xy_cr_dry_n_per_m"]) > 0.0

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec_wet = spec.model_copy(deep=True)
    spec_wet.mission.relative_humidity_pct = 95.0  # > 90% Mrowczynski bound
    b_wet = solver.solve_single(spec_wet, mode="L1", caliber="limit")
    assert _has_warning(b_wet, "EXTRAPOLATION_WARN")


def test_gap9_parameterized_bolted_joints_and_cf_petg() -> None:
    """Gap 9: Duda/ASTM D5961 bearing/shear-out/net-tension & anisotropic CF-PETG XY vs Z."""
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    b = solver.solve_single(spec, mode="L1", caliber="limit")

    assert b.structures.sf_bear > 0.0
    assert b.structures.sf_shear_out > 0.0
    assert b.structures.sf_net_tension > 0.0
    assert b.structures.sf_petg_xy > b.structures.sf_petg_z > 0.0

    spec_single = spec.model_copy(deep=True)
    spec_single.joints.n_shear = 1
    b_single = solver.solve_single(spec_single, mode="L1", caliber="limit")
    assert b_single.structures.sf_bear == pytest.approx(0.5 * b.structures.sf_bear, rel=1e-6)


@pytest.mark.parametrize("bad_span", [float("nan"), float("inf"), -1.5, 0.0])
def test_negative_validation_raises_explicit_error(bad_span: float) -> None:
    """IEEE 754 NaN/Inf/non-positive geometry MUST raise PhysicsValidationError."""
    from vortra_core.exceptions import PhysicsDomainError, PhysicsValidationError
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    with pytest.raises((PhysicsValidationError, PhysicsDomainError)):
        spec.wing.span_m = bad_span
        solver.solve_single(spec, mode="L1", caliber="limit")


@pytest.mark.parametrize("level", ["L2", "L3"])
def test_missing_l2_l3_data_raises_missing_fidelity_error(level: str) -> None:
    """Selecting L2/L3 without required polar/thrust/coupon data MUST fail explicitly."""
    from vortra_core.exceptions import MissingFidelityDataError
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.fidelity.aerodynamics = level  # type: ignore[assignment]
    with pytest.raises(MissingFidelityDataError):
        solver.solve_single(spec, mode=None, caliber="limit")
