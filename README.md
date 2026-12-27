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

## Linux / macOS & Remote Development

Remote conversation environments and collaborator VMs automatically bootstrap via `.agents/environment.json` (installing Python 3.13, running `uv sync --locked --extra dev --python 3.13`, enabling `.githooks/pre-commit`, and adding `.venv/bin` to `PATH`).

To set up manually:

```bash
uv python install 3.13
uv sync --locked --extra dev --python 3.13
git config core.hooksPath .githooks

# Launch offline workbench (runs `vcore doctor` first; skips browser auto-open in headless/SSH sessions)
./launch_workbench.sh
./launch_workbench.sh --no-open --port 8765 --lang zh-TW
./launch_workbench.sh path/to/data --config aircraft.yaml
```

## Verification Gate

```bash
uv run --no-sync vcore doctor
uv run --no-sync ruff check src tests
node --check src/vortra_core/web/static/app.js
bash -n launch_workbench.sh
VORTRA_CI=1 uv run --no-sync pytest -q
```

- All 8 headless browser E2E/CDP tests auto-detect Microsoft Edge, Google Chrome, Chromium, or Playwright Chromium across Windows, macOS, and Linux (override with `VORTRA_TEST_BROWSER`).
- When `VORTRA_CI=1` is set, missing browser binaries fail loudly instead of skipping.
- See `AGENTS.md` and `.agents/skills/` for repository invariants, IP isolation rules, and remote workbench inspection SOPs.

