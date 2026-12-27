"""Tests for L2 6-lever Auto-Trim engine and `vcore autotrim` CLI (`T-TRM-01`..`T-TRM-06`)."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from vortra_core.analysis.autotrim import (
    AUTOTRIM_LEVER_UNITS,
    AUTOTRIM_LEVER_WHITELIST,
    auto_trim,
)
from vortra_core.exceptions import PhysicsValidationError
from vortra_core.schema.aircraft import AircraftSpec, MissionRequirements, TailSpec
from vortra_core.schema.autotrim import AutoTrimRequest, AutoTrimResult

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"


def _run_vcore(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "vortra_core.cli", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _assert_all_finite(obj: Any, path: str = "root") -> None:
    if isinstance(obj, float):
        assert math.isfinite(obj), f"Non-finite float at {path}: {obj}"
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_all_finite(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_all_finite(item, f"{path}[{idx}]")


def _make_trimmable_spec(*, x_spar_m: float = 0.30, spar_thickness_m: float = 0.0006) -> AircraftSpec:
    """Derive a trimmable spec from generic_uav.yaml with stiffer boom & sufficient battery."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.structure.boom_od_m = 0.036
    spec.structure.boom_thickness_m = 0.002
    spec.battery.capacity_ah = 9.0
    spec.wing.x_spar_m = x_spar_m
    spec.structure.spar_thickness_m = spar_thickness_m
    return spec


def _make_feasible_spec() -> AircraftSpec:
    """Construct a spec whose baseline already passes all 15 hard redlines."""
    spec = _make_trimmable_spec(x_spar_m=0.355, spar_thickness_m=0.0026)
    spec.wing.span_m = 2.04
    spec.wing.aspect_ratio = 5.6
    spec.tail.volume_h = 0.56
    spec.structure.spar_od_m = 0.029
    return spec


def _make_infeasible_spec() -> AircraftSpec:
    """Construct an unfeasible spec (mtow_limit_kg=1.5 with payload_kg=1.2 & fixed battery)."""
    base = AircraftSpec.from_yaml(FIXTURE_YAML)
    m_data = base.mission.model_dump()
    m_data["oew_max_kg"] = 1.5
    m_data["mtow_limit_kg"] = 1.5
    m_data["payload_kg"] = 1.2
    return base.model_copy(update={"mission": MissionRequirements.model_validate(m_data)})


def test_t_trm_01_exact_convergence_whitelist_and_provenance() -> None:
    """T-TRM-01: Trimmable spec converges to exact, sets auto-sized only on changed whitelist levers."""
    assert len(AUTOTRIM_LEVER_WHITELIST) == 6
    assert set(AUTOTRIM_LEVER_UNITS) == set(AUTOTRIM_LEVER_WHITELIST)

    spec = _make_trimmable_spec()
    spec.provenance["mission.payload_kg"] = "assumed"
    spec.extensions = {"vortra_cad": {"fillet_mm": 2.5}}
    spec_snapshot = spec.model_copy(deep=True)

    res = auto_trim(AutoTrimRequest(spec=spec, caliber="limit"))

    assert res.status == "exact"
    assert res.reason_code == "converged"
    assert not res.before_bundle.redlines.hard_passed
    assert res.after_bundle.redlines.hard_passed
    assert res.before_bundle.caliber == "limit"
    assert res.after_bundle.caliber == "limit"
    assert res.bottlenecks == []
    assert len(res.auto_sized_fields) >= 1
    assert set(res.auto_sized_fields) <= set(AUTOTRIM_LEVER_WHITELIST)
    assert [d.field for d in res.diffs] == res.auto_sized_fields

    # Input spec must never be mutated in-place, and extensions/non-lever fields stay preserved
    assert spec == spec_snapshot
    assert res.spec.extensions == {"vortra_cad": {"fillet_mm": 2.5}}
    assert res.spec.mission == spec_snapshot.mission
    assert res.spec.battery == spec_snapshot.battery
    assert res.spec.propulsion == spec_snapshot.propulsion

    for d in res.diffs:
        assert abs(d.after - d.before) > 1e-12
        assert res.spec.provenance.get(d.field) == "auto-sized"
        assert d.overrode_measured is False

    # Unchanged fields must NOT receive "auto-sized" provenance
    for lever in AUTOTRIM_LEVER_WHITELIST:
        if lever not in res.auto_sized_fields:
            assert res.spec.provenance.get(lever) != "auto-sized"
    assert res.spec.provenance.get("mission.payload_kg") == "assumed"
    _assert_all_finite(res.model_dump(mode="json"))

    # Also verify caliber="bom" parity
    res_bom = auto_trim(AutoTrimRequest(spec=spec, caliber="bom"))
    assert res_bom.status == "exact"
    assert res_bom.before_bundle.caliber == "bom"
    assert res_bom.after_bundle.caliber == "bom"
    assert res_bom.after_bundle.redlines.hard_passed


