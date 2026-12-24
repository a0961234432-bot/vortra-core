(function () {
  "use strict";

  const I18N = {
    "zh-TW": {
      docTitle: "vortra-core 離線工程工作台",
      appTitle: "vortra-core 離線工程工作台",
      appSub: "多保真度固定翼無人機物理引擎與稽核套件（100% 本地 / 零外網）",
      btnLoadSample: "載入範例機",
      btnSolve: "執行求解",
      btnMc: "執行 5,000 次蒙地卡羅",
      btnSens: "敏感度與診斷建議",
      btnPareto: "執行 Pareto NSGA-II",
      lblExport: "匯出：",
      hdrConfig: "飛機組態參數",
      lblName: "構型名稱 Config Name",
      lblMode: "保真度層級 Fidelity",
      optL1: "L1（9 項物理升級）",
      optL0: "L0（舊版相容基準）",
      lblCaliber: "重量口徑 Caliber",
      optLimit: "limit（MTOW 上限）",
      optBom: "bom（設計 MTOW）",
      lblSpan: "翼展 Span (m)",
      lblAr: "展弦比 AR",
      lblTaper: "尖削比 Taper",
      lblVcr: "巡航速度 V_cr (m/s)",
      lblPayload: "任務酬載 Payload (kg)",
      lblTemp: "環境溫度 Temp (°C)",
      lblRh: "相對濕度 RH (%)",
      lblCapAh: "電池容量 Battery (Ah)",
      lblSparOd: "大樑外徑 Spar OD (mm)",
      hdrSpecJson: "組態 JSON（進階）",
      hdrAdvisories: "診斷建議 Advisories",
      advisePlaceholder: "點擊「敏感度與診斷建議」檢視關鍵改善槓桿。",
      adviseEmpty: "所有硬紅線與診斷項目皆通過，無開放建議。",
      chartVn: "ASTM F3116-24 V-n 陣風與機動包線",
      chartTwWs: "推重比–翼負荷約束圖 T/W–W/S",
      chartSchrenk: "Schrenk 10 站位剪力與彎矩",
      chartMc: "蒙地卡羅分佈 Monte Carlo",
      chartTornado: "龍捲風敏感度 Tornado",
      chartPareto: "柏拉圖前沿 Pareto Frontier",
      notRunYet: "尚未執行",
      hdrRedlines: "硬紅線與診斷目標",
      thTier: "層級",
      thSymbol: "Symbol",
      thName: "項目名稱",
      thValue: "數值",
      thThreshold: "門檻",
      thMargin: "餘裕",
      thStatus: "狀態",
      hdrGate3: "Gate 3 附加型實測日誌（Append-Only）",
      g3Id: "編號 ID",
      g3Subsystem: "子系統 Subsystem",
      g3Kpi: "指標 KPI",
      g3Unit: "單位 Unit",
      g3Pred: "預測值 Predicted",
      g3Meas: "實測值 Measured",
      g3Status: "狀態 Status",
      btnGate3Append: "附加 Gate 3 紀錄",
      g3ThId: "ID",
      g3ThConfig: "構型",
      g3ThKpi: "KPI",
      g3ThPred: "預測值",
      g3ThMeas: "實測值",
      g3ThKcal: "k_cal",
      g3ThStatus: "狀態",
      g3ThNotes: "備註",
      sampleOption: "通用範例機 (Generic Sample)",
      healthReady: (ver) => `離線就緒 OFFLINE (${ver})`,
      healthErr: "連線錯誤",
      kpiOew: "空重 OEW",
      kpiWact: "起飛總重 W_act",
      kpiVs: "失速速度 V_s",
      kpiLd: "升阻比 L/D",
      kpiSm: "靜穩定裕度 SM_C1",
      kpiTreal: "實飛航時 t_real",
      kpiSfSpar: "大樑安全係數 SF_spar",
      kpiSfSkin90: "90% 濕度蒙皮 SF_skin,90",
      kpiTaint: "假設汙染率 Taint %",
      axisCount: "次數",
      axisForceMoment: "剪力 N / 彎矩 N·m",
      statusRunningSolve: "執行多保真度物理求解中...",
      statusSolveDone: (mode, caliber) => `求解完成 (${mode} | ${caliber})`,
      statusSolveFail: (msg) => `求解失敗：${msg}`,
      statusRunningMc: "執行向量化 5,000 次蒙地卡羅模擬中...",
      statusMcDone: (n, s) => `蒙地卡羅完成（N=${n}，耗時 ${s}s）`,
      statusMcFail: (msg) => `蒙地卡羅失敗：${msg}`,
      mcStats: (n, p, s, c) => `N=${n} | 通過率=${p}% | 耗時=${s}s | 電壓崩潰=${c}`,
      statusRunningSens: "執行龍捲風／田口敏感度與診斷建議中...",
      statusSensDone: "敏感度與診斷建議完成。",
      statusSensFail: (msg) => `敏感度分析失敗：${msg}`,
      statusRunningPareto: "執行純 NumPy NSGA-II 柏拉圖最佳化中...",
      statusParetoDone: (st, cnt) => `柏拉圖完成（${st}，前沿點數 ${cnt}）`,
      statusParetoFail: (msg) => `柏拉圖最佳化失敗：${msg}`,
      paretoStats: (st, f, pop) => `${st} | 可行解：${f}/${pop}`,
      statusExporting: (fmt) => `正在產生 .${fmt} 匯出檔...`,
      statusExported: (fmt, bytes) => `已產生 .${fmt} 匯出檔（${bytes} bytes）`,
      statusExportFail: (fmt, msg) => `匯出 .${fmt} 失敗：${msg}`,
      exportDownloaded: (name, bytes) => `已下載 ${name} (${bytes} bytes)`,
      statusGate3Done: (id) => `已附加 Gate 3 紀錄 ${id}。`,
      statusGate3Fail: (msg) => `附加 Gate 3 失敗：${msg}`,
      statusInitErr: (msg) => `初始化錯誤：${msg}`,
      statusConfigLoaded: (name) => `已載入構型：${name}`,
    },
    en: {
      docTitle: "vortra-core Offline Engineering Workbench",
      appTitle: "vortra-core Offline Engineering Workbench",
      appSub: "Multi-Fidelity UAV Physics Engine & Audit Suite (100% Local / Zero Network)",
      btnLoadSample: "Load Sample Spec",
      btnSolve: "Run Solve",
      btnMc: "Run 5,000 Monte Carlo",
      btnSens: "Sensitivity & Advise",
      btnPareto: "Run Pareto NSGA-II",
      lblExport: "Export:",
      hdrConfig: "Aircraft Configuration",
      lblName: "Config Name",
      lblMode: "Fidelity Mode",
      optL1: "L1 (Full 9-Gap)",
      optL0: "L0 (Legacy Compat)",
      lblCaliber: "Weight Caliber",
      optLimit: "limit (MTOW ceiling)",
      optBom: "bom (Design MTOW)",
      lblSpan: "Span (m)",
      lblAr: "Aspect Ratio",
      lblTaper: "Taper Ratio",
      lblVcr: "V_cruise (m/s)",
      lblPayload: "Payload (kg)",
      lblTemp: "Temp (°C)",
      lblRh: "RH (%)",
      lblCapAh: "Battery (Ah)",
      lblSparOd: "Spar OD (mm)",
      hdrSpecJson: "Spec JSON (Advanced)",
      hdrAdvisories: "Advisories",
      advisePlaceholder: 'Click "Sensitivity & Advise" to inspect levers.',
      adviseEmpty: "All redlines and diagnostic checks passed with no open advisories.",
      chartVn: "ASTM F3116-24 V-n Envelope",
      chartTwWs: "T/W – W/S Constraint Diagram",
      chartSchrenk: "Schrenk 10-Station Shear & Moment",
      chartMc: "Monte Carlo Distribution",
      chartTornado: "Tornado Sensitivity",
      chartPareto: "Pareto Frontier",
      notRunYet: "Not run yet",
      hdrRedlines: "Hard Redlines & Diagnostic Targets",
      thTier: "Tier",
      thSymbol: "Symbol",
      thName: "Name",
      thValue: "Value",
      thThreshold: "Threshold",
      thMargin: "Margin",
      thStatus: "Status",
      hdrGate3: "Append-Only Gate 3 Log",
      g3Id: "ID",
      g3Subsystem: "Subsystem",
      g3Kpi: "KPI",
      g3Unit: "Unit",
      g3Pred: "Predicted",
      g3Meas: "Measured",
      g3Status: "Status",
      btnGate3Append: "Append Gate 3",
      g3ThId: "ID",
      g3ThConfig: "Config",
      g3ThKpi: "KPI",
      g3ThPred: "Predicted",
      g3ThMeas: "Measured",
      g3ThKcal: "k_cal",
      g3ThStatus: "Status",
      g3ThNotes: "Notes",
      sampleOption: "Generic Sample (generic_trainer_180)",
      healthReady: (ver) => `OFFLINE READY (${ver})`,
      healthErr: "ERROR",
      kpiOew: "OEW",
      kpiWact: "W_act",
      kpiVs: "V_stall",
      kpiLd: "L/D",
      kpiSm: "SM_C1",
      kpiTreal: "t_real",
      kpiSfSpar: "SF_spar",
      kpiSfSkin90: "SF_skin,90",
      kpiTaint: "Taint %",
      axisCount: "Count",
      axisForceMoment: "N / N*m",
      statusRunningSolve: "Running multi-fidelity physics solve...",
      statusSolveDone: (mode, caliber) => `Solve complete (${mode} | ${caliber}).`,
      statusSolveFail: (msg) => `Solve failed: ${msg}`,
      statusRunningMc: "Running vectorized 5,000-run Monte Carlo...",
      statusMcDone: (n, s) => `Monte Carlo complete (N=${n} in ${s}s).`,
      statusMcFail: (msg) => `Monte Carlo failed: ${msg}`,
      mcStats: (n, p, s, c) => `N=${n} | Pass=${p}% | Elapsed=${s}s | Collapse=${c}`,
      statusRunningSens: "Running Tornado/Taguchi sensitivity & advise...",
      statusSensDone: "Sensitivity & advise complete.",
      statusSensFail: (msg) => `Sensitivity failed: ${msg}`,
      statusRunningPareto: "Running pure-NumPy NSGA-II Pareto...",
      statusParetoDone: (st, cnt) => `Pareto complete (${st}, ${cnt} frontier pts).`,
      statusParetoFail: (msg) => `Pareto failed: ${msg}`,
      paretoStats: (st, f, pop) => `${st} | Feasible: ${f}/${pop}`,
      statusExporting: (fmt) => `Generating .${fmt} export...`,
      statusExported: (fmt, bytes) => `Export .${fmt} ready (${bytes} bytes).`,
      statusExportFail: (fmt, msg) => `Export .${fmt} failed: ${msg}`,
      exportDownloaded: (name, bytes) => `Downloaded ${name} (${bytes} bytes)`,
      statusGate3Done: (id) => `Appended Gate 3 record ${id}.`,
      statusGate3Fail: (msg) => `Gate 3 append failed: ${msg}`,
      statusInitErr: (msg) => `Initialization error: ${msg}`,
      statusConfigLoaded: (name) => `Loaded config: ${name}`,
    },
  };

  const state = {
    lang: "zh-TW",
    version: "0.1.0",
    spec: null,
    configs: [],
    solveData: null,
    mcData: null,
    sensData: null,
    adviseData: null,
    paretoData: null,
  };

  function el(id) {
    return document.getElementById(id);
  }

  function t(key) {
    const dict = I18N[state.lang] || I18N["zh-TW"];
    return dict[key] !== undefined ? dict[key] : I18N.en[key];
  }

  function escapeHtml(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function setStatus(msg, isError) {
    const node = el("statusBanner");
    node.textContent = msg;
    node.style.color = isError ? "#ef4444" : "#94a3b8";
  }

  function populateConfigSelect(selectedValue) {
    const sel = el("configSelect");
    const opts = [{ value: "__sample__", label: t("sampleOption") }];
    for (const c of state.configs) {
      opts.push({ value: c.filename, label: c.filename });
    }
    sel.innerHTML = opts
      .map((o) => `<option value="${escapeHtml(o.value)}">${escapeHtml(o.label)}</option>`)
      .join("");
    if (selectedValue && opts.some((o) => o.value === selectedValue)) {
      sel.value = selectedValue;
    } else {
      sel.value = "__sample__";
    }
  }

  function applyLanguage(lang) {
    state.lang = lang === "en" ? "en" : "zh-TW";
    document.documentElement.lang = state.lang === "en" ? "en" : "zh-Hant";
    document.title = t("docTitle");
    document.querySelectorAll("[data-i18n]").forEach((node) => {
      const key = node.getAttribute("data-i18n");
      const val = t(key);
      if (typeof val === "string") {
        node.textContent = val;
      }
    });
    const healthBadge = el("healthBadge");
    if (healthBadge.classList.contains("pass")) {
      healthBadge.textContent = t("healthReady")(state.version);
    } else if (healthBadge.classList.contains("fail")) {
      healthBadge.textContent = t("healthErr");
    }
    populateConfigSelect(el("configSelect").value || "__sample__");
    if (state.solveData) renderSolve(state.solveData);
    if (state.mcData) renderMonteCarlo(state.mcData);
    if (state.sensData && state.adviseData) {
      renderSensitivityAndAdvise(state.sensData, state.adviseData);
    }
    if (state.paretoData) renderPareto(state.paretoData);
  }

  async function apiJson(url, options) {
    const resp = await fetch(url, options);
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.detail || data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  function syncInputsFromSpec(spec) {
    if (!spec) return;
    el("inName").value = spec.name || "";
    el("inSpan").value = spec.wing.span_m;
    el("inAr").value = spec.wing.aspect_ratio;
    el("inTaper").value = spec.wing.taper_ratio;
    el("inVcr").value = spec.mission.v_cruise_ms;
    el("inPayload").value = spec.mission.payload_kg;
    el("inTemp").value = spec.mission.temperature_c;
    el("inRh").value = spec.mission.relative_humidity_pct;
    el("inCapAh").value = spec.battery.capacity_ah;
    el("inSparOdMm").value = (spec.structure.spar_od_m * 1000).toFixed(2);
    el("inCaliber").value = spec.mission.caliber_mode === "bom" ? "bom" : "limit";
    el("specJsonEditor").value = JSON.stringify(spec, null, 2);
  }

  function buildSpecFromInputs() {
    let base = state.spec ? JSON.parse(JSON.stringify(state.spec)) : null;
    try {
      const parsed = JSON.parse(el("specJsonEditor").value);
      if (parsed && parsed.wing) {
        base = parsed;
      }
    } catch (_err) {
      // Keep previous spec if JSON editor has temporary syntax edits
    }
    if (!base) return null;
    base.name = el("inName").value.trim() || base.name;
    base.wing.span_m = parseFloat(el("inSpan").value);
    base.wing.aspect_ratio = parseFloat(el("inAr").value);
    base.wing.taper_ratio = parseFloat(el("inTaper").value);
    base.mission.v_cruise_ms = parseFloat(el("inVcr").value);
    base.mission.payload_kg = parseFloat(el("inPayload").value);
    base.mission.temperature_c = parseFloat(el("inTemp").value);
    base.mission.relative_humidity_pct = parseFloat(el("inRh").value);
    base.battery.capacity_ah = parseFloat(el("inCapAh").value);
    base.structure.spar_od_m = parseFloat(el("inSparOdMm").value) / 1000.0;
    state.spec = base;
    el("specJsonEditor").value = JSON.stringify(base, null, 2);
    return base;
  }

  function setupCanvas(id) {
    const c = el(id);
    const ctx = c.getContext("2d");
    ctx.clearRect(0, 0, c.width, c.height);
    return { ctx, w: c.width, h: c.height };
  }

  function drawAxes(ctx, w, h, pad, xLabel, yLabel, xMin, xMax, yMin, yMax) {
    ctx.strokeStyle = "#2a3a58";
    ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
      const gy = pad.t + (h - pad.t - pad.b) * (i / 4);
      ctx.beginPath();
      ctx.moveTo(pad.l, gy);
      ctx.lineTo(w - pad.r, gy);
      ctx.stroke();
      const val = yMax - (yMax - yMin) * (i / 4);
      ctx.fillStyle = "#94a3b8";
      ctx.font = "11px monospace";
      ctx.fillText(val.toFixed(1), 4, gy + 4);
    }
    for (let i = 0; i <= 4; i++) {
      const gx = pad.l + (w - pad.l - pad.r) * (i / 4);
      ctx.beginPath();
      ctx.moveTo(gx, pad.t);
      ctx.lineTo(gx, h - pad.b);
      ctx.stroke();
      const val = xMin + (xMax - xMin) * (i / 4);
      ctx.fillStyle = "#94a3b8";
      ctx.font = "11px monospace";
      ctx.fillText(val.toFixed(1), gx - 12, h - pad.b + 14);
    }
    ctx.fillStyle = "#cbd5e1";
    ctx.font = '11px "Segoe UI", "Microsoft JhengHei", sans-serif';
    ctx.fillText(xLabel, w / 2 - 28, h - 4);
    ctx.fillText(yLabel, 6, 14);
  }

  function mapX(v, xMin, xMax, pad, w) {
    return pad.l + ((v - xMin) / Math.max(xMax - xMin, 1e-9)) * (w - pad.l - pad.r);
  }
  function mapY(v, yMin, yMax, pad, h) {
    return h - pad.b - ((v - yMin) / Math.max(yMax - yMin, 1e-9)) * (h - pad.t - pad.b);
  }

  function renderSolve(data) {
    state.solveData = data;
    const bundle = data.limit ? data.limit : data;
    const cards = [
      [t("kpiOew"), `${bundle.mass.oew_kg.toFixed(3)} kg`],
      [t("kpiWact"), `${bundle.mass.w_act_kg.toFixed(3)} kg`],
      [t("kpiVs"), `${bundle.aerodynamics.v_stall_ms.toFixed(2)} m/s`],
      [t("kpiLd"), bundle.aerodynamics.l_over_d.toFixed(2)],
      [t("kpiSm"), `${(bundle.stability.sm_c1 * 100).toFixed(2)} %`],
      [t("kpiTreal"), `${bundle.propulsion.t_real_min.toFixed(1)} min`],
      [t("kpiSfSpar"), bundle.structures.sf_spar.toFixed(2)],
      [t("kpiSfSkin90"), bundle.structures.sf_skin_90.toFixed(2)],
      [t("kpiTaint"), bundle.taint_pct != null ? `${bundle.taint_pct.toFixed(1)} %` : "N/A"],
    ];
    el("kpiGrid").innerHTML = cards
      .map(
        ([k, v]) =>
          `<div class="kpi-card"><div class="k-label">${escapeHtml(k)}</div><div class="k-val">${escapeHtml(v)}</div></div>`
      )
      .join("");

    const allChecks = [...bundle.redlines.hard_checks, ...bundle.redlines.diagnostic_checks];
    el("redlinesBody").innerHTML = allChecks
      .map((c) => {
        const cls = c.status === "PASS" ? "pass" : c.status === "WARN" ? "warn" : "fail";
        return `<tr>
          <td>${escapeHtml(c.tier)}</td>
          <td class="mono">${escapeHtml(c.symbol)}</td>
          <td>${escapeHtml(c.name)}</td>
          <td class="mono">${c.value.toFixed(4)} ${escapeHtml(c.unit)}</td>
          <td class="mono">${escapeHtml(c.threshold)}</td>
          <td class="mono">${c.margin.toFixed(4)}</td>
          <td><span class="badge ${cls}">${escapeHtml(c.status)}</span></td>
        </tr>`;
      })
      .join("");

    drawVnChart(bundle);
    drawSchrenkChart(bundle);
    if (data.constraints) {
      drawTwWsChart(data.constraints);
    }
  }

  function drawVnChart(bundle) {
    const { ctx, w, h } = setupCanvas("vnChart");
    const pts = (bundle.loads && bundle.loads.vn_points) || [];
    if (!pts.length) return;
    const pad = { l: 44, r: 14, t: 22, b: 30 };
    const xs = pts.map((p) => p.v_eas_ms);
    const ys = pts.flatMap((p) => [p.n_ult_pos, p.n_ult_neg, p.n_limit_pos, p.n_limit_neg]);
    const xMin = 0;
    const xMax = Math.max(...xs) * 1.08;
    const yMin = Math.min(...ys) * 1.15;
    const yMax = Math.max(...ys) * 1.15;
    drawAxes(ctx, w, h, pad, "V_EAS (m/s)", "n (G)", xMin, xMax, yMin, yMax);
    const plot = (key, color, dash) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.setLineDash(dash);
      ctx.beginPath();
      pts.forEach((p, idx) => {
        const px = mapX(p.v_eas_ms, xMin, xMax, pad, w);
        const py = mapY(p[key], yMin, yMax, pad, h);
        if (idx === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.stroke();
      ctx.setLineDash([]);
    };
    plot("n_limit_pos", "#38bdf8", []);
    plot("n_limit_neg", "#38bdf8", []);
    plot("n_ult_pos", "#f59e0b", [5, 4]);
    plot("n_ult_neg", "#f59e0b", [5, 4]);
  }

  function drawTwWsChart(cd) {
    const { ctx, w, h } = setupCanvas("twWsChart");
    const xs = cd.ws_grid_pa || [];
    if (!xs.length) return;
    const pad = { l: 44, r: 14, t: 22, b: 30 };
    const allY = [
      ...cd.curves.cruise,
      ...cd.curves.climb,
      ...cd.curves.turn,
      ...cd.curves.takeoff_roll,
      cd.operating_point[1],
    ];
    const xMin = Math.min(...xs);
    const xMax = Math.max(...xs);
    const yMin = 0;
    const yMax = Math.min(1.5, Math.max(...allY) * 1.15);
    drawAxes(ctx, w, h, pad, "W/S (Pa)", "T/W", xMin, xMax, yMin, yMax);
    const palette = { cruise: "#38bdf8", climb: "#22c55e", turn: "#f59e0b", takeoff_roll: "#a855f7" };
    for (const [k, arr] of Object.entries(cd.curves)) {
      ctx.strokeStyle = palette[k] || "#e2e8f0";
      ctx.lineWidth = 2;
      ctx.beginPath();
      xs.forEach((xv, i) => {
        const px = mapX(xv, xMin, xMax, pad, w);
        const py = mapY(Math.min(yMax, arr[i]), yMin, yMax, pad, h);
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.stroke();
    }
    if (cd.ws_stall_pa >= xMin && cd.ws_stall_pa <= xMax) {
      const sx = mapX(cd.ws_stall_pa, xMin, xMax, pad, w);
      ctx.strokeStyle = "#ef4444";
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(sx, pad.t);
      ctx.lineTo(sx, h - pad.b);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    const [opWs, opTw] = cd.operating_point;
    const ox = mapX(opWs, xMin, xMax, pad, w);
    const oy = mapY(Math.min(yMax, opTw), yMin, yMax, pad, h);
    ctx.fillStyle = "#22c55e";
    ctx.beginPath();
    ctx.arc(ox, oy, 5, 0, Math.PI * 2);
    ctx.fill();
  }

  function drawSchrenkChart(bundle) {
    const { ctx, w, h } = setupCanvas("schrenkChart");
    const sch = bundle.loads && bundle.loads.schrenk;
    if (!sch || !sch.y_stations_m.length) return;
    const ys = sch.y_stations_m;
    const pad = { l: 46, r: 14, t: 22, b: 30 };
    const xMin = 0;
    const xMax = Math.max(...ys);
    const yMax = Math.max(...sch.shear_n, ...sch.moment_nm) * 1.1;
    drawAxes(ctx, w, h, pad, "y (m)", t("axisForceMoment"), xMin, xMax, 0, yMax);
    const plot = (arr, color) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ys.forEach((yv, i) => {
        const px = mapX(yv, xMin, xMax, pad, w);
        const py = mapY(arr[i], 0, yMax, pad, h);
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.stroke();
    };
    plot(sch.shear_n, "#38bdf8");
    plot(sch.moment_nm, "#f59e0b");
  }

  function renderMonteCarlo(data) {
    state.mcData = data;
    const sum = data.summary;
    el("mcStatsText").textContent = t("mcStats")(
      sum.n_samples,
      (sum.redline_pass_rate * 100).toFixed(1),
      sum.elapsed_s.toFixed(3),
      sum.voltage_collapse_count
    );

    const sel = el("mcKpiSelect");
    const keys = Object.keys(data.histograms || {});
    const prev = sel.value;
    sel.innerHTML = keys
      .map((k) => `<option value="${escapeHtml(k)}">${escapeHtml(k)}</option>`)
      .join("");
    if (prev && keys.includes(prev)) sel.value = prev;
    if (keys.length) drawMcChart(sel.value);
  }

  function drawMcChart(kpi) {
    const { ctx, w, h } = setupCanvas("mcChart");
    if (!state.mcData) return;
    const hist = state.mcData.histograms[kpi];
    const stats = state.mcData.summary.kpis[kpi];
    if (!hist || !stats) return;
    const pad = { l: 44, r: 14, t: 22, b: 30 };
    const edges = hist.edges;
    const counts = hist.counts;
    const xMin = edges[0];
    const xMax = edges[edges.length - 1];
    const yMax = Math.max(1, ...counts) * 1.15;
    drawAxes(ctx, w, h, pad, kpi, t("axisCount"), xMin, xMax, 0, yMax);
    counts.forEach((c, i) => {
      const x0 = mapX(edges[i], xMin, xMax, pad, w);
      const x1 = mapX(edges[i + 1], xMin, xMax, pad, w);
      const y0 = mapY(c, 0, yMax, pad, h);
      const yb = mapY(0, 0, yMax, pad, h);
      ctx.fillStyle = "rgba(56,189,248,0.65)";
      ctx.fillRect(x0 + 1, y0, Math.max(1, x1 - x0 - 2), yb - y0);
    });
    [
      ["P5", stats.p5, "#f59e0b"],
      ["P50", stats.p50, "#22c55e"],
      ["P95", stats.p95, "#ef4444"],
    ].forEach(([lbl, v, col]) => {
      if (!Number.isFinite(v)) return;
      const vx = mapX(v, xMin, xMax, pad, w);
      ctx.strokeStyle = col;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(vx, pad.t);
      ctx.lineTo(vx, h - pad.b);
      ctx.stroke();
      ctx.fillStyle = col;
      ctx.font = "11px monospace";
      ctx.fillText(`${lbl}=${v.toFixed(2)}`, vx + 3, pad.t + 12);
    });
  }

  function renderSensitivityAndAdvise(sensData, advData) {
    state.sensData = sensData;
    state.adviseData = advData;
    const { ctx, w, h } = setupCanvas("tornadoChart");
    const bars = (sensData.tornado.bars || []).slice(0, 8);
    if (bars.length) {
      const base = sensData.tornado.base_val;
      const vals = bars.flatMap((b) => [b.low_val, b.high_val, base]).filter(Number.isFinite);
      const vMin = Math.min(...vals) * 0.98;
      const vMax = Math.max(...vals) * 1.02;
      const pad = { l: 120, r: 16, t: 18, b: 24 };
      const bx = mapX(base, vMin, vMax, pad, w);
      ctx.strokeStyle = "#94a3b8";
      ctx.beginPath();
      ctx.moveTo(bx, pad.t);
      ctx.lineTo(bx, h - pad.b);
      ctx.stroke();
      const rowH = (h - pad.t - pad.b) / bars.length;
      bars.forEach((b, i) => {
        const y = pad.t + i * rowH + 3;
        const bh = Math.max(8, rowH - 6);
        const lx = mapX(b.low_val, vMin, vMax, pad, w);
        const hx = mapX(b.high_val, vMin, vMax, pad, w);
        ctx.fillStyle = "#ef4444";
        ctx.fillRect(Math.min(lx, bx), y, Math.abs(bx - lx), bh);
        ctx.fillStyle = "#22c55e";
        ctx.fillRect(Math.min(hx, bx), y, Math.abs(bx - hx), bh);
        ctx.fillStyle = "#cbd5e1";
        ctx.font = "11px monospace";
        ctx.fillText(b.parameter.slice(0, 16), 4, y + bh * 0.75);
      });
    }

    const items = advData.items || [];
    el("adviseList").innerHTML = items.length
      ? items
          .map(
            (it) =>
              `<div style="margin-bottom:8px;"><strong>[${escapeHtml(it.severity)}] ${escapeHtml(it.id)}</strong> (${escapeHtml(it.kpi_symbol)}): ${escapeHtml(it.message)}</div>`
          )
          .join("")
      : `<div class="status-line">${escapeHtml(t("adviseEmpty"))}</div>`;
  }

  function renderPareto(par) {
    state.paretoData = par;
    el("paretoStatusText").textContent = t("paretoStats")(par.status, par.feasible_count, par.pop_size);
    const { ctx, w, h } = setupCanvas("paretoChart");
    const pts = par.frontier || [];
    if (!pts.length) return;
    const xs = pts.map((p) => p.kpis.oew_kg);
    const ys = pts.map((p) => p.kpis.t_real_min).filter(Number.isFinite);
    if (!ys.length) return;
    const pad = { l: 46, r: 14, t: 22, b: 30 };
    const xMin = Math.min(...xs) * 0.97;
    const xMax = Math.max(...xs) * 1.03;
    const yMin = Math.min(...ys) * 0.97;
    const yMax = Math.max(...ys) * 1.03;
    drawAxes(ctx, w, h, pad, "OEW (kg)", "t_real (min)", xMin, xMax, yMin, yMax);
    pts.forEach((p) => {
      if (!Number.isFinite(p.kpis.t_real_min)) return;
      const px = mapX(p.kpis.oew_kg, xMin, xMax, pad, w);
      const py = mapY(p.kpis.t_real_min, yMin, yMax, pad, h);
      ctx.fillStyle = p.feasible ? "#22c55e" : "#f59e0b";
      ctx.beginPath();
      ctx.arc(px, py, 4.5, 0, Math.PI * 2);
      ctx.fill();
    });
  }

  async function refreshGate3() {
    const data = await apiJson("/api/gate3");
    const entries = data.entries || [];
    el("gate3Body").innerHTML = entries
      .map(
        (e) => `<tr>
          <td class="mono">${escapeHtml(e.id)}</td>
          <td class="mono">${escapeHtml(e.config_id)}</td>
          <td>${escapeHtml(e.kpi || "-")}</td>
          <td class="mono">${e.predicted.toFixed(4)}</td>
          <td class="mono">${e.measured.toFixed(4)}</td>
          <td class="mono">${e.k_cal != null ? e.k_cal.toFixed(4) : "1.0000"}</td>
          <td>${escapeHtml(e.status)}</td>
          <td>${escapeHtml(e.notes || "-")}</td>
        </tr>`
      )
      .join("");
  }

  async function runSolve() {
    const spec = buildSpecFromInputs();
    const mode = el("inMode").value;
    const caliber = el("inCaliber").value;
    setStatus(t("statusRunningSolve"), false);
    const data = await apiJson("/api/solve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ spec, mode, caliber }),
    });
    renderSolve(data);
    setStatus(t("statusSolveDone")(mode, caliber), false);
  }

  async function runMc() {
    const btn = el("mcRunBtn");
    btn.disabled = true;
    try {
      const spec = buildSpecFromInputs();
      const mode = el("inMode").value;
      const caliber = el("inCaliber").value;
      const mcMode = mode === "L0" ? "L0" : "L1";
      setStatus(t("statusRunningMc"), false);
      const data = await apiJson("/api/montecarlo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ spec, n_samples: 5000, seed: 42, mode: mcMode, caliber }),
      });
      renderMonteCarlo(data);
      setStatus(t("statusMcDone")(data.summary.n_samples, data.summary.elapsed_s.toFixed(3)), false);
    } catch (err) {
      setStatus(t("statusMcFail")(err.message), true);
    } finally {
      btn.disabled = false;
    }
  }

  async function runSensitivityAndAdvise() {
    const spec = buildSpecFromInputs();
    const mode = el("inMode").value;
    const caliber = el("inCaliber").value;
    const analMode = mode === "L0" ? "L0" : "L1";
    setStatus(t("statusRunningSens"), false);
    const [sensData, advData] = await Promise.all([
      apiJson("/api/sensitivity", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ spec, kpi: "t_real_min", mode: analMode, caliber }),
      }),
      apiJson("/api/advise", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ spec, mode, caliber, with_tornado: true }),
      }),
    ]);
    renderSensitivityAndAdvise(sensData, advData);
    setStatus(t("statusSensDone"), false);
  }

  async function runPareto() {
    const spec = buildSpecFromInputs();
    const mode = el("inMode").value;
    const caliber = el("inCaliber").value;
    const analMode = mode === "L0" ? "L0" : "L1";
    setStatus(t("statusRunningPareto"), false);
    const par = await apiJson("/api/pareto", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ spec, pop_size: 28, n_generations: 12, seed: 42, mode: analMode, caliber }),
    });
    renderPareto(par);
    setStatus(t("statusParetoDone")(par.status, par.frontier.length), false);
  }

  async function triggerExport(fmt) {
    const spec = buildSpecFromInputs();
    const mode = el("inMode").value;
    const caliber = el("inCaliber").value;
    setStatus(t("statusExporting")(fmt), false);
    const reqBody = fmt === "html" ? { spec, mode, caliber, lang: state.lang } : { spec, mode, caliber };
    const resp = await fetch(`/api/export/${fmt}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(reqBody),
    });
    if (!resp.ok) {
      const errText = await resp.text();
      throw new Error(errText || `Export HTTP ${resp.status}`);
    }
    const blob = await resp.blob();
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = `${spec.name || "vortra_uav"}.${fmt}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(objUrl);
    el("exportStatus").textContent = t("exportDownloaded")(a.download, blob.size);
    setStatus(t("statusExported")(fmt, blob.size), false);
  }

  async function loadSample() {
    const data = await apiJson("/api/sample-spec");
    state.spec = data.spec;
    syncInputsFromSpec(state.spec);
    el("configSelect").value = "__sample__";
  }

  async function loadSelectedConfig(filename) {
    if (!filename || filename === "__sample__") {
      await loadSample();
      return;
    }
    const data = await apiJson(`/api/configs/${encodeURIComponent(filename)}`);
    state.spec = data.spec;
    syncInputsFromSpec(state.spec);
    setStatus(t("statusConfigLoaded")(data.filename), false);
  }

  async function init() {
    el("langToggleBtn").addEventListener("click", () => {
      applyLanguage(state.lang === "zh-TW" ? "en" : "zh-TW");
    });

    el("configSelect").addEventListener("change", async () => {
      try {
        await loadSelectedConfig(el("configSelect").value);
        await runSolve();
      } catch (err) {
        setStatus(t("statusSolveFail")(err.message), true);
      }
    });

    el("loadSampleBtn").addEventListener("click", async () => {
      try {
        await loadSample();
        await runSolve();
      } catch (err) {
        setStatus(err.message, true);
      }
    });

    el("solveBtn").addEventListener("click", async () => {
      try {
        await runSolve();
      } catch (err) {
        setStatus(t("statusSolveFail")(err.message), true);
      }
    });

    el("mcRunBtn").addEventListener("click", runMc);
    el("mcKpiSelect").addEventListener("change", () => drawMcChart(el("mcKpiSelect").value));

    el("sensBtn").addEventListener("click", async () => {
      try {
        await runSensitivityAndAdvise();
      } catch (err) {
        setStatus(t("statusSensFail")(err.message), true);
      }
    });

    el("paretoBtn").addEventListener("click", async () => {
      try {
        await runPareto();
      } catch (err) {
        setStatus(t("statusParetoFail")(err.message), true);
      }
    });

    document.querySelectorAll("[data-export-fmt]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const fmt = btn.getAttribute("data-export-fmt");
        try {
          await triggerExport(fmt);
        } catch (err) {
          setStatus(t("statusExportFail")(fmt, err.message), true);
        }
      });
    });

    el("gate3SubmitBtn").addEventListener("click", async () => {
      try {
        const payload = {
          id: el("g3Id").value.trim(),
          config_id: el("inName").value.trim() || "generic_trainer_180",
          subsystem: el("g3Subsystem").value.trim(),
          kpi: el("g3Kpi").value.trim(),
          predicted: parseFloat(el("g3Pred").value),
          measured: parseFloat(el("g3Meas").value),
          unit: el("g3Unit").value.trim(),
          status: el("g3Status").value,
        };
        await apiJson("/api/gate3", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        await refreshGate3();
        setStatus(t("statusGate3Done")(payload.id), false);
      } catch (err) {
        setStatus(t("statusGate3Fail")(err.message), true);
      }
    });

    try {
      const health = await apiJson("/api/health");
      state.version = health.version || "0.1.0";
      el("healthBadge").className = "badge pass";

      const cfgData = await apiJson("/api/configs");
      state.configs = cfgData.configs || [];

      const urlLang = new URLSearchParams(window.location.search).get("lang");
      const initialLang =
        urlLang === "en" || urlLang === "zh-TW"
          ? urlLang
          : cfgData.default_lang === "en"
            ? "en"
            : "zh-TW";
      applyLanguage(initialLang);

      if (cfgData.default_config) {
        populateConfigSelect(cfgData.default_config);
        await loadSelectedConfig(cfgData.default_config);
      } else {
        populateConfigSelect("__sample__");
        await loadSample();
      }
      await runSolve();
      await refreshGate3();
    } catch (err) {
      el("healthBadge").textContent = t("healthErr");
      el("healthBadge").className = "badge fail";
      setStatus(t("statusInitErr")(err.message), true);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
