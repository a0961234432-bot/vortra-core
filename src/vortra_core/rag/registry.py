"""Literature BibKey registry, validity bounds checking, and RAG lookup data loaders."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import numpy as np

from vortra_core.exceptions import ExtrapolationWarning

ConfidenceTier = Literal["經驗公式估算", "數值模擬", "實測", "待實測"]

_DATA_DIR = Path(__file__).resolve().parent / "data"


@dataclass(frozen=True, slots=True)
class PhysicsEquationMeta:
    """Metadata and validity envelope for a registered physics equation."""

    eq_id: str
    bibkey: str
    eq_ref: str
    validity_bounds: dict[str, tuple[float, float]] = field(default_factory=dict)
    confidence_tier: ConfidenceTier = "經驗公式估算"
    subsystem: str = ""
    description: str = ""


class EquationRegistry:
    """Registry of physics equations with BibKey provenance and bounds checking."""

    def __init__(self) -> None:
        self._entries: dict[str, PhysicsEquationMeta] = {}

    def register(self, meta: PhysicsEquationMeta) -> None:
        self._entries[meta.eq_id] = meta

    def get(self, eq_id: str) -> PhysicsEquationMeta:
        if eq_id not in self._entries:
            raise KeyError(f"Unregistered equation ID: {eq_id}")
        return self._entries[eq_id]

    def list_all(self) -> list[PhysicsEquationMeta]:
        return list(self._entries.values())

    def by_subsystem(self, subsystem: str) -> list[PhysicsEquationMeta]:
        return [m for m in self._entries.values() if m.subsystem == subsystem]

    def check_bounds(
        self,
        eq_id: str,
        values: dict[str, float | np.ndarray],
        subsystem: str | None = None,
    ) -> list[ExtrapolationWarning]:
        meta = self.get(eq_id)
        sub = subsystem or meta.subsystem
        warnings: list[ExtrapolationWarning] = []
        for param, (lo, hi) in meta.validity_bounds.items():
            if param not in values:
                continue
            raw = values[param]
            arr = np.asarray(raw, dtype=np.float64)
            mask = (arr < lo) | (arr > hi)
            if bool(np.any(mask)):
                bad_vals = arr[mask]
                if arr.ndim == 0:
                    rep_val = float(arr)
                else:
                    # Report furthest extreme outside bounds deterministically
                    dist_lo = np.maximum(0.0, lo - bad_vals)
                    dist_hi = np.maximum(0.0, bad_vals - hi)
                    idx = int(np.argmax(np.maximum(dist_lo, dist_hi)))
                    rep_val = float(bad_vals[idx])
                warnings.append(
                    ExtrapolationWarning(
                        code="EXTRAPOLATION_WARN",
                        message=(
                            f"[{meta.bibkey} | {meta.eq_ref}] {param}={rep_val:.6g} "
                            f"outside validity bounds [{lo}, {hi}]"
                        ),
                        subsystem=sub,
                        parameter=param,
                        value=rep_val,
                        bounds=(float(lo), float(hi)),
                        bibkey=meta.bibkey,
                    )
                )
        return warnings


def _build_default_registry() -> EquationRegistry:
    reg = EquationRegistry()
    entries = [
        PhysicsEquationMeta(
            eq_id="L1_ATM_ISA_SUTHERLAND",
            bibkey="ISA_1975_StdAtm",
            eq_ref="ISA 1975 + Sutherland Viscosity",
            validity_bounds={"temperature_c": (-50.0, 60.0), "altitude_m": (0.0, 11000.0)},
            confidence_tier="經驗公式估算",
            subsystem="atmosphere",
            description="Ideal gas density and Sutherland dynamic viscosity",
        ),
        PhysicsEquationMeta(
            eq_id="L1_AERO_TRIM_CLMAX",
            bibkey="Barlow_1999_C14 / Raymer_1989_C16 / ASTM_F3116_24",
            eq_ref="Raymer Ch.12 + F3116 §4.3.1",
            validity_bounds={"reynolds": (1.0e5, 5.0e6), "sweep_qc_deg": (-35.0, 35.0)},
            confidence_tier="經驗公式估算",
            subsystem="aerodynamics",
            description="Finite-wing CLmax with tail trim download increment",
        ),
        PhysicsEquationMeta(
            eq_id="L1_AERO_FUSELAGE_DRAG",
            bibkey="Nita_Scholz_2012_C12 / Raymer_1989_C16",
            eq_ref="Raymer Ch.12 Eq.12.30-12.31",
            validity_bounds={"fineness_ratio": (3.0, 20.0)},
            confidence_tier="經驗公式估算",
            subsystem="aerodynamics",
            description="Dynamic fuselage wetted area Swet_f, fineness ratio f, and form factor FF_f",
        ),
        PhysicsEquationMeta(
            eq_id="L1_AERO_OSWALD_NITA_SCHOLZ",
            bibkey="Nita_Scholz_2012_C12",
            eq_ref="Eq. 35-42",
            validity_bounds={
                "aspect_ratio": (3.0, 20.0),
                "taper_ratio": (0.1, 1.0),
                "df_over_b": (0.0, 0.35),
                "mach": (0.0, 0.85),
            },
            confidence_tier="經驗公式估算",
            subsystem="aerodynamics",
            description="Theoretical + fuselage + viscous + compressibility Oswald span efficiency",
        ),
        PhysicsEquationMeta(
            eq_id="L1_STAB_DERIVATIVES",
            bibkey="Williams_1979_DATCOM / Gilruth_1941_C11 / Dziewonski_2026_D4_3 / Raymer_1989_C16",
            eq_ref="Raymer Ch.16 Eqs.16.20-16.22, 16.47-16.48 + DATCOM §4.4/§7.1",
            validity_bounds={
                "x_w_root_qc_over_lf": (0.10, 0.60),
                "mach": (0.0, 0.80),
                "aspect_ratio": (2.0, 20.0),
            },
            confidence_tier="經驗公式估算",
            subsystem="stability",
            description="Analytical downwash, Raymer Fig. 16.14 fuselage shift, Cn_beta, Cmq",
        ),
        PhysicsEquationMeta(
            eq_id="L1_PROP_J_CURVE",
            bibkey="Brandt_Selig_2011_P01",
            eq_ref="AIAA-2011-1255 Eq.4-7",
            validity_bounds={"advance_ratio": (0.0, 1.2)},
            confidence_tier="數值模擬",
            subsystem="propulsion",
            description="Dimensionless propeller CT(J), CP(J), eta_p(J) with PCHIP/analytical J-curve",
        ),
        PhysicsEquationMeta(
            eq_id="L1_BATT_TRAUB_STEPPING",
            bibkey="Traub_2011_P02 / Samsung_50S_P03c",
            eq_ref="J.Aircraft 48(2) Eq.21-25 + DCIR",
            validity_bounds={"peukert_n": (1.0, 1.5), "dod": (0.1, 0.95)},
            confidence_tier="經驗公式估算",
            subsystem="propulsion",
            description="Coupled voltage-drop Peukert time-stepping endurance and range",
        ),
        PhysicsEquationMeta(
            eq_id="L1_LOADS_SCHRENK_DISCRETE",
            bibkey="ASTM_F3116_24 / Kruger_2022_D5_2",
            eq_ref="Schrenk NACA TM 948 + Euler-Bernoulli",
            validity_bounds={"taper_ratio": (0.2, 1.0)},
            confidence_tier="數值模擬",
            subsystem="structures",
            description="Discrete N_int>=20 Schrenk V(y), M(y) with mass relief, tip deflection, twist",
        ),
        PhysicsEquationMeta(
            eq_id="L1_LOADS_ASTM_GUST_VN",
            bibkey="ASTM_F3116_24",
            eq_ref="§4.6.3 Eq.2, §4.18.4 Eq.6, §4.21.3 Eq.7",
            validity_bounds={"V_cruise_eas": (5.0, 80.0)},
            confidence_tier="經驗公式估算",
            subsystem="structures",
            description="ASTM F3116-24 gust load factor and horizontal/vertical tail gust loads",
        ),
        PhysicsEquationMeta(
            eq_id="L1_STRUCT_CARDBOARD_GARBOWSKI",
            bibkey="Garbowski_2020_D1_1 / Marinelli_2022_D1_3",
            eq_ref="Garbowski Eq.6-18, 28, 37",
            validity_bounds={"panel_aspect": (0.2, 10.0)},
            confidence_tier="經驗公式估算",
            subsystem="cardboard",
            description="Orthotropic homogenization with transverse shear buckling and ECT crushing",
        ),
        PhysicsEquationMeta(
            eq_id="L1_STRUCT_HUMIDITY_MROWCZYNSKI",
            bibkey="Mrowczynski_2024_D1_2",
            eq_ref="Table 2-7 6x7 PCHIP Matrix",
            validity_bounds={"temperature_c": (10.0, 60.0), "relative_humidity_pct": (30.0, 90.0)},
            confidence_tier="實測",
            subsystem="cardboard",
            description="2D PCHIP hygrothermal knockdown across 6 corrugated flutes and 6 properties",
        ),
        PhysicsEquationMeta(
            eq_id="L1_JOINTS_BOLTED_ANISOTROPIC",
            bibkey="Duda_2025_D3_2 / Zhang_2026_D3_3 / ElMehtedi_2024_D3_4 / Jones_1999_D3_1",
            eq_ref="ASTM D5961 / Zhang_2026 §3.4 Eq.11 + Jones §7.5.3 + ElMehtedi Table 3",
            validity_bounds={"clearance_ratio": (0.0, 0.15)},
            confidence_tier="經驗公式估算",
            subsystem="joints",
            description="Parameterized composite bearing/shear-out/net-tension and CF-PETG XY/Z checks",
        ),
        PhysicsEquationMeta(
            eq_id="L1_VTAIL_PROJECTION",
            bibkey="Raymer_1989_C16 / Gudmundsson_2014",
            eq_ref="V-Tail Dihedral Area Projection",
            validity_bounds={"v_tail_dihedral_deg": (15.0, 60.0)},
            confidence_tier="經驗公式估算",
            subsystem="aerodynamics",
            description="V-tail developed-to-projected horizontal/vertical area separation",
        ),
        PhysicsEquationMeta(
            eq_id="L1_TAILLESS_STAB",
            bibkey="Raymer_1989_C16 / Roskam_PtVI",
            eq_ref="Tailless Wing-Only Pitch/Yaw Stability",
            validity_bounds={"sweep_qc_deg": (0.0, 45.0)},
            confidence_tier="經驗公式估算",
            subsystem="stability",
            description="Tailless flying-wing neutral point, pitch damping, and directional stability",
        ),
        PhysicsEquationMeta(
            eq_id="L1_TWIN_BOOM_LOADS",
            bibkey="Raymer_1989_C15 / Bruhn_1973",
            eq_ref="Twin-Boom Asymmetric Load Sharing (0.60)",
            validity_bounds={"y_boom_ratio": (0.10, 0.45)},
            confidence_tier="經驗公式估算",
            subsystem="structures",
            description="Twin-boom conservative 0.60 asymmetric load sharing and differential bending",
        ),
        PhysicsEquationMeta(
            eq_id="L1_MULTI_MOTOR_COUPLED",
            bibkey="Traub_2011_JAir",
            eq_ref="Multi-Motor Per-Unit J + Pack Peukert",
            validity_bounds={"n_motors": (1.0, 8.0)},
            confidence_tier="經驗公式估算",
            subsystem="propulsion",
            description="Multi-motor per-unit propeller J/ESC sizing coupled with total pack DCIR/Peukert",
        ),
        PhysicsEquationMeta(
            eq_id="L1_RIGID_SKIN_SHEAR",
            bibkey="Bruhn_1973 / Megson_2017",
            eq_ref="Bredt-Batho Torsion + Panel Shear Buckling",
            validity_bounds={"t_skin_m": (1.0e-4, 1.0e-2)},
            confidence_tier="待實測",
            subsystem="structures",
            description="Closed-cell Bredt-Batho torsional shear flow and isotropic thin-panel shear buckling",
        ),
    ]
    for meta in entries:
        reg.register(meta)
    return reg


EQUATION_REGISTRY = _build_default_registry()


def get_registry() -> EquationRegistry:
    return EQUATION_REGISTRY


def get_equation(eq_id: str) -> PhysicsEquationMeta:
    return EQUATION_REGISTRY.get(eq_id)


def check_equation_bounds(
    eq_id: str,
    values: dict[str, float | np.ndarray],
    subsystem: str | None = None,
) -> list[ExtrapolationWarning]:
    return EQUATION_REGISTRY.check_bounds(eq_id, values, subsystem=subsystem)


@lru_cache(maxsize=1)
def load_mrowczynski_2024() -> dict[str, Any]:
    with (_DATA_DIR / "mrowczynski_2024.json").open("r", encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def load_raymer_fig16_14() -> dict[str, Any]:
    with (_DATA_DIR / "raymer_fig16_14.json").open("r", encoding="utf-8") as fh:
        return json.load(fh)
