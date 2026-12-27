---
name: vortra-dev
description: Development workflow, architecture layout, verification gates, Schema v1.2 / SI float64 physics invariants, and IP/license compliance rules for vortra-core. Use when modifying code, physics models, schemas, CLI commands, exporters, tests, or preparing PRs in vortra-core.
---

# vortra-core Development Workflow

## Repository Layout
- `src/vortra_core/physics/` — Strict SI `float64` kernel (`atmosphere`, `geometry`, `aerodynamics`, `stability`, `propulsion`, `battery`, `loads`, `structures`, `solver`).
- `src/vortra_core/schema/` — Pydantic v2 DTOs (`aircraft.py`, `autotrim.py`, `redlines.py`, `results.py`).
- `src/vortra_core/analysis/` — `autotrim`, `advise`, `matrix`, `montecarlo`, `pareto`, `sensitivity`, `cli_commands`.
- `src/vortra_core/calibration/` — Append-only `store.py`, `ingestors.py`, `koh.py`, `cli_commands`.
- `src/vortra_core/bridges/` — Exporters (`export_xlsx`, `export_html`, `export_tex`, `export_param`, `export_vspscript`), `import_gate3`, `migrate_v10`, `cli_commands` (`serve`, `export`, `import-gate3`).
- `src/vortra_core/rag/` — Literature lookup JSON tables (`data/*.json`), presets, and `BibKey` registry.
- `src/vortra_core/web/` — Offline FastAPI workbench (`app.py`, `static/{index.html,app.js,styles.css}`).
- `src/vortra_core/doctor.py` & `cli.py` — Offline preflight diagnostics (`vcore doctor`) and CLI entrypoint (`vcore`).

## Locked Environment (`uv` + Python 3.13)
```bash
uv python install 3.13
uv sync --locked --extra dev --python 3.13
git config core.hooksPath .githooks
```
- Never run unpinned `pip install` or add GPL/LGPL/AGPL dependencies.
- Keep `pyproject.toml` and `uv.lock` synchronized whenever dependencies or version numbers change.
- Ruff checks (`pyproject.toml`): `select = ["E", "F", "I", "UP", "B", "SIM"]`, `ignore = ["E501"]`, `target-version = "py313"`.

## Schema v1.2 & Physics Invariants
- All physics inputs/outputs are strict SI `float64` (display-unit conversion happens only at the UI boundary).
- Preserve Schema v1.2 SSOT contracts: `schema_version` (`"1.1"` / `"1.2"`), lossless `extensions` namespace validation, and `"auto-sized"` provenance tier with taint weight `0.75`.
- Out-of-bounds literature evaluations must emit `EXTRAPOLATION_WARN`; invalid domains/inputs must raise `PhysicsValidationError` or `PhysicsDomainError` instead of silently clamping or producing `NaN`/`Inf`.
- Keep `calibration/store.py` (`gate3_logs.jsonl`) strictly append-only.

## IP Isolation & Compliance Rules
- Public `vortra-core` uses strictly synthetic fixtures (`tests/fixtures/generic_uav.yaml`, `build_generic_sample_spec()`).
- Never commit spreadsheets (`*.xlsx`, `*.xls`), secrets (`*.env`, `.env.*`, `*.pem`, `*.key`, `id_rsa*`), files > 2 MB, private `VORTRA_DATA_DIR` configs, or proprietary project keywords.
- Keep `.githooks/pre-commit` fast and focused on file type, secret, size, and optional `$VORTRA_DATA_DIR/precommit_denylist.txt` checks.
- `tests/test_compliance.py` scans `src/`, `tests/`, `.agents/`, `README.md`, `AGY_IMPLEMENTATION_PLAN.md`, `AGENTS.md`, `launch_workbench.sh`, `pyproject.toml`, and `LICENSE` when `VORTRA_FORBIDDEN_TOKENS_FILE` or `VORTRA_DATA_DIR` is configured, and enforces zero GPL/LGPL/AGPL packages via `pip-licenses`.

## Pre-PR Verification Checklist
Run from repo root:
```bash
uv run --no-sync vcore doctor
uv run --no-sync ruff check src tests
node --check src/vortra_core/web/static/app.js
bash -n launch_workbench.sh
VORTRA_CI=1 uv run --no-sync pytest -q
```
- When changing `launch_workbench.bat`, note that `cmd.exe` syntax tests run on `windows-latest` CI; keep CRLF line endings and UTF-8 without BOM.
- When changing `launch_workbench.sh`, keep LF line endings, UTF-8 without BOM, and mode `100755`.
- Report any skipped platform/private-baseline tests explicitly in PR descriptions.