def test_t_trm_02_already_feasible_one_eval_noop() -> None:
    """T-TRM-02: Already-passing spec short-circuits in 1 eval with zero diffs or provenance edits."""
    spec = _make_feasible_spec()
    spec.provenance = {"wing.span_m": "assumed"}

    res = auto_trim(AutoTrimRequest(spec=spec, caliber="limit"))

    assert res.status == "exact"
    assert res.reason_code == "already_feasible"
    assert res.evals_used == 1
    assert res.diffs == []
    assert res.auto_sized_fields == []
    assert res.bottlenecks == []
    assert res.before_bundle.redlines.hard_passed
    assert res.after_bundle.redlines.hard_passed
    assert res.spec.provenance == {"wing.span_m": "assumed"}
    assert "auto-sized" not in res.spec.provenance.values()


def test_t_trm_03_tailless_locked_vars_and_measured_protection() -> None:
    """T-TRM-03: Tailless excludes volume_h, locked_vars & measured levers stay protected unless overridden."""
    base = _make_trimmable_spec(x_spar_m=0.35, spar_thickness_m=0.0005)
    t_data = base.tail.model_dump()
    t_data["tail_type"] = "tailless"
    spec = base.model_copy(update={"tail": TailSpec.model_validate(t_data)})
    spec.provenance["structure.spar_od_m"] = "measured"

    orig_vh = spec.tail.volume_h
    orig_span = spec.wing.span_m
    orig_od = spec.structure.spar_od_m

    res_locked = auto_trim(
        AutoTrimRequest(
            spec=spec,
            locked_vars=["wing.span_m"],
            allow_override_measured=False,
        )
    )
    assert res_locked.spec.tail.volume_h == pytest.approx(orig_vh)
    assert res_locked.spec.wing.span_m == pytest.approx(orig_span)
    assert res_locked.spec.structure.spar_od_m == pytest.approx(orig_od)
    assert "tail.volume_h" not in res_locked.auto_sized_fields
    assert "wing.span_m" not in res_locked.auto_sized_fields
    assert "structure.spar_od_m" not in res_locked.auto_sized_fields
    assert res_locked.spec.provenance.get("structure.spar_od_m") == "measured"

    # With allow_override_measured=True, spar_od_m may be modified and flagged overrode_measured=True
    spec_force = _make_feasible_spec()
    spec_force.structure.spar_od_m = 0.012
    spec_force.provenance["structure.spar_od_m"] = "measured"
    res_override = auto_trim(
        AutoTrimRequest(
            spec=spec_force,
            locked_vars=[
                "wing.span_m",
                "wing.aspect_ratio",
                "wing.x_spar_m",
                "tail.volume_h",
                "structure.spar_thickness_m",
            ],
            allow_override_measured=True,
        )
    )
    assert res_override.status == "exact"
    assert "structure.spar_od_m" in res_override.auto_sized_fields
    od_diff = next(d for d in res_override.diffs if d.field == "structure.spar_od_m")
    assert od_diff.overrode_measured is True
    assert res_override.spec.provenance["structure.spar_od_m"] == "auto-sized"

    # Hard-forbidden or unknown locked_vars fail fast with PhysicsValidationError
    for bad_lock in ("mission.payload_kg", "tail.tail_type", "battery.capacity_ah", "unknown.lever"):
        with pytest.raises(PhysicsValidationError):
            AutoTrimRequest(spec=spec, locked_vars=[bad_lock])

    proc = _run_vcore("autotrim", str(FIXTURE_YAML), "--lock", "mission.payload_kg")
    assert proc.returncode == 2
    assert "Traceback" not in proc.stderr


