"""Gate 2 Challenger Shard 1 regression and empirical boundary tests."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from scipy.interpolate import PchipInterpolator

from vortra_core.calibration.ingestors import ingest_thrust_stand
from vortra_core.calibration.store import CalibrationStore
from vortra_core.exceptions import (
    AppendOnlyViolationError,
    MissingFidelityDataError,
    PhysicsDomainError,
    PhysicsValidationError,
)
from vortra_core.physics.battery import solve_dcir_current, traub_coupled_stepping
from vortra_core.physics.geometry import compute_geometry, compute_tube_section
from vortra_core.physics.solver import CalibrationFidelityProvider, solve_single
from vortra_core.physics.structures import mrowczynski_knockdown
from vortra_core.rag.registry import load_mrowczynski_2024
from vortra_core.schema.aircraft import AircraftSpec

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"
POLAR_CSV = Path(__file__).parent / "fixtures" / "synthetic_polar.csv"
THRUST_CSV = Path(__file__).parent / "fixtures" / "synthetic_thrust_stand.csv"


def test_regression_taint_tracking_rectangular_wing_l1() -> None:
    """Regression: valid rectangular wing (taper_ratio=1.0) must not crash L1 taint tracking."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.wing.taper_ratio = 1.0
    bundle = solve_single(spec, mode="L1", caliber="limit")
    assert bundle.taint_pct is not None
    assert 0.0 <= bundle.taint_pct <= 100.0


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("airfoil", "f_rough", 1.0),
        ("wing", "taper_ratio", 1.0),
        ("propulsion", "eta_p", 1.0),
    ],
)
def test_regression_taint_tracking_upper_bound_inputs_with_l2(
    section: str, field: str, value: float
) -> None:
    """Regression: upper-bounded valid inputs (e.g. f_rough=1.0) must not crash L2/L3 taint tracking."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    setattr(getattr(spec, section), field, value)
    spec.fidelity.aerodynamics = "L2"
    spec.fidelity.l2_data_paths["aerodynamics"] = str(POLAR_CSV)
    bundle = solve_single(spec, mode=None, caliber="limit")
    assert bundle.taint_pct is not None
    assert 0.0 <= bundle.taint_pct <= 100.0


def test_challenger_scalar_domain_and_geometry_errors() -> None:
    """Boundary probe: NaN/Inf/zero geometry, OD<=2t, zero l_h, and scalar voltage collapse raise explicitly."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)

    for bad_val in (float("nan"), float("inf"), float("-inf"), 0.0, -1.0):
        with pytest.raises(PhysicsValidationError):
            compute_geometry(
                span_m=bad_val,
                aspect_ratio=5.0,
                taper_ratio=0.6,
                ht_ratio=0.76,
                tc_ratio=0.14,
                eff_mask_m=0.0,
                volume_h=0.4,
                volume_v=0.05,
                arm_h_m=0.8,
            )
        with pytest.raises(PhysicsValidationError):
            compute_geometry(
                span_m=2.0,
                aspect_ratio=5.0,
                taper_ratio=0.6,
                ht_ratio=0.76,
                tc_ratio=0.14,
                eff_mask_m=0.0,
                volume_h=0.4,
                volume_v=0.05,
                arm_h_m=bad_val,
            )

    with pytest.raises(PhysicsValidationError):
        compute_tube_section(0.020, 0.010)
    with pytest.raises(PhysicsValidationError):
        spec.structure.spar_od_m = 2.0 * spec.structure.spar_thickness_m
    with pytest.raises(PhysicsValidationError):
        spec.mission.payload_kg = -0.1
    with pytest.raises(PhysicsValidationError):
        spec.tail.arm_h_m = 0.0

    with pytest.raises(PhysicsDomainError):
        solve_dcir_current(12.0, 0.5, 500.0, raise_on_collapse=True)
    with pytest.raises(PhysicsDomainError):
        traub_coupled_stepping(
            v0_v=20.0,
            k1_v_per_ah=2.0,
            v_cutoff_v=5.0,
            r_dcir_ohm=0.2,
            p_req_w=450.0,
            capacity_ah=10.0,
            peukert_n=1.05,
            peukert_rt_h=1.0,
            dod=0.9,
            raise_on_collapse=True,
        )


def test_challenger_extrapolation_warnings(tmp_path: Path) -> None:
    """Out-of-bounds RH, T, Re, and CSV advance ratio J must emit EXTRAPOLATION_WARN."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)

    for mut in (
        lambda s: setattr(s.mission, "relative_humidity_pct", 25.0),
        lambda s: setattr(s.mission, "relative_humidity_pct", 95.0),
        lambda s: setattr(s.mission, "temperature_c", 5.0),
        lambda s: setattr(s.mission, "temperature_c", 65.0),
        lambda s: setattr(s.mission, "v_stall_req_ms", 1.5),
    ):
        s_case = spec.model_copy(deep=True)
        mut(s_case)
        b_case = solve_single(s_case, mode="L1")
        assert any(w.code == "EXTRAPOLATION_WARN" for w in b_case.warnings)

    ts = ingest_thrust_stand(THRUST_CSV, diameter_m=0.4064, rho_kg_m3=1.184, eta_em=0.84)
    out_j = ts.lookup(ts.j_bounds[1] + 0.15)
    assert any(w.code == "EXTRAPOLATION_WARN" for w in out_j["warnings"])

    narrow_csv = tmp_path / "narrow_ts.csv"
    narrow_csv.write_text(
        "J,CT,CP,eta_p\n0.45,0.06,0.04,0.65\n0.55,0.04,0.03,0.70\n0.65,0.02,0.02,0.60\n",
        encoding="utf-8",
    )
    s_ts = spec.model_copy(deep=True)
    s_ts.fidelity.propulsion = "L2"
    s_ts.fidelity.l2_data_paths["propulsion"] = str(narrow_csv)
    b_ts = solve_single(s_ts, mode=None)
    assert any(
        w.code == "EXTRAPOLATION_WARN" and w.parameter == "advance_ratio" for w in b_ts.warnings
    )


def test_challenger_missing_l2_l3_raises_across_all_subsystems() -> None:
    """Selecting L2 or L3 without datasets raises MissingFidelityDataError on every subsystem."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    for sub in ("aerodynamics", "stability", "propulsion", "structures", "cardboard", "joints"):
        for lvl in ("L2", "L3"):
            s_m = spec.model_copy(deep=True)
            setattr(s_m.fidelity, sub, lvl)
            with pytest.raises(MissingFidelityDataError):
                solve_single(s_m, mode=None)


