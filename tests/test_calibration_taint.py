"""Slice 2 black-box tests: L2/L3 CSV ingestors, append-only Gate 3 store, k_cal, and Taint %."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"
POLAR_CSV = Path(__file__).parent / "fixtures" / "synthetic_polar.csv"
THRUST_CSV = Path(__file__).parent / "fixtures" / "synthetic_thrust_stand.csv"
WT_CSV = Path(__file__).parent / "fixtures" / "synthetic_wind_tunnel.csv"
_RAW_DATA_DIR = os.environ.get("VORTRA_DATA_DIR")
DATA_DIR: Path | None = Path(_RAW_DATA_DIR) if _RAW_DATA_DIR else None


def test_ingestors_polar_thrust_and_wind_tunnel() -> None:
    """Ingest flow5/XFLR5 polar, thrust-stand, and wind-tunnel CSVs with bounds warnings."""
    from vortra_core.calibration.ingestors import (
        ingest_aero_derivatives,
        ingest_flow5_polar,
        ingest_thrust_stand,
        ingest_wind_tunnel_csv,
    )

    polar = ingest_flow5_polar(POLAR_CSV)
    res_in = polar.lookup_by_alpha(4.0)
    assert res_in["cl"] == pytest.approx(0.65, rel=1e-6)
    assert not res_in["warnings"]

    res_oob = polar.lookup_by_alpha(22.0)  # outside [-4, 15]
    assert any(w.code == "EXTRAPOLATION_WARN" for w in res_oob["warnings"])

    wt = ingest_wind_tunnel_csv(WT_CSV)
    assert wt.lookup_by_alpha(2.0)["cd"] == pytest.approx(0.032, rel=1e-6)

    deriv = ingest_aero_derivatives(WT_CSV)
    d_res = deriv.lookup_by_alpha(2.0)
    assert d_res["cmq"] == pytest.approx(-11.0, rel=1e-6)
    assert d_res["cnb"] == pytest.approx(0.088, rel=1e-6)

    thrust = ingest_thrust_stand(THRUST_CSV, diameter_m=0.3556)
    t_in = thrust.eval_thrust_power(airspeed_ms=14.0, rpm=7500.0, rho_kg_m3=1.184)
    assert float(t_in["thrust_n"]) > 0.0
    assert not t_in["warnings"]

    t_oob = thrust.lookup(5.0)  # well outside measured J range
    assert any(w.code == "EXTRAPOLATION_WARN" for w in t_oob["warnings"])


def test_ingestors_reject_malformed_csv(tmp_path: Path) -> None:
    """Missing files, missing columns, <2 rows, or NaN values raise PhysicsValidationError."""
    from vortra_core.calibration.ingestors import ingest_flow5_polar
    from vortra_core.exceptions import PhysicsValidationError

    with pytest.raises(PhysicsValidationError):
        ingest_flow5_polar(tmp_path / "does_not_exist.csv")

    bad_csv = tmp_path / "bad_polar.csv"
    bad_csv.write_text("alpha_deg,CL,CD,Cm\n0.0,0.2,nan,-0.05\n4.0,0.6,0.02,-0.05\n", encoding="utf-8")
    with pytest.raises(PhysicsValidationError):
        ingest_flow5_polar(bad_csv)

    one_row = tmp_path / "one_row.csv"
    one_row.write_text("alpha_deg,CL,CD,Cm\n0.0,0.2,0.01,-0.05\n", encoding="utf-8")
    with pytest.raises(PhysicsValidationError):
        ingest_flow5_polar(one_row)


def test_append_only_store_and_dual_track_kcal_drift(tmp_path: Path) -> None:
    """gate3_logs.jsonl enforces append-only semantics and k_cal=1.18 triggers drift warn."""
    from vortra_core.calibration.store import CalibrationStore, Gate3LogEntry
    from vortra_core.exceptions import AppendOnlyViolationError

    log_path = tmp_path / "gate3_logs.jsonl"
    store = CalibrationStore(log_path)

    entry1, warn1 = store.record(
        id="G3-01",
        config_id="textbook_trainer_180",
        predicted=10.0,
        measured=10.5,
        unit="m/s",
        tolerance_spec="<=12.0",
        status="GREEN",
        subsystem="aerodynamics",
        kpi="v_stall_ms",
        entry_id="entry-uuid-001",
    )
    assert warn1 is None
    assert entry1.k_cal == pytest.approx(1.05, rel=1e-6)

    # k_cal = 1.18 (> 15% drift) must trigger CALIBRATION_DRIFT_WARN
    entry2, warn2 = store.record(
        id="G3-02",
        config_id="textbook_trainer_180",
        predicted=10.0,
        measured=11.8,
        unit="N",
        status="YELLOW",
        k_cal=1.18,
        subsystem="aerodynamics",
        kpi="drag_cruise_n",
        entry_id="entry-uuid-002",
    )
    assert warn2 is not None
    assert warn2.code == "CALIBRATION_DRIFT_WARN"

    # Dual-track: predicted stays unmutated while calibrated = predicted * k_cal
    dt = store.apply_dual_track(
        predicted=20.0,
        config_id="textbook_trainer_180",
        subsystem="aerodynamics",
        kpi="drag_cruise_n",
    )
    assert dt["predicted"] == pytest.approx(20.0)
    assert dt["k_cal"] == pytest.approx(1.18)
    assert dt["calibrated"] == pytest.approx(23.6)
    assert dt["warning"] is not None and dt["warning"].code == "CALIBRATION_DRIFT_WARN"

    # Duplicate entry_id or overwrite=True MUST raise AppendOnlyViolationError
    with pytest.raises(AppendOnlyViolationError):
        store.append(
            Gate3LogEntry(
                entry_id="entry-uuid-001",
                id="G3-01",
                timestamp_utc="2026-12-24T00:00:00Z",
                config_id="textbook_trainer_180",
                predicted=10.0,
                measured=10.2,
                unit="m/s",
                tolerance_spec="<=12.0",
                status="GREEN",
                k_cal=1.02,
            )
        )
    with pytest.raises(AppendOnlyViolationError):
        store.record(
            id="G3-03",
            config_id="textbook_trainer_180",
            predicted=1.0,
            measured=1.0,
            overwrite=True,
        )
    for forbidden in (store.rewrite, store.delete, store.truncate):
        with pytest.raises(AppendOnlyViolationError):
            forbidden()

    # Modifying/truncating existing JSONL externally must also be detected on reload/append
    log_path.write_text("", encoding="utf-8")
    with pytest.raises(AppendOnlyViolationError):
        store.record(
            id="G3-04",
            config_id="textbook_trainer_180",
            predicted=1.0,
            measured=1.0,
        )


def test_solver_l2_l3_wiring_and_taint_tracking(tmp_path: Path) -> None:
    """L2 CSV + L3 CalibrationStore wiring, L0 bypass of k_cal, and Taint Tracking %."""
    from vortra_core.calibration.store import CalibrationStore
    from vortra_core.physics.solver import CalibrationFidelityProvider, solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    base_l1 = solve_single(spec, mode="L1", caliber="limit")
    assert base_l1.taint_pct is not None
    assert 0.0 <= base_l1.taint_pct <= 100.0
    assert len(base_l1.taint_breakdown) > 0

    # L2 aerodynamics + propulsion via CSV ingestors
    spec_l2 = spec.model_copy(deep=True)
    spec_l2.fidelity.aerodynamics = "L2"
    spec_l2.fidelity.propulsion = "L2"
    spec_l2.fidelity.l2_data_paths = {
        "aerodynamics": str(POLAR_CSV),
        "propulsion": str(THRUST_CSV),
    }
    b_l2 = solve_single(spec_l2, mode=None, caliber="limit")
    assert b_l2.fidelity_map["aerodynamics"] == "L2"
    assert b_l2.fidelity_map["propulsion"] == "L2"

    # L3 store with k_cal=1.18 -> emits CALIBRATION_DRIFT_WARN & preserves L0 bypass
    store = CalibrationStore(tmp_path / "gate3_logs.jsonl")
    store.record(
        id="G3-02",
        config_id=spec.name,
        predicted=base_l1.aerodynamics.drag_cruise_n,
        measured=base_l1.aerodynamics.drag_cruise_n * 1.18,
        unit="N",
        status="YELLOW",
        k_cal=1.18,
        subsystem="aerodynamics",
        kpi="drag_cruise_n",
    )
    provider = CalibrationFidelityProvider(store=store, config_id=spec.name)

    spec_l3 = spec.model_copy(deep=True)
    spec_l3.fidelity.aerodynamics = "L3"
    b_l3 = solve_single(spec_l3, mode=None, caliber="limit", provider=provider)
    assert any(w.code == "CALIBRATION_DRIFT_WARN" for w in b_l3.warnings)
    assert b_l3.aerodynamics.drag_cruise_n == pytest.approx(
        base_l1.aerodynamics.drag_cruise_n * 1.18, rel=1e-6
    )

    # L0 mode must ignore k_cal multipliers completely
    b_l0_a = solve_single(spec, mode="L0", caliber="limit")
    b_l0_b = solve_single(spec, mode="L0", caliber="limit", provider=provider)
    assert b_l0_b.aerodynamics.drag_cruise_n == pytest.approx(
        b_l0_a.aerodynamics.drag_cruise_n, rel=1e-12
    )
