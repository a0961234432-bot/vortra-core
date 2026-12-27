---
name: vortra-workbench-verify
description: Safe startup/teardown SOP, DESIGN.md §8.1 DOM ID compatibility contracts, CSP/zero-network rules, headless Chromium CDP E2E tests, and remote browser visual inspection for the :8765 vortra-core offline FastAPI workbench. Use when editing src/vortra_core/web/, export_html.py, or verifying UI behavior.
---

# vortra-core Offline Workbench Verification (`:8765`)

## Startup & Teardown SOP
1. Run offline preflight diagnostics first:
   ```bash
   uv run --no-sync vcore doctor
   ```
2. Launch in **Synthetic Sample Mode** without `--open` on headless/remote VMs:
   ```bash
   ./launch_workbench.sh --no-open --host 127.0.0.1 --port 8765
   ```
   (Or run `uv run --no-sync vcore serve --host 127.0.0.1 --port 8765`.)
3. Health checks:
   - `GET http://127.0.0.1:8765/api/health` must return HTTP `200` with `"status": "ok"` and `"offline": true`.
   - `GET http://127.0.0.1:8765/` must return HTTP `200` HTML (note: `HEAD /` returns `405 Method Not Allowed` because `/` only registers `GET`).
4. **Always stop ephemeral servers** after verification (`kill`/`trap` or terminate the daemon task). `_resolve_serve_port` automatically reuses any active Vortra server on port `8765`, so leaving a stray synthetic-sample server running interferes with subsequent `--data-dir` launches and port checks.

## Offline Security & Zero-Network Rules
- The workbench and `src/vortra_core/bridges/export_html.py` must make **zero external network requests** (no CDNs, remote fonts, analytics, or external image URLs).
- Preserve the strict CSP header in `src/vortra_core/web/app.py` (`default-src 'self'`, `script-src 'self'`, `connect-src 'self'`, `font-src 'self'`, `object-src 'none'`, `base-uri 'self'`).
- Escape all dynamic HTML strings via `escapeHtml(...)` in both `app.js` and `export_html.py` to prevent XSS.
- Keep `app.js` passing `node --check src/vortra_core/web/static/app.js`.

## Retained DOM ID Compatibility Contract (`DESIGN.md` §8.1)
Do not rename or remove these DOM IDs (verified by `tests/test_web_offline.py`):
- **Topbar / status**: `#healthBadge` (must include `OFFLINE`), `#langToggleBtn`, `#statusBanner` (solve completion includes `求解完成` or `Solve complete`), `#exportStatus`.
- **Controls & analysis**: `#configSelect`, `#loadSampleBtn`, `#solveBtn`, `#mcRunBtn`, `#sensBtn`, `#paretoBtn`.
- **Export buttons** (keep `data-export-fmt`): `#exportXlsxBtn`, `#exportHtmlBtn`, `#exportTexBtn`, `#exportParamBtn`, `#exportVspBtn`.
- **KPIs & charts**: `#kpiGrid`, `#vnChart`, `#twWsChart`, `#schrenkChart`, `#mcKpiSelect`, `#mcStatsText` (after MC includes `5000`/`5,000` or `p50`), `#mcChart`, `#tornadoChart`, `#paretoChart`, `#paretoStatusText`.
- **Audit tables**: `#redlinesBody`, `#gate3Body`, `#gate3SubmitBtn` (append-only writes).

## Running the 8 Cross-Platform Headless Chromium CDP Tests
```bash
VORTRA_CI=1 uv run --no-sync pytest -v \
  tests/test_web_offline.py::test_headless_edge_network_blocked_mc_and_exports \
  tests/test_web_offline.py::test_t_web_rt_presets_zero_json_pareto_diff_and_html_parity \
  tests/test_web_offline.py::test_t_unfly_01_web_ui_and_html_export_zero_nan \
  tests/test_web_offline.py::test_headless_edge_v11_topology_controls_presets_svg_and_html_parity \
  tests/test_web_offline.py::test_t_web_01_headless_edge_autotrim_diff_modal_cancel_apply_and_badges \
  tests/test_web_offline.py::test_web_autotrim_modal_locks_and_measured_override \
  tests/test_launcher_and_cli.py::test_headless_edge_config_switcher_and_bilingual_toggle \
  tests/test_thermo_nuclear_fixes.py::test_fix8_html_escaping_in_export_html_and_web_workbench
```
- Discovery order (`_find_headless_browser` in `tests/test_web_offline.py`): `VORTRA_TEST_BROWSER` → Windows/macOS Edge/Chrome paths → `PATH` (`google-chrome`, `google-chrome-stable`, `chromium`, `chromium-browser`, `microsoft-edge`, `microsoft-edge-stable`, `msedge`) → Playwright Chromium cache (`/opt/ms-playwright` or `~/.cache/ms-playwright`).
- Linux launches automatically add `--no-sandbox --disable-dev-shm-usage`, and all platforms keep `--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1` to verify offline isolation.
- When `VORTRA_CI=1`, missing browser fails loudly; locally without `VORTRA_CI=1`, tests skip gracefully.

## Remote Visual Inspection SOP
- Keep `vortra-core` 100% offline — do **not** deploy the workbench publicly just to preview changes, and do **not** tell users to open remote VM `localhost:8765` in their local browser.
- When visual verification is needed in a remote agent environment:
  1. Start `vcore serve --host 127.0.0.1 --port 8765` as a temporary daemon/background process.
  2. Delegate visual inspection (desktop `1280x800`, tablet `960x800`, mobile `390x844`, bilingual `zh-TW` / `en`, console errors, zero horizontal overflow) to the built-in browser subagent.
  3. Capture screenshots / report concrete DOM and visual findings, then terminate the server process cleanly.
