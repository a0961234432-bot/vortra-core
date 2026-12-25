"""RAG literature provenance registry, empirical lookup tables, and offline presets."""

from vortra_core.rag.presets import (
    AIRFOIL_PRESETS,
    BATTERY_PRESETS,
    get_presets_payload,
)
from vortra_core.rag.registry import (
    EQUATION_REGISTRY,
    ConfidenceTier,
    EquationRegistry,
    PhysicsEquationMeta,
    check_equation_bounds,
    get_equation,
    get_registry,
    load_mrowczynski_2024,
    load_raymer_fig16_14,
)

__all__ = [
    "AIRFOIL_PRESETS",
    "BATTERY_PRESETS",
    "ConfidenceTier",
    "EQUATION_REGISTRY",
    "EquationRegistry",
    "PhysicsEquationMeta",
    "check_equation_bounds",
    "get_equation",
    "get_presets_payload",
    "get_registry",
    "load_mrowczynski_2024",
    "load_raymer_fig16_14",
]