def test_t_trm_04_infeasible_bottlenecks_and_zero_free_levers() -> None:
    """T-TRM-04: Infeasible specs return approximate/infeasible with deterministic Top-3 bottlenecks."""
    inf_spec = _make_infeasible_spec()

    res_a = auto_trim(AutoTrimRequest(spec=inf_spec, caliber="bom"))
    res_b = auto_trim(AutoTrimRequest(spec=inf_spec, caliber="bom"))

    assert res_a.status == "approximate"
    assert res_a.reason_code == "infeasible"
    assert not res_a.after_bundle.redlines.hard_passed
    assert 1 <= len(res_a.bottlenecks) <= 3
    assert res_a.bottlenecks == res_b.bottlenecks
    _assert_all_finite(res_a.model_dump(mode="json"))

    # 0 free levers on unfeasible spec -> immediate infeasible with Top-3 bottlenecks
    res_zero = auto_trim(
        AutoTrimRequest(
            spec=inf_spec,
            caliber="limit",
            locked_vars=list(AUTOTRIM_LEVER_WHITELIST),
        )
    )
    assert res_zero.status == "approximate"
    assert res_zero.reason_code == "infeasible"
    assert res_zero.evals_used == 1
    assert res_zero.diffs == []
    assert 1 <= len(res_zero.bottlenecks) <= 3
    _assert_all_finite(res_zero.model_dump(mode="json"))


def test_t_trm_05_budget_and_timeout_solver_diverged_safety() -> None:
    """T-TRM-05: max_evals=1 or tiny timeout returns solver_diverged with zero NaN/Inf and input untouched."""
    unfeasible = _make_trimmable_spec()
    snapshot = unfeasible.model_copy(deep=True)

    res_min_eval = auto_trim(AutoTrimRequest(spec=unfeasible, max_evals=1))
    assert res_min_eval.status == "solver_diverged"
    assert res_min_eval.reason_code == "diverged"
    assert res_min_eval.evals_used == 1
    assert res_min_eval.spec == snapshot
    assert res_min_eval.diffs == []
    assert res_min_eval.auto_sized_fields == []
    _assert_all_finite(res_min_eval.model_dump(mode="json"))

    res_tiny_timeout = auto_trim(AutoTrimRequest(spec=unfeasible, timeout_s=1e-6))
    assert res_tiny_timeout.status == "solver_diverged"
    assert res_tiny_timeout.reason_code == "diverged"
    assert res_tiny_timeout.spec == snapshot
    assert res_tiny_timeout.diffs == []
    _assert_all_finite(res_tiny_timeout.model_dump(mode="json"))

    # Tight small budget on infeasible spec -> budget_exhausted
    inf_spec = _make_infeasible_spec()
    res_budget = auto_trim(AutoTrimRequest(spec=inf_spec, max_evals=5))
    assert res_budget.status == "approximate"
    assert res_budget.reason_code == "budget_exhausted"
    assert res_budget.evals_used <= 5
    _assert_all_finite(res_budget.model_dump(mode="json"))

    # Invalid request bounds fail fast (lower and upper bounds)
    with pytest.raises(PhysicsValidationError):
        AutoTrimRequest(spec=unfeasible, max_evals=0)
    with pytest.raises(PhysicsValidationError):
        AutoTrimRequest(spec=unfeasible, timeout_s=0.0)
    with pytest.raises(PhysicsValidationError):
        AutoTrimRequest(spec=unfeasible, max_evals=5001)
    with pytest.raises(PhysicsValidationError):
        AutoTrimRequest(spec=unfeasible, timeout_s=61.0)


