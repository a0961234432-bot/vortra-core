# `vortra-core` Implementation Plan (`AGY_IMPLEMENTATION_PLAN.md`)

> **Scope & Public Repository Isolation Notice**: This document describes the public, MIT-licensed `vortra-core` physics engine (`import vortra_core`, CLI `vcore`). All project-specific geometries, BOMs, test logs, and Golden Master baselines reside strictly in an external private data repository and are never committed here.

---

## 1. Pre-Implementation `/oss-scout` Verdict & Tech Stack

### 1.1 `/oss-scout` Evaluation & Honest Coverage Gap
- **Tooling Note**: Local `oss-scout.exe` CLI could not query the GitHub API directly because the local `gh` OAuth refresh token was expired (`bad_refresh_token`). Web search over public Python aerospace and optimization repositories was used as fallback.
- **Evaluated Candidates**:
  - **Aircraft conceptual design**:
    - `AeroSandbox` (MIT): Rich, but pulls a heavy `casadi`/IPOPT optimization stack unsuitable for an ultra-lean `< 3 s` vectorized Monte Carlo + offline single-file engine.
    - `SUAVE` (LGPL-2.1) & `ADRpy` (GPL-3.0): **Excluded** by the strict zero-GPL/LGPL policy.
    - `OpenVSP` (NOSA C++ executable): Retained strictly via a zero-runtime-dependency `.vspscript` file export bridge.
  - **Multi-objective optimization (MOO)**:
    - `DEAP` (LGPL-3.0): **Excluded** due to LGPL-3.0.
    - `pymoo` (Apache-2.0): Transitive dependency on `moocore` (plus `autograd`/`cma`/`alive-progress`) requires extra license audit and adds overhead; avoided in favor of a zero-LGPL pure-NumPy NSGA-II implementation.
    - `scipy.optimize` (BSD-3-Clause): Retained for numerical optimization and lightweight Kennedy & O'Hagan MLE calibration.
  - **Propeller / Polar tooling**:
    - `xflrpy` (GPL-3.0): **Excluded**.
    - `pyBEMT` (MIT): Inspiration only; v1.0 models propellers via dimensionless $J = V/(nD)$ curves and PCHIP interpolation over thrust-stand CSVs, with an abstract plugin hook for future BEMT.
- **Verdict**: **`BUILD`** `vortra-core` from scratch on an ultra-lean permissive stack.

### 1.2 Locked Dependencies & Licensing (MIT / BSD / Apache-2.0 / PSF Only)
- **Runtime**: Python `>=3.13`, `numpy` (BSD-3-Clause), `scipy` (BSD-3-Clause), `pyyaml` (MIT), `openpyxl` (MIT), `fastapi` (MIT), `uvicorn` (BSD-3-Clause), `pydantic` (MIT), `jinja2` (BSD-3-Clause, optional).
- **Dev & Compliance**: `pytest` (MIT), `ruff` (MIT), `pip-licenses` (MIT).
- **Frontend Static Assets**: Zero external CDNs, zero Google Fonts, zero telemetry; offline SVG/Canvas interactive charts bundled locally inside `src/vortra_core/web/static/` and inlined into single-file HTML exports.

---

## 2. Core Engineering Discipline & Architecture

