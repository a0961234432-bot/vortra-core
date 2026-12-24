"""RAG literature provenance registry and empirical lookup tables."""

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
    "ConfidenceTier",
    "EQUATION_REGISTRY",
    "EquationRegistry",
    "PhysicsEquationMeta",
    "check_equation_bounds",
    "get_equation",
    "get_registry",
    "load_mrowczynski_2024",
    "load_raymer_fig16_14",
]