def test_t_trm_06_bom_guard_and_cli_atomic_out_and_json(tmp_path: Path) -> None:
    """T-TRM-06: Fail-fast BOM guard, CLI --out/--force overwrite guard, atomic write, and --json."""
    # 1. caliber="bom" without bom_items must fail fast (never fall back to "limit")
    no_bom = _make_trimmable_spec()
    no_bom.bom_items = []
    no_bom.bom_csv = None
    with pytest.raises(PhysicsValidationError):
        AutoTrimRequest(spec=no_bom, caliber="bom")

    no_bom_yaml = tmp_path / "no_bom.yaml"
    no_bom.to_yaml(no_bom_yaml)
    proc_nobom = _run_vcore("autotrim", str(no_bom_yaml), "--caliber", "bom")
    assert proc_nobom.returncode == 2
    assert "Traceback" not in proc_nobom.stderr

    # 2. Prepare trimmable v1.1-like YAML with extensions for CLI tests
    cfg_spec = _make_trimmable_spec()
    cfg_spec.schema_version = "1.1"
    cfg_spec.extensions = {"vortra_cad": {"spar_slot_mm": 24.2}}
    cfg_path = tmp_path / "trimmable.yaml"
    cfg_spec.to_yaml(cfg_path)
    orig_text = cfg_path.read_text(encoding="utf-8")

    # 3. --out resolving to <config.yaml> without --force must exit 2 and keep input untouched
    proc_refuse = _run_vcore("autotrim", str(cfg_path), "--out", str(cfg_path))
    assert proc_refuse.returncode == 2
    assert "Traceback" not in proc_refuse.stderr
    assert cfg_path.read_text(encoding="utf-8") == orig_text

    # 4. --out <new.yaml> writes atomically, preserves extensions, upgrades 1.1->1.2, and emits JSON
    out_path = tmp_path / "trimmed_out.yaml"
    proc_ok = _run_vcore(
        "autotrim",
        str(cfg_path),
        "--out",
        str(out_path),
        "--lock",
        "wing.span_m",
        "--json",
    )
    assert proc_ok.returncode == 0, proc_ok.stderr
    parsed = json.loads(proc_ok.stdout)
    validated = AutoTrimResult.model_validate(parsed)
    assert validated.status == "exact"
    assert "wing.span_m" not in validated.auto_sized_fields

    assert out_path.exists()
    # Ensure no leftover atomic temp files remain
    leftovers = list(tmp_path.glob(".vcore_autotrim_*"))
    assert leftovers == []

    reloaded = AircraftSpec.from_yaml(out_path)
    assert reloaded.schema_version == "1.2"
    assert reloaded.extensions == {"vortra_cad": {"spar_slot_mm": 24.2}}
    assert reloaded.wing.span_m == pytest.approx(cfg_spec.wing.span_m)
    assert cfg_path.read_text(encoding="utf-8") == orig_text

    # 5. --out <cfg> --force overwrites input cleanly
    proc_force = _run_vcore("autotrim", str(cfg_path), "--out", str(cfg_path), "--force")
    assert proc_force.returncode == 0, proc_force.stderr
    overwritten = AircraftSpec.from_yaml(cfg_path)
    assert overwritten.extensions == {"vortra_cad": {"spar_slot_mm": 24.2}}
    assert any(v == "auto-sized" for v in overwritten.provenance.values())

    # 6. solver_diverged exits with code 1 and skips writing --out (use unfeasible no_bom_yaml on limit caliber)
    div_out = tmp_path / "should_not_exist.yaml"
    proc_div = _run_vcore(
        "autotrim",
        str(no_bom_yaml),
        "--max-evals",
        "1",
        "--out",
        str(div_out),
        "--json",
    )
    assert proc_div.returncode == 1
    div_parsed = AutoTrimResult.model_validate(json.loads(proc_div.stdout))
    assert div_parsed.status == "solver_diverged"
    assert not div_out.exists()