1. **Dual-Repo Isolation**: `vortra-core` contains pure physics, generic unit-test fixtures, schemas, CLI, bridges, and offline web UI. Project-specific YAML configurations, BOM CSVs, polars, append-only test logs, and Golden Master regression baselines live in an external `--data-dir` repository. CI enforces a private-keyword IP blacklist scan.
2. **100% Offline, Zero-Network, Zero-AI**: Every CLI command, simulation, exporter, and local web workbench endpoint runs with external network completely blocked and zero LLM/AI dependencies.
3. **IEEE 754 `float64` SI & Zero-Silent-Error**: All numeric inputs and arrays use `np.float64` in SI units (`m`, `kg`, `s`, `N`, `Pa`, `W`, `A`, `V`, `rad`). Any `NaN`, `Inf`, non-positive geometry, division by zero, or negative radicand raises an explicit `PhysicsValidationError` or `PhysicsDomainError` — never silently clamped or swallowed.
4. **Repository Layout**:
```text
vortra-core/
├── pyproject.toml
├── LICENSE                      # MIT
├── README.md
├── AGY_IMPLEMENTATION_PLAN.md
├── src/vortra_core/
│   ├── __init__.py
│   ├── exceptions.py            # Explicit validation/domain/append-only errors & warnings
│   ├── cli.py                   # `vcore` CLI entrypoint
│   ├── schema/
│   │   ├── aircraft.py          # Config-as-Code YAML/BOM dataclasses & validators
│   │   ├── redlines.py          # Pre-registered redlines & pass/warn/fail evaluator
│   │   └── results.py           # SolveBundle, provenance & Taint Tracking %
│   ├── rag/
│   │   ├── registry.py          # BibKey, eq_ref, validity_bounds, 4-tier confidence tags
│   │   └── data/                # Reference matrices (e.g., hygrothermal & catalog tables)
│   ├── physics/
│   │   ├── atmosphere.py        # ISA density, Sutherland viscosity, speed of sound
│   │   ├── geometry.py          # Trapezoidal wing, MAC, tail areas, spar/boom section props
│   │   ├── aerodynamics.py      # Trim download CLmax, fuselage Swet/FF, Nita-Scholz Oswald e
│   │   ├── stability.py         # Downwash d_eps/d_alpha, fuselage Munk shift, Cnb, Cmq
│   │   ├── propulsion.py        # J-curves, PCHIP thrust-stand interpolator, BEMT plugin interface
│   │   ├── battery.py           # DCIR quadratic + vectorized Traub Eq. 21-25 time-stepping
│   │   ├── loads.py             # Schrenk 10-station V/M/deflection/twist + ASTM F3116 gust V-n
│   │   ├── structures.py        # Tsai-Hill, local buckling, Garbowski/Mrowczynski, bolted joints
│   │   └── solver.py            # Subsystem-level L0/L1/L2/L3 orchestrator & Taint Tracking %
│   ├── calibration/
│   │   ├── store.py             # Append-only gate3_logs.jsonl + dual-track k_cal
│   │   ├── ingestors.py         # flow5/XFLR5, thrust-stand, wind-tunnel, aero derivative CSVs
│   │   └── koh.py               # Lightweight scipy-only Kennedy & O'Hagan skeleton
│   ├── analysis/
│   │   ├── matrix.py            # Multi-configuration matrix, red-team scenarios, T/W-W/S diagram
│   │   ├── montecarlo.py        # Reproducible vectorized Monte Carlo (<3s, <1e-12 parity)
│   │   ├── sensitivity.py       # Taguchi S/N orthogonal arrays & Tornado sensitivity
│   │   ├── advise.py            # Read-only constraint & sensitivity diagnostics
│   │   └── pareto.py            # Pure-NumPy NSGA-II + INFEASIBLE min-violation frontier
│   ├── bridges/
│   │   ├── migrate_v10.py       # Legacy workbook -> YAML + BOM CSV + Golden Master JSON
│   │   ├── export_xlsx.py       # Audit workbook with live formulas + Gate3_Exchange
│   │   ├── import_gate3.py      # Lossless Gate 3 exchange importer
│   │   ├── export_html.py       # Standalone single-file offline interactive HTML
│   │   ├── export_tex.py        # LaTeX audit manual with BibKey provenance
│   │   ├── export_param.py      # ArduPlane .param generator
│   │   └── export_vspscript.py  # OpenVSP .vspscript parametric geometry generator
│   └── web/
│       ├── app.py               # Local FastAPI server (127.0.0.1, offline)
│       └── static/              # Embedded HTML/CSS/JS + SVG/Canvas charts (zero CDN)
└── tests/
    ├── fixtures/                # Generic textbook fixtures only (no private project data)
    └── test_*.py                # Unit, monotonicity, vectorization, exporters, compliance
```

---

## 3. Subsystem & Multi-Fidelity Contracts

