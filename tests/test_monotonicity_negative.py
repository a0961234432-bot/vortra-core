"""Gate B black-box tests: physical monotonicity invariants, quadrature bounds, and negative injections."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"


def test_physics_monotonicity_invariants() -> None:
    """Verify Gate B monotonicity laws: W↑->V_s↑, RH↑->SF_skin↓, T↑->rho↓->V_s↑, AR↑->C_Di↓."""
    from vortra_core.physics.solver import solve_batch, solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)

    # 1. W↑ -> V_s↑
    w_grid = np.array([4.5, 5.5, 6.5, 7.5], dtype=np.float64)
    res_w = solve_batch(spec, {"w_act_kg": w_grid}, mode="L1", caliber="limit")
    assert np.all(np.diff(res_w["v_stall_ms"]) > 0.0)

    # 2. RH↑ -> SF_skin↓ (using Mrowczynski 2D PCHIP knockdown at mission RH)
    rh_grid = np.array([50.0, 65.0, 80.0, 90.0], dtype=np.float64)
    res_rh = solve_batch(spec, {"relative_humidity_pct": rh_grid}, mode="L1", caliber="limit")
    assert np.all(np.diff(res_rh["sf_skin_env"]) < 0.0)

    # 3. T↑ -> rho↓ -> V_s↑
    from vortra_core.physics.atmosphere import compute_atmosphere

    t_grid = np.array([15.0, 25.0, 35.0, 45.0], dtype=np.float64)
    atm_t = compute_atmosphere(temperature_c=t_grid, fidelity="L1")
    res_t = solve_batch(spec, {"temperature_c": t_grid}, mode="L1", caliber="limit")
    assert np.all(np.diff(atm_t["rho"]) < 0.0)
    assert np.all(np.diff(res_t["v_stall_ms"]) > 0.0)

    # 4. AR↑ -> C_Di↓ at constant wing area S_w (and thus constant C_L)
    import math

    base_bundle = solve_single(spec, mode="L1", caliber="limit")
    sw_ref = base_bundle.geometry.s_w_m2
    ar_grid = np.array([4.5, 5.5, 6.5, 7.5], dtype=np.float64)
    cdi_vals: list[float] = []
    for ar in ar_grid:
        s_ar = spec.model_copy(deep=True)
        s_ar.wing.aspect_ratio = float(ar)
        s_ar.wing.span_m = math.sqrt(float(ar) * sw_ref)
        b = solve_single(s_ar, mode="L1", caliber="limit")
        cdi_vals.append(b.aerodynamics.cd_cruise - b.aerodynamics.cd0)
    assert np.all(np.diff(cdi_vals) < 0.0)


def test_schrenk_quadrature_residual_under_half_percent() -> None:
    """Gate B: Schrenk Trapezoid vs Composite Simpson root bending moment residual < 0.5%."""
    from vortra_core.physics.solver import solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    bundle = solve_single(spec, mode="L1", caliber="limit")
    sch = bundle.loads.schrenk
    rel_diff = abs(sch.moment_trapz_nm - sch.moment_simpson_nm) / abs(sch.moment_simpson_nm)
    assert rel_diff < 0.005
    assert sch.quadrature_diff_pct < 0.5


def test_solve_batch_matches_scalar_within_1e_12() -> None:
    """Vectorized solve_batch matches scalar solve_single within < 1e-12 across key KPIs."""
    from vortra_core.physics.solver import solve_batch, solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    temps = [18.0, 28.0, 34.0]
    rhs = [55.0, 72.0, 88.0]
    batch = solve_batch(
        spec,
        {
            "temperature_c": np.array(temps, dtype=np.float64),
            "relative_humidity_pct": np.array(rhs, dtype=np.float64),
        },
        mode="L1",
        caliber="limit",
    )

    for i, (t_c, rh) in enumerate(zip(temps, rhs, strict=True)):
        s_i = spec.model_copy(deep=True)
        s_i.mission.temperature_c = t_c
        s_i.mission.relative_humidity_pct = rh
        scalar = solve_single(s_i, mode="L1", caliber="limit")
        assert abs(float(batch["v_stall_ms"][i]) - scalar.aerodynamics.v_stall_ms) < 1e-12
        assert abs(float(batch["t_real_min"][i]) - scalar.propulsion.t_real_min) < 1e-12
        assert abs(float(batch["sf_spar"][i]) - scalar.structures.sf_spar) < 1e-12
        assert abs(float(batch["sf_skin_env"][i]) - scalar.structures.sf_skin_env) < 1e-12


@pytest.mark.parametrize(
    ("field", "bad_val"),
    [
        ("span_m", float("nan")),
        ("span_m", float("inf")),
        ("span_m", -2.0),
        ("aspect_ratio", 0.0),
        ("taper_ratio", -0.5),
    ],
)
def test_negative_injections_raise_explicit_errors(field: str, bad_val: float) -> None:
    """Gate B: NaN, Inf, and non-positive geometry MUST raise PhysicsValidationError."""
    from vortra_core.exceptions import PhysicsValidationError
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    with pytest.raises(PhysicsValidationError):
        setattr(spec.wing, field, bad_val)


def test_negative_injection_rh95_and_batch_voltage_collapse() -> None:
    """Gate B: RH=95% triggers EXTRAPOLATION_WARN; extreme batch power triggers collapse."""
    from vortra_core.exceptions import PhysicsDomainError
    from vortra_core.physics.battery import traub_coupled_stepping
    from vortra_core.physics.solver import solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.mission.relative_humidity_pct = 95.0
    bundle = solve_single(spec, mode="L1", caliber="limit")
    assert any(w.code == "EXTRAPOLATION_WARN" for w in bundle.warnings)

    # Batch mode: 1 of 2 samples collapses -> marks voltage_collapse=True and NaN
    batch = traub_coupled_stepping(
        v0_v=np.array([16.0, 16.0]),
        k1_v_per_ah=np.array([0.2, 0.2]),
        v_cutoff_v=np.array([12.0, 12.0]),
        r_dcir_ohm=np.array([0.02, 0.50]),
        p_req_w=np.array([150.0, 500.0]),
        capacity_ah=np.array([8.0, 8.0]),
        peukert_n=np.array([1.05, 1.05]),
        peukert_rt_h=np.array([1.0, 1.0]),
        dod=np.array([0.8, 0.8]),
        raise_on_collapse=False,
    )
    assert not bool(batch["voltage_collapse"][0])
    assert bool(batch["voltage_collapse"][1])
    assert np.isnan(batch["t_real_min"][1])

    # 100% collapse raises PhysicsDomainError even with raise_on_collapse=False
    with pytest.raises(PhysicsDomainError):
        traub_coupled_stepping(
            v0_v=np.array([12.0, 12.0]),
            k1_v_per_ah=np.array([0.2, 0.2]),
            v_cutoff_v=np.array([10.0, 10.0]),
            r_dcir_ohm=np.array([0.5, 0.5]),
            p_req_w=np.array([500.0, 600.0]),
            capacity_ah=np.array([8.0, 8.0]),
            peukert_n=np.array([1.05, 1.05]),
            peukert_rt_h=np.array([1.0, 1.0]),
            dod=np.array([0.8, 0.8]),
            raise_on_collapse=False,
        )