def test_traub_scalar_batch_parity_20_cases() -> None:
    """Verify size==1 pure-Python float64 fast-path matches NumPy batch path (< 1e-12) across 20 cases."""
    import numpy as np

    from vortra_core.exceptions import PhysicsDomainError
    from vortra_core.physics.battery import traub_coupled_stepping

    # (v0, k1, vcut, r_dcir, p_req, cap_ah, peukert_n, rt_h, dod, dt_s, raise_on_coll, allow_all_coll)
    cases: list[tuple[float, float, float, float, float, float, float, float, float, float, bool, bool]] = [
        # Normal DoD terminations
        (21.6, 0.30, 18.0, 0.042, 220.0, 12.0, 1.05, 1.0, 0.80, 1.0, True, False),
        (21.6, 0.15, 16.0, 0.030, 180.0, 10.0, 1.08, 1.0, 0.75, 1.0, True, False),
        (14.8, 0.10, 11.0, 0.025, 110.0, 8.0, 1.04, 1.0, 0.85, 2.0, True, False),
        (25.2, 0.00, 18.0, 0.050, 300.0, 15.0, 1.12, 1.0, 0.80, 1.0, True, False),
        (22.2, 0.05, 15.0, 0.020, 400.0, 16.0, 1.02, 2.0, 0.70, 5.0, True, False),
        (29.6, 0.25, 20.0, 0.060, 260.0, 9.0, 1.10, 1.0, 0.65, 1.0, True, False),
        (11.1, 0.08, 8.0, 0.018, 70.0, 5.0, 1.06, 0.5, 0.80, 0.5, True, False),
        # v_cutoff terminations (steep k1 or high vcut)
        (21.6, 0.90, 18.5, 0.042, 250.0, 12.0, 1.05, 1.0, 0.90, 1.0, True, False),
        (21.6, 1.20, 17.5, 0.055, 280.0, 10.0, 1.05, 1.0, 0.95, 1.0, True, False),
        (16.8, 0.80, 13.8, 0.040, 190.0, 6.0, 1.07, 1.0, 0.90, 1.0, True, False),
        (25.2, 1.50, 21.0, 0.050, 320.0, 12.0, 1.03, 1.0, 0.90, 2.0, True, False),
        (21.6, 0.60, 19.2, 0.060, 300.0, 12.0, 1.05, 1.0, 0.85, 1.0, True, False),
        # Immediate t=0 cutoff (v_term_prev <= vcut)
        (21.6, 0.30, 21.5, 0.050, 250.0, 12.0, 1.05, 1.0, 0.80, 1.0, True, False),
        (14.8, 0.20, 14.2, 0.080, 200.0, 8.0, 1.05, 1.0, 0.80, 1.0, True, False),
        # Initial voltage collapse (disc0 < 0)
        (12.0, 0.20, 9.0, 0.500, 100.0, 5.0, 1.05, 1.0, 0.80, 1.0, False, True),
        (12.0, 0.20, 9.0, 0.500, 100.0, 5.0, 1.05, 1.0, 0.80, 1.0, True, False),
        (12.0, 0.20, 9.0, 0.500, 100.0, 5.0, 1.05, 1.0, 0.80, 1.0, False, False),
        # Mid-discharge voltage collapse (V_ocv drops until V_ocv^2 < 4*R*P)
        (20.0, 3.00, 1.0, 0.100, 850.0, 10.0, 1.05, 1.0, 0.95, 1.0, False, True),
        (20.0, 3.00, 1.0, 0.100, 850.0, 10.0, 1.05, 1.0, 0.95, 1.0, True, False),
        # High Peukert exponent + non-scalar 1-element array input
        (22.0, 0.22, 16.5, 0.035, 240.0, 11.0, 1.25, 1.0, 0.82, 1.0, True, False),
    ]
    assert len(cases) == 20

    for idx, (v0, k1, vcut, r_dcir, p_req, cap, pn, rt, dod, dt_s, raise_coll, allow_all) in enumerate(cases):
        if raise_coll or not allow_all:
            scalar_exc: type[Exception] | None = None
            batch_exc: type[Exception] | None = None
            s_res: dict[str, Any] | None = None
            b_res: dict[str, Any] | None = None
            try:
                s_res = traub_coupled_stepping(
                    v0, k1, vcut, r_dcir, p_req, cap, pn, rt, dod,
                    dt_s=dt_s, raise_on_collapse=raise_coll, allow_all_collapse=allow_all,
                )
            except PhysicsDomainError:
                scalar_exc = PhysicsDomainError

            try:
                b_res = traub_coupled_stepping(
                    np.array([v0, v0]), k1, vcut, r_dcir, p_req, cap, pn, rt, dod,
                    dt_s=dt_s, raise_on_collapse=raise_coll, allow_all_collapse=allow_all,
                )
            except PhysicsDomainError:
                batch_exc = PhysicsDomainError

            assert scalar_exc is batch_exc, f"Case {idx}: exception mismatch scalar={scalar_exc} batch={batch_exc}"
            if scalar_exc is not None:
                continue
            assert s_res is not None and b_res is not None
        else:
            s_res = traub_coupled_stepping(
                v0, k1, vcut, r_dcir, p_req, cap, pn, rt, dod,
                dt_s=dt_s, raise_on_collapse=raise_coll, allow_all_collapse=allow_all,
            )
            b_res = traub_coupled_stepping(
                np.array([v0, v0]), k1, vcut, r_dcir, p_req, cap, pn, rt, dod,
                dt_s=dt_s, raise_on_collapse=raise_coll, allow_all_collapse=allow_all,
            )

        assert bool(s_res["voltage_collapse"]) == bool(b_res["voltage_collapse"][0]), f"Case {idx}: collapse mismatch"
        if math.isnan(float(b_res["t_real_min"][0])):
            assert math.isnan(float(s_res["t_real_min"])), f"Case {idx}: expected NaN t_real_min"
        else:
            assert float(s_res["t_real_min"]) == pytest.approx(float(b_res["t_real_min"][0]), abs=1e-12), (
                f"Case {idx}: t_real_min mismatch"
            )
        if math.isnan(float(b_res["i_initial_a"][0])):
            assert math.isnan(float(s_res["i_initial_a"])), f"Case {idx}: expected NaN i_initial_a"
        else:
            assert float(s_res["i_initial_a"]) == pytest.approx(float(b_res["i_initial_a"][0]), abs=1e-12), (
                f"Case {idx}: i_initial_a mismatch"
            )

    # Also verify 1-element ndarray returns 1-element ndarray preserving shape
    arr1 = traub_coupled_stepping(
        np.array([21.6]), 0.30, 18.0, 0.042, 220.0, 12.0, 1.05, 1.0, 0.80,
    )
    arr2 = traub_coupled_stepping(
        np.array([21.6, 21.6]), 0.30, 18.0, 0.042, 220.0, 12.0, 1.05, 1.0, 0.80,
    )
    assert isinstance(arr1["t_real_min"], np.ndarray) and arr1["t_real_min"].shape == (1,)
    assert float(arr1["t_real_min"][0]) == pytest.approx(float(arr2["t_real_min"][0]), abs=1e-12)

    # Extreme non-physical underflow probe (i0_s == 0.0, n > 1): no ZeroDivisionError, matches batch
    s_uf = traub_coupled_stepping(100.0, 0.1, 10.0, 1e-9, 1e-9, 10.0, 1.05, 1.0, 0.8)
    b_uf = traub_coupled_stepping(
        np.array([100.0, 100.0]), 0.1, 10.0, 1e-9, 1e-9, 10.0, 1.05, 1.0, 0.8
    )
    assert bool(s_uf["voltage_collapse"]) == bool(b_uf["voltage_collapse"][0]) is False
    assert float(s_uf["t_real_min"]) == pytest.approx(float(b_uf["t_real_min"][0]), abs=1e-12)


def test_autotrim_runtime_under_budget_with_scalar_fastpath() -> None:
    """With scalar Traub fast-path and proportional budget allocation, Auto-Trim explores past 88 evals."""
    inf_spec = _make_infeasible_spec()
    res = auto_trim(AutoTrimRequest(spec=inf_spec, caliber="limit", max_evals=480, timeout_s=10.0))
    assert res.elapsed_s < 4.0, f"Auto-Trim took {res.elapsed_s:.3f}s (>= 4.0s)"
    assert res.evals_used > 100, f"Expected budget utilization past legacy 88-eval choke, got {res.evals_used}"
    assert res.reason_code != "budget_exhausted"
    assert res.status == "approximate"
    assert res.reason_code == "infeasible"