- **RAG Provenance & Boundary Guard**: Every L1 equation registers `(bibkey, eq_ref, validity_bounds, confidence_tier)` where `confidence_tier ∈ {"經驗公式估算", "數值模擬", "實測", "待實測"}`. Out-of-bounds inputs attach `EXTRAPOLATION_WARN` without silent suppression.
- **L0 Compatibility & 9-Gap L1 Physics Upgrades**:
  1. Tail trim download ($\Delta C_{L,\text{trim}} = C_{m0} \cdot \text{MAC}/l_h + C_L (x_{cg,\text{MAC}}-x_{ac,\text{MAC}}) \cdot \text{MAC}/l_h$) replacing flat trim factors.
  2. Dynamic fuselage wetted area $S_{\text{wet},f}$, fineness ratio $f$, and form factor $FF_f$.
  3. Nita & Scholz (2012) Oswald efficiency factor $e_{\text{theo}}(\lambda, \Lambda)$, fuselage interference $k_{e,F}(d_f/b)$, viscous coupling, and compressibility $k_{e,M}$ (verified against original derivations).
  4. Analytical downwash gradient $\partial\varepsilon/\partial\alpha$, fuselage destabilization, $C_{n\beta}$, and pitch damping $C_{mq}$.
  5. Dimensionless propeller $J = V/(nD)$ PCHIP curves (plus analytical $J$-curve fallback) + thrust-stand CSV + vectorized Traub (2011) Eq. 21–25 coupled voltage-current Peukert time-stepping (with $\Delta t / 3600.0$ hourly integration and explicit batch voltage-collapse tracking).
  6. Schrenk discrete spanwise shear, bending moment (with wing/battery mass relief), tip deflection, and wing torsion integrated on an even refined grid ($N_{\text{int}} \ge 20$, default 40; Trapezoidal vs Composite Simpson $< 0.5\%$) and reported at 10 stations (11 nodes).
  7. ASTM F3116-24 §4.6.3 gust V-n envelope (exact SI conversion) + §4.18/4.21 horizontal/vertical tail gust loads.
  8. Dual-mode corrugated panel mechanics: orthotropic homogenization + transverse shear buckling + ECT crushing, paired with 2D shape-preserving `PchipInterpolator` over the 6-property discrete `(T, RH%)` matrix (`RH > 90%` triggers `EXTRAPOLATION_WARN`), plus optional coating factor and L3 coupon override.
  9. Parameterized bolted/printed joint checks (bearing, shear-out, net-tension with consistent `n_shear` shear-plane scaling, plus anisotropic XY vs Z-interlayer safety factors).
- **Multi-Fidelity & Dual-Track Calibration**:
  - Independent `L0/L1/L2/L3` fidelity selection per subsystem (selecting `L2`/`L3` without loaded data raises `MissingFidelityDataError`; `L0` Golden Master mode bypasses `k_cal`).
  - Dual-track $k_{\text{cal}}$ calibration preserves original L1/L2 predictions untouched; $|k_{\text{cal}} - 1| > 15\%$ raises `CALIBRATION_DRIFT_WARN`.
  - `gate3_logs.jsonl` enforces append-only writes keyed by unique `entry_id`; any attempt to overwrite or mutate existing entries raises `AppendOnlyViolationError`.
  - Taint Tracking % propagates input provenance weights (`measured=0.0`, `simulated=0.5`, `literature=0.8`, `assumed=1.0`) via hybrid sensitivity perturbations $\max(|x_i|\cdot 0.01, \text{floor}_i)$.
  - Pre-registered hard redlines are partitioned from diagnostic advisory targets; Pareto feasibility enforces hard redlines only and degrades to `status="INFEASIBLE"` with a Minimum-Violation Frontier when unachievable.

---

## 4. Slices 1–4 Implementation Plan

| Slice | Scope & Deliverables | Target Verification |
| :--- | :--- | :--- |
| **Slice 1** | Package skeleton, `exceptions.py`, `schema/`, `rag/` registry, L0 compatibility mode, all 9 L1 physics modules, `migrate-v10`, `delta_audit` generator | **Gate A**: `migrate-v10` populates external private repo; L0 matches dual-caliber Golden Master within `< 0.1%`; L1 emits per-item `delta_audit.md`; all open baseline WARNs preserved truthfully |
| **Slice 2** | `calibration/store.py` (append-only JSONL + `k_cal`), `ingestors.py`, subsystem `L0/L1/L2/L3` switching, Taint Tracking %, multi-config matrix, `T/W–W/S` constraint diagram | Unit & integration tests for CSV ingest, `CALIBRATION_DRIFT_WARN` at `k_cal=1.18`, append-only rejection, Taint % bounds, and multi-config comparison |
| **Slice 3** | Vectorized 5,000-run Monte Carlo, Taguchi S/N, Tornado, read-only `advise`, pure-NumPy NSGA-II (`status="INFEASIBLE"` + min-violation frontier), `scipy`-only KOH skeleton | **Gate B**: 5,000-run MC `< 3.0 s`, fixed-seed reproducible, `< 1e-12` scalar parity; monotonicity & Schrenk `< 0.5%`; negative injections (`NaN`/`Inf`/negative span, `RH=95%`, `k_cal=1.18`, JSONL overwrite, infeasible redlines) |
| **Slice 4** | All 5 exporters (`.xlsx` + `import-gate3`, offline HTML, `.tex`, `.param`, `.vspscript`) + offline FastAPI web workbench | **Gate C & D**: Zero `.xlsx` formula errors + lossless `import-gate3`; network-blocked web workbench runs 5,000-run MC + 5 exports with 0 console network errors; `ruff`, `pytest`, `pip-licenses` (0 GPL/LGPL), IP blacklist scan (0 hits) |

