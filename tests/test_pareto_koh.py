"""Gate B black-box tests: pure-NumPy NSGA-II Pareto (with INFEASIBLE frontier) & scipy KOH."""

from __future__ import annotations

from pathlib import Path

import numpy as np

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"


def test_pareto_nsga2_feasible_and_deterministic() -> None:
    """NSGA-II produces deterministic non-dominated frontier without mutating input YAML."""
    from vortra_core.analysis.pareto import run_pareto_nsga2
    from vortra_core.schema.aircraft import AircraftSpec

    raw_before = FIXTURE_YAML.read_text(encoding="utf-8")
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)

    res1 = run_pareto_nsga2(spec, pop_size=24, n_generations=10, seed=77, mode="L1", caliber="limit")
    res2 = run_pareto_nsga2(spec, pop_size=24, n_generations=10, seed=77, mode="L1", caliber="limit")

    assert res1.status == "FEASIBLE"
    assert res1.feasible_count > 0
    assert len(res1.frontier) > 0
    assert res1.frontier[0].objectives == res2.frontier[0].objectives
    assert FIXTURE_YAML.read_text(encoding="utf-8") == raw_before


def test_pareto_infeasible_returns_minimum_violation_frontier() -> None:
    """Over-tightened redlines MUST return status='INFEASIBLE' + bottleneck & min-violation frontier."""
    from vortra_core.analysis.pareto import DesignVariableSpec, run_pareto_nsga2
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    spec.mission.v_stall_req_ms = 4.0  # Unachievable stall speed redline
    variables = [
        DesignVariableSpec(name="wing.span_m", low=1.6, high=2.0),
        DesignVariableSpec(name="wing.aspect_ratio", low=5.0, high=7.5),
    ]
    res = run_pareto_nsga2(
        spec,
        variables=variables,
        pop_size=20,
        n_generations=8,
        seed=42,
        mode="L1",
        caliber="limit",
    )

    assert res.status == "INFEASIBLE"
    assert res.feasible_count == 0
    assert res.bottleneck_constraint is not None
    assert len(res.frontier) > 0
    violations = [c.total_violation for c in res.frontier]
    assert all(v > 0.0 for v in violations)
    assert violations == sorted(violations)


def test_scipy_koh_calibration_recovers_synthetic_truth() -> None:
    """Lightweight scipy-only KOH calibrator recovers synthetic parameter & GP discrepancy."""
    from vortra_core.calibration.koh import fit_koh_calibration

    rng = np.random.default_rng(123)
    x_obs = np.linspace(0.0, 4.0, 12)[:, None]

    def eta_model(x: np.ndarray, theta: np.ndarray) -> np.ndarray:
        return theta[0] * x[:, 0] + 1.0

    true_theta = np.array([2.5])
    true_rho = 1.0
    discrepancy = 0.4 * np.sin(1.5 * x_obs[:, 0])
    y_obs = true_rho * eta_model(x_obs, true_theta) + discrepancy + rng.normal(0.0, 0.02, size=12)

    calibrator, result = fit_koh_calibration(
        eta_model=eta_model,
        x_exp=x_obs,
        y_exp=y_obs,
        theta_bounds=[(0.5, 5.0)],
        theta_names=["slope"],
        fit_rho=False,
    )

    assert result.n_obs == 12
    assert abs(result.theta_hat[0] - float(true_theta[0])) < 0.2
    assert result.rmse_calibrated < result.rmse_model_only
    assert result.r2_calibrated > 0.95
    pred = calibrator.predict(np.array([[1.5], [3.0]]))
    assert pred.mean.shape == (2,)
    assert np.all(pred.std >= 0.0)
