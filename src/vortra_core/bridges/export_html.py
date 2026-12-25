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

    def _finite_or(val: Any, fallback: float) -> float:
        try:
            f = float(val)
        except (TypeError, ValueError):
            return fallback
        return f if math.isfinite(f) else fallback

    fuse_len = _finite_or(spec.fuselage.length_m, 1.1)
    span_m = _finite_or(spec.wing.span_m, 1.8)
    y_boom_m = (
        _finite_or(spec.structure.y_boom_m, 0.25 * span_m)
        if spec.structure.y_boom_m is not None
        else 0.25 * span_m
    )
    planform_meta = {
        "span_m": span_m,
        "taper_ratio": _finite_or(spec.wing.taper_ratio, 0.7),
        "sweep_qc_deg": _finite_or(spec.wing.sweep_qc_deg, 0.0),
        "fuse_len_m": fuse_len,
        "fuse_w_m": _finite_or(spec.fuselage.width_m, 0.14),
        "x_w_root_qc_m": _finite_or(spec.fuselage.x_w_root_qc_m, fuse_len * 0.32),
        "arm_h_m": _finite_or(spec.tail.arm_h_m, 0.65),
        "ar_h": _finite_or(spec.tail.ar_h, 4.0),
        "x_spar_m": _finite_or(spec.wing.x_spar_m, fuse_len * 0.32),
        "tail_type": spec.tail.tail_type,
        "v_tail_dihedral_deg": _finite_or(spec.tail.v_tail_dihedral_deg, 35.0),
        "winglet_area_m2": _finite_or(spec.tail.winglet_area_m2, 0.0),
        "boom_layout": spec.structure.boom_layout,
        "y_boom_m": y_boom_m,
        "boom_length_m": _finite_or(spec.structure.boom_length_m, 0.70),
        "boom_od_m": _finite_or(spec.structure.boom_od_m, 0.028),
        "skin_mode": spec.structure.skin_mode,
        "n_motors": int(spec.propulsion.n_motors),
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
  .info, .na {{ color: var(--status-info); border-color: var(--status-info); background: color-mix(in srgb, var(--status-info) 12%, transparent); }}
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
  function numOr(v, fallback) {{
    if (v === null || v === undefined || v === "") return fallback;
    const n = typeof v === "number" ? v : Number(v);
    return Number.isFinite(n) ? n : fallback;
  }}
  function fmtNum(v, digits = 2, fallback = "N/A") {{
    if (v === null || v === undefined || v === "") return fallback;
    const n = typeof v === "number" ? v : Number(v);
    return Number.isFinite(n) ? n.toFixed(digits) : fallback;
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
      kSm: "靜穩定裕度 SM_C1", kSmTailless: "靜穩定裕度 SM_C1 [5-12%]",
      kTreal: "實飛航時 t_real", kSfSpar: "大樑安全係數 SF_spar",
      kSfSkin90: "90% 濕度蒙皮 SF_skin,90", kSfSkinRigid: "剛性蒙皮 SF_skin,rigid",
      kOei: "單發失效推力裕度 OEI", kTaint: "假設汙染率 Taint %", kMcPass: "蒙地卡羅通過率 MC Pass"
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
      kSm: "SM_C1", kSmTailless: "SM_C1 [5-12%]",
      kTreal: "t_real", kSfSpar: "SF_spar",
      kSfSkin90: "SF_skin,90", kSfSkinRigid: "SF_skin,rigid",
      kOei: "OEI Margin", kTaint: "Taint %", kMcPass: "MC Pass"
    }}
  }};

  let currentLang = VORTRA_DATA.initial_lang === "en" ? "en" : "zh-TW";
  const b = VORTRA_DATA.bundle;
  const passed = b.redlines.hard_passed;
  const hasWarn = (b.redlines.open_warns || []).length > 0;
  const chartDraws = {{}};

  function renderLangTexts() {{
    const d = I18N[currentLang] || I18N["zh-TW"];
    const pf = VORTRA_DATA.planform || {{}};
    const tailType = pf.tail_type || "conventional";
    const skinMode = pf.skin_mode || "corrugated_cardboard";
    const nMotors = Math.max(1, Math.round(numOr(pf.n_motors, numOr(b.propulsion?.n_motors, 1))));
    document.documentElement.lang = currentLang === "en" ? "en" : "zh-Hant";
    document.querySelectorAll("[data-i18n]").forEach(el => {{
      const k = el.getAttribute("data-i18n");
      if (d[k] !== undefined) el.textContent = d[k];
    }});
    document.getElementById("overallBadge").innerHTML = `<span class="badge ${{passed ? (hasWarn ? "warn" : "pass") : "fail"}}">${{escapeHtml(passed ? d.passBadge : d.failBadge)}} | ${{escapeHtml(d.caliberLbl)}}: ${{escapeHtml(b.caliber)}}</span>`;
    const mcRate = VORTRA_DATA.mc_summary && Number.isFinite(Number(VORTRA_DATA.mc_summary.redline_pass_rate))
      ? (Number(VORTRA_DATA.mc_summary.redline_pass_rate) * 100).toFixed(1) + " %"
      : "N/A";
    const smVal = b.stability && Number.isFinite(Number(b.stability.sm_c1))
      ? (Number(b.stability.sm_c1) * 100).toFixed(2) + " %"
      : "N/A";
    const skinKpi = skinMode === "composite_or_rigid"
      ? [d.kSfSkinRigid, fmtNum(b.structures?.sf_skin_rigid ?? b.structures?.sf_skin_80, 2)]
      : [d.kSfSkin90, fmtNum(b.structures?.sf_skin_90, 2)];
    const smLabel = tailType === "tailless" ? d.kSmTailless : d.kSm;
    const kpis = [
      [d.kOew, fmtNum(b.mass?.oew_kg, 3) + " kg"],
      [d.kWact, fmtNum(b.mass?.w_act_kg, 3) + " kg"],
      [d.kVs, fmtNum(b.aerodynamics?.v_stall_ms, 2) + " m/s"],
      [d.kLd, fmtNum(b.aerodynamics?.l_over_d, 2)],
      [smLabel, smVal],
      [d.kTreal, fmtNum(b.propulsion?.t_real_min, 1) + " min"],
      [d.kSfSpar, fmtNum(b.structures?.sf_spar, 2)],
      skinKpi,
      ...(nMotors >= 2 ? [[d.kOei, fmtNum(b.propulsion?.oei_thrust_margin, 2)]] : []),
      [d.kTaint, b.taint_pct != null && Number.isFinite(Number(b.taint_pct)) ? Number(b.taint_pct).toFixed(1) + " %" : "N/A"],
      [d.kMcPass, mcRate]
    ];
    document.getElementById("kpiCards").innerHTML = kpis.map(([lbl, val]) => `<div class="card"><div class="label">${{escapeHtml(lbl)}}</div><div class="val">${{escapeHtml(val)}}</div></div>`).join("");
  }}

  function renderPlanform() {{
    const pf = VORTRA_DATA.planform || {{}};
    const g = b.geometry || {{}};
    const svg = document.getElementById("planformSvg");
    const cAccent = cssVar("--accent-primary");
    const cInfo = cssVar("--status-info");
    const cOk = cssVar("--status-ok");
    const cWarn = cssVar("--status-warn");
    const cText = cssVar("--text-primary");
    const cMuted = cssVar("--text-muted");
    const cElev = cssVar("--bg-elevated");
    const cBorder = cssVar("--border-strong");

    const spanM = Math.max(0.2, numOr(pf.span_m, 1.8));
    const taper = Math.max(0.1, Math.min(1.0, numOr(pf.taper_ratio, 0.7)));
    const sweepDeg = Math.max(-60, Math.min(60, numOr(pf.sweep_qc_deg, 0)));
    const sweepRad = sweepDeg * Math.PI / 180;
    const fuseLenM = Math.max(0.3, numOr(pf.fuse_len_m, 1.1));
    const fuseWM = Math.max(0.04, numOr(pf.fuse_w_m, 0.14));
    const xRootQcM = numOr(pf.x_w_root_qc_m, fuseLenM * 0.32);
    const armHM = Math.max(0.1, numOr(pf.arm_h_m, 0.65));
    const arH = Math.max(1.0, numOr(pf.ar_h, 4.0));
    const xSparM = numOr(pf.x_spar_m, xRootQcM);

    const tailType = pf.tail_type || "conventional";
    const vDihedralDeg = Math.max(1, Math.min(84, numOr(pf.v_tail_dihedral_deg, 35)));
    const wingletAreaM2 = Math.max(0, numOr(pf.winglet_area_m2, 0));
    const boomLayout = pf.boom_layout || "single_boom";
    const yBoomM = Math.max(0.01, Math.min(0.49 * spanM, numOr(pf.y_boom_m, 0.25 * spanM)));
    const boomLenM = Math.max(0.1, numOr(pf.boom_length_m, 0.7));
    const boomOdM = Math.max(0.005, numOr(pf.boom_od_m, 0.028));
    const nMotors = Math.max(1, Math.round(numOr(pf.n_motors, numOr(b.propulsion?.n_motors, 1))));

    const sHM2 = Math.max(0.005, numOr(g.s_h_m2, 0.12));
    const cRM = Math.max(0.05, numOr(g.c_r_m, 0.3));
    const cTM = Math.max(0.02, numOr(g.c_t_m, cRM * taper));
    const macM = Math.max(0.05, numOr(g.mac_m, 0.3));
    const cgC1Mm = numOr(b.mass?.cg_c1_mm, fuseLenM * 350);
    const smC1 = numOr(b.stability?.sm_c1, 0.0);

    let bHRaw = 0;
    let cHRaw = 0;
    let maxExtentX = fuseLenM;
    if (tailType === "tailless") {{
      const xWingTeMax = xRootQcM + Math.max(0.75 * cRM, 0.5 * spanM * Math.tan(sweepRad) + 0.75 * cTM);
      maxExtentX = Math.max(fuseLenM, xWingTeMax);
    }} else if (tailType === "v_tail") {{
      const sVtailTot = Math.max(0.005, numOr(g.s_vtail_tot_m2, sHM2 + numOr(g.s_v_m2, 0.04)));
      const bVtailRaw = Math.sqrt(Math.max(0.01, sVtailTot * arH));
      cHRaw = sVtailTot / Math.max(0.1, bVtailRaw);
      bHRaw = bVtailRaw * Math.cos(vDihedralDeg * Math.PI / 180);
      maxExtentX = Math.max(fuseLenM, xRootQcM + armHM + cHRaw * 0.75);
    }} else {{
      bHRaw = Math.sqrt(Math.max(0.01, sHM2 * arH));
      cHRaw = sHM2 / Math.max(0.1, bHRaw);
      maxExtentX = Math.max(fuseLenM, xRootQcM + armHM + cHRaw * 0.75);
    }}

    const scale = Math.max(1e-3, Math.min(440 / Math.max(0.8, maxExtentX), 84 / Math.max(0.5, spanM * 0.5)));
    const cx0 = (640 - maxExtentX * scale) * 0.5;
    const cy = 112;
    const fLen = fuseLenM * scale;
    const fWid = Math.max(13, fuseWM * scale * 1.15);
    const xRootQc = cx0 + xRootQcM * scale;
    const xLeRoot = xRootQc - 0.25 * cRM * scale;
    const xTeRoot = xRootQc + 0.75 * cRM * scale;
    const halfB = spanM * 0.5 * scale;
    const xTipQc = xRootQc + halfB * Math.tan(sweepRad);
    const xLeTip = xTipQc - 0.25 * cTM * scale;
    const xTeTip = xTipQc + 0.75 * cTM * scale;
    const xTailQc = xRootQc + armHM * scale;
    const bH = bHRaw * scale;
    const cH = cHRaw * scale;
    const xSpar = cx0 + xSparM * scale;
    const xBoundMax = cx0 + Math.max(fLen, maxExtentX * scale) - 12;
    const xCg = Math.max(cx0 + 12, Math.min(xBoundMax, cx0 + (cgC1Mm / 1000) * scale));
    const xNp = Math.max(cx0 + 12, Math.min(xBoundMax, xCg + smC1 * macM * scale));

    const wingPath = `M ${{xLeRoot}} ${{cy - fWid * 0.35}} L ${{xLeTip}} ${{cy - halfB}} L ${{xTeTip}} ${{cy - halfB}} L ${{xTeRoot}} ${{cy - fWid * 0.35}} L ${{xTeRoot}} ${{cy + fWid * 0.35}} L ${{xTeTip}} ${{cy + halfB}} L ${{xLeTip}} ${{cy + halfB}} L ${{xLeRoot}} ${{cy + fWid * 0.35}} Z`;
    const fusePath = `M ${{cx0}} ${{cy - fWid * 0.35}} Q ${{cx0 - 14}} ${{cy}} ${{cx0}} ${{cy + fWid * 0.35}} L ${{cx0 + fLen * 0.55}} ${{cy + fWid * 0.5}} L ${{cx0 + fLen}} ${{cy + fWid * 0.16}} L ${{cx0 + fLen}} ${{cy - fWid * 0.16}} L ${{cx0 + fLen * 0.55}} ${{cy - fWid * 0.5}} Z`;

    let tailMarkup = "";
    if (tailType === "conventional") {{
      const hTailPath = `M ${{xTailQc - cH * 0.3}} ${{cy - fWid * 0.16}} L ${{xTailQc - cH * 0.15}} ${{cy - bH * 0.5}} L ${{xTailQc + cH * 0.55}} ${{cy - bH * 0.5}} L ${{xTailQc + cH * 0.65}} ${{cy + bH * 0.5}} L ${{xTailQc - cH * 0.15}} ${{cy + bH * 0.5}} L ${{xTailQc - cH * 0.3}} ${{cy + fWid * 0.16}} Z`;
      tailMarkup = `<path d="${{hTailPath}}" fill="${{cInfo}}" fill-opacity="0.18" stroke="${{cInfo}}" stroke-width="1.3" />`
        + `<rect x="${{xTailQc - 4}}" y="${{cy - 3.5}}" width="${{Math.max(16, cH * 0.7)}}" height="7" rx="2" fill="${{cAccent}}" />`;
    }} else if (tailType === "v_tail") {{
      const vTailPath = `M ${{xTailQc - cH * 0.25}} ${{cy - fWid * 0.16}} L ${{xTailQc - cH * 0.05}} ${{cy - bH * 0.5}} L ${{xTailQc + cH * 0.60}} ${{cy - bH * 0.5}} L ${{xTailQc + cH * 0.60}} ${{cy + bH * 0.5}} L ${{xTailQc - cH * 0.05}} ${{cy + bH * 0.5}} L ${{xTailQc - cH * 0.25}} ${{cy + fWid * 0.16}} Z`;
      tailMarkup = `<path d="${{vTailPath}}" fill="${{cInfo}}" fill-opacity="0.22" stroke="${{cInfo}}" stroke-width="1.4" stroke-dasharray="4 2" />`
        + `<line x1="${{xTailQc}}" y1="${{cy}}" x2="${{xTailQc + cH * 0.25}}" y2="${{cy - bH * 0.48}}" stroke="${{cAccent}}" stroke-width="1.8" />`
        + `<line x1="${{xTailQc}}" y1="${{cy}}" x2="${{xTailQc + cH * 0.25}}" y2="${{cy + bH * 0.48}}" stroke="${{cAccent}}" stroke-width="1.8" />`;
    }} else if (tailType === "tailless" && wingletAreaM2 > 0) {{
      const wlW = Math.max(8, xTeTip - xLeTip);
      tailMarkup = `<rect x="${{xLeTip}}" y="${{cy - halfB - 5}}" width="${{wlW}}" height="5" rx="1.5" fill="${{cInfo}}" fill-opacity="0.45" stroke="${{cInfo}}" stroke-width="1.2" />`
        + `<rect x="${{xLeTip}}" y="${{cy + halfB}}" width="${{wlW}}" height="5" rx="1.5" fill="${{cInfo}}" fill-opacity="0.45" stroke="${{cInfo}}" stroke-width="1.2" />`;
    }}

    let boomMarkup = "";
    if (boomLayout === "twin_boom" && tailType !== "tailless") {{
      const yBoomPx = Math.max(fWid * 0.6, Math.min(halfB * 0.92, yBoomM * scale));
      const xBoomStart = xRootQc - 0.1 * cRM * scale;
      const xBoomEnd = Math.max(xBoomStart + boomLenM * scale, xTailQc + cH * 0.35);
      const boomLenPx = Math.max(18, xBoomEnd - xBoomStart);
      const boomW = Math.max(3, Math.min(8, boomOdM * scale * 1.4));
      boomMarkup = `<rect x="${{xBoomStart}}" y="${{cy - yBoomPx - boomW * 0.5}}" width="${{boomLenPx}}" height="${{boomW}}" rx="1.5" fill="${{cElev}}" stroke="${{cBorder}}" stroke-width="1.1" />`
        + `<rect x="${{xBoomStart}}" y="${{cy + yBoomPx - boomW * 0.5}}" width="${{boomLenPx}}" height="${{boomW}}" rx="1.5" fill="${{cElev}}" stroke="${{cBorder}}" stroke-width="1.1" />`;
    }}

    const motorOffsets = [];
    if (nMotors === 1) {{
      motorOffsets.push(0);
    }} else {{
      if (nMotors % 2 === 1) motorOffsets.push(0);
      const nPairs = Math.floor(nMotors / 2);
      for (let i = 0; i < nPairs; i++) {{
        const frac = 0.24 + (i * 0.52) / Math.max(1, nPairs);
        const yOff = Math.min(halfB * 0.85, Math.max(fWid * 0.75, halfB * frac));
        motorOffsets.push(-yOff, yOff);
      }}
    }}
    const propHalfR = Math.max(6, Math.min(14, halfB * 0.12));
    const motorMarkup = motorOffsets.map(dy => {{
      const spanFrac = dy === 0 ? 0 : Math.min(1, Math.abs(dy) / Math.max(1, halfB));
      const xLeAtY = dy === 0 ? cx0 : xLeRoot + spanFrac * (xLeTip - xLeRoot);
      const nacX = xLeAtY - 6;
      const nacY = cy + dy - 3;
      const propX = xLeAtY - 8;
      return `<rect x="${{nacX}}" y="${{nacY}}" width="12" height="6" rx="2" fill="${{cText}}" fill-opacity="0.75" />`
        + `<line x1="${{propX}}" y1="${{cy + dy - propHalfR}}" x2="${{propX}}" y2="${{cy + dy + propHalfR}}" stroke="${{cWarn}}" stroke-width="2" stroke-linecap="round" />`;
    }}).join("");

    svg.innerHTML = `
      <line x1="20" y1="${{cy}}" x2="620" y2="${{cy}}" stroke="${{cBorder}}" stroke-dasharray="4 4" stroke-width="1" />
      ${{boomMarkup}}
      <path d="${{wingPath}}" fill="${{cAccent}}" fill-opacity="0.20" stroke="${{cAccent}}" stroke-width="1.4" />
      <line x1="${{xSpar}}" y1="${{cy - halfB * 0.94}}" x2="${{xSpar}}" y2="${{cy + halfB * 0.94}}" stroke="${{cInfo}}" stroke-width="2.2" />
      ${{tailMarkup}}
      <path d="${{fusePath}}" fill="${{cElev}}" stroke="${{cBorder}}" stroke-width="1.3" />
      ${{motorMarkup}}
      <circle cx="${{xCg}}" cy="${{cy}}" r="5" fill="${{cOk}}" stroke="${{cText}}" stroke-width="1.2" />
      <text x="${{xCg - 10}}" y="${{cy - 14}}" text-anchor="end" fill="${{cOk}}" font-size="10" font-weight="700" font-family="JetBrains Mono, Consolas, monospace">CG</text>
      <polygon points="${{xNp}},${{cy - 5}} ${{xNp + 4.5}},${{cy + 4}} ${{xNp - 4.5}},${{cy + 4}}" fill="${{cWarn}}" stroke="${{cText}}" stroke-width="1" />
      <text x="${{xNp + 10}}" y="${{cy + 20}}" text-anchor="start" fill="${{cWarn}}" font-size="10" font-weight="700" font-family="JetBrains Mono, Consolas, monospace">NP</text>
      <text x="16" y="18" fill="${{cMuted}}" font-size="10" font-family="JetBrains Mono, Consolas, monospace">S=${{fmtNum(g.s_w_m2, 3)}} m² · MAC=${{fmtNum(g.mac_m, 3)}} m · ${{escapeHtml(tailType)}} / ${{escapeHtml(boomLayout)}} · ${{nMotors}}M</text>
    `;
    const smPctText = Number.isFinite(Number(b.stability?.sm_c1)) ? (Number(b.stability.sm_c1) * 100).toFixed(1) + "%" : "N/A";
    document.getElementById("smSummary").textContent = `CG=${{fmtNum(b.mass?.cg_c1_mm, 1)}} mm · SM_C1=${{smPctText}}`;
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

  function drawAxes(ctx, w, h, pad, xLabel, yLabel, xMinIn, xMaxIn, yMinIn, yMaxIn) {{
    const plotW = Math.max(10, w - pad.l - pad.r);
    const plotH = Math.max(10, h - pad.t - pad.b);
    let xMin = Number.isFinite(xMinIn) ? xMinIn : 0;
    let xMax = Number.isFinite(xMaxIn) ? xMaxIn : xMin + 1;
    if (xMax <= xMin) xMax = xMin + 1;
    let yMin = Number.isFinite(yMinIn) ? yMinIn : 0;
    let yMax = Number.isFinite(yMaxIn) ? yMaxIn : yMin + 1;
    if (yMax <= yMin) yMax = yMin + 1;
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
      ctx.textAlign = "center"; ctx.fillText(fmtNum(xMin + (xMax - xMin) * f, 1, "0.0"), gx, h - pad.b + 13);
      ctx.textAlign = "right"; ctx.fillText(fmtNum(yMin + (yMax - yMin) * f, 1, "0.0"), pad.l - 5, gy + 3);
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

  function drawEmptyPlaceholder(ctx, w, h, msg) {{
    ctx.fillStyle = cssVar("--text-muted");
    ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
    ctx.textAlign = "center";
    ctx.fillText(msg, w / 2, h / 2);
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
    const pts = (b.loads?.vn_points || []).filter(p => p && Number.isFinite(p.v_eas_ms) && Number.isFinite(p.n_limit_pos) && Number.isFinite(p.n_limit_neg) && Number.isFinite(p.n_ult_pos) && Number.isFinite(p.n_ult_neg));
    if (!pts.length) {{
      drawEmptyPlaceholder(ctx, w, h, "無有限 V-n 資料 / No finite V-n data");
      return null;
    }}
    const pad = {{ l: 44, r: 16, t: 18, b: 30 }};
    const xs = pts.map(p => p.v_eas_ms);
    const ys = pts.flatMap(p => [p.n_ult_pos, p.n_ult_neg, p.n_limit_pos, p.n_limit_neg]);
    const ax = drawAxes(ctx, w, h, pad, "V_EAS (m/s)", "n (G)", 0, Math.max(1, ...xs) * 1.08, Math.min(-1, ...ys) * 1.15, Math.max(1, ...ys) * 1.15);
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
      return `<strong>${{escapeHtml(best.label)}} · V=${{fmtNum(best.v_eas_ms, 1)}} m/s</strong><br/>Limit: +${{fmtNum(best.n_limit_pos, 2)}} / ${{fmtNum(best.n_limit_neg, 2)}} G`;
    }}
    return null;
  }};

  // 2. T/W-W/S Chart
  chartDraws.twWsChart = (mx, my) => {{
    const {{ ctx, w, h }} = prepareCanvas("twWsChart");
    const cd = VORTRA_DATA.constraints;
    const xsRaw = (cd && cd.ws_grid_pa) || [];
    const xs = xsRaw.filter(Number.isFinite);
    if (!xs.length || !cd || !cd.curves) {{
      drawEmptyPlaceholder(ctx, w, h, "無有限約束圖資料 / No finite constraints");
      return null;
    }}
    const pad = {{ l: 44, r: 16, t: 18, b: 30 }};
    const allY = [...(cd.curves.cruise || []), ...(cd.curves.climb || []), ...(cd.curves.turn || []), ...(cd.curves.takeoff_roll || []), cd.operating_point ? cd.operating_point[1] : null].filter(Number.isFinite);
    const yMax = Math.min(1.5, Math.max(0.2, ...allY) * 1.15);
    const xMin = Math.min(...xs), xMax = Math.max(...xs);
    const ax = drawAxes(ctx, w, h, pad, "W/S (Pa)", "T/W", xMin, xMax, 0, yMax);
    const palette = {{ cruise: cssVar("--status-info"), climb: cssVar("--status-ok"), turn: cssVar("--status-warn"), takeoff_roll: cssVar("--accent-primary") }};
    for (const [name, arr] of Object.entries(cd.curves)) {{
      if (!Array.isArray(arr)) continue;
      ctx.strokeStyle = palette[name] || cssVar("--text-primary"); ctx.lineWidth = 2; ctx.beginPath();
      let started = false;
      xsRaw.forEach((xv, i) => {{
        const yv = arr[i];
        if (!Number.isFinite(xv) || !Number.isFinite(yv)) {{ started = false; return; }}
        const px = ax.mapX(xv), py = ax.mapY(Math.min(yMax, Math.max(0, yv)));
        if (!started) {{ ctx.moveTo(px, py); started = true; }} else ctx.lineTo(px, py);
      }});
      ctx.stroke();
    }}
    if (Number.isFinite(cd.ws_stall_pa) && cd.ws_stall_pa >= xMin && cd.ws_stall_pa <= xMax) {{
      const sx = ax.mapX(cd.ws_stall_pa);
      ctx.strokeStyle = cssVar("--status-danger"); ctx.setLineDash([4, 4]);
      ctx.beginPath(); ctx.moveTo(sx, pad.t); ctx.lineTo(sx, h - pad.b); ctx.stroke(); ctx.setLineDash([]);
    }}
    const opWs = cd.operating_point ? cd.operating_point[0] : null;
    const opTw = cd.operating_point ? cd.operating_point[1] : null;
    if (Number.isFinite(opWs) && Number.isFinite(opTw)) {{
      ctx.fillStyle = cssVar("--status-ok");
      ctx.beginPath(); ctx.arc(ax.mapX(opWs), ax.mapY(Math.min(yMax, Math.max(0, opTw))), 5, 0, Math.PI * 2); ctx.fill();
    }}
    if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {{
      const wsH = ax.invX(mx);
      let idx = 0, bd = Infinity;
      xsRaw.forEach((xv, i) => {{ if (!Number.isFinite(xv)) return; const d = Math.abs(xv - wsH); if (d < bd) {{ bd = d; idx = i; }} }});
      return `<strong>W/S = ${{fmtNum(xsRaw[idx], 1)}} Pa</strong><br/>cruise: ${{fmtNum(cd.curves.cruise?.[idx], 3)}} · climb: ${{fmtNum(cd.curves.climb?.[idx], 3)}}`;
    }}
    return null;
  }};

  // 3. Schrenk Chart
  chartDraws.schrenkChart = (mx, my) => {{
    const {{ ctx, w, h }} = prepareCanvas("schrenkChart");
    const sch = b.loads?.schrenk;
    const ysRaw = (sch && sch.y_stations_m) || [];
    const ys = ysRaw.filter(Number.isFinite);
    const finiteVals = [...((sch && sch.shear_n) || []), ...((sch && sch.moment_nm) || [])].filter(Number.isFinite);
    if (!ys.length || !finiteVals.length) {{
      drawEmptyPlaceholder(ctx, w, h, "無有限 Schrenk 資料 / No finite Schrenk data");
      return null;
    }}
    const pad = {{ l: 44, r: 16, t: 18, b: 30 }};
    const yMin = Math.min(0, ...finiteVals);
    const yMax = Math.max(1, ...finiteVals) * 1.1;
    const ax = drawAxes(ctx, w, h, pad, "y (m)", "V (N) / M (N·m)", 0, Math.max(0.1, ...ys), yMin, yMax);
    const plotSeries = (arr, color) => {{
      if (!Array.isArray(arr)) return;
      ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.beginPath();
      let started = false;
      ysRaw.forEach((yv, i) => {{
        const val = arr[i];
        if (!Number.isFinite(yv) || !Number.isFinite(val)) {{ started = false; return; }}
        const px = ax.mapX(yv), py = ax.mapY(val);
        if (!started) {{ ctx.moveTo(px, py); started = true; }} else ctx.lineTo(px, py);
      }});
      ctx.stroke();
    }};
    plotSeries(sch.shear_n, cssVar("--status-info"));
    plotSeries(sch.moment_nm, cssVar("--status-warn"));
    if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {{
      const yH = ax.invX(mx);
      let idx = 0, bd = Infinity;
      ysRaw.forEach((yv, i) => {{ if (!Number.isFinite(yv)) return; const d = Math.abs(yv - yH); if (d < bd) {{ bd = d; idx = i; }} }});
      return `<strong>y = ${{fmtNum(ysRaw[idx], 3)}} m</strong><br/>V: ${{fmtNum(sch.shear_n?.[idx], 2)}} N · M: ${{fmtNum(sch.moment_nm?.[idx], 2)}} N·m`;
    }}
    return null;
  }};

  // 4. Tornado Chart
  chartDraws.tornadoChart = (mx, my) => {{
    const {{ ctx, w, h }} = prepareCanvas("tornadoChart");
    const bars = (VORTRA_DATA.tornado?.bars || []).slice(0, 8);
    const base = VORTRA_DATA.tornado?.base_val;
    const allV = bars.flatMap(r => [r.low_val, r.high_val, base]).filter(Number.isFinite);
    if (!bars.length || allV.length === 0 || !Number.isFinite(base)) {{
      drawEmptyPlaceholder(ctx, w, h, "無有限敏感度資料 / No finite sensitivity data");
      return null;
    }}
    const rawMin = Math.min(...allV), rawMax = Math.max(...allV);
    const padV = Math.max(1e-6, (rawMax - rawMin) * 0.05);
    const vMin = rawMin - padV, vMax = rawMax + padV;
    const pad = {{ l: 120, r: 18, t: 18, b: 26 }};
    const plotW = Math.max(10, w - pad.l - pad.r);
    const mapX = (v) => pad.l + ((v - vMin) / Math.max(vMax - vMin, 1e-9)) * plotW;
    const bx = mapX(base);
    ctx.strokeStyle = cssVar("--border-strong"); ctx.beginPath(); ctx.moveTo(bx, pad.t); ctx.lineTo(bx, h - pad.b); ctx.stroke();
    const rowH = (h - pad.t - pad.b) / bars.length;
    bars.forEach((bar, i) => {{
      const y = pad.t + i * rowH + 4;
      const bh = Math.max(8, rowH - 8);
      if (Number.isFinite(bar.low_val)) {{
        const lx = mapX(bar.low_val);
        ctx.fillStyle = cssVar("--status-danger"); ctx.fillRect(Math.min(lx, bx), y, Math.abs(bx - lx), bh);
      }}
      if (Number.isFinite(bar.high_val)) {{
        const hx = mapX(bar.high_val);
        ctx.fillStyle = cssVar("--status-ok"); ctx.fillRect(Math.min(hx, bx), y, Math.abs(bx - hx), bh);
      }}
      ctx.fillStyle = cssVar("--text-primary"); ctx.font = '10px "JetBrains Mono", Consolas, monospace'; ctx.textAlign = "right";
      ctx.fillText(String(bar.parameter || "").slice(0, 16), pad.l - 6, y + bh * 0.72);
    }});
    if (mx !== null && my >= pad.t && my <= h - pad.b) {{
      const idx = Math.floor((my - pad.t) / rowH);
      const bar = bars[idx];
      if (bar) return `<strong>${{escapeHtml(bar.parameter)}}</strong><br/>Low: ${{fmtNum(bar.low_val, 2)}} · High: ${{fmtNum(bar.high_val, 2)}}`;
    }}
    return null;
  }};

  // 5. Pareto Chart
  const par = VORTRA_DATA.pareto || {{ status: "INFEASIBLE", feasible_count: 0, pop_size: 0, frontier: [] }};
  document.getElementById("paretoStatus").textContent = `${{par.status}} (${{par.feasible_count}}/${{par.pop_size}})`;
  chartDraws.paretoChart = (mx, my) => {{
    const {{ ctx, w, h }} = prepareCanvas("paretoChart");
    const pts = (par.frontier || []).filter(p => p && p.kpis && Number.isFinite(p.kpis.t_real_min) && Number.isFinite(p.kpis.oew_kg));
    if (!pts.length) {{
      drawEmptyPlaceholder(ctx, w, h, "無有限前沿解 / No finite frontier points");
      return null;
    }}
    const xs = pts.map(p => p.kpis.oew_kg), ys = pts.map(p => p.kpis.t_real_min);
    const xMinRaw = Math.min(...xs), xMaxRaw = Math.max(...xs);
    const yMinRaw = Math.min(...ys), yMaxRaw = Math.max(...ys);
    const xPad = Math.max(0.05, (xMaxRaw - xMinRaw) * 0.05);
    const yPad = Math.max(0.5, (yMaxRaw - yMinRaw) * 0.05);
    const pad = {{ l: 44, r: 16, t: 18, b: 30 }};
    const ax = drawAxes(ctx, w, h, pad, "OEW (kg)", "t_real (min)", xMinRaw - xPad, xMaxRaw + xPad, yMinRaw - yPad, yMaxRaw + yPad);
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
      if (best) return `<strong>OEW ${{fmtNum(best.kpis.oew_kg, 2)}} kg · t_real ${{fmtNum(best.kpis.t_real_min, 1)}} min</strong><br/>${{best.feasible ? "FEASIBLE" : "MIN-VIOLATION"}}`;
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
    const hist = VORTRA_DATA.mc_histograms?.[kpi];
    const stats = VORTRA_DATA.mc_summary?.kpis?.[kpi];
    const edges = (hist && hist.edges) || [];
    const counts = (hist && hist.counts) || [];
    if (!hist || !stats || edges.length < 2 || !counts.length || !edges.every(Number.isFinite)) {{
      drawEmptyPlaceholder(ctx, w, h, "無有限蒙地卡羅資料 / No finite MC data");
      return null;
    }}
    const pad = {{ l: 44, r: 16, t: 18, b: 30 }};
    const ax = drawAxes(ctx, w, h, pad, kpi, "Count", edges[0], edges[edges.length - 1], 0, Math.max(1, ...counts.filter(Number.isFinite)) * 1.15);
    counts.forEach((c, i) => {{
      if (!Number.isFinite(c)) return;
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
      if (idx >= 0) return `<strong>[${{fmtNum(edges[idx], 2)}}, ${{fmtNum(edges[idx + 1], 2)}}]</strong><br/>Count: ${{counts[idx]}}`;
    }}
    return null;
  }};

  function drawAll() {{
    renderPlanform();
    Object.keys(chartDraws).forEach(id => chartDraws[id](null, null));
  }}

  // Redlines & Matrix
  const allChecks = [...(b.redlines?.hard_checks || []), ...(b.redlines?.diagnostic_checks || [])];
  document.querySelector("#redlineTable tbody").innerHTML = allChecks.map(c => {{
    const cls = c.status === "PASS" ? "pass" : (c.status === "WARN" ? "warn" : (c.status === "N/A" ? "info" : "fail"));
    const valStr = c.status === "N/A" ? "N/A" : `${{fmtNum(c.value, 4)}} ${{escapeHtml(c.unit)}}`;
    return `<tr>
      <td>${{escapeHtml(c.tier)}}</td>
      <td class="mono">${{escapeHtml(c.symbol)}}</td>
      <td>${{escapeHtml(c.name)}}</td>
      <td class="mono">${{valStr}}</td>
      <td class="mono">${{escapeHtml(c.threshold)}}</td>
      <td class="mono">${{fmtNum(c.margin, 4)}}</td>
      <td><span class="badge ${{cls}}">${{escapeHtml(c.status)}}</span></td>
    </tr>`;
  }}).join("");

  document.querySelector("#matrixTable tbody").innerHTML = (VORTRA_DATA.matrix?.rows || []).map(r => `<tr>
    <td class="mono">${{escapeHtml(r.config_name)}}</td>
    <td>${{fmtNum(r.oew_kg, 3)}}</td>
    <td>${{fmtNum(r.w_act_kg, 3)}}</td>
    <td>${{fmtNum(r.aspect_ratio, 2)}}</td>
    <td>${{fmtNum(r.v_stall_ms, 2)}}</td>
    <td>${{fmtNum(r.l_over_d, 2)}}</td>
    <td>${{r.sm_c1 != null && Number.isFinite(Number(r.sm_c1)) ? (Number(r.sm_c1) * 100).toFixed(1) + "%" : "N/A"}}</td>
    <td>${{fmtNum(r.t_real_min, 2)}}</td>
    <td>${{fmtNum(r.sf_spar, 2)}}</td>
    <td>${{r.taint_pct != null && Number.isFinite(Number(r.taint_pct)) ? Number(r.taint_pct).toFixed(1) + "%" : "N/A"}}</td>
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