---

## 5. Gate A–D Acceptance Matrix

| Gate | Criterion | Pass Condition |
| :--- | :--- | :--- |
| **Gate A** | Dual-Caliber Golden Master & Delta Audit | `migrate-v10` cleanly separates private data; L0 `< 0.1%` residual on both weight calibers; L1 `delta_audit.md` attributes every KPI delta; baseline WARNs truthfully flagged |
| **Gate B** | Vectorization, Monotonicity & Negative Injection | 5,000-run MC `< 3.0 s`, deterministic seed, `< 1e-12` vs scalar; monotonicity & Schrenk `< 0.5%`; all 5 negative injections trigger expected exceptions/warnings/`INFEASIBLE` frontier |
| **Gate C** | Exporters & Round-Trip | `.xlsx`, offline HTML, `.tex`, `.param`, `.vspscript` generate cleanly; `.xlsx` has 0 formula errors; `import-gate3` round-trips Gate 3 data losslessly |
| **Gate D** | Offline & Compliance | Network-blocked workbench passes 5,000-run MC + 5 exports with 0 network errors; `ruff check` 0 errors; `pytest` 100% pass; `pip-licenses` 0 GPL/LGPL; IP blacklist scan 0 hits in `vortra-core` |

---

## 6. v1.1 Generalization & v1.2-LTS Architecture (Stage 4 Schema SSOT + Stage 3B L2 Auto-Trim)

### 6.1 v1.1 Four-Axis Orthogonal Topologies
- `AircraftSpec` supports four orthogonal topology axes without breaking v1.0 numerical parity when omitted (external `--data-dir` L0 Golden Master residual `< 0.1%`):
  1. `tail.tail_type ∈ {"conventional", "v_tail", "tailless"}` (with V-tail projected vs unfolded areas, tailless static margin `[5%, 12%]` / `[5%, 15%]`, and graceful `N/A` tail-load / tail-boom handling).
  2. `structure.boom_layout ∈ {"single_boom", "twin_boom"}` (with `structure.y_boom_m < 0.5 * wing.span_m` and asymmetric twin-boom load distribution).
  3. `structure.skin_mode ∈ {"corrugated_cardboard", "composite_or_rigid"}` (with `RigidSkinSpec` Bredt–Batho torsional shear & panel buckling checks).
  4. `propulsion.n_motors >= 1` (per-motor thrust/ESC sizing, summed total current into DCIR + Traub battery stepping, and OEI thrust-margin diagnostics for multi-motor layouts).
- Offline `vcore doctor` preflight verifies runtime environment, web static assets, RAG preset data, external `--data-dir`, and port availability.

### 6.2 Stage 4 — Schema SSOT (`schema_version`, `extensions`, `"auto-sized"` Provenance)
- **Version SSOT (`"1.2.0"`)**: Synchronized across `src/vortra_core/__init__.py`, `pyproject.toml`, `web/app.py` (`FastAPI(..., version=__version__)` & `GET /api/health`), and `web/static/app.js`.
- **`AircraftSpec.schema_version`**: `Literal["1.1", "1.2"] = "1.2"`. Direct Python construction and JSON dict payloads default to `"1.2"`; legacy YAML inputs missing `"schema_version"` are backfilled to `"1.1"` exclusively at `AircraftSpec.from_yaml()` and YAML-string parsing endpoints (`/api/spec/parse-yaml`). `to_yaml()` / `/api/spec/to-yaml` preserve `schema_version`, automatically upgrading `"1.1"` to `"1.2"` when `extensions` is non-empty.
- **`AircraftSpec.extensions`**: `dict[str, dict[str, Any]]` namespaced metadata store validated for:
  - Top-level namespace keys matching `^[a-z][a-z0-9_-]*$` (`1 <= len <= 64`) mapping to `dict`.
  - JSON-native finite primitive inner trees (`None | bool | int | float | str | list | dict[str, ...]`), rejecting `NaN`/`Inf`, `datetime`/`date`, and non-string keys.
  - Nesting depth `<= 8` (top-level `extensions` at depth `0`, namespace dict at depth `1`) and UTF-8 JSON size `<= 65536` bytes (`64 KB`).
  - Lossless passthrough across `from_yaml`, `to_yaml`, `solve` / `solve_single`, `/api/spec/parse-yaml`, `/api/spec/to-yaml`, `auto_trim()`, and all `:8765` UI edits.
