"""Standalone single-file offline interactive HTML report exporter (zero external assets)."""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any, Literal

import numpy as np

from vortra_core.analysis.matrix import (
    ComparisonMatrix,
    ConstraintDiagramResult,
    compare_configs,
    compute_tw_ws_constraints,
)
from vortra_core.analysis.montecarlo import MonteCarloSummary, run_monte_carlo
from vortra_core.analysis.pareto import ParetoResult, run_pareto_nsga2
from vortra_core.analysis.sensitivity import TornadoResult, run_tornado_sensitivity
from vortra_core.exceptions import PhysicsValidationError
from vortra_core.physics.solver import solve_single
from vortra_core.schema.aircraft import AircraftSpec, FidelityLevel
from vortra_core.schema.results import SolveBundle


def _build_hist(values: np.ndarray, bins: int = 24) -> dict[str, Any]:
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return {"edges": [0.0, 1.0], "counts": [0]}
    counts, edges = np.histogram(finite, bins=bins)
    return {
        "edges": [float(x) for x in edges],
        "counts": [int(c) for c in counts],
    }


def _sanitize_json(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_json(v) for v in obj]
    return obj


def export_html(
    spec: AircraftSpec,
    out_path: str | Path | None = None,
    *,
    bundle: SolveBundle | None = None,
    matrix: ComparisonMatrix | None = None,
    constraint_diagram: ConstraintDiagramResult | None = None,
    mc_summary: MonteCarloSummary | None = None,
    mc_samples: dict[str, np.ndarray] | None = None,
    tornado: TornadoResult | None = None,
    pareto: ParetoResult | None = None,
    mode: FidelityLevel | None = None,
    caliber: Literal["limit", "bom"] = "limit",
    lang: Literal["zh-TW", "en"] = "zh-TW",
) -> str:
    """Generate a 100% offline, zero-CDN, single-file interactive HTML engineering report."""
    if lang not in ("zh-TW", "en"):
        raise PhysicsValidationError(f"Unsupported HTML report lang '{lang}'; expected 'zh-TW' or 'en'")
    solved = bundle or solve_single(spec, mode=mode, caliber=caliber)
    mat_mode: FidelityLevel | None = mode or "L1"
    mat = matrix or compare_configs([spec], mode=mat_mode, caliber=caliber)

    anal_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"
    tw_ws = constraint_diagram or compute_tw_ws_constraints(spec, mode=anal_mode, caliber=caliber)
    tor = tornado or run_tornado_sensitivity(spec, mode=anal_mode, caliber=caliber)
    par = pareto or run_pareto_nsga2(
        spec, pop_size=24, n_generations=12, seed=42, mode=anal_mode, caliber=caliber
    )

    if mc_summary is not None and mc_samples is not None:
        mc_sum = mc_summary
        samples_dict = mc_samples
    else:
        mc_res, samples_dict = run_monte_carlo(
            spec,
            n_samples=1000,
            seed=42,
            mode=anal_mode,
            caliber=caliber,
            return_samples=True,
        )  # type: ignore[misc]
        mc_sum = mc_summary or mc_res

    hist_kpis = ("t_real_min", "v_stall_ms", "sf_spar", "sf_skin_90", "l_over_d", "oew_kg")
    mc_histograms = {
        k: _build_hist(np.asarray(samples_dict[k], dtype=np.float64))
        for k in hist_kpis
        if k in samples_dict
    }

    planform_meta = {
        "span_m": float(spec.wing.span_m),
        "taper_ratio": float(spec.wing.taper_ratio),
        "sweep_qc_deg": float(spec.wing.sweep_qc_deg),
        "fuse_len_m": float(spec.fuselage.length_m),
        "fuse_w_m": float(spec.fuselage.width_m),
        "x_w_root_qc_m": float(spec.fuselage.x_w_root_qc_m) if spec.fuselage.x_w_root_qc_m is not None else float(spec.fuselage.length_m * 0.32),
        "arm_h_m": float(spec.tail.arm_h_m),
        "ar_h": float(spec.tail.ar_h),
        "x_spar_m": float(spec.wing.x_spar_m),
    }

    payload = _sanitize_json(
        {
            "spec_name": spec.name,
            "description": spec.description,
            "caliber": solved.caliber,
            "initial_lang": lang,
            "planform": planform_meta,
            "bundle": solved.model_dump(mode="json"),
            "matrix": mat.model_dump(mode="json"),
            "constraints": tw_ws.model_dump(mode="json"),
            "tornado": tor.model_dump(mode="json"),
            "pareto": par.model_dump(mode="json"),
            "mc_summary": mc_sum.model_dump(mode="json"),
            "mc_histograms": mc_histograms,
        }
    )
    json_blob = (
        json.dumps(payload, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    esc_name = html.escape(spec.name)
    esc_desc = html.escape(spec.description or "Offline Multi-Fidelity UAV Physics Audit")
    html_lang = "en" if lang == "en" else "zh-Hant"
    page_title = (
        f"vortra-core Offline Report — {esc_name}"
        if lang == "en"
        else f"vortra-core 離線稽核報告 — {esc_name}"
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="{html_lang}" data-theme="dark" data-density="compact">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:;" />
<title>{page_title}</title>
<link rel="icon" href="data:," />
<style>
  :root,
  [data-theme="dark"] {{
    --bg-canvas: #101319;
    --bg-surface: #151A23;
    --bg-elevated: #1E2533;
    --text-primary: #E8ECF4;
    --text-secondary: #A0AAB8;
    --text-muted: #8895A8;
    --border-subtle: rgba(148, 163, 184, 0.16);
    --border-strong: rgba(148, 163, 184, 0.34);
    --accent-primary: #2563EB;
    --accent-contrast: #FFFFFF;
    --status-ok: #22C55E;
    --status-warn: #F59E0B;
    --status-danger: #EF4444;
    --status-info: #38BDF8;
  }}
  [data-theme="light"] {{
    --bg-canvas: #F4F6F9;
    --bg-surface: #FFFFFF;
    --bg-elevated: #EEF2F7;
    --text-primary: #0F172A;
    --text-secondary: #334155;
    --text-muted: #526071;
    --border-subtle: rgba(15, 23, 42, 0.12);
    --border-strong: rgba(15, 23, 42, 0.28);
    --accent-primary: #2563EB;
    --accent-contrast: #FFFFFF;
    --status-ok: #15803D;
    --status-warn: #B45309;
    --status-danger: #B91C1C;
    --status-info: #0369A1;
  }}
  @media print {{
    :root,
    [data-theme="dark"],
    [data-theme="light"] {{
      --bg-canvas: #FFFFFF;
      --bg-surface: #FFFFFF;
      --bg-elevated: #F8FAFC;
      --text-primary: #0F172A;
      --text-secondary: #334155;
      --text-muted: #526071;
      --border-subtle: #CBD5E1;
      --border-strong: #64748B;
      --accent-primary: #1D4ED8;
      --accent-contrast: #FFFFFF;
      --status-ok: #15803D;
      --status-warn: #B45309;
      --status-danger: #B91C1C;
      --status-info: #0369A1;
    }}
    body {{ padding: 0; }}
    .hdr-actions button, #chartTooltip {{ display: none !important; }}
    .planform-svg {{ min-width: 0 !important; max-width: 100% !important; }}
  }}
  *, *::before, *::after {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 18px;
    background: var(--bg-canvas);
    color: var(--text-primary);
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif;
    font-size: 13px;
    font-weight: 400;
    line-height: 1.6;
  }}
  .mono {{ font-family: "JetBrains Mono", "Cascadia Code", Consolas, "SFMono-Regular", Menlo, monospace; }}
  .num {{ font-variant-numeric: tabular-nums; }}
  h1, h2, h3 {{ margin: 0 0 8px 0; font-weight: 700; line-height: 1.25; }}
  .header {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    padding: 14px 18px;
    background: var(--bg-surface);
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
    margin-bottom: 14px;
  }}
  .header h1 {{ font-size: 16px; margin-bottom: 2px; }}
  .hdr-actions {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .ctrl-btn {{
    background: var(--bg-elevated);
    color: var(--text-primary);
    border: 1px solid var(--border-subtle);
    border-radius: 4px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
  }}
  .ctrl-btn:hover {{ border-color: var(--border-strong); }}
  .badge {{
    display: inline-flex;
    align-items: center;
    padding: 2px 8px;
    border-radius: 4px;
    font-size: 11px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    font-family: "JetBrains Mono", "Cascadia Code", Consolas, monospace;
    border: 1px solid var(--border-subtle);
  }}
  .pass {{ color: var(--status-ok); border-color: var(--status-ok); background: color-mix(in srgb, var(--status-ok) 12%, transparent); }}
  .warn {{ color: var(--status-warn); border-color: var(--status-warn); background: color-mix(in srgb, var(--status-warn) 12%, transparent); }}
  .fail {{ color: var(--status-danger); border-color: var(--status-danger); background: color-mix(in srgb, var(--status-danger) 12%, transparent); }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 10px;
    margin-bottom: 14px;
  }}
  .card {{
    background: var(--bg-surface);
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
    padding: 10px 12px;
    min-width: 0;
  }}
  .card .label {{ font-size: 11px; color: var(--text-secondary); }}
  .card .val {{
    font-size: 18px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    font-family: "JetBrains Mono", "Cascadia Code", Consolas, monospace;
    color: var(--text-primary);
  }}
  .planform-stage {{
    background: var(--bg-canvas);
    border: 1px solid var(--border-subtle);
    border-radius: 4px;
    padding: 8px;
    margin-bottom: 14px;
  }}
  .planform-svg {{ display: block; width: 100%; height: 210px; min-width: 0; }}
  .chart-grid {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 14px;
    margin-bottom: 14px;
  }}
  .chart-panel {{
    background: var(--bg-surface);
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
    padding: 12px 14px;
    min-width: 0;
  }}
  .chart-header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
    padding-bottom: 6px;
    border-bottom: 1px solid var(--border-subtle);
  }}
  .chart-header h3 {{ margin: 0; font-size: 13px; }}
  .canvas-wrap {{
    position: relative;
    width: 100%;
    height: 250px;
    background: var(--bg-canvas);
    border: 1px solid var(--border-subtle);
    border-radius: 4px;
    overflow: hidden;
  }}
  canvas {{ display: block; width: 100%; height: 100%; }}
  select {{
    background: var(--bg-canvas);
    color: var(--text-primary);
    border: 1px solid var(--border-subtle);
    border-radius: 4px;
    padding: 3px 7px;
    font-size: 12px;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
    font-variant-numeric: tabular-nums;
  }}
  th, td {{
    padding: 7px 8px;
    border-bottom: 1px solid var(--border-subtle);
    text-align: left;
  }}
  th {{ color: var(--text-secondary); font-weight: 700; border-bottom-color: var(--border-strong); }}
  tbody tr:last-child td {{ border-bottom: none; }}
  .muted {{ color: var(--text-muted); font-size: 12px; }}
  #chartTooltip {{
    position: fixed;
    pointer-events: none;
    background: var(--bg-elevated);
    color: var(--text-primary);
    border: 1px solid var(--border-strong);
    border-radius: 4px;
    padding: 6px 9px;
    font-size: 11px;
    line-height: 1.45;
    display: none;
    z-index: 90;
    font-variant-numeric: tabular-nums;
  }}
  @media (max-width: 960px) {{
    .chart-grid {{ grid-template-columns: minmax(0, 1fr); }}
  }}
