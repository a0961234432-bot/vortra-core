"""Multi-fidelity fixed-wing UAV physics modules."""

from vortra_core.physics.aerodynamics import (
    compute_aerodynamics,
    compute_aerodynamics_batch,
    compute_cl_max_eff,
    compute_fuselage_wetted_area,
    compute_oswald_nita_scholz,
)
from vortra_core.physics.atmosphere import compute_atmosphere
from vortra_core.physics.battery import (
    solve_dcir_current,
    traub_closed_form_endurance_min,
    traub_coupled_stepping,
)
from vortra_core.physics.geometry import (
    compute_geometry,
    compute_mass_cg,
    compute_tube_section,
    compute_wing_mass_kg,
)
from vortra_core.physics.loads import compute_astm_gust_vn, compute_loads, compute_schrenk_loads
from vortra_core.physics.propulsion import (
    PropellerJCurve,
    PropulsionPlugin,
    compute_propulsion,
    compute_propulsion_batch,
    compute_takeoff_roll,
)
from vortra_core.physics.solver import (
    DefaultFidelityProvider,
    FidelityProvider,
    delta_audit,
    render_delta_audit_markdown,
    solve,
    solve_batch,
    solve_single,
)
from vortra_core.physics.stability import (
    compute_stability,
    compute_stability_batch,
    raymer_kf_pchip,
)
from vortra_core.physics.structures import (
    compute_bolted_joint_sf,
    compute_structures,
    compute_structures_batch,
    garbowski_panel_buckling,
    mrowczynski_knockdown,
)

__all__ = [
    "DefaultFidelityProvider",
    "FidelityProvider",
    "PropellerJCurve",
    "PropulsionPlugin",
    "compute_aerodynamics",
    "compute_aerodynamics_batch",
    "compute_astm_gust_vn",
    "compute_atmosphere",
    "compute_bolted_joint_sf",
    "compute_cl_max_eff",
    "compute_fuselage_wetted_area",
    "compute_geometry",
    "compute_loads",
    "compute_mass_cg",
    "compute_oswald_nita_scholz",
    "compute_propulsion",
    "compute_propulsion_batch",
    "compute_schrenk_loads",
    "compute_stability",
    "compute_stability_batch",
    "compute_structures",
    "compute_structures_batch",
    "compute_takeoff_roll",
    "compute_tube_section",
    "compute_wing_mass_kg",
    "delta_audit",
    "garbowski_panel_buckling",
    "mrowczynski_knockdown",
    "raymer_kf_pchip",
    "render_delta_audit_markdown",
    "solve",
    "solve_batch",
    "solve_single",
    "solve_dcir_current",
    "traub_closed_form_endurance_min",
    "traub_coupled_stepping",
]
