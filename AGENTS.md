# AGENTS.md — vortra-core

`vortra-core` is an offline, zero-network, MIT-licensed multi-fidelity conceptual design and structural/aerodynamic audit engine for small fixed-wing electric UAVs (`import vortra_core`, CLI `vcore`).

## Environment Setup
- **Python**: `>=3.13` (managed via `uv` and locked in `uv.lock`).
- **Bootstrap**:
  ```bash
  uv python install 3.13
  uv sync --locked --extra dev --python 3.13
  git config core.hooksPath .githooks
  ```
- Cloud/remote conversation VMs run `.agents/environment.json` automatically on boot.
- **Node.js 22** is used for `node --check src/vortra_core/web/static/app.js`.

## Mandatory Verification Gate
Run before committing or opening a PR:
```bash
uv run --no-sync vcore doctor
uv run --no-sync ruff check src tests
node --check src/vortra_core/web/static/app.js
bash -n launch_workbench.sh
VORTRA_CI=1 uv run --no-sync pytest -q
```
- `VORTRA_CI=1` causes the 8 cross-platform headless Chromium/Edge CDP tests to fail loudly instead of skipping if no browser is found. Set `VORTRA_TEST_BROWSER` to override browser discovery.
- Windows `cmd.exe` batch checks (`launch_workbench.bat`) run on `windows-latest` CI.

## Non-Negotiable Engineering Invariants
1. **Strict Dual-Repo IP Isolation**: This public repo contains only synthetic textbook UAV fixtures (`tests/fixtures/generic_uav.yaml`, `build_generic_sample_spec()`). Never commit `.xlsx`, `.xls`, `.env`, keys, private configs, or proprietary project terms. `.githooks/pre-commit` enforces forbidden file types, the 2 MB staged file limit, and optional `$VORTRA_DATA_DIR/precommit_denylist.txt` checks.
2. **Permissive License Compliance**: MIT / BSD / Apache-2.0 / PSF dependencies only (enforced by `pip-licenses` in `tests/test_compliance.py`).
3. **Zero-Network / Offline Workbench**: No external CDNs, remote fonts, or outbound fetches in `src/vortra_core/web/static/` or `src/vortra_core/bridges/export_html.py`. Preserve all `DESIGN.md` §8.1 DOM IDs and status text contracts.
4. **SI `float64` & Schema v1.2 SSOT**: Use strict SI units across the physics kernel, raise explicit `PhysicsValidationError` / `PhysicsDomainError` on invalid inputs, emit `EXTRAPOLATION_WARN` outside validity bounds, preserve lossless `extensions`, and maintain `"auto-sized"` provenance taint tracking (`0.75`).
5. **Line Endings & Encoding**: Keep `launch_workbench.sh` UTF-8 (no BOM) with LF endings and mode `100755`; keep `launch_workbench.bat` UTF-8 (no BOM) with CRLF endings.

## Repo Skills
- `.agents/skills/vortra-dev/SKILL.md` — Core development workflow, architecture layout, Schema v1.2/physics invariants, compliance checks, and PR checklist.
- `.agents/skills/vortra-workbench-verify/SKILL.md` — `:8765` offline FastAPI workbench startup/teardown SOP, DOM ID contracts, CSP/zero-CDN rules, headless CDP tests, and remote browser inspection.