</style>
</head>
<body>
<div class="header">
  <div>
    <h1><span data-i18n="reportPrefix">vortra-core 離線稽核報告：</span><span class="mono">{esc_name}</span></h1>
    <div class="muted">{esc_desc} | <span data-i18n="offlineSub">單檔離線互動報告</span></div>
  </div>
  <div class="hdr-actions">
    <button id="themeToggleBtn" class="ctrl-btn" type="button">Dark / Light</button>
    <button id="langToggleBtn" class="ctrl-btn" type="button">繁中 / EN</button>
    <div id="overallBadge"></div>
  </div>
</div>

<div class="kpi-grid" id="kpiCards"></div>

<div class="card" style="margin-bottom: 14px;">
  <div class="chart-header">
    <h3 data-i18n="hdrPlanform">2D 參數化平面幾何與靜穩定標記</h3>
    <span id="smSummary" class="muted mono"></span>
  </div>
  <div class="planform-stage">
    <svg id="planformSvg" class="planform-svg" viewBox="0 0 640 220" role="group" aria-label="2D Aircraft Planform"></svg>
  </div>
</div>

<div class="chart-grid">
  <div class="chart-panel">
    <div class="chart-header"><h3 data-i18n="chartVn">1. ASTM F3116-24 V-n 陣風與機動包線</h3></div>
    <div class="canvas-wrap"><canvas id="vnChart"></canvas></div>
  </div>
  <div class="chart-panel">
    <div class="chart-header"><h3 data-i18n="chartTwWs">2. 推重比–翼負荷約束圖 T/W–W/S</h3></div>
    <div class="canvas-wrap"><canvas id="twWsChart"></canvas></div>
  </div>
  <div class="chart-panel">
    <div class="chart-header"><h3 data-i18n="chartSchrenk">3. Schrenk 10 站位剪力與彎矩</h3></div>
    <div class="canvas-wrap"><canvas id="schrenkChart"></canvas></div>
  </div>
  <div class="chart-panel">
    <div class="chart-header"><h3 data-i18n="chartTornado">4. 龍捲風敏感度分析 Tornado</h3></div>
    <div class="canvas-wrap"><canvas id="tornadoChart"></canvas></div>
  </div>
  <div class="chart-panel">
    <div class="chart-header">
      <h3 data-i18n="chartPareto">5. NSGA-II 柏拉圖前沿 Pareto Frontier</h3>
      <span id="paretoStatus" class="muted mono"></span>
    </div>
    <div class="canvas-wrap"><canvas id="paretoChart"></canvas></div>
  </div>
  <div class="chart-panel">
    <div class="chart-header">
      <h3 data-i18n="chartMc">6. 蒙地卡羅分佈與 P5/P50/P95</h3>
      <select id="mcKpiSelect"></select>
    </div>
    <div class="canvas-wrap"><canvas id="mcChart"></canvas></div>
  </div>
