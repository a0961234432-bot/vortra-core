# vortra-core

Offline, zero-network, MIT-licensed multi-fidelity conceptual design and structural/aerodynamic audit engine for small fixed-wing electric UAVs (`import vortra_core`, CLI `vcore`).

## Core Capabilities (v0.1.0)
- **Strict SI `float64` Physics Kernel**: Atmosphere, geometry, aerodynamics (trim download, fuselage wetted area & form factor, Nita & Scholz 2012 Oswald `e`), stability (`d_eps/d_alpha`, Raymer Fig. 16.14 fuselage shift, `C_nb`, `C_mq`), propulsion (`J`-curve & PCHIP thrust-stand interpolator), battery (DCIR quadratic & vectorized Traub 2011 Eq. 21–25 Peukert time-stepping), discrete loads (Schrenk 10-station + ASTM F3116-24 gust V-n), and composite/corrugated/bolted-joint structures (Garbowski 2020 transverse shear + Mrowczynski 2024 6-property 6×7 PCHIP humidity-temperature matrix + ASTM D5961 joints).
- **Multi-Fidelity Orchestration**: Independent subsystem selection across `L0` (legacy workbook compatibility), `L1` (literature-verified analytical upgrades), `L2` (VLM/wind-tunnel/thrust-stand/CAE CSVs), and `L3` (Gate 3 test overrides & dual-track `k_cal`).
- **Provenance & Boundary Guards**: Every L1 equation carries a registered `BibKey`, equation reference, validity bounds, and 4-tier confidence tag; out-of-bounds evaluations emit `EXTRAPOLATION_WARN`, and domain/input violations raise explicit `PhysicsValidationError` / `PhysicsDomainError`.
- **Legacy Workbook Bridge (`vcore migrate-v10`)**: Cleanly migrates `.xlsx` workbooks into external private Config-as-Code YAML, BOM CSV, and Golden Master regression baselines while preserving strict dual-repository IP isolation.

## Quickstart

```bash
uv venv --python 3.13
uv pip install -e ".[dev]"

# Solve (single or dual-caliber), L0-vs-L1 delta audit, and directory matrix
vcore solve path/to/config.yaml --mode L1 --caliber both
vcore audit path/to/config.yaml --out delta_audit.md
vcore matrix path/to/configs/ --mode L1

# Export all 5 offline audit artifacts (.xlsx, .html, .tex, .param, .vspscript)
vcore export path/to/config.yaml --format all --out path/to/exports

# Launch 100% offline local web workbench (bilingual zh-TW / EN, auto-open browser)
vcore serve --data-dir path/to/data --config aircraft.yaml --lang zh-TW --open
```