- **`ProvenanceTier` & Taint Tracking**:
  - `ProvenanceTier` expands to `Literal["measured", "simulated", "literature", "assumed", "auto-sized"]` with `_PROVENANCE_TAINT_WEIGHT["auto-sized"] = 0.75`.
  - `_TAINT_INPUT_SPECS` remains unchanged for non-auto-sized baselines; when `spec.provenance.get(path) == "auto-sized"`, `_get_taint_input_specs()` dynamically appends `wing.x_spar_m`, `tail.volume_h` (excluded when `tailless`), `structure.spar_od_m`, and `structure.spar_thickness_m`, enforcing coupled spar bounds and falling back to scalar `_solve_single_core()` perturbation when non-batch keys (`wing.x_spar_m`) are active.

### 6.3 Stage 3B — Level 2 Auto-Trim Engine, CLI & `:8765` Diff Modal
- **DTOs (`src/vortra_core/schema/autotrim.py`)**: `AutoTrimRequest`, `SpecFieldDiff`, `BottleneckAttribution`, and `AutoTrimResult` with fail-fast `PhysicsValidationError` guards (`caliber="bom"` without `bom_items`, unknown/hard-forbidden `locked_vars`, `max_evals < 1`, `timeout_s <= 0`).
- **6-Lever L2 Auto-Trim Engine (`src/vortra_core/analysis/autotrim.py`)**:
  - Whitelist levers only: `wing.span_m`, `wing.aspect_ratio`, `wing.x_spar_m`, `tail.volume_h` (auto-excluded for `tailless`), `structure.spar_od_m`, `structure.spar_thickness_m`.
  - Auto-locks `"measured"` levers unless `allow_override_measured=True`; hard-forbids mission, topology, propulsion, and battery parameters.
  - Short-circuits feasible baselines in `1` eval (`reason_code="already_feasible"`), guards zero-opt-eval timeouts (`status="solver_diverged"`), and optimizes `[0, 1]^d`-normalized levers via deterministic fixed-seed multi-start + `scipy.optimize.minimize` (BSD-3-Clause, zero new dependencies) over `_solve_single_core()` with coupled-domain projections and minimal-perturbation tie-breaking.
  - Sets `provenance[field] = "auto-sized"` strictly on modified levers (`|after - before| > 1e-12`) and emits deterministic Top-3 `BottleneckAttribution` diagnostics with unlock guidance when `approximate` / `infeasible`.
- **CLI & Offline Web Workbench (`:8765`)**:
  - `vcore autotrim <config.yaml> [--caliber limit|bom] [--lock <field>...] [--allow-override-measured] [--max-evals <int>] [--timeout <float>] [--out <path>] [--force] [--json]` with exit code `2` on validation/guard/overwrite errors and atomic temp-file + `os.replace` writes for `--out`.
  - `POST /api/autotrim` protected by `app.state.autotrim_lock` (immediate HTTP `409 Conflict` when busy), executing `auto_trim()` off-loop via `asyncio.to_thread` with `_sanitize_json` serialization and zero server-side file mutations.
  - `:8765` UI adds 1-click `#autoTrimBtn` and native `<dialog id="autoTrimModal">` `Before -> After` Diff modal (Cancel leaves `state.spec` & YAML untouched; Apply updates in-memory `state.spec`, preserves `schema_version` & `extensions`, renders `#autoSizedBadge` + per-field `auto-sized` badges, and re-solves).
  - `vcore doctor` adds `schema_v12` and `autotrim_smoke` offline readiness checks.