</div>

<div class="card" style="margin-bottom: 14px;">
  <h3 data-i18n="hdrRedlines">硬紅線與診斷檢查</h3>
  <div style="overflow-x:auto;">
    <table id="redlineTable">
      <thead><tr><th data-i18n="thTier">層級</th><th data-i18n="thSymbol">Symbol</th><th data-i18n="thName">項目名稱</th><th data-i18n="thValue">數值</th><th data-i18n="thThreshold">門檻</th><th data-i18n="thMargin">餘裕</th><th data-i18n="thStatus">狀態</th></tr></thead>
      <tbody></tbody>
    </table>
  </div>
</div>

<div class="card">
  <h3 data-i18n="hdrMatrix">多構型比較矩陣</h3>
  <div style="overflow-x:auto;">
    <table id="matrixTable">
      <thead><tr><th data-i18n="mxConfig">構型</th><th>OEW (kg)</th><th>W_act (kg)</th><th>AR</th><th>V_s (m/s)</th><th>L/D</th><th>SM_C1 (%)</th><th>t_real (min)</th><th>SF_spar</th><th>Taint (%)</th><th data-i18n="mxRedlines">紅線</th></tr></thead>
      <tbody></tbody>
    </table>
  </div>
</div>

<div id="chartTooltip" role="status"></div>

<script>
const VORTRA_DATA = {json_blob};

