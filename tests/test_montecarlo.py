"""Gate B black-box tests: vectorized 5,000-run Monte Carlo (< 3s, < 1e-12), Taguchi S/N, Tornado, and advise."""

from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
import pytest

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"


def test_monte_carlo_5000_performance_determinism_and_scalar_parity() -> None:
    """5,000-run MC finishes < 3.0 s, is 100% deterministic under seed, and matches scalar < 1e-12."""
    from vortra_core.analysis.montecarlo import run_monte_carlo
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)

    summary1, samples1 = run_monte_carlo(
        spec,
        n_samples=5000,
        seed=12345,
        mode="L1",
        caliber="limit",
        return_samples=True,
    )
    summary2, samples2 = run_monte_carlo(
        spec,
        n_samples=5000,
        seed=12345,
        mode="L1",
        caliber="limit",
        return_samples=True,
    )

    assert summary1.n_samples == 5000
    assert summary1.elapsed_s < 3.0, f"5,000-run MC took {summary1.elapsed_s:.3f}s >= 3.0s"
    assert summary1.kpis["t_real_min"].p50 == summary2.kpis["t_real_min"].p50
    assert np.array_equal(samples1["t_real_min"], samples2["t_real_min"], equal_nan=True)

    for kpi in ("v_stall_ms", "t_real_min", "sf_spar", "sf_skin_env"):
        assert kpi in summary1.kpis
        q = summary1.kpis[kpi]
        assert q.p5 <= q.p50 <= q.p95

    # Verify < 1e-12 scalar parity on MC samples drawn with DistributionSpec + PCG64
    from vortra_core.analysis.montecarlo import DistributionSpec
    from vortra_core.physics.solver import solve_single

    dists_2 = [
        DistributionSpec(parameter="temperature_c", dist_type="uniform", low=15.0, high=35.0),
        DistributionSpec(parameter="relative_humidity_pct", dist_type="uniform", low=50.0, high=90.0),
    ]
    _, samples_2 = run_monte_carlo(
        spec,
        n_samples=16,
        seed=99,
        mode="L1",
        caliber="limit",
        distributions=dists_2,
        return_samples=True,
    )
    rng = np.random.Generator(np.random.PCG64(99))
    temps_draw = rng.uniform(15.0, 35.0, size=16)
    rhs_draw = rng.uniform(50.0, 90.0, size=16)
    for i in range(5):
        s_i = copy.deepcopy(spec)
        s_i.mission.temperature_c = float(temps_draw[i])
        s_i.mission.relative_humidity_pct = float(rhs_draw[i])
        scalar = solve_single(s_i, mode="L1", caliber="limit")
        assert abs(float(samples_2["v_stall_ms"][i]) - scalar.aerodynamics.v_stall_ms) < 1e-12
        assert abs(float(samples_2["t_real_min"][i]) - scalar.propulsion.t_real_min) < 1e-12
        assert abs(float(samples_2["sf_skin_env"][i]) - scalar.structures.sf_skin_env) < 1e-12

    # Direct MC summary integrity check
    assert 0.0 <= summary1.redline_pass_rate <= 1.0
    assert 0.0 <= summary1.voltage_collapse_rate <= 1.0

    from vortra_core.exceptions import PhysicsValidationError

    with pytest.raises(PhysicsValidationError):
        DistributionSpec(parameter="nonexistent_param", dist_type="uniform", low=0.0, high=1.0)


def test_taguchi_sn_tornado_and_readonly_advise() -> None:
    """Taguchi L9 S/N, Tornado ranking, and strictly read-only advise diagnostics."""
    from vortra_core.analysis.advise import advise
    from vortra_core.analysis.sensitivity import run_taguchi_sn, run_tornado_sensitivity
    from vortra_core.physics.solver import solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    raw_before = FIXTURE_YAML.read_text(encoding="utf-8")
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)

    tag = run_taguchi_sn(spec, array_type="L9", target_kpi="t_real_min", sn_type="larger_is_better")
    assert len(tag.runs) == 9
    assert len(tag.ranked_factors) > 0
    assert len(tag.best_levels) == len(tag.ranked_factors)

    torn = run_tornado_sensitivity(spec, target_kpi="t_real_min", rel_delta=0.10)
    assert len(torn.bars) > 0
    swings = [b.swing for b in torn.bars]
    assert swings == sorted(swings, reverse=True)

    # Trigger a hard redline failure on an in-memory copy to exercise advise recommendations
    bad_spec = spec.model_copy(deep=True)
    bad_spec.mission.v_stall_req_ms = 6.0  # impossible redline -> triggers stall advice
    bundle = solve_single(bad_spec, mode="L1", caliber="limit")
    report = advise(bad_spec, bundle, tornado=torn)
    assert report.overall_status in {"WARN", "FAIL"}
    assert len(report.items) >= 1
    assert any(it.kpi_symbol == "V_s" for it in report.items)
    assert FIXTURE_YAML.read_text(encoding="utf-8") == raw_before
