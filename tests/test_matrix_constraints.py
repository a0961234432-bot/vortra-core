"""Slice 2 black-box tests: multi-config matrix, red-team scenarios, and T/W-W/S constraints."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"
_RAW_DATA_DIR = os.environ.get("VORTRA_DATA_DIR")
DATA_DIR: Path | None = Path(_RAW_DATA_DIR) if _RAW_DATA_DIR else None
PRIVATE_CONFIG_DIR: Path | None = (DATA_DIR / "configs") if DATA_DIR else None


def test_multi_config_matrix_and_redteam_on_synthetic_specs() -> None:
    """Compare two synthetic variants side-by-side and evaluate S0..S6b red-team scenarios."""
    from vortra_core.analysis.matrix import compare_configs, run_redteam_scenarios
    from vortra_core.schema.aircraft import AircraftSpec

    base = AircraftSpec.from_yaml(FIXTURE_YAML)
    higher_ar = base.model_copy(deep=True)
    higher_ar.name = "textbook_trainer_ar7"
    higher_ar.wing.aspect_ratio = 7.2

    matrix = compare_configs([base, higher_ar], mode="L1", caliber="limit")
    assert len(matrix.rows) == 2
    assert matrix.configs == ["textbook_trainer_180", "textbook_trainer_ar7"]
    table = matrix.summary_table()
    assert len(table) == 2
    # Higher AR reduces induced drag / improves L/D
    assert matrix.rows[1].l_over_d > matrix.rows[0].l_over_d

    rt = run_redteam_scenarios(base, mode="L1")
    assert rt.config_name == base.name
    for sid in ("S0", "S1", "S2", "S3", "S4", "S5", "S6b"):
        assert sid in rt.by_id


def test_tw_ws_constraint_diagram_curves() -> None:
    """Compute all 5 constraint curves (stall, cruise, climb, turn, takeoff_roll) & operating pt."""
    from vortra_core.analysis.matrix import compute_tw_ws_constraints
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    res = compute_tw_ws_constraints(spec, n_points=50, bank_angle_deg=45.0, s_g_max_m=50.0)

    assert len(res.ws_grid_pa) == 50
    for key in ("cruise", "climb", "turn", "takeoff_roll"):
        assert key in res.curves
        assert len(res.curves[key]) == 50
        assert all(val > 0.0 for val in res.curves[key])

    assert res.ws_stall_pa > 0.0
    assert res.n_turn == pytest.approx(2.0**0.5, rel=1e-4)
    assert len(res.tw_required_envelope) == 50
    ws_op, tw_op = res.operating_point
    assert ws_op > 0.0 and tw_op > 0.0
    assert 0.0 < res.thrust_lapse_takeoff <= 1.0


@pytest.mark.skipif(
    not (PRIVATE_CONFIG_DIR is not None and (PRIVATE_CONFIG_DIR / "a4.yaml").exists()),
    reason="External private configs directory not present (set VORTRA_DATA_DIR)",
)
def test_private_multi_config_matrix_a4_a4fixed_a1b_scale() -> None:
    """Verify multi-config matrix over all 4 private configurations when available."""
    from vortra_core.analysis.matrix import compare_configs

    assert PRIVATE_CONFIG_DIR is not None

    configs = [
        PRIVATE_CONFIG_DIR / name
        for name in ("a4.yaml", "a4_fixed.yaml", "a1b.yaml", "scale_model.yaml")
        if (PRIVATE_CONFIG_DIR / name).exists()
    ]
    assert len(configs) == 4
    matrix = compare_configs(configs, mode="L1", caliber="limit")
    assert len(matrix.rows) == 4

    by_name = {r.config_name: r for r in matrix.rows}
    assert by_name["a4_fixed"].oew_kg < by_name["a4"].oew_kg
    assert by_name["a1b"].l_over_d > by_name["a4"].l_over_d
    assert by_name["scale_model"].s_w_m2 < by_name["a4"].s_w_m2