(function() {{
  function escapeHtml(val) {{
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }}
  function cssVar(name) {{
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
  }}
  const I18N = {{
    "zh-TW": {{
      reportPrefix: "vortra-core 離線稽核報告：",
      offlineSub: "單檔離線互動報告",
      hdrPlanform: "2D 參數化平面幾何與靜穩定標記",
      chartVn: "1. ASTM F3116-24 V-n 陣風與機動包線",
      chartTwWs: "2. 推重比–翼負荷約束圖 T/W–W/S",
      chartSchrenk: "3. Schrenk 10 站位剪力與彎矩",
      chartTornado: "4. 龍捲風敏感度分析 Tornado",
      chartPareto: "5. NSGA-II 柏拉圖前沿 Pareto Frontier",
      chartMc: "6. 蒙地卡羅分佈與 P5/P50/P95",
      hdrRedlines: "硬紅線與診斷檢查",
      thTier: "層級", thSymbol: "Symbol", thName: "項目名稱", thValue: "數值", thThreshold: "門檻", thMargin: "餘裕", thStatus: "狀態",
      hdrMatrix: "多構型比較矩陣", mxConfig: "構型", mxRedlines: "紅線",
      passBadge: "硬紅線全數通過 PASS", failBadge: "存在開放警告/未通過 WARN/FAIL", caliberLbl: "口徑",
      kOew: "空重 OEW", kWact: "起飛總重 W_act", kVs: "失速速度 V_s", kLd: "升阻比 L/D",
      kSm: "靜穩定裕度 SM_C1", kTreal: "實飛航時 t_real", kSfSpar: "大樑安全係數 SF_spar",
      kSfSkin90: "90% 濕度蒙皮 SF_skin,90", kTaint: "假設汙染率 Taint %", kMcPass: "蒙地卡羅通過率 MC Pass"
    }},
    "en": {{
      reportPrefix: "vortra-core Offline Report: ",
      offlineSub: "Offline Self-Contained HTML",
      hdrPlanform: "2D Parametric Planform & Stability Markers",
      chartVn: "1. ASTM F3116-24 V-n Gust & Maneuver Envelope",
      chartTwWs: "2. T/W – W/S Constraint Diagram",
      chartSchrenk: "3. Schrenk 10-Station Shear & Bending Moment",
      chartTornado: "4. Tornado Sensitivity (Swing on Target KPI)",
      chartPareto: "5. NSGA-II Pareto Frontier",
      chartMc: "6. Monte Carlo Histogram & P5/P50/P95",
      hdrRedlines: "Hard Redlines & Diagnostic Checks",
      thTier: "Tier", thSymbol: "Symbol", thName: "Name", thValue: "Value", thThreshold: "Threshold", thMargin: "Margin", thStatus: "Status",
      hdrMatrix: "Multi-Configuration Comparison Matrix", mxConfig: "Config", mxRedlines: "Redlines",
      passBadge: "HARD REDLINES PASS", failBadge: "OPEN WARNS / FAILS", caliberLbl: "Caliber",
      kOew: "OEW", kWact: "W_act", kVs: "V_stall", kLd: "L/D",
      kSm: "SM_C1", kTreal: "t_real", kSfSpar: "SF_spar",
      kSfSkin90: "SF_skin,90", kTaint: "Taint %", kMcPass: "MC Pass"
    }}
  }};

  let currentLang = VORTRA_DATA.initial_lang === "en" ? "en" : "zh-TW";
  const b = VORTRA_DATA.bundle;
  const passed = b.redlines.hard_passed;
  const hasWarn = (b.redlines.open_warns || []).length > 0;
  const chartDraws = {{}};

  function renderLangTexts() {{
    const d = I18N[currentLang] || I18N["zh-TW"];
    document.documentElement.lang = currentLang === "en" ? "en" : "zh-Hant";
    document.querySelectorAll("[data-i18n]").forEach(el => {{
      const k = el.getAttribute("data-i18n");
      if (d[k] !== undefined) el.textContent = d[k];
    }});
    document.getElementById("overallBadge").innerHTML = `<span class="badge ${{passed ? (hasWarn ? "warn" : "pass") : "fail"}}">${{escapeHtml(passed ? d.passBadge : d.failBadge)}} | ${{escapeHtml(d.caliberLbl)}}: ${{escapeHtml(b.caliber)}}</span>`;
    const kpis = [
      [d.kOew, b.mass.oew_kg.toFixed(3) + " kg"],
      [d.kWact, b.mass.w_act_kg.toFixed(3) + " kg"],
      [d.kVs, b.aerodynamics.v_stall_ms.toFixed(2) + " m/s"],
      [d.kLd, b.aerodynamics.l_over_d.toFixed(2)],
      [d.kSm, (b.stability.sm_c1 * 100).toFixed(2) + " %"],
      [d.kTreal, b.propulsion.t_real_min.toFixed(1) + " min"],
      [d.kSfSpar, b.structures.sf_spar.toFixed(2)],
      [d.kSfSkin90, b.structures.sf_skin_90.toFixed(2)],
      [d.kTaint, b.taint_pct != null ? b.taint_pct.toFixed(1) + " %" : "N/A"],
      [d.kMcPass, (VORTRA_DATA.mc_summary.redline_pass_rate * 100).toFixed(1) + " %"]
    ];
    document.getElementById("kpiCards").innerHTML = kpis.map(([lbl, val]) => `<div class="card"><div class="label">${{escapeHtml(lbl)}}</div><div class="val">${{escapeHtml(val)}}</div></div>`).join("");
  }}

  function renderPlanform() {{
    const pf = VORTRA_DATA.planform;
    const g = b.geometry;
    const svg = document.getElementById("planformSvg");
    const cAccent = cssVar("--accent-primary");
    const cInfo = cssVar("--status-info");
    const cOk = cssVar("--status-ok");
    const cWarn = cssVar("--status-warn");
    const cText = cssVar("--text-primary");
    const cMuted = cssVar("--text-muted");
    const cElev = cssVar("--bg-elevated");
    const cBorder = cssVar("--border-strong");

    const sweepRad = pf.sweep_qc_deg * Math.PI / 180;
    const bHRaw = Math.sqrt(Math.max(0.01, g.s_h_m2 * pf.ar_h));
    const cHRaw = g.s_h_m2 / Math.max(0.1, bHRaw);
    const maxExtentX = Math.max(pf.fuse_len_m, pf.x_w_root_qc_m + pf.arm_h_m + cHRaw * 0.75);
    const scale = Math.min(440 / Math.max(0.8, maxExtentX), 84 / Math.max(0.5, pf.span_m * 0.5));
    const cx0 = (640 - maxExtentX * scale) * 0.5;
    const cy = 112;
    const fLen = pf.fuse_len_m * scale;
    const fWid = Math.max(13, pf.fuse_w_m * scale * 1.15);
    const xRootQc = cx0 + pf.x_w_root_qc_m * scale;
    const xLeRoot = xRootQc - 0.25 * g.c_r_m * scale;
    const xTeRoot = xRootQc + 0.75 * g.c_r_m * scale;
    const halfB = pf.span_m * 0.5 * scale;
    const xTipQc = xRootQc + halfB * Math.tan(sweepRad);
    const xLeTip = xTipQc - 0.25 * g.c_t_m * scale;
    const xTeTip = xTipQc + 0.75 * g.c_t_m * scale;
    const xTailQc = xRootQc + pf.arm_h_m * scale;
    const bH = bHRaw * scale;
    const cH = cHRaw * scale;
    const xSpar = cx0 + pf.x_spar_m * scale;
    const xCg = Math.max(cx0 + 12, Math.min(cx0 + fLen - 12, cx0 + (b.mass.cg_c1_mm / 1000) * scale));
    const xNp = Math.max(cx0 + 12, Math.min(cx0 + fLen - 12, xCg + b.stability.sm_c1 * g.mac_m * scale));

    const wingPath = `M ${{xLeRoot}} ${{cy - fWid * 0.35}} L ${{xLeTip}} ${{cy - halfB}} L ${{xTeTip}} ${{cy - halfB}} L ${{xTeRoot}} ${{cy - fWid * 0.35}} L ${{xTeRoot}} ${{cy + fWid * 0.35}} L ${{xTeTip}} ${{cy + halfB}} L ${{xLeTip}} ${{cy + halfB}} L ${{xLeRoot}} ${{cy + fWid * 0.35}} Z`;
    const fusePath = `M ${{cx0}} ${{cy - fWid * 0.35}} Q ${{cx0 - 14}} ${{cy}} ${{cx0}} ${{cy + fWid * 0.35}} L ${{cx0 + fLen * 0.55}} ${{cy + fWid * 0.5}} L ${{cx0 + fLen}} ${{cy + fWid * 0.16}} L ${{cx0 + fLen}} ${{cy - fWid * 0.16}} L ${{cx0 + fLen * 0.55}} ${{cy - fWid * 0.5}} Z`;
    const hTailPath = `M ${{xTailQc - cH * 0.3}} ${{cy - fWid * 0.16}} L ${{xTailQc - cH * 0.15}} ${{cy - bH * 0.5}} L ${{xTailQc + cH * 0.55}} ${{cy - bH * 0.5}} L ${{xTailQc + cH * 0.65}} ${{cy + bH * 0.5}} L ${{xTailQc - cH * 0.15}} ${{cy + bH * 0.5}} L ${{xTailQc - cH * 0.3}} ${{cy + fWid * 0.16}} Z`;

    svg.innerHTML = `
      <line x1="20" y1="${{cy}}" x2="620" y2="${{cy}}" stroke="${{cBorder}}" stroke-dasharray="4 4" stroke-width="1" />
      <path d="${{wingPath}}" fill="${{cAccent}}" fill-opacity="0.20" stroke="${{cAccent}}" stroke-width="1.4" />
      <line x1="${{xSpar}}" y1="${{cy - halfB * 0.94}}" x2="${{xSpar}}" y2="${{cy + halfB * 0.94}}" stroke="${{cInfo}}" stroke-width="2.2" />
      <path d="${{hTailPath}}" fill="${{cInfo}}" fill-opacity="0.18" stroke="${{cInfo}}" stroke-width="1.3" />
      <path d="${{fusePath}}" fill="${{cElev}}" stroke="${{cBorder}}" stroke-width="1.3" />
      <rect x="${{xTailQc - 4}}" y="${{cy - 3.5}}" width="${{Math.max(16, cH * 0.7)}}" height="7" rx="2" fill="${{cAccent}}" />
      <circle cx="${{xCg}}" cy="${{cy}}" r="5" fill="${{cOk}}" stroke="${{cText}}" stroke-width="1.2" />
      <text x="${{xCg - 10}}" y="${{cy - 14}}" text-anchor="end" fill="${{cOk}}" font-size="10" font-weight="700" font-family="JetBrains Mono, Consolas, monospace">CG</text>
      <polygon points="${{xNp}},${{cy - 5}} ${{xNp + 4.5}},${{cy + 4}} ${{xNp - 4.5}},${{cy + 4}}" fill="${{cWarn}}" stroke="${{cText}}" stroke-width="1" />
      <text x="${{xNp + 10}}" y="${{cy + 20}}" text-anchor="start" fill="${{cWarn}}" font-size="10" font-weight="700" font-family="JetBrains Mono, Consolas, monospace">NP</text>
      <text x="16" y="18" fill="${{cMuted}}" font-size="10" font-family="JetBrains Mono, Consolas, monospace">S=${{g.s_w_m2.toFixed(3)}} m² · MAC=${{g.mac_m.toFixed(3)}} m</text>
    `;
    document.getElementById("smSummary").textContent = `CG=${{b.mass.cg_c1_mm.toFixed(1)}} mm · SM_C1=${{(b.stability.sm_c1 * 100).toFixed(1)}}%`;
  }}

  function prepareCanvas(id) {{
    const canvas = document.getElementById(id);
    const rect = canvas.parentElement.getBoundingClientRect();
    const w = Math.max(240, Math.floor(rect.width || 480));
    const h = Math.max(180, Math.floor(rect.height || 250));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (canvas.width !== w * dpr || canvas.height !== h * dpr) {{
      canvas.width = w * dpr;
      canvas.height = h * dpr;
    }}
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return {{ ctx, w, h }};
  }}

  function drawAxes(ctx, w, h, pad, xLabel, yLabel, xMin, xMax, yMin, yMax) {{
    const plotW = Math.max(10, w - pad.l - pad.r);
    const plotH = Math.max(10, h - pad.t - pad.b);
    ctx.font = '10px "JetBrains Mono", Consolas, monospace';
    ctx.strokeStyle = cssVar("--border-subtle");
    ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {{
      const f = i / 4;
      const gx = pad.l + plotW * f;
      const gy = pad.t + plotH * (1 - f);
      ctx.beginPath(); ctx.moveTo(gx, pad.t); ctx.lineTo(gx, h - pad.b); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(pad.l, gy); ctx.lineTo(w - pad.r, gy); ctx.stroke();
      ctx.fillStyle = cssVar("--text-muted");
      ctx.textAlign = "center"; ctx.fillText((xMin + (xMax - xMin) * f).toFixed(1), gx, h - pad.b + 13);
      ctx.textAlign = "right"; ctx.fillText((yMin + (yMax - yMin) * f).toFixed(1), pad.l - 5, gy + 3);
    }}
    ctx.strokeStyle = cssVar("--border-strong");
    ctx.strokeRect(pad.l, pad.t, plotW, plotH);
    ctx.fillStyle = cssVar("--text-muted");
    ctx.textAlign = "center"; ctx.fillText(xLabel, pad.l + plotW / 2, h - 4);
    ctx.save(); ctx.translate(12, pad.t + plotH / 2); ctx.rotate(-Math.PI / 2); ctx.fillText(yLabel, 0, 0); ctx.restore();
    return {{
      mapX: (v) => pad.l + ((v - xMin) / Math.max(xMax - xMin, 1e-9)) * plotW,
      mapY: (v) => pad.t + (1 - (v - yMin) / Math.max(yMax - yMin, 1e-9)) * plotH,
      invX: (px) => xMin + ((px - pad.l) / Math.max(1, plotW)) * (xMax - xMin),
      plotW, plotH
    }};
  }}

  function bindHover(id) {{
    const canvas = document.getElementById(id);
    const tt = document.getElementById("chartTooltip");
    canvas.addEventListener("mousemove", (ev) => {{
      const rect = canvas.getBoundingClientRect();
      const tip = chartDraws[id] ? chartDraws[id](ev.clientX - rect.left, ev.clientY - rect.top) : null;
      if (tip) {{
        tt.innerHTML = tip;
        tt.style.display = "block";
        tt.style.left = Math.min(window.innerWidth - 260, ev.clientX + 12) + "px";
        tt.style.top = Math.min(window.innerHeight - 90, ev.clientY + 12) + "px";
      }} else {{
        tt.style.display = "none";
      }}
    }});
    canvas.addEventListener("mouseleave", () => {{
      tt.style.display = "none";
      if (chartDraws[id]) chartDraws[id](null, null);
    }});
  }}

  // 1. V-n Chart
  chartDraws.vnChart = (mx, my) => {{
    const {{ ctx, w, h }} = prepareCanvas("vnChart");
    const pts = b.loads.vn_points || [];
    if (!pts.length) return null;
    const pad = {{ l: 44, r: 16, t: 18, b: 30 }};
    const xs = pts.map(p => p.v_eas_ms);
    const ys = pts.flatMap(p => [p.n_ult_pos, p.n_ult_neg, p.n_limit_pos, p.n_limit_neg]);
    const ax = drawAxes(ctx, w, h, pad, "V_EAS (m/s)", "n (G)", 0, Math.max(...xs) * 1.08, Math.min(...ys) * 1.15, Math.max(...ys) * 1.15);
    const drawLine = (key, color, dash) => {{
      ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.setLineDash(dash); ctx.beginPath();
      pts.forEach((p, idx) => {{
        const px = ax.mapX(p.v_eas_ms), py = ax.mapY(p[key]);
        if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }});
      ctx.stroke(); ctx.setLineDash([]);
    }};
    drawLine("n_limit_pos", cssVar("--status-info"), []);
    drawLine("n_limit_neg", cssVar("--status-info"), []);
    drawLine("n_ult_pos", cssVar("--status-warn"), [5, 4]);
    drawLine("n_ult_neg", cssVar("--status-warn"), [5, 4]);
    if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {{
      const vH = ax.invX(mx);
      let best = pts[0], bd = Infinity;
      pts.forEach(p => {{ const d = Math.abs(p.v_eas_ms - vH); if (d < bd) {{ bd = d; best = p; }} }});
      ctx.strokeStyle = cssVar("--text-primary"); ctx.globalAlpha = 0.3;
      ctx.beginPath(); ctx.moveTo(ax.mapX(best.v_eas_ms), pad.t); ctx.lineTo(ax.mapX(best.v_eas_ms), h - pad.b); ctx.stroke(); ctx.globalAlpha = 1;
      return `<strong>${{escapeHtml(best.label)}} · V=${{best.v_eas_ms.toFixed(1)}} m/s</strong><br/>Limit: +${{best.n_limit_pos.toFixed(2)}} / ${{best.n_limit_neg.toFixed(2)}} G`;
    }}
    return null;
  }};

  // 2. T/W-W/S Chart
  chartDraws.twWsChart = (mx, my) => {{
    const {{ ctx, w, h }} = prepareCanvas("twWsChart");
    const cd = VORTRA_DATA.constraints;
    const xs = cd.ws_grid_pa || [];
    if (!xs.length) return null;
    const pad = {{ l: 44, r: 16, t: 18, b: 30 }};
    const allY = [...cd.curves.cruise, ...cd.curves.climb, ...cd.curves.turn, ...cd.curves.takeoff_roll, cd.operating_point[1]];
    const yMax = Math.min(1.5, Math.max(...allY) * 1.15);
    const ax = drawAxes(ctx, w, h, pad, "W/S (Pa)", "T/W", Math.min(...xs), Math.max(...xs), 0, yMax);
    const palette = {{ cruise: cssVar("--status-info"), climb: cssVar("--status-ok"), turn: cssVar("--status-warn"), takeoff_roll: cssVar("--accent-primary") }};
    for (const [name, arr] of Object.entries(cd.curves)) {{
      ctx.strokeStyle = palette[name] || cssVar("--text-primary"); ctx.lineWidth = 2; ctx.beginPath();
      xs.forEach((xv, i) => {{
        const px = ax.mapX(xv), py = ax.mapY(Math.min(yMax, arr[i]));
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }});
      ctx.stroke();
    }}
    if (cd.ws_stall_pa >= Math.min(...xs) && cd.ws_stall_pa <= Math.max(...xs)) {{
      const sx = ax.mapX(cd.ws_stall_pa);
      ctx.strokeStyle = cssVar("--status-danger"); ctx.setLineDash([4, 4]);
      ctx.beginPath(); ctx.moveTo(sx, pad.t); ctx.lineTo(sx, h - pad.b); ctx.stroke(); ctx.setLineDash([]);
    }}
    const [opWs, opTw] = cd.operating_point;
    ctx.fillStyle = cssVar("--status-ok");
    ctx.beginPath(); ctx.arc(ax.mapX(opWs), ax.mapY(Math.min(yMax, opTw)), 5, 0, Math.PI * 2); ctx.fill();
    if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {{
      const wsH = ax.invX(mx);
      let idx = 0, bd = Infinity;
      xs.forEach((xv, i) => {{ const d = Math.abs(xv - wsH); if (d < bd) {{ bd = d; idx = i; }} }});
      return `<strong>W/S = ${{xs[idx].toFixed(1)}} Pa</strong><br/>cruise: ${{cd.curves.cruise[idx].toFixed(3)}} · climb: ${{cd.curves.climb[idx].toFixed(3)}}`;
    }}
    return null;
  }};

  // 3. Schrenk Chart
  chartDraws.schrenkChart = (mx, my) => {{
    const {{ ctx, w, h }} = prepareCanvas("schrenkChart");
    const sch = b.loads.schrenk;
    const ys = sch.y_stations_m || [];
    if (!ys.length) return null;
    const pad = {{ l: 44, r: 16, t: 18, b: 30 }};
    const ax = drawAxes(ctx, w, h, pad, "y (m)", "V (N) / M (N·m)", 0, Math.max(...ys), 0, Math.max(1, ...sch.shear_n, ...sch.moment_nm) * 1.1);
    const plotSeries = (arr, color) => {{
      ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.beginPath();
      ys.forEach((yv, i) => {{
        const px = ax.mapX(yv), py = ax.mapY(arr[i]);
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }});
      ctx.stroke();
    }};
    plotSeries(sch.shear_n, cssVar("--status-info"));
    plotSeries(sch.moment_nm, cssVar("--status-warn"));
    if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {{
      const yH = ax.invX(mx);
      let idx = 0, bd = Infinity;
      ys.forEach((yv, i) => {{ const d = Math.abs(yv - yH); if (d < bd) {{ bd = d; idx = i; }} }});
      return `<strong>y = ${{ys[idx].toFixed(3)}} m</strong><br/>V: ${{sch.shear_n[idx].toFixed(2)}} N · M: ${{sch.moment_nm[idx].toFixed(2)}} N·m`;
    }}
    return null;
  }};

  // 4. Tornado Chart
  chartDraws.tornadoChart = (mx, my) => {{
    const {{ ctx, w, h }} = prepareCanvas("tornadoChart");
    const bars = (VORTRA_DATA.tornado.bars || []).slice(0, 8);
    if (!bars.length) return null;
    const base = VORTRA_DATA.tornado.base_val;
    const allV = bars.flatMap(r => [r.low_val, r.high_val, base]).filter(Number.isFinite);
    const vMin = Math.min(...allV) * 0.985, vMax = Math.max(...allV) * 1.015;
    const pad = {{ l: 120, r: 18, t: 18, b: 26 }};
    const plotW = Math.max(10, w - pad.l - pad.r);
    const mapX = (v) => pad.l + ((v - vMin) / Math.max(vMax - vMin, 1e-9)) * plotW;
    const bx = mapX(base);
    ctx.strokeStyle = cssVar("--border-strong"); ctx.beginPath(); ctx.moveTo(bx, pad.t); ctx.lineTo(bx, h - pad.b); ctx.stroke();
    const rowH = (h - pad.t - pad.b) / bars.length;
    bars.forEach((bar, i) => {{
      const y = pad.t + i * rowH + 4;
      const bh = Math.max(8, rowH - 8);
      const lx = mapX(bar.low_val), hx = mapX(bar.high_val);
      ctx.fillStyle = cssVar("--status-danger"); ctx.fillRect(Math.min(lx, bx), y, Math.abs(bx - lx), bh);
      ctx.fillStyle = cssVar("--status-ok"); ctx.fillRect(Math.min(hx, bx), y, Math.abs(bx - hx), bh);
      ctx.fillStyle = cssVar("--text-primary"); ctx.font = '10px "JetBrains Mono", Consolas, monospace'; ctx.textAlign = "right";
      ctx.fillText(bar.parameter.slice(0, 16), pad.l - 6, y + bh * 0.72);
    }});
    if (mx !== null && my >= pad.t && my <= h - pad.b) {{
      const idx = Math.floor((my - pad.t) / rowH);
      const bar = bars[idx];
      if (bar) return `<strong>${{escapeHtml(bar.parameter)}}</strong><br/>Low: ${{bar.low_val.toFixed(2)}} · High: ${{bar.high_val.toFixed(2)}}`;
    }}
    return null;
  }};

  // 5. Pareto Chart
  const par = VORTRA_DATA.pareto;
  document.getElementById("paretoStatus").textContent = `${{par.status}} (${{par.feasible_count}}/${{par.pop_size}})`;
  chartDraws.paretoChart = (mx, my) => {{
    const {{ ctx, w, h }} = prepareCanvas("paretoChart");
    const pts = (par.frontier || []).filter(p => Number.isFinite(p.kpis.t_real_min));
    if (!pts.length) return null;
    const xs = pts.map(p => p.kpis.oew_kg), ys = pts.map(p => p.kpis.t_real_min);
    const pad = {{ l: 44, r: 16, t: 18, b: 30 }};
    const ax = drawAxes(ctx, w, h, pad, "OEW (kg)", "t_real (min)", Math.min(...xs) * 0.97, Math.max(...xs) * 1.03, Math.min(...ys) * 0.97, Math.max(...ys) * 1.03);
    pts.forEach(p => {{
      ctx.fillStyle = p.feasible ? cssVar("--status-ok") : cssVar("--status-warn");
      ctx.beginPath(); ctx.arc(ax.mapX(p.kpis.oew_kg), ax.mapY(p.kpis.t_real_min), 4.8, 0, Math.PI * 2); ctx.fill();
    }});
    if (mx !== null) {{
      let best = null, bd = 14;
      pts.forEach(p => {{
        const d = Math.hypot(mx - ax.mapX(p.kpis.oew_kg), my - ax.mapY(p.kpis.t_real_min));
        if (d < bd) {{ bd = d; best = p; }}
      }});
      if (best) return `<strong>OEW ${{best.kpis.oew_kg.toFixed(2)}} kg · t_real ${{best.kpis.t_real_min.toFixed(1)}} min</strong><br/>${{best.feasible ? "FEASIBLE" : "MIN-VIOLATION"}}`;
    }}
    return null;
  }};

  // 6. Monte Carlo Chart
  const mcSel = document.getElementById("mcKpiSelect");
  const histKeys = Object.keys(VORTRA_DATA.mc_histograms || {{}});
  mcSel.innerHTML = histKeys.map(k => `<option value="${{escapeHtml(k)}}">${{escapeHtml(k)}}</option>`).join("");
  chartDraws.mcChart = (mx, my) => {{
    const kpi = mcSel.value || histKeys[0];
    const {{ ctx, w, h }} = prepareCanvas("mcChart");
    const hist = VORTRA_DATA.mc_histograms[kpi];
    const stats = VORTRA_DATA.mc_summary.kpis[kpi];
    if (!hist || !stats) return null;
    const pad = {{ l: 44, r: 16, t: 18, b: 30 }};
    const edges = hist.edges, counts = hist.counts;
    const ax = drawAxes(ctx, w, h, pad, kpi, "Count", edges[0], edges[edges.length - 1], 0, Math.max(1, ...counts) * 1.15);
    counts.forEach((c, i) => {{
      const x0 = ax.mapX(edges[i]), x1 = ax.mapX(edges[i + 1]);
      ctx.fillStyle = cssVar("--accent-primary"); ctx.globalAlpha = 0.72;
      ctx.fillRect(x0 + 1, ax.mapY(c), Math.max(1, x1 - x0 - 2), ax.mapY(0) - ax.mapY(c));
    }});
    ctx.globalAlpha = 1;
    [["P5", stats.p5, cssVar("--status-warn")], ["P50", stats.p50, cssVar("--status-ok")], ["P95", stats.p95, cssVar("--status-danger")]].forEach(([lbl, v, col]) => {{
      if (!Number.isFinite(v)) return;
      const vx = ax.mapX(v);
      ctx.strokeStyle = col; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(vx, pad.t); ctx.lineTo(vx, h - pad.b); ctx.stroke();
      ctx.fillStyle = col; ctx.font = '700 10px "JetBrains Mono", Consolas, monospace'; ctx.textAlign = "left";
      ctx.fillText(`${{lbl}}=${{v.toFixed(2)}}`, vx + 3, pad.t + 11);
    }});
    if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {{
      const xH = ax.invX(mx);
      const idx = counts.findIndex((_, i) => xH >= edges[i] && xH <= edges[i + 1]);
      if (idx >= 0) return `<strong>[${{edges[idx].toFixed(2)}}, ${{edges[idx + 1].toFixed(2)}}]</strong><br/>Count: ${{counts[idx]}}`;
    }}
    return null;
  }};

  function drawAll() {{
    renderPlanform();
    Object.keys(chartDraws).forEach(id => chartDraws[id](null, null));
  }}

  // Redlines & Matrix
  const allChecks = [...b.redlines.hard_checks, ...b.redlines.diagnostic_checks];
  document.querySelector("#redlineTable tbody").innerHTML = allChecks.map(c => {{
    const cls = c.status === "PASS" ? "pass" : (c.status === "WARN" ? "warn" : "fail");
    return `<tr>
      <td>${{escapeHtml(c.tier)}}</td>
      <td class="mono">${{escapeHtml(c.symbol)}}</td>
      <td>${{escapeHtml(c.name)}}</td>
      <td class="mono">${{c.value.toFixed(4)}} ${{escapeHtml(c.unit)}}</td>
      <td class="mono">${{escapeHtml(c.threshold)}}</td>
      <td class="mono">${{c.margin.toFixed(4)}}</td>
      <td><span class="badge ${{cls}}">${{escapeHtml(c.status)}}</span></td>
    </tr>`;
  }}).join("");

  document.querySelector("#matrixTable tbody").innerHTML = (VORTRA_DATA.matrix.rows || []).map(r => `<tr>
    <td class="mono">${{escapeHtml(r.config_name)}}</td>
    <td>${{r.oew_kg.toFixed(3)}}</td>
    <td>${{r.w_act_kg.toFixed(3)}}</td>
    <td>${{r.aspect_ratio.toFixed(2)}}</td>
    <td>${{r.v_stall_ms.toFixed(2)}}</td>
    <td>${{r.l_over_d.toFixed(2)}}</td>
    <td>${{(r.sm_c1 * 100).toFixed(1)}}%</td>
    <td>${{r.t_real_min.toFixed(2)}}</td>
    <td>${{r.sf_spar.toFixed(2)}}</td>
    <td>${{r.taint_pct != null ? r.taint_pct.toFixed(1) + "%" : "N/A"}}</td>
    <td>${{r.hard_passed ? "PASS" : "WARN/FAIL"}}</td>
  </tr>`).join("");

  renderLangTexts();
  drawAll();
  Object.keys(chartDraws).forEach(bindHover);
  mcSel.addEventListener("change", () => chartDraws.mcChart(null, null));
  document.getElementById("langToggleBtn").addEventListener("click", () => {{
    currentLang = currentLang === "zh-TW" ? "en" : "zh-TW";
    renderLangTexts();
  }});
  document.getElementById("themeToggleBtn").addEventListener("click", () => {{
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    drawAll();
  }});
  window.addEventListener("resize", drawAll);
}})();
</script>
</body>
</html>
"""
    if out_path is not None:
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(html_doc, encoding="utf-8")
    return html_doc
