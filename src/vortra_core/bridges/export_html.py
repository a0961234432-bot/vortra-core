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

    payload = _sanitize_json(
        {
            "spec_name": spec.name,
            "description": spec.description,
            "caliber": solved.caliber,
            "initial_lang": lang,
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
<html lang="{html_lang}">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:;" />
<title>{page_title}</title>
<link rel="icon" href="data:," />
<style>
  :root {{
    --bg: #0f172a;
    --panel: #1e293b;
    --border: #334155;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --good: #22c55e;
    --warn: #f59e0b;
    --bad: #ef4444;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 20px;
    background: var(--bg);
    color: var(--text);
    font-family: "Segoe UI", "Microsoft JhengHei", "PingFang TC", "Noto Sans TC", system-ui, -apple-system, sans-serif;
    line-height: 1.6;
  }}
  .lang-btn {{
    background: #0b1220;
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }}
  .lang-btn:hover {{ border-color: var(--accent); }}
  .hdr-actions {{
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  h1, h2, h3 {{ margin: 0 0 10px 0; font-weight: 600; }}
  .header {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    padding: 16px 20px;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    margin-bottom: 16px;
  }}
  .badge {{
    display: inline-block;
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 700;
    font-family: "Cascadia Mono", Consolas, monospace;
  }}
  .pass {{ background: rgba(34,197,94,0.18); color: var(--good); border: 1px solid var(--good); }}
  .warn {{ background: rgba(245,158,11,0.18); color: var(--warn); border: 1px solid var(--warn); }}
  .fail {{ background: rgba(239,68,68,0.18); color: var(--bad); border: 1px solid var(--bad); }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 12px;
    margin-bottom: 18px;
  }}
  .card {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px 14px;
  }}
  .card .label {{ font-size: 12px; color: var(--muted); }}
  .card .val {{
    font-size: 20px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    font-family: "Cascadia Mono", Consolas, monospace;
  }}
  .chart-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(460px, 1fr));
    gap: 16px;
    margin-bottom: 18px;
  }}
  .chart-panel {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 14px;
  }}
  .chart-header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 8px;
  }}
  canvas {{
    width: 100%;
    height: 290px;
    background: #0b1220;
    border: 1px solid var(--border);
    border-radius: 6px;
    display: block;
  }}
  select {{
    background: #0b1220;
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 4px 8px;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
    font-variant-numeric: tabular-nums;
  }}
  th, td {{
    padding: 7px 9px;
    border-bottom: 1px solid var(--border);
    text-align: left;
  }}
  th {{ color: var(--accent); font-weight: 600; }}
  .mono {{ font-family: "Cascadia Mono", Consolas, monospace; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
</style>
</head>
<body>
<div class="header">
  <div>
    <h1><span data-i18n="reportPrefix">vortra-core 稽核報告：</span><span class="mono">{esc_name}</span></h1>
    <div class="muted">{esc_desc} | <span data-i18n="offlineSub">單檔離線互動報告</span></div>
  </div>
  <div class="hdr-actions">
    <button id="langToggleBtn" class="lang-btn" type="button">繁中 / EN</button>
    <div id="overallBadge"></div>
  </div>
</div>

<div class="kpi-grid" id="kpiCards"></div>

<div class="chart-grid">
  <div class="chart-panel">
    <div class="chart-header"><h3 data-i18n="chartVn">1. ASTM F3116-24 V-n 陣風與機動包線</h3></div>
    <canvas id="vnChart" width="560" height="300"></canvas>
  </div>
  <div class="chart-panel">
    <div class="chart-header"><h3 data-i18n="chartTwWs">2. 推重比–翼負荷約束圖 T/W–W/S</h3></div>
    <canvas id="twWsChart" width="560" height="300"></canvas>
  </div>
  <div class="chart-panel">
    <div class="chart-header"><h3 data-i18n="chartSchrenk">3. Schrenk 10 站位剪力與彎矩</h3></div>
    <canvas id="schrenkChart" width="560" height="300"></canvas>
  </div>
  <div class="chart-panel">
    <div class="chart-header"><h3 data-i18n="chartTornado">4. 龍捲風敏感度分析 Tornado</h3></div>
    <canvas id="tornadoChart" width="560" height="300"></canvas>
  </div>
  <div class="chart-panel">
    <div class="chart-header">
      <h3 data-i18n="chartPareto">5. NSGA-II 柏拉圖前沿 Pareto Frontier</h3>
      <span id="paretoStatus" class="muted"></span>
    </div>
    <canvas id="paretoChart" width="560" height="300"></canvas>
  </div>
  <div class="chart-panel">
    <div class="chart-header">
      <h3 data-i18n="chartMc">6. 蒙地卡羅分佈與 P5/P50/P95</h3>
      <select id="mcKpiSelect"></select>
    </div>
    <canvas id="mcChart" width="560" height="300"></canvas>
  </div>
</div>

<div class="card" style="margin-bottom: 18px;">
  <h3 data-i18n="hdrRedlines">硬紅線與診斷檢查</h3>
  <div style="overflow-x:auto;">
    <table id="redlineTable">
      <thead><tr><th data-i18n="thTier">層級</th><th data-i18n="thSymbol">Symbol</th><th data-i18n="thName">項目名稱</th><th data-i18n="thValue">數值</th><th data-i18n="thThreshold">門檻</th><th data-i18n="thMargin">餘裕</th><th data-i18n="thStatus">狀態</th></tr></thead>
      <tbody></tbody>
    </table>
  </div>
</div>

<div class="card" style="margin-bottom: 18px;">
  <h3 data-i18n="hdrMatrix">多構型比較矩陣</h3>
  <div style="overflow-x:auto;">
    <table id="matrixTable">
      <thead><tr><th data-i18n="mxConfig">構型</th><th>OEW (kg)</th><th>W_act (kg)</th><th>AR</th><th>V_s (m/s)</th><th>L/D</th><th>SM_C1 (%)</th><th>t_real (min)</th><th>SF_spar</th><th>Taint (%)</th><th data-i18n="mxRedlines">紅線</th></tr></thead>
      <tbody></tbody>
    </table>
  </div>
</div>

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
  const I18N = {{
    "zh-TW": {{
      reportPrefix: "vortra-core 稽核報告：",
      offlineSub: "單檔離線互動報告",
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
      reportPrefix: "vortra-core Audit Report: ",
      offlineSub: "Offline Self-Contained HTML",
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
  function renderLangTexts() {{
    const d = I18N[currentLang] || I18N["zh-TW"];
    document.documentElement.lang = currentLang === "en" ? "en" : "zh-Hant";
    document.querySelectorAll("[data-i18n]").forEach(el => {{
      const k = el.getAttribute("data-i18n");
      if (d[k] !== undefined) el.textContent = d[k];
    }});
    const badgeEl = document.getElementById("overallBadge");
    badgeEl.innerHTML = `<span class="badge ${{passed ? (hasWarn ? 'warn' : 'pass') : 'fail'}}">${{escapeHtml(passed ? d.passBadge : d.failBadge)}} | ${{escapeHtml(d.caliberLbl)}}: ${{escapeHtml(b.caliber)}}</span>`;
    const kpis = [
      [d.kOew, b.mass.oew_kg.toFixed(3) + " kg"],
      [d.kWact, b.mass.w_act_kg.toFixed(3) + " kg"],
      [d.kVs, b.aerodynamics.v_stall_ms.toFixed(2) + " m/s"],
      [d.kLd, b.aerodynamics.l_over_d.toFixed(2)],
      [d.kSm, (b.stability.sm_c1 * 100).toFixed(2) + " %"],
      [d.kTreal, b.propulsion.t_real_min.toFixed(1) + " min"],
      [d.kSfSpar, b.structures.sf_spar.toFixed(2)],
      [d.kSfSkin90, b.structures.sf_skin_90.toFixed(2)],
      [d.kTaint, (b.taint_pct != null ? b.taint_pct.toFixed(1) + " %" : "N/A")],
      [d.kMcPass, (VORTRA_DATA.mc_summary.redline_pass_rate * 100).toFixed(1) + " %"]
    ];
    document.getElementById("kpiCards").innerHTML = kpis.map(([lbl, val]) => `<div class="card"><div class="label">${{escapeHtml(lbl)}}</div><div class="val">${{escapeHtml(val)}}</div></div>`).join("");
  }}
  renderLangTexts();
  document.getElementById("langToggleBtn").addEventListener("click", () => {{
    currentLang = currentLang === "zh-TW" ? "en" : "zh-TW";
    renderLangTexts();
  }});

  function setupCanvas(id) {{
    const canvas = document.getElementById(id);
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    return {{ ctx, w: canvas.width, h: canvas.height }};
  }}

  function drawAxes(ctx, w, h, pad, xLabel, yLabel, xMin, xMax, yMin, yMax) {{
    ctx.strokeStyle = "#334155";
    ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {{
      const gy = pad.t + (h - pad.t - pad.b) * (i / 4);
      ctx.beginPath(); ctx.moveTo(pad.l, gy); ctx.lineTo(w - pad.r, gy); ctx.stroke();
      const val = yMax - (yMax - yMin) * (i / 4);
      ctx.fillStyle = "#94a3b8"; ctx.font = "11px monospace";
      ctx.fillText(val.toFixed(1), 4, gy + 4);
    }}
    for (let i = 0; i <= 4; i++) {{
      const gx = pad.l + (w - pad.l - pad.r) * (i / 4);
      ctx.beginPath(); ctx.moveTo(gx, pad.t); ctx.lineTo(gx, h - pad.b); ctx.stroke();
      const val = xMin + (xMax - xMin) * (i / 4);
      ctx.fillStyle = "#94a3b8"; ctx.font = "11px monospace";
      ctx.fillText(val.toFixed(1), gx - 12, h - pad.b + 14);
    }}
    ctx.fillStyle = "#cbd5e1"; ctx.font = "12px sans-serif";
    ctx.fillText(xLabel, w / 2 - 30, h - 4);
    ctx.fillText(yLabel, 6, 14);
  }}

  function mapX(val, xMin, xMax, pad, w) {{
    return pad.l + ((val - xMin) / Math.max(xMax - xMin, 1e-9)) * (w - pad.l - pad.r);
  }}
  function mapY(val, yMin, yMax, pad, h) {{
    return h - pad.b - ((val - yMin) / Math.max(yMax - yMin, 1e-9)) * (h - pad.t - pad.b);
  }}

  // 1. V-n Chart
  (function() {{
    const {{ ctx, w, h }} = setupCanvas("vnChart");
    const pts = b.loads.vn_points || [];
    if (!pts.length) return;
    const pad = {{ l: 46, r: 16, t: 24, b: 32 }};
    const xs = pts.map(p => p.v_eas_ms);
    const ys = pts.flatMap(p => [p.n_ult_pos, p.n_ult_neg, p.n_limit_pos, p.n_limit_neg]);
    const xMin = 0, xMax = Math.max(...xs) * 1.08;
    const yMin = Math.min(...ys) * 1.15, yMax = Math.max(...ys) * 1.15;
    drawAxes(ctx, w, h, pad, "V_EAS (m/s)", "Load Factor n (G)", xMin, xMax, yMin, yMax);

    const drawLine = (key, color, dash) => {{
      ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.setLineDash(dash);
      ctx.beginPath();
      pts.forEach((p, idx) => {{
        const px = mapX(p.v_eas_ms, xMin, xMax, pad, w);
        const py = mapY(p[key], yMin, yMax, pad, h);
        if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }});
      ctx.stroke(); ctx.setLineDash([]);
    }};
    drawLine("n_limit_pos", "#38bdf8", []);
    drawLine("n_limit_neg", "#38bdf8", []);
    drawLine("n_ult_pos", "#f59e0b", [5, 4]);
    drawLine("n_ult_neg", "#f59e0b", [5, 4]);
    ctx.fillStyle = "#38bdf8"; ctx.fillText("Limit", w - 90, 20);
    ctx.fillStyle = "#f59e0b"; ctx.fillText("Ultimate", w - 90, 34);
  }})();

  // 2. T/W-W/S Chart
  (function() {{
    const {{ ctx, w, h }} = setupCanvas("twWsChart");
    const cd = VORTRA_DATA.constraints;
    const xs = cd.ws_grid_pa || [];
    if (!xs.length) return;
    const pad = {{ l: 46, r: 16, t: 24, b: 32 }};
    const allY = [...cd.curves.cruise, ...cd.curves.climb, ...cd.curves.turn, ...cd.curves.takeoff_roll, cd.operating_point[1]];
    const xMin = Math.min(...xs), xMax = Math.max(...xs);
    const yMin = 0, yMax = Math.min(1.5, Math.max(...allY) * 1.15);
    drawAxes(ctx, w, h, pad, "W/S (Pa)", "T/W (-)", xMin, xMax, yMin, yMax);

    const palette = {{ cruise: "#38bdf8", climb: "#22c55e", turn: "#f59e0b", takeoff_roll: "#a855f7" }};
    for (const [name, arr] of Object.entries(cd.curves)) {{
      ctx.strokeStyle = palette[name] || "#e2e8f0"; ctx.lineWidth = 2;
      ctx.beginPath();
      xs.forEach((xv, i) => {{
        const px = mapX(xv, xMin, xMax, pad, w);
        const py = mapY(Math.min(yMax, arr[i]), yMin, yMax, pad, h);
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }});
      ctx.stroke();
    }}
    if (cd.ws_stall_pa >= xMin && cd.ws_stall_pa <= xMax) {{
      const sx = mapX(cd.ws_stall_pa, xMin, xMax, pad, w);
      ctx.strokeStyle = "#ef4444"; ctx.setLineDash([4, 4]);
      ctx.beginPath(); ctx.moveTo(sx, pad.t); ctx.lineTo(sx, h - pad.b); ctx.stroke();
      ctx.setLineDash([]);
    }}
    const [opWs, opTw] = cd.operating_point;
    const ox = mapX(opWs, xMin, xMax, pad, w);
    const oy = mapY(Math.min(yMax, opTw), yMin, yMax, pad, h);
    ctx.fillStyle = "#22c55e";
    ctx.beginPath(); ctx.arc(ox, oy, 5, 0, Math.PI * 2); ctx.fill();
    ctx.fillText("Op Point", ox + 7, oy - 4);
  }})();

  // 3. Schrenk Chart
  (function() {{
    const {{ ctx, w, h }} = setupCanvas("schrenkChart");
    const sch = b.loads.schrenk;
    const ys = sch.y_stations_m || [];
    if (!ys.length) return;
    const pad = {{ l: 48, r: 18, t: 24, b: 32 }};
    const xMin = 0, xMax = Math.max(...ys);
    const yMax = Math.max(...sch.shear_n, ...sch.moment_nm) * 1.1;
    drawAxes(ctx, w, h, pad, "Span Station y (m)", "Shear (N) / Moment (N*m)", xMin, xMax, 0, yMax);
    const plotSeries = (arr, color) => {{
      ctx.strokeStyle = color; ctx.lineWidth = 2;
      ctx.beginPath();
      ys.forEach((yv, i) => {{
        const px = mapX(yv, xMin, xMax, pad, w);
        const py = mapY(arr[i], 0, yMax, pad, h);
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }});
      ctx.stroke();
    }};
    plotSeries(sch.shear_n, "#38bdf8");
    plotSeries(sch.moment_nm, "#f59e0b");
    ctx.fillStyle = "#38bdf8"; ctx.fillText("Shear V(y) [N]", w - 120, 20);
    ctx.fillStyle = "#f59e0b"; ctx.fillText("Moment M(y) [N*m]", w - 120, 34);
  }})();

  // 4. Tornado Chart
  (function() {{
    const {{ ctx, w, h }} = setupCanvas("tornadoChart");
    const bars = (VORTRA_DATA.tornado.bars || []).slice(0, 8);
    if (!bars.length) return;
    const base = VORTRA_DATA.tornado.base_val;
    const allV = bars.flatMap(r => [r.low_val, r.high_val, base]).filter(Number.isFinite);
    const vMin = Math.min(...allV) * 0.98, vMax = Math.max(...allV) * 1.02;
    const pad = {{ l: 135, r: 20, t: 22, b: 28 }};
    const bx = mapX(base, vMin, vMax, pad, w);
    ctx.strokeStyle = "#94a3b8"; ctx.beginPath(); ctx.moveTo(bx, pad.t); ctx.lineTo(bx, h - pad.b); ctx.stroke();
    const rowH = (h - pad.t - pad.b) / bars.length;
    bars.forEach((bar, i) => {{
      const y = pad.t + i * rowH + 4;
      const bh = Math.max(8, rowH - 8);
      const lx = mapX(bar.low_val, vMin, vMax, pad, w);
      const hx = mapX(bar.high_val, vMin, vMax, pad, w);
      ctx.fillStyle = "#ef4444"; ctx.fillRect(Math.min(lx, bx), y, Math.abs(bx - lx), bh);
      ctx.fillStyle = "#22c55e"; ctx.fillRect(Math.min(hx, bx), y, Math.abs(hx - bx), bh);
      ctx.fillStyle = "#cbd5e1"; ctx.font = "11px monospace";
      ctx.fillText(bar.parameter.slice(0, 18), 6, y + bh * 0.75);
    }});
    ctx.fillStyle = "#94a3b8"; ctx.font = "11px monospace";
    ctx.fillText(`Base: ${{base.toFixed(2)}} (${{VORTRA_DATA.tornado.target_kpi}})`, pad.l, h - 8);
  }})();

  // 5. Pareto Chart
  (function() {{
    const {{ ctx, w, h }} = setupCanvas("paretoChart");
    const par = VORTRA_DATA.pareto;
    document.getElementById("paretoStatus").textContent = `${{par.status}} (${{par.feasible_count}}/${{par.pop_size}})`;
    const pts = par.frontier || [];
    if (!pts.length) return;
    const xs = pts.map(p => p.kpis.oew_kg);
    const ys = pts.map(p => p.kpis.t_real_min).filter(Number.isFinite);
    if (!ys.length) return;
    const pad = {{ l: 48, r: 16, t: 24, b: 32 }};
    const xMin = Math.min(...xs) * 0.97, xMax = Math.max(...xs) * 1.03;
    const yMin = Math.min(...ys) * 0.97, yMax = Math.max(...ys) * 1.03;
    drawAxes(ctx, w, h, pad, "OEW (kg)", "t_real (min)", xMin, xMax, yMin, yMax);
    pts.forEach(p => {{
      if (!Number.isFinite(p.kpis.t_real_min)) return;
      const px = mapX(p.kpis.oew_kg, xMin, xMax, pad, w);
      const py = mapY(p.kpis.t_real_min, yMin, yMax, pad, h);
      ctx.fillStyle = p.feasible ? "#22c55e" : "#f59e0b";
      ctx.beginPath(); ctx.arc(px, py, 4.5, 0, Math.PI * 2); ctx.fill();
    }});
  }})();

  // 6. Monte Carlo Histogram
  const mcSel = document.getElementById("mcKpiSelect");
  const histKeys = Object.keys(VORTRA_DATA.mc_histograms || {{}});
  mcSel.innerHTML = histKeys.map(k => `<option value="${{escapeHtml(k)}}">${{escapeHtml(k)}}</option>`).join("");
  function renderMcChart(kpi) {{
    const {{ ctx, w, h }} = setupCanvas("mcChart");
    const hist = VORTRA_DATA.mc_histograms[kpi];
    const stats = VORTRA_DATA.mc_summary.kpis[kpi];
    if (!hist || !stats) return;
    const pad = {{ l: 46, r: 16, t: 24, b: 32 }};
    const edges = hist.edges;
    const counts = hist.counts;
    const xMin = edges[0], xMax = edges[edges.length - 1];
    const yMax = Math.max(1, ...counts) * 1.15;
    drawAxes(ctx, w, h, pad, kpi, "Count", xMin, xMax, 0, yMax);
    counts.forEach((c, i) => {{
      const x0 = mapX(edges[i], xMin, xMax, pad, w);
      const x1 = mapX(edges[i + 1], xMin, xMax, pad, w);
      const y0 = mapY(c, 0, yMax, pad, h);
      const yb = mapY(0, 0, yMax, pad, h);
      ctx.fillStyle = "rgba(56,189,248,0.65)";
      ctx.fillRect(x0 + 1, y0, Math.max(1, x1 - x0 - 2), yb - y0);
    }});
    [["P5", stats.p5, "#f59e0b"], ["P50", stats.p50, "#22c55e"], ["P95", stats.p95, "#ef4444"]].forEach(([lbl, v, col]) => {{
      if (!Number.isFinite(v)) return;
      const vx = mapX(v, xMin, xMax, pad, w);
      ctx.strokeStyle = col; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(vx, pad.t); ctx.lineTo(vx, h - pad.b); ctx.stroke();
      ctx.fillStyle = col; ctx.font = "11px monospace";
      ctx.fillText(`${{lbl}}=${{v.toFixed(2)}}`, vx + 3, pad.t + 12);
    }});
  }}
  if (histKeys.length) {{
    renderMcChart(histKeys[0]);
    mcSel.addEventListener("change", () => renderMcChart(mcSel.value));
  }}

  // Redlines table
  const rlBody = document.querySelector("#redlineTable tbody");
  const allChecks = [...b.redlines.hard_checks, ...b.redlines.diagnostic_checks];
  rlBody.innerHTML = allChecks.map(c => {{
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

  // Matrix table
  const matBody = document.querySelector("#matrixTable tbody");
  matBody.innerHTML = (VORTRA_DATA.matrix.rows || []).map(r => {{
    return `<tr>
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
    </tr>`;
  }}).join("");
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
