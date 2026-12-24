"""Analysis modules: multi-config comparison matrix, Red-Team scenarios, and T/W-W/S constraints."""

from vortra_core.analysis.matrix import (
    ComparisonMatrix,
    ConfigComparisonRow,
    ConstraintDiagramResult,
    RedTeamReport,
    RedTeamScenarioResult,
    compare_configs,
    compute_tw_ws_constraints,
    run_redteam_scenarios,
)

__all__ = [
    "ComparisonMatrix",
    "ConfigComparisonRow",
    "ConstraintDiagramResult",
    "RedTeamReport",
    "RedTeamScenarioResult",
    "compare_configs",
    "compute_tw_ws_constraints",
    "run_redteam_scenarios",
]
