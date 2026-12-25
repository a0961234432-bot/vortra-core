"""Offline SSOT preset library for airfoils, battery packs, and rigid/composite skins."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

AIRFOIL_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "sd7062",
        "name": "SD7062",
        "category": "high_lift_trainer",
        "re_ref": 300000,
        "description_zh": "高升力低雷諾數厚翼型（14% t/c），適合載重耐力無人機",
        "description_en": "High-lift low-Re thick airfoil (14% t/c) for endurance/payload UAVs",
        "fields": {
            "name": "SD7062",
            "thickness_ratio": 0.14,
            "max_thickness_xc": 0.30,
            "cl_max_2d": 1.68,
            "cm0": -0.092,
            "alpha_0l_deg": -3.8,
        },
    },
    {
        "id": "clark_y",
        "name": "Clark Y",
        "category": "general_trainer",
        "re_ref": 300000,
        "description_zh": "經典平底練習機翼型（11.7% t/c），失速溫和、製造容易",
        "description_en": "Classic flat-bottom trainer airfoil (11.7% t/c) with docile stall",
        "fields": {
            "name": "Clark Y",
            "thickness_ratio": 0.117,
            "max_thickness_xc": 0.28,
            "cl_max_2d": 1.42,
            "cm0": -0.070,
            "alpha_0l_deg": -3.5,
        },
    },
    {
        "id": "naca_2412",
        "name": "NACA 2412",
        "category": "general_aviation",
        "re_ref": 500000,
        "description_zh": "通用 2% 彎度 12% 厚度翼型，兼顧巡航阻力與低速升力",
        "description_en": "General 2%-camber 12%-thick airfoil balancing cruise drag and CLmax",
        "fields": {
            "name": "NACA 2412",
            "thickness_ratio": 0.12,
            "max_thickness_xc": 0.30,
            "cl_max_2d": 1.45,
            "cm0": -0.050,
            "alpha_0l_deg": -2.0,
        },
    },
    {
        "id": "naca_4415",
        "name": "NACA 4415",
        "category": "high_lift_cargo",
        "re_ref": 500000,
        "description_zh": "高彎度厚翼型（15% t/c），提供充裕大樑空間與起降升力",
        "description_en": "High-camber thick airfoil (15% t/c) with generous spar depth and lift",
        "fields": {
            "name": "NACA 4415",
            "thickness_ratio": 0.15,
            "max_thickness_xc": 0.30,
            "cl_max_2d": 1.56,
            "cm0": -0.095,
            "alpha_0l_deg": -4.2,
        },
    },
    {
        "id": "mh45",
        "name": "MH45",
        "category": "reflex_flying_wing",
        "re_ref": 300000,
        "description_zh": "上反翹正俯仰力矩翼型（9.85% t/c），適用飛翼或無尾構型",
        "description_en": "Reflex positive-Cm0 airfoil (9.85% t/c) for flying-wing / tailless UAVs",
        "fields": {
            "name": "MH45",
            "thickness_ratio": 0.0985,
            "max_thickness_xc": 0.27,
            "cl_max_2d": 1.12,
            "cm0": 0.015,
            "alpha_0l_deg": -0.5,
        },
    },
    {
        "id": "naca_0009",
        "name": "NACA 0009",
        "category": "symmetric_tail",
        "re_ref": 300000,
        "description_zh": "薄對稱翼型（9% t/c），常用於尾翼面或高速低阻主翼",
        "description_en": "Thin symmetric airfoil (9% t/c) suited to tail surfaces or fast wings",
        "fields": {
            "name": "NACA 0009",
            "thickness_ratio": 0.09,
            "max_thickness_xc": 0.30,
            "cl_max_2d": 0.95,
            "cm0": 0.0,
            "alpha_0l_deg": 0.0,
        },
    },
    {
        "id": "naca_0012",
        "name": "NACA 0012",
        "category": "symmetric_general",
        "re_ref": 500000,
        "description_zh": "標準對稱翼型（12% t/c），零俯仰力矩、基準氣動參考用",
        "description_en": "Standard symmetric airfoil (12% t/c) with zero Cm0 for baseline reference",
        "fields": {
            "name": "NACA 0012",
            "thickness_ratio": 0.12,
            "max_thickness_xc": 0.30,
            "cl_max_2d": 1.15,
            "cm0": 0.0,
            "alpha_0l_deg": 0.0,
        },
    },
)


def _build_battery_presets() -> tuple[dict[str, Any], ...]:
    items: list[dict[str, Any]] = []
    specs = (
        ("lipo", "LiPo", 3.7, 4.2, 3.2, 3.6, "高放電倍率鋰聚電池（僅更新電壓參數）", "High-discharge LiPo pack (voltage-only)"),
        ("liion", "Li-ion", 3.6, 4.15, 3.0, 3.5, "高能量密度圓柱鋰離子電池（僅更新電壓參數）", "High-energy-density Li-ion pack (voltage-only)"),
    )
    for chem_id, chem_name, v_nom_c, v_0_c, v_cut_c, v_ga_c, desc_zh, desc_en in specs:
        for cells in range(3, 13):
            v_nom = round(v_nom_c * cells, 2)
            v_0 = round(v_0_c * cells, 2)
            v_cut = round(v_cut_c * cells, 2)
            v_ga = round(v_ga_c * cells, 2)
            items.append(
                {
                    "id": f"{chem_id}_{cells}s",
                    "name": f"{chem_name} {cells}S ({v_nom:.1f} V)",
                    "chemistry": chem_name,
                    "cells": cells,
                    "description_zh": f"{cells}S {desc_zh}",
                    "description_en": f"{cells}S {desc_en}",
                    "fields": {
                        "nominal_voltage_v": v_nom,
                        "V_0_v": v_0,
                        "V_cutoff_v": v_cut,
                        "go_around_ocv_v": v_ga,
                    },
                }
            )
    return tuple(items)


BATTERY_PRESETS: tuple[dict[str, Any], ...] = _build_battery_presets()

RIGID_SKIN_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "gfrp_thin",
        "name": "GFRP 薄玻纖複合蒙皮 (0.5 mm)",
        "material": "GFRP",
        "description_zh": "保守薄玻纖複合蒙皮預設（0.5 mm，待試片實測）",
        "description_en": "Conservative thin GFRP composite skin preset (0.5 mm, unmeasured)",
        "fields": {
            "t_skin_m": 0.0005,
            "tau_allow_pa": 35.0e6,
            "E_skin_pa": 14.0e9,
            "nu_skin": 0.25,
            "dbox_area_factor": 0.065,
            "confidence_tier": "待實測",
        },
    },
    {
        "id": "cfrp_thin",
        "name": "CFRP 薄碳纖複合蒙皮 (0.4 mm)",
        "material": "CFRP",
        "description_zh": "高剛度薄碳纖複合蒙皮預設（0.4 mm，待試片實測）",
        "description_en": "High-stiffness thin CFRP composite skin preset (0.4 mm, unmeasured)",
        "fields": {
            "t_skin_m": 0.0004,
            "tau_allow_pa": 65.0e6,
            "E_skin_pa": 45.0e9,
            "nu_skin": 0.30,
            "dbox_area_factor": 0.065,
            "confidence_tier": "待實測",
        },
    },
    {
        "id": "balsa_plywood",
        "name": "Balsa / 航空合板蒙皮 (1.5 mm)",
        "material": "Balsa / Birch Plywood",
        "description_zh": "傳統巴爾杉木／航空合板扭力盒蒙皮預設（1.5 mm，待實測）",
        "description_en": "Classic balsa / aircraft plywood D-box skin preset (1.5 mm, unmeasured)",
        "fields": {
            "t_skin_m": 0.0015,
            "tau_allow_pa": 6.5e6,
            "E_skin_pa": 3.5e9,
            "nu_skin": 0.30,
            "dbox_area_factor": 0.065,
            "confidence_tier": "待實測",
        },
    },
)


def get_presets_payload() -> dict[str, list[dict[str, Any]]]:
    """Return a deep-copied offline presets payload suitable for JSON serialization."""
    return {
        "airfoils": [deepcopy(item) for item in AIRFOIL_PRESETS],
        "batteries": [deepcopy(item) for item in BATTERY_PRESETS],
        "rigid_skins": [deepcopy(item) for item in RIGID_SKIN_PRESETS],
    }