def test_challenger_calibration_store_append_only_and_kcal_118(tmp_path: Path) -> None:
    """Append-only enforcement, k_cal=1.18 drift warn, L1 unchanged, and L0 bypass."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    log_path = tmp_path / "gate3_logs.jsonl"
    store = CalibrationStore(log_path)
    entry, drift_warn = store.record(
        id="G3-01",
        config_id=spec.name,
        predicted=1.2,
        measured=1.2 * 1.18,
        subsystem="aerodynamics",
        kpi="cl_max_eff",
    )
    assert drift_warn is not None and drift_warn.code == "CALIBRATION_DRIFT_WARN"

    with pytest.raises(AppendOnlyViolationError):
        store.record(id="G3-02", config_id=spec.name, predicted=1.0, measured=1.0, overwrite=True)
    with pytest.raises(AppendOnlyViolationError):
        store.append(entry)

    orig = log_path.read_text(encoding="utf-8")
    log_path.write_text(orig.replace("G3-01", "G3-XX"), encoding="utf-8")
    with pytest.raises(AppendOnlyViolationError):
        store.verify_integrity()

    log_path.write_text(orig, encoding="utf-8")
    store = CalibrationStore(log_path)
    log_path.write_text("", encoding="utf-8")
    with pytest.raises(AppendOnlyViolationError):
        store.verify_integrity()

    log_path.write_text(orig, encoding="utf-8")
    store = CalibrationStore(log_path)
    prov = CalibrationFidelityProvider(store=store, config_id=spec.name)

    b_l1 = solve_single(spec, mode="L1")
    b_l1_prov = solve_single(spec, mode="L1", provider=prov)
    assert b_l1.aerodynamics.cl_max_eff == b_l1_prov.aerodynamics.cl_max_eff

    b_l0 = solve_single(spec, mode="L0")
    b_l0_prov = solve_single(spec, mode="L0", provider=prov)
    assert b_l0.aerodynamics.cl_max_eff == b_l0_prov.aerodynamics.cl_max_eff

    s_l3 = spec.model_copy(deep=True)
    s_l3.fidelity.aerodynamics = "L3"
    b_l3 = solve_single(s_l3, mode=None, provider=prov)
    assert abs(b_l3.aerodynamics.cl_max_eff - b_l1.aerodynamics.cl_max_eff * 1.18) < 1e-12
    assert any(w.code == "CALIBRATION_DRIFT_WARN" for w in b_l3.warnings)


def test_challenger_mrowczynski_batch_matches_scipy_out_of_bounds() -> None:
    """Vectorized 2D PCHIP matches SciPy PchipInterpolator to <1e-12 even outside [10,60]C x [30,90]%."""
    data = load_mrowczynski_2024()
    t_grid = np.asarray(data["temperatures_c"], dtype=np.float64)
    rh_grid = np.asarray(data["relative_humidities_pct"], dtype=np.float64)
    mat = np.asarray(data["flutes"]["B"]["matrices"]["SST"], dtype=np.float64)
    row_interps = [PchipInterpolator(rh_grid, mat[i, :], extrapolate=True) for i in range(len(t_grid))]

    pts = [(5.0, 25.0), (25.0, 90.0), (35.0, 75.0), (65.0, 95.0)]
    batch = mrowczynski_knockdown(
        "B",
        "SST",
        np.array([p[0] for p in pts], dtype=np.float64),
        np.array([p[1] for p in pts], dtype=np.float64),
    )
    for idx, (tc, rh) in enumerate(pts):
        col = np.array([float(ri(rh)) for ri in row_interps])
        ref = float(PchipInterpolator(t_grid, col, extrapolate=True)(tc))
        assert math.isclose(float(batch["factor"][idx]), ref, abs_tol=1e-12)


def test_challenger_taint_zero_inputs_and_provenance_flip() -> None:
    """Zero-valued inputs get non-zero sensitivity and measured flip lowers taint_pct."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.wing.sweep_qc_deg = 0.0
    spec.flap.delta_cl_max = 0.0
    b_assumed = solve_single(spec, mode="L1")
    assert b_assumed.taint_breakdown["sensitivity.wing.sweep_qc_deg"] > 0.0
    assert b_assumed.taint_breakdown["sensitivity.flap.delta_cl_max"] > 0.0

    spec_meas = spec.model_copy(deep=True)
    spec_meas.provenance["wing.span_m"] = "measured"
    b_meas = solve_single(spec_meas, mode="L1")
    assert b_meas.taint_pct is not None and b_assumed.taint_pct is not None
    assert b_meas.taint_pct < b_assumed.taint_pct
