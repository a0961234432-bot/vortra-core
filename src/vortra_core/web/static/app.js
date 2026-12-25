(function () {
  "use strict";

  /* ---------------------------------------------------------------
     1. Exact XSS Escape & Utilities (required by regression tests)
     --------------------------------------------------------------- */
  function escapeHtml(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function el(id) {
    return document.getElementById(id);
  }

  function cloneDeep(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
  }

  function getPath(obj, path) {
    return path.split(".").reduce((acc, p) => (acc != null ? acc[p] : undefined), obj);
  }

  function setPath(obj, path, value) {
    const parts = path.split(".");
    let cur = obj;
    for (let i = 0; i < parts.length - 1; i++) {
      if (cur[parts[i]] == null) cur[parts[i]] = {};
      cur = cur[parts[i]];
    }
    cur[parts[parts.length - 1]] = value;
  }

  function toast(msg, kind = "info") {
    const box = el("toastContainer");
    if (!box) return;
    const node = document.createElement("div");
    node.className = `toast ${kind}`;
    node.textContent = msg;
    box.appendChild(node);
    setTimeout(() => node.remove(), 3600);
  }

  /* ---------------------------------------------------------------
     2. Bilingual Dictionary (zh-TW / en)
     --------------------------------------------------------------- */
  const I18N = {
    "zh-TW": {
      pageTitle: "vortra-core 離線工程工作台",
      modeSolve: "Solve 求解",
      modeExplore: "Explore 探索矩陣",
      modeAudit: "Audit 稽核實測",
      btnLoadSample: "載入範例機",
      btnExport: "匯出",
      exportMenuTitle: "離線稽核報告匯出（5 格式）",
      dirtyUnapplied: "有未套用異動",
      optPerSub: "Per-Subsystem",
      caliberBoth: "both 並列",
      solveAuto: "Auto 250ms",
      solveManual: "Manual",
      btnSolve: "執行求解",
      sidebarTitle: "參數快速編輯",
      grpQuick: "常用調參 Quick Tune",
      grpEnv: "任務與環境 Environment",
      grpProp: "推進與電池 Powertrain",
      grpStruct: "結構與尾翼 Airframe",
      lblName: "構型名稱",
      lblSpan: "翼展 Span",
      lblAr: "展弦比 AR",
      lblTaper: "尖削比 Taper",
      lblSweep: "後掠角 Sweep",
      lblVcr: "巡航速度 V_cr",
      lblPayload: "酬載 Payload",
      lblTemp: "溫度 Temp",
      lblRh: "相對濕度 RH",
      lblMtowLimit: "MTOW 上限",
      lblAlt: "飛行海拔",
      lblCapAh: "電池容量",
      lblDcir: "內阻 DCIR",
      lblThrust: "靜推力",
      lblEtaP: "螺旋槳效率",
      lblSparOd: "大樑外徑 OD",
      lblSparT: "大樑壁厚 t",
      lblArmH: "平尾力臂 l_h",
      lblFuseLen: "機身長度",
      btnFullSpec: "完整 12 子系統與 BOM 編輯器",
      yamlDropHint: "拖放 .yaml 檔至此匯入",
      btnYamlImport: "匯入 YAML",
      btnYamlExport: "下載 YAML",
      hdrPlanform: "2D 參數化平面幾何與靜穩定標記",
      subPlanform: "Hover 或鍵盤 Tab 檢視元件尺寸、CG / AC / NP 與靜穩定裕度",
      planformDefaultHint: "移動滑鼠至機翼、機身、水平尾翼、垂直尾翼或 CG / AC / NP 標記以檢視即時幾何數值。",
      hdrAdvisories: "診斷建議 Advisories",
      subAdvisories: "來自後端 /api/advise 敏感度槓桿分析",
      btnGoSens: "前往敏感度",
      advisePlaceholder: "點擊「敏感度與診斷建議」取得後端改善槓桿。",
      adviseEmpty: "目前無開放改善建議。",
      chartVn: "ASTM F3116-24 V-n 包線",
      chartTwWs: "推重比–翼負荷 T/W–W/S",
      chartSchrenk: "Schrenk 10 站位剪力/彎矩",
      btnMc: "執行 5,000 次蒙地卡羅",
      btnSens: "敏感度與診斷建議",
      btnPareto: "執行 Pareto NSGA-II",
      btnMatrix: "更新比較矩陣與紅隊",
      liveBackendHint: "真實後端 float64 向量化計算",
      chartMc: "蒙地卡羅分佈 Monte Carlo",
      chartTornado: "龍捲風敏感度 Tornado",
      chartPareto: "柏拉圖前沿 Pareto Frontier",
      notRunYet: "尚未執行",
      btnApplyPareto: "套用此組態",
      paretoHint: "點擊任一前沿散點以預覽並套用設計變數",
      hdrMatrix: "多構型比較矩陣（/api/matrix）",
      subMatrix: "將當前構型與 data_dir 中其他 YAML 設定檔並列比較",
      thCfg: "構型",
      thStatus: "狀態",
      hdrRedteam: "紅隊極端情境壓力測試 Red-Team Scenarios (S0–S6b)",
      subRedteam: "高溫、增阻、粗糙度與電池壓降下的 7 項耦合情境",
      thScenario: "極端情境",
      hdrFidelity: "子系統獨立保真度切換器",
      subFidelity: "切換即切為 Per-Subsystem 模式呼叫後端；缺外部實測將報錯提示",
      hdrTaint: "Taint Tracking % 來源汙染權重",
      subTaint: "依後端敏感度加權計算未實測風險佔比",
      hdrBibkey: "RAG Provenance & BibKey 公式出處",
      btnExpandAll: "展開/收合",
      hdrRedlines: "硬紅線與診斷目標（點擊列跳轉高亮圖表門檻）",
      subRedlines: "Hard Redlines 決定 Pareto 可行域；Diagnostic 僅作工程警示",
      thTier: "層級",
      thName: "項目名稱",
      thValue: "數值",
      thThreshold: "門檻",
      thMargin: "餘裕",
      thLinkedChart: "關聯圖表",
      hdrGate3: "Gate 3 附加型實測日誌（Append-Only）",
      subGate3: "寫入外部 gate3_logs.jsonl；|k_cal - 1| > 15% 亮漂移警示，禁止覆寫既有 ID",
      g3Sub: "子系統",
      g3Unit: "單位",
      g3Pred: "預測值 Predicted",
      g3Meas: "實測值 Measured",
      g3Status: "狀態",
      btnGate3Append: "附加 Gate 3 紀錄",
      g3ThPred: "預測值",
      g3ThMeas: "實測值",
      g3ThNotes: "備註",
      modalTitle: "完整 12 子系統與 BOM 視覺化編輯器（零原始 JSON）",
      modalSub: "友善工程單位顯示，送出求解與下載 YAML 時換算為精確 SI float64",
      btnClose: "關閉",
      btnApplySolve: "套用並重算",
      statusRunningSolve: "求解中...",
      statusSolveDone: (mode, cal, name) => `求解完成 (${mode} / ${cal}) — ${name}`,
      statusSolveFail: (err) => `求解失敗：${err}`,
      statusRunningMc: "執行 5,000 次蒙地卡羅模擬中...",
      statusMcDone: (n, elapsed) => `蒙地卡羅完成：${n.toLocaleString()} 次（耗時 ${elapsed} s）`,
      statusMcFail: (err) => `蒙地卡羅失敗：${err}`,
      statusRunningSens: "執行 Tornado 敏感度與診斷建議中...",
      statusSensDone: "敏感度與診斷建議更新完成",
      statusSensFail: (err) => `敏感度失敗：${err}`,
      statusRunningPareto: "執行 Pareto NSGA-II 最佳化中...",
      statusParetoDone: (st, n) => `Pareto 完成：${st}（${n} 個前沿解）`,
      statusParetoFail: (err) => `Pareto 失敗：${err}`,
      statusExporting: (fmt) => `匯出 .${fmt} 中...`,
      statusExported: (fmt, bytes) => `已匯出 .${fmt}（${bytes} bytes）`,
      statusExportFail: (fmt, err) => `匯出 .${fmt} 失敗：${err}`,
      exportDownloaded: (fn, bytes) => `已下載 ${fn} (${bytes} B)`,
      mcStats: (n, p50, passPct, elapsed, col) =>
        `n=${n.toLocaleString()} | p50=${p50} | Pass=${passPct}% | ${elapsed}s | collapse=${col}`,
      paretoStats: (st, feas, pop) => `${st} (${feas}/${pop})`,
      sampleLabel: "合成範例機 (generic_trainer_180)",
      searchPlaceholder: "搜尋參數（例：翼展、RH、大樑）...",
      statusConfigLoaded: (fn) => `已載入組態：${fn}`,
      statusGate3Appended: (id) => `已附加 Gate 3 紀錄：${id}`,
      statusGate3Drift: (id, warn) => `已附加 ${id} — ${warn}`,
      statusGate3Fail: (err) => `Gate 3 寫入失敗：${err}`,
    },
    en: {
      pageTitle: "vortra-core Offline Engineering Workbench",
      modeSolve: "Solve",
      modeExplore: "Explore & Matrix",
      modeAudit: "Audit & Gate 3",
      btnLoadSample: "Load Sample",
      btnExport: "Export",
      exportMenuTitle: "Offline Audit Exports (5 Formats)",
      dirtyUnapplied: "Unapplied edits",
      optPerSub: "Per-Subsystem",
      caliberBoth: "both (Side-by-Side)",
      solveAuto: "Auto 250ms",
      solveManual: "Manual",
      btnSolve: "Run Solve",
      sidebarTitle: "Quick Parameters",
      grpQuick: "Quick Tune",
      grpEnv: "Mission & Environment",
      grpProp: "Propulsion & Battery",
      grpStruct: "Structure & Tail",
      lblName: "Config Name",
      lblSpan: "Wing Span",
      lblAr: "Aspect Ratio",
      lblTaper: "Taper Ratio",
      lblSweep: "Sweep (c/4)",
      lblVcr: "Cruise Speed",
      lblPayload: "Payload",
      lblTemp: "Temperature",
      lblRh: "Rel. Humidity",
      lblMtowLimit: "MTOW Limit",
      lblAlt: "Altitude",
      lblCapAh: "Battery Cap",
      lblDcir: "Pack DCIR",
      lblThrust: "Static Thrust",
      lblEtaP: "Prop Eff. η_p",
      lblSparOd: "Spar OD",
      lblSparT: "Spar Wall t",
      lblArmH: "Tail Arm l_h",
      lblFuseLen: "Fuselage Len",
      btnFullSpec: "Full 12-Subsystem & BOM Editor",
      yamlDropHint: "Drop .yaml file to import",
      btnYamlImport: "Import YAML",
      btnYamlExport: "Download YAML",
      hdrPlanform: "2D Parametric Planform & Stability Markers",
      subPlanform: "Hover or Tab components to inspect geometry, CG / AC / NP & SM%",
      planformDefaultHint: "Hover over wing, fuselage, H-tail, V-tail, or CG/AC/NP markers to inspect live geometry.",
      hdrAdvisories: "Diagnostic Advisories",
      subAdvisories: "Sensitivity levers from backend /api/advise",
      btnGoSens: "Open Tornado",
      advisePlaceholder: "Click 'Sensitivity & Advisories' to inspect backend levers.",
      adviseEmpty: "No open advisory levers.",
      chartVn: "ASTM F3116-24 V-n Envelope",
      chartTwWs: "Constraint Diagram T/W–W/S",
      chartSchrenk: "Schrenk 10-Station Shear / Moment",
      btnMc: "Run 5,000 Monte Carlo",
      btnSens: "Sensitivity & Advisories",
      btnPareto: "Run Pareto NSGA-II",
      btnMatrix: "Refresh Matrix & Red-Team",
      liveBackendHint: "Live backend float64 engine",
      chartMc: "Monte Carlo Distribution",
      chartTornado: "Tornado Sensitivity",
      chartPareto: "Pareto Frontier",
      notRunYet: "Not run yet",
      btnApplyPareto: "Apply Candidate",
      paretoHint: "Click a Pareto scatter dot to preview & apply design vars",
      hdrMatrix: "Multi-Config Matrix (/api/matrix)",
      subMatrix: "Compares live spec against other YAML configs in data_dir",
      thCfg: "Config",
      thStatus: "Status",
      hdrRedteam: "Red-Team Stress Scenarios (S0–S6b)",
      subRedteam: "7 coupled stress cases across temp, drag, roughness & cell sag",
      thScenario: "Scenario",
      hdrFidelity: "Per-Subsystem Fidelity Switcher",
      subFidelity: "Switches to Per-Subsystem mode; missing external data raises error",
      hdrTaint: "Taint Tracking % Provenance Risk",
      subTaint: "Sensitivity-weighted unmeasured input share from backend",
      hdrBibkey: "RAG Provenance & BibKey Sources",
      btnExpandAll: "Toggle",
      hdrRedlines: "Hard Redlines & Targets (Click row to highlight chart)",
      subRedlines: "Hard Redlines gate Pareto feasibility; Diagnostic rows advise only",
      thTier: "Tier",
      thName: "Metric",
      thValue: "Value",
      thThreshold: "Limit",
      thMargin: "Margin",
      thLinkedChart: "Chart",
      hdrGate3: "Gate 3 Append-Only Test Log",
      subGate3: "Persists to gate3_logs.jsonl; |k_cal - 1| > 15% warns drift; duplicate ID rejected",
      g3Sub: "Subsystem",
      g3Unit: "Unit",
      g3Pred: "Predicted",
      g3Meas: "Measured",
      g3Status: "Status",
      btnGate3Append: "Append Gate 3 Entry",
      g3ThPred: "Predicted",
      g3ThMeas: "Measured",
      g3ThNotes: "Notes",
      modalTitle: "Full 12-Subsystem & BOM Visual Editor (Zero Raw JSON)",
      modalSub: "Friendly display units converted to exact SI float64 for solve & YAML export",
      btnClose: "Close",
      btnApplySolve: "Apply & Re-Solve",
      statusRunningSolve: "Solving...",
      statusSolveDone: (mode, cal, name) => `Solve complete (${mode} / ${cal}) — ${name}`,
      statusSolveFail: (err) => `Solve failed: ${err}`,
      statusRunningMc: "Running 5,000 Monte Carlo samples...",
      statusMcDone: (n, elapsed) => `Monte Carlo done: ${n.toLocaleString()} runs in ${elapsed} s`,
      statusMcFail: (err) => `Monte Carlo failed: ${err}`,
      statusRunningSens: "Running Tornado sensitivity & advisories...",
      statusSensDone: "Sensitivity & advisories updated",
      statusSensFail: (err) => `Sensitivity failed: ${err}`,
      statusRunningPareto: "Running Pareto NSGA-II...",
      statusParetoDone: (st, n) => `Pareto complete: ${st} (${n} frontier points)`,
      statusParetoFail: (err) => `Pareto failed: ${err}`,
      statusExporting: (fmt) => `Exporting .${fmt}...`,
      statusExported: (fmt, bytes) => `Exported .${fmt} (${bytes} bytes)`,
      statusExportFail: (fmt, err) => `Export .${fmt} failed: ${err}`,
      exportDownloaded: (fn, bytes) => `Downloaded ${fn} (${bytes} B)`,
      mcStats: (n, p50, passPct, elapsed, col) =>
        `n=${n.toLocaleString()} | p50=${p50} | Pass=${passPct}% | ${elapsed}s | collapse=${col}`,
      paretoStats: (st, feas, pop) => `${st} (${feas}/${pop})`,
      sampleLabel: "Synthetic Sample (generic_trainer_180)",
      searchPlaceholder: "Search parameters (e.g. span, RH, spar)...",
      statusConfigLoaded: (fn) => `Loaded config: ${fn}`,
      statusGate3Appended: (id) => `Appended Gate 3 entry: ${id}`,
      statusGate3Drift: (id, warn) => `Appended ${id} — ${warn}`,
      statusGate3Fail: (err) => `Gate 3 append failed: ${err}`,
    },
  };

  /* ---------------------------------------------------------------
     3. Full 12-Subsystem Schema (Zero Raw JSON)
     --------------------------------------------------------------- */
  const SPEC_SCHEMA = [
    { id: "mission", labelZh: "mission 任務", labelEn: "mission", fields: [
      ["v_stall_req_ms", "失速需求 V_stall_req", "m/s", 1, 0.2],
      ["v_cruise_ms", "巡航速度 V_cr", "m/s", 1, 0.5],
      ["v_dive_ratio", "俯衝比 V_d/V_cr", "-", 1, 0.05],
      ["oew_max_kg", "空機重上限 OEW_max", "kg", 1, 0.1],
      ["mtow_limit_kg", "MTOW 上限", "kg", 1, 0.2],
      ["endurance_req_min", "航時需求", "min", 1, 1],
      ["roc_target_ms", "爬升率目標 RoC", "m/s", 1, 0.1],
      ["payload_kg", "酬載質量", "kg", 1, 0.1],
      ["payload_x_m", "酬載力臂 x_pl", "m", 1, 0.02],
      ["temperature_c", "環境溫度", "°C", 1, 1],
      ["altitude_m", "飛行海拔", "m", 1, 50],
      ["relative_humidity_pct", "相對濕度 RH", "%", 1, 5],
    ]},
    { id: "wing", labelZh: "wing 主翼", labelEn: "wing", fields: [
      ["span_m", "翼展 Span", "m", 1, 0.05],
      ["aspect_ratio", "展弦比 AR", "-", 1, 0.2],
      ["taper_ratio", "尖削比 Taper", "-", 1, 0.05],
      ["sweep_qc_deg", "1/4弦後掠角", "deg", 1, 1],
      ["ht_ratio", "翼厚比有效係數", "-", 1, 0.02],
      ["eff_mask_m", "機身遮蔽寬度", "m", 1, 0.01],
      ["delta_alpha_nl_deg", "非線性攻角修正", "deg", 1, 0.2],
      ["rib_spacing_m", "翼肋間距", "mm", 1000, 5],
      ["x_spar_m", "大樑站位 x_spar", "m", 1, 0.01],
      ["y_batt_m", "翼內電池站位", "m", 1, 0.05],
    ]},
    { id: "airfoil", labelZh: "airfoil 翼型", labelEn: "airfoil", fields: [
      ["name", "翼型名稱", "-", 1, 0, "text"],
      ["thickness_ratio", "相對厚度 t/c", "%", 100, 0.5],
      ["max_thickness_xc", "最大厚度位置 x/c", "-", 1, 0.02],
      ["cl_max_2d", "2D 最大升力 Cl_max", "-", 1, 0.05],
      ["cm0", "零升力矩係數 Cm0", "-", 1, 0.01],
      ["alpha_0l_deg", "零升攻角 α_0L", "deg", 1, 0.2],
      ["eta_af", "翼型效率 η_af", "-", 1, 0.01],
      ["f_rough", "表面粗糙折減", "-", 1, 0.02],
    ]},
    { id: "flap", labelZh: "flap 襟翼", labelEn: "flap", fields: [
      ["name", "襟翼型式", "-", 1, 0, "text"],
      ["delta_cl_max", "增升 ΔCl_max", "-", 1, 0.05],
      ["mass_kg", "機構增重", "g", 1000, 10],
      ["extra_servos", "額外舵機數", "ea", 1, 1],
      ["deflection_deg", "偏轉角度", "deg", 1, 1],
      ["chord_ratio", "弦長比 c_f/c", "-", 1, 0.02],
    ]},
    { id: "fuselage", labelZh: "fuselage 機身", labelEn: "fuselage", fields: [
      ["width_m", "機身寬度", "mm", 1000, 5],
      ["height_m", "機身高度", "mm", 1000, 5],
      ["length_m", "機身長度", "m", 1, 0.05],
      ["shape", "外形幾何", "-", 1, 0, "text"],
      ["k_taper", "收窄係數 k_taper", "-", 1, 0.01],
      ["k_taper_side", "側視收窄係數", "-", 1, 0.01],
      ["x_w_root_qc_m", "翼根 1/4弦位置", "m", 1, 0.02],
      ["cd_misc", "雜項阻力 Cd_misc", "-", 1, 0.0005],
    ]},
    { id: "tail", labelZh: "tail 尾翼", labelEn: "tail", fields: [
      ["arm_h_m", "平尾力臂 l_h", "m", 1, 0.05],
      ["volume_h", "平尾容積比 V_H", "-", 1, 0.02],
      ["volume_v", "垂尾容積比 V_V", "-", 1, 0.005],
      ["ar_h", "平尾展弦比 AR_h", "-", 1, 0.2],
      ["ar_v", "垂尾展弦比 AR_v", "-", 1, 0.1],
      ["eta_h", "動壓比 η_h", "-", 1, 0.02],
      ["airfoil_name", "尾翼翼型", "-", 1, 0, "text"],
      ["tc_ratio", "厚度比 t/c", "%", 100, 0.5],
      ["eta_af_t", "尾翼效率 η_af_t", "-", 1, 0.01],
      ["cd_t", "尾翼阻力 Cd_t", "-", 1, 0.0002],
    ]},
    { id: "gear", labelZh: "gear 起落架", labelEn: "gear", fields: [
      ["name", "起落架型式", "-", 1, 0, "text"],
      ["mass_kg", "起落架質量", "g", 1000, 10],
      ["mu_asphalt", "柏油摩擦 μ", "-", 1, 0.01],
      ["mu_grass", "草地摩擦 μ", "-", 1, 0.01],
      ["x_main_m", "主輪站位 x_main", "m", 1, 0.02],
      ["z_cg_m", "CG 離地高 z_cg", "m", 1, 0.02],
    ]},
    { id: "propulsion", labelZh: "propulsion 推進", labelEn: "propulsion", fields: [
      ["prop_name", "螺旋槳型號", "-", 1, 0, "text"],
      ["diameter_m", "螺旋槳直徑", "mm", 1000, 5],
      ["pitch_m", "螺旋槳螺距", "mm", 1000, 5],
      ["eta_p", "槳效 η_p", "-", 1, 0.02],
      ["eta_em", "馬達電變效率", "-", 1, 0.02],
      ["static_thrust_n", "靜推力", "N", 1, 1],
      ["rpm_nominal", "額定轉速", "RPM", 1, 200],
      ["avionics_power_w", "航電耗功", "W", 1, 1],
      ["servo_stall_power_w", "舵機堵轉耗功", "W", 1, 2],
    ]},
    { id: "battery", labelZh: "battery 電池", labelEn: "battery", fields: [
      ["name", "電池組名稱", "-", 1, 0, "text"],
      ["capacity_ah", "標稱容量", "Ah", 1, 0.5],
      ["nominal_voltage_v", "標稱電壓", "V", 1, 0.1],
      ["mass_kg", "電池質量", "kg", 1, 0.05],
      ["i_max_a", "最大電流", "A", 1, 5],
      ["dcir_ohm", "直流內阻 DCIR", "mΩ", 1000, 2],
      ["peukert_n", "Peukert 指數 n", "-", 1, 0.01],
      ["dod", "放電深度 DOD", "%", 100, 2],
      ["go_around_ocv_v", "重飛開路電壓", "V", 1, 0.2],
    ]},
    { id: "structure", labelZh: "structure 結構", labelEn: "structure", fields: [
      ["spar_od_m", "大樑外徑 OD", "mm", 1000, 1],
      ["spar_thickness_m", "大樑壁厚 t", "mm", 1000, 0.2],
      ["spar_e_pa", "大樑彈性模數 E", "GPa", 1e-9, 5],
      ["spar_xc_pa", "大樑壓縮許用 σ_c", "MPa", 1e-6, 10],
      ["boom_od_m", "尾管外徑 OD", "mm", 1000, 1],
      ["boom_thickness_m", "尾管壁厚 t", "mm", 1000, 0.2],
      ["boom_length_m", "尾管長度", "m", 1, 0.05],
      ["n_lim_pos", "正向限制載荷 +n", "g", 1, 0.1],
      ["n_lim_neg", "負向限制載荷 -n", "g", 1, 0.1],
      ["sf_ult", "極限安全係數 SF_ult", "-", 1, 0.05],
    ]},
    { id: "cardboard", labelZh: "cardboard 蒙皮", labelEn: "cardboard", fields: [
      ["flute", "楞型 Flute", "-", 1, 0, "text"],
      ["thickness_m", "板材厚度", "mm", 1000, 0.1],
      ["ect_n_per_m", "邊壓強度 ECT", "kN/m", 1e-3, 0.2],
      ["coating_factor", "塗層防潮係數", "-", 1, 0.05],
      ["dbox_area_factor", "D-box 面積係數", "-", 1, 0.005],
      ["seydel_c_s", "Seydel 係數 C_s", "-", 1, 0.1],
    ]},
    { id: "joints", labelZh: "joints 接頭", labelEn: "joints", fields: [
      ["d_pin_m", "插銷/螺栓直徑", "mm", 1000, 0.5],
      ["e_edge_m", "邊距 e", "mm", 1000, 1],
      ["w_tab_m", "耳寬 w", "mm", 1000, 1],
      ["n_bolts", "螺栓數量", "ea", 1, 1],
      ["n_shear", "剪力面數", "-", 1, 1],
      ["cfrp_shear_allow_pa", "複材許用剪應力", "MPa", 1e-6, 5],
      ["cfrp_tens_allow_pa", "複材許用張應力", "MPa", 1e-6, 10],
      ["cfpetg_uts_xy_pa", "列印 XY 強度", "MPa", 1e-6, 2],
      ["cfpetg_uts_z_pa", "列印 Z 層間強度", "MPa", 1e-6, 2],
      ["landing_load_g", "著陸載荷", "g", 1, 0.5],
    ]},
    { id: "bom", labelZh: "BOM 清單", labelEn: "BOM Table", isBom: true },
  ];

  const PARETO_VAR_MAP = {
    span_m: "wing.span_m",
    "wing.span_m": "wing.span_m",
    aspect_ratio: "wing.aspect_ratio",
    "wing.aspect_ratio": "wing.aspect_ratio",
    taper_ratio: "wing.taper_ratio",
    "wing.taper_ratio": "wing.taper_ratio",
    rib_spacing_m: "wing.rib_spacing_m",
    "wing.rib_spacing_m": "wing.rib_spacing_m",
    v_cruise_ms: "mission.v_cruise_ms",
    "mission.v_cruise_ms": "mission.v_cruise_ms",
    spar_od_m: "structure.spar_od_m",
    "structure.spar_od_m": "structure.spar_od_m",
    spar_thickness_m: "structure.spar_thickness_m",
    "structure.spar_thickness_m": "structure.spar_thickness_m",
    boom_od_m: "structure.boom_od_m",
    "structure.boom_od_m": "structure.boom_od_m",
    volume_h: "tail.volume_h",
    "tail.volume_h": "tail.volume_h",
    capacity_ah: "battery.capacity_ah",
    "battery.capacity_ah": "battery.capacity_ah",
    f_rough: "airfoil.f_rough",
    "airfoil.f_rough": "airfoil.f_rough",
  };

  /* ---------------------------------------------------------------
     4. Application State
     --------------------------------------------------------------- */
  const state = {
    lang: "zh-TW",
    theme: "dark",
    mode: "solve",
    caliber: "both",
    autoSolve: true,
    dirty: false,
    spec: null,
    draftSpec: null,
    activeModalTab: "mission",
    availableConfigs: [],
    prevBundle: null,
    solveData: null,
    mcData: null,
    sensData: null,
    adviseData: null,
    paretoData: null,
    selectedParetoPt: null,
    matrixData: null,
    highlightThreshold: null,
    bibExpanded: true,
    version: "0.1.0",
  };

  function t(key) {
    return (I18N[state.lang] && I18N[state.lang][key]) ?? I18N["zh-TW"][key] ?? key;
  }

  function setStatus(msg, isError) {
    const node = el("statusBanner");
    if (!node) return;
    node.textContent = msg;
    node.classList.toggle("is-error", Boolean(isError));
  }

  async function apiJson(url, options) {
    const resp = await fetch(url, options);
    const txt = await resp.text();
    let parsed = null;
    try {
      parsed = JSON.parse(txt);
    } catch (_e) {
      parsed = null;
    }
    if (!resp.ok) {
      const detail = (parsed && (parsed.detail || parsed.error)) || txt || `HTTP ${resp.status}`;
      const err = new Error(String(detail));
      err.status = resp.status;
      err.errorType = parsed && parsed.error_type ? parsed.error_type : "";
      throw err;
    }
    return parsed;
  }

  function getActiveBundle(data) {
    if (!data) return null;
    if (data.limit && data.bom) {
      return state.caliber === "bom" ? data.bom : data.limit;
    }
    return data;
  }

  function getSingleCaliber() {
    return state.caliber === "bom" ? "bom" : "limit";
  }

  function getModePayload() {
    const v = el("inMode") ? el("inMode").value : "L1";
    return v === "" ? null : v;
  }

  function computeBomSummary(spec) {
    const items = (spec && spec.bom_items) || [];
    let estTotal = 0;
    let effTotal = 0;
    let moment = 0;
    const weights = { measured: 0, simulated: 0, literature: 0, assumed: 0 };
    items.forEach((it) => {
      const est = Number(it.est_mass_kg) || 0;
      const m =
        it.measured_mass_kg !== null &&
        it.measured_mass_kg !== undefined &&
        it.measured_mass_kg !== "" &&
        Number.isFinite(Number(it.measured_mass_kg))
          ? Number(it.measured_mass_kg)
          : est;
      const x = Number(it.x_arm_m) || 0;
      estTotal += est;
      effTotal += m;
      moment += m * x;
      const tier = weights[it.provenance] !== undefined ? it.provenance : "assumed";
      weights[tier] += m;
    });
    const fuseLen = (spec && spec.fuselage && spec.fuselage.length_m) || 1.0;
    return { estTotal, effTotal, cgX: effTotal > 0 ? moment / effTotal : fuseLen * 0.36, weights };
  }

  /* ---------------------------------------------------------------
     5. High-DPI Canvas Helpers + Hover Tooltip Registry
     --------------------------------------------------------------- */
  const chartRegistry = {};

  function prepareCanvas(canvas) {
    if (!canvas) return null;
    const parent = canvas.parentElement;
    const rect = parent ? parent.getBoundingClientRect() : { width: 0, height: 0 };
    const w = Math.max(240, Math.floor(rect.width || 420));
    const h = Math.max(180, Math.floor(rect.height || 240));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
      canvas.width = w * dpr;
      canvas.height = h * dpr;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return { ctx, w, h };
  }

  function drawGridAxes(ctx, w, h, pad, xLabel, yLabel, xMin, xMax, yMin, yMax) {
    const cBorder = cssVar("--border-subtle");
    const cAxis = cssVar("--border-strong");
    const cMuted = cssVar("--text-muted");
    const plotW = Math.max(10, w - pad.l - pad.r);
    const plotH = Math.max(10, h - pad.t - pad.b);

    ctx.font = '10px "JetBrains Mono", Consolas, monospace';
    ctx.strokeStyle = cBorder;
    ctx.lineWidth = 1;

    for (let i = 0; i <= 4; i++) {
      const frac = i / 4;
      const x = pad.l + plotW * frac;
      const y = pad.t + plotH * (1 - frac);
      ctx.beginPath();
      ctx.moveTo(x, pad.t);
      ctx.lineTo(x, h - pad.b);
      ctx.stroke();

      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(w - pad.r, y);
      ctx.stroke();

      ctx.fillStyle = cMuted;
      ctx.textAlign = "center";
      ctx.fillText((xMin + (xMax - xMin) * frac).toFixed(1), x, h - pad.b + 13);
      ctx.textAlign = "right";
      ctx.fillText((yMin + (yMax - yMin) * frac).toFixed(1), pad.l - 5, y + 3);
    }

    ctx.strokeStyle = cAxis;
    ctx.strokeRect(pad.l, pad.t, plotW, plotH);

    ctx.fillStyle = cMuted;
    ctx.textAlign = "center";
    ctx.fillText(xLabel, pad.l + plotW / 2, h - 4);
    ctx.save();
    ctx.translate(12, pad.t + plotH / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText(yLabel, 0, 0);
    ctx.restore();

    return {
      mapX: (v) => pad.l + ((v - xMin) / Math.max(1e-9, xMax - xMin)) * plotW,
      mapY: (v) => pad.t + (1 - (v - yMin) / Math.max(1e-9, yMax - yMin)) * plotH,
      invX: (px) => xMin + ((px - pad.l) / Math.max(1, plotW)) * (xMax - xMin),
      plotW,
      plotH,
    };
  }

  function attachChartHover(canvasId, clickHandler) {
    const canvas = el(canvasId);
    if (!canvas || canvas.dataset.hoverBound) return;
    canvas.dataset.hoverBound = "1";
    canvas.addEventListener("mousemove", (ev) => {
      const rect = canvas.getBoundingClientRect();
      const mx = ev.clientX - rect.left;
      const my = ev.clientY - rect.top;
      const tip = chartRegistry[canvasId] ? chartRegistry[canvasId](mx, my) : null;
      const tt = el("chartTooltip");
      if (tip) {
        tt.innerHTML = tip;
        tt.style.display = "block";
        tt.style.left = `${Math.min(window.innerWidth - 270, ev.clientX + 12)}px`;
        tt.style.top = `${Math.min(window.innerHeight - 100, ev.clientY + 12)}px`;
      } else {
        tt.style.display = "none";
      }
    });
    canvas.addEventListener("mouseleave", () => {
      el("chartTooltip").style.display = "none";
      if (chartRegistry[canvasId]) chartRegistry[canvasId](null, null);
    });
    if (clickHandler) canvas.addEventListener("click", clickHandler);
  }

  /* ---------------------------------------------------------------
     6. Rendering: KPIs, 2D Planform SVG, Charts, Advisories, Audit
     --------------------------------------------------------------- */
  function renderKpis(data, prevBundle) {
    const bundle = getActiveBundle(data);
    if (!bundle) return;
    const lim = data.limit || bundle;
    const bom = data.bom || bundle;
    const mission = (state.spec && state.spec.mission) || {};
    const smPct = bundle.stability.sm_c1 * 100;
    const prevSmPct = prevBundle ? prevBundle.stability.sm_c1 * 100 : undefined;

    const defs = [
      { label: "V_stall", val: bundle.aerodynamics.v_stall_ms, lv: lim.aerodynamics.v_stall_ms, bv: bom.aerodynamics.v_stall_ms, pv: prevBundle?.aerodynamics.v_stall_ms, unit: "m/s", fmt: (v) => v.toFixed(2), st: bundle.aerodynamics.v_stall_ms <= (mission.v_stall_req_ms || 12) ? "ok" : "danger", goodDown: true, tier: bundle.fidelity_map.aerodynamics || "L1" },
      { label: "t_real", val: bundle.propulsion.t_real_min, lv: lim.propulsion.t_real_min, bv: bom.propulsion.t_real_min, pv: prevBundle?.propulsion.t_real_min, unit: "min", fmt: (v) => v.toFixed(1), st: bundle.propulsion.t_real_min >= (mission.endurance_req_min || 30) ? "ok" : "warn", goodDown: false, tier: bundle.fidelity_map.propulsion || "L1" },
      { label: "L/D (cruise)", val: bundle.aerodynamics.l_over_d, lv: lim.aerodynamics.l_over_d, bv: bom.aerodynamics.l_over_d, pv: prevBundle?.aerodynamics.l_over_d, unit: "", fmt: (v) => v.toFixed(2), st: bundle.aerodynamics.l_over_d >= 10 ? "ok" : "warn", goodDown: false, tier: bundle.fidelity_map.aerodynamics || "L1" },
      { label: "RoC", val: bundle.propulsion.roc_s0_ms, lv: lim.propulsion.roc_s0_ms, bv: bom.propulsion.roc_s0_ms, pv: prevBundle?.propulsion.roc_s0_ms, unit: "m/s", fmt: (v) => v.toFixed(2), st: bundle.propulsion.roc_s0_ms >= (mission.roc_target_ms || 3) ? "ok" : "warn", goodDown: false, tier: bundle.fidelity_map.propulsion || "L1" },
      { label: "SF_spar", val: bundle.structures.sf_spar, lv: lim.structures.sf_spar, bv: bom.structures.sf_spar, pv: prevBundle?.structures.sf_spar, unit: "", fmt: (v) => v.toFixed(2), st: bundle.structures.sf_spar >= 1.5 ? "ok" : bundle.structures.sf_spar >= 1.0 ? "warn" : "danger", goodDown: false, tier: bundle.fidelity_map.structures || "L1" },
      { label: "SF_skin,90", val: bundle.structures.sf_skin_90, lv: lim.structures.sf_skin_90, bv: bom.structures.sf_skin_90, pv: prevBundle?.structures.sf_skin_90, unit: "", fmt: (v) => v.toFixed(2), st: bundle.structures.sf_skin_90 >= 1.5 ? "ok" : bundle.structures.sf_skin_90 >= 1.0 ? "warn" : "danger", goodDown: false, tier: bundle.fidelity_map.cardboard || "L1" },
      { label: "SM_C1", val: smPct, lv: lim.stability.sm_c1 * 100, bv: bom.stability.sm_c1 * 100, pv: prevSmPct, unit: "%", fmt: (v) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}`, st: smPct >= 8 ? "ok" : smPct >= 5 ? "warn" : "danger", goodDown: false, tier: bundle.fidelity_map.stability || "L1" },
      { label: "OEW / W_act", val: bundle.mass.oew_kg, lv: lim.mass.w_act_kg, bv: bom.mass.w_act_kg, pv: prevBundle?.mass.oew_kg, unit: "kg", fmt: (v) => v.toFixed(2), st: bundle.mass.oew_kg <= (mission.oew_max_kg || 99) ? "ok" : "warn", goodDown: true, tier: "BOM" },
    ];

    el("kpiGrid").innerHTML = defs
      .map((d) => {
        let deltaHtml = `<span class="kpi-delta flat">—</span>`;
        if (d.pv !== undefined && Number.isFinite(d.pv) && Math.abs(d.val - d.pv) > 0.005) {
          const diff = d.val - d.pv;
          const cls = (d.goodDown ? diff < 0 : diff > 0) ? "pos" : "neg";
          deltaHtml = `<span class="kpi-delta ${cls}">${diff > 0 ? "+" : ""}${diff.toFixed(2)}</span>`;
        }
        const dualRow =
          data.limit && data.bom
            ? `<div class="kpi-dual"><span>lim ${escapeHtml(d.fmt(d.lv))}</span><span>bom ${escapeHtml(d.fmt(d.bv))}</span></div>`
            : `<div class="kpi-dual"><span>${escapeHtml(bundle.caliber)}</span><span>${escapeHtml(d.st.toUpperCase())}</span></div>`;
        return `<div class="kpi-card status-${d.st}">
          <div class="kpi-top">
            <span class="kpi-label">${escapeHtml(d.label)}</span>
            <span class="badge ${d.st}">${escapeHtml(d.tier)}</span>
          </div>
          <div class="kpi-val-row">
            <span class="kpi-val">${escapeHtml(d.fmt(d.val))}<span class="kpi-unit">${escapeHtml(d.unit)}</span></span>
            ${deltaHtml}
          </div>
          ${dualRow}
        </div>`;
      })
      .join("");
  }

  function renderPlanformSvg(bundle) {
    const svg = el("planformSvg");
    if (!svg || !bundle || !state.spec) return;
    const spec = state.spec;
    const geo = bundle.geometry;
    const stab = bundle.stability;
    const mass = bundle.mass;

    const cAccent = cssVar("--accent-primary");
    const cInfo = cssVar("--status-info");
    const cOk = cssVar("--status-ok");
    const cWarn = cssVar("--status-warn");
    const cDanger = cssVar("--status-danger");
    const cText = cssVar("--text-primary");
    const cMuted = cssVar("--text-muted");
    const cElev = cssVar("--bg-elevated");
    const cBorder = cssVar("--border-strong");

    const b = spec.wing.span_m || 1.8;
    const taper = spec.wing.taper_ratio || 0.7;
    const sweepDeg = spec.wing.sweep_qc_deg || 0;
    const sweepRad = (sweepDeg * Math.PI) / 180;
    const fLenRaw = (spec.fuselage && spec.fuselage.length_m) || 1.1;
    const fWidRaw = (spec.fuselage && spec.fuselage.width_m) || 0.14;
    const lH = (spec.tail && spec.tail.arm_h_m) || 0.65;
    const arH = (spec.tail && spec.tail.ar_h) || 4.0;
    const cRootRaw = geo.c_r_m || 0.3;
    const cTipRaw = geo.c_t_m || cRootRaw * taper;
    const macRaw = geo.mac_m || 0.3;
    const sH = geo.s_h_m2 || 0.12;
    const bHRaw = Math.sqrt(Math.max(0.01, sH * arH));
    const cHRaw = sH / Math.max(0.1, bHRaw);
    const xRootQcRaw =
      spec.fuselage && spec.fuselage.x_w_root_qc_m != null
        ? Number(spec.fuselage.x_w_root_qc_m)
        : fLenRaw * 0.32;

    const maxExtentX = Math.max(fLenRaw, xRootQcRaw + lH + cHRaw * 0.75);
    const scale = Math.min(440 / Math.max(0.8, maxExtentX), 92 / Math.max(0.5, b * 0.5));
    const cx0 = (640 - maxExtentX * scale) * 0.5;
    const cy = 122;
    const fLen = fLenRaw * scale;
    const fWid = Math.max(14, fWidRaw * scale * 1.15);

    const xRootQc = cx0 + xRootQcRaw * scale;
    const xLeRoot = xRootQc - 0.25 * cRootRaw * scale;
    const xTeRoot = xRootQc + 0.75 * cRootRaw * scale;
    const halfB = b * 0.5 * scale;
    const xTipQc = xRootQc + halfB * Math.tan(sweepRad);
    const xLeTip = xTipQc - 0.25 * cTipRaw * scale;
    const xTeTip = xTipQc + 0.75 * cTipRaw * scale;
    const xTailQc = xRootQc + lH * scale;
    const bH = bHRaw * scale;
    const cH = cHRaw * scale;
    const xSpar = cx0 + ((spec.wing && spec.wing.x_spar_m) || xRootQcRaw) * scale;

    const xCgRaw = (mass.cg_c1_mm || 0) / 1000.0;
    const xAcRaw = xRootQcRaw + (b / 6) * Math.tan(sweepRad);
    const xNpRaw = xLeRoot / scale - cx0 / scale + (stab.x_np_mac || 0.35) * macRaw;
    const xCg = Math.max(cx0 + 12, Math.min(cx0 + fLen - 12, cx0 + xCgRaw * scale));
    const xAc = Math.max(cx0 + 12, Math.min(cx0 + fLen - 12, cx0 + xAcRaw * scale));
    const xNp = Math.max(cx0 + 12, Math.min(cx0 + fLen - 12, xCg + stab.sm_c1 * macRaw * scale));

    const wingPath = `M ${xLeRoot} ${cy - fWid * 0.35} L ${xLeTip} ${cy - halfB} L ${xTeTip} ${cy - halfB} L ${xTeRoot} ${cy - fWid * 0.35} L ${xTeRoot} ${cy + fWid * 0.35} L ${xTeTip} ${cy + halfB} L ${xLeTip} ${cy + halfB} L ${xLeRoot} ${cy + fWid * 0.35} Z`;
    const fusePath = `M ${cx0} ${cy - fWid * 0.35} Q ${cx0 - 16} ${cy} ${cx0} ${cy + fWid * 0.35} L ${cx0 + fLen * 0.55} ${cy + fWid * 0.5} L ${cx0 + fLen} ${cy + fWid * 0.16} L ${cx0 + fLen} ${cy - fWid * 0.16} L ${cx0 + fLen * 0.55} ${cy - fWid * 0.5} Z`;
    const hTailPath = `M ${xTailQc - cH * 0.3} ${cy - fWid * 0.16} L ${xTailQc - cH * 0.15} ${cy - bH * 0.5} L ${xTailQc + cH * 0.55} ${cy - bH * 0.5} L ${xTailQc + cH * 0.65} ${cy + bH * 0.5} L ${xTailQc - cH * 0.15} ${cy + bH * 0.5} L ${xTailQc - cH * 0.3} ${cy + fWid * 0.16} Z`;
    const smPct = stab.sm_c1 * 100;

    const partInfo = {
      wing: `<strong>Main Wing</strong> — Span ${b.toFixed(2)} m · AR ${spec.wing.aspect_ratio.toFixed(2)} · S ${geo.s_w_m2.toFixed(3)} m² · c_r ${(cRootRaw * 1000).toFixed(0)} mm`,
      fuselage: `<strong>Fuselage</strong> — L ${fLenRaw.toFixed(2)} m · W ${(fWidRaw * 1000).toFixed(0)} mm · S_wet ${bundle.aerodynamics.swet_f_m2.toFixed(3)} m²`,
      htail: `<strong>H-Tail</strong> — l_h ${lH.toFixed(2)} m · S_h ${sH.toFixed(3)} m² · V_H ${((spec.tail && spec.tail.volume_h) || 0.5).toFixed(2)}`,
      vtail: `<strong>V-Tail</strong> — S_v ${geo.s_v_m2.toFixed(3)} m² · C_nβ ${stab.c_n_beta.toFixed(3)}`,
      spar: `<strong>Main Spar</strong> — OD ${((spec.structure && spec.structure.spar_od_m) * 1000).toFixed(1)} mm · SF_spar ${bundle.structures.sf_spar.toFixed(2)}`,
      cg: `<strong>CG (C1)</strong> — ${(mass.cg_c1_mm || 0).toFixed(1)} mm · SM_C1 ${smPct >= 0 ? "+" : ""}${smPct.toFixed(1)}% MAC`,
      ac: `<strong>AC</strong> — x_ac ${xAcRaw.toFixed(3)} m · MAC ${macRaw.toFixed(3)} m`,
      np: `<strong>NP</strong> — x_np/MAC ${stab.x_np_mac.toFixed(3)} · SM_C3 ${(stab.sm_c3 * 100).toFixed(1)}%`,
    };
    void xNpRaw;

    svg.innerHTML = `
      <line x1="20" y1="${cy}" x2="620" y2="${cy}" stroke="${cBorder}" stroke-dasharray="4 4" stroke-width="1" />
      <path class="planform-part" data-part="wing" role="button" tabindex="0" aria-label="Main Wing" d="${wingPath}" fill="${cAccent}" fill-opacity="0.20" stroke="${cAccent}" stroke-width="1.4" />
      <line class="planform-part" data-part="spar" role="button" tabindex="0" aria-label="Main Spar" x1="${xSpar}" y1="${cy - halfB * 0.94}" x2="${xSpar}" y2="${cy + halfB * 0.94}" stroke="${cInfo}" stroke-width="2.4" stroke-linecap="round" />
      <path class="planform-part" data-part="htail" role="button" tabindex="0" aria-label="Horizontal Tail" d="${hTailPath}" fill="${cInfo}" fill-opacity="0.18" stroke="${cInfo}" stroke-width="1.3" />
      <path class="planform-part" data-part="fuselage" role="button" tabindex="0" aria-label="Fuselage" d="${fusePath}" fill="${cElev}" stroke="${cBorder}" stroke-width="1.3" />
      <rect class="planform-part" data-part="vtail" role="button" tabindex="0" aria-label="Vertical Tail" x="${xTailQc - 4}" y="${cy - 3.5}" width="${Math.max(18, cH * 0.72)}" height="7" rx="2" fill="${cAccent}" />
      <g class="planform-part" data-part="cg" role="button" tabindex="0" aria-label="Center of Gravity">
        <line x1="${xCg}" y1="${cy}" x2="${xCg - 22}" y2="${cy - 28}" stroke="${cOk}" stroke-width="1" stroke-dasharray="2 2" />
        <circle cx="${xCg}" cy="${cy}" r="5.5" fill="${cOk}" stroke="${cText}" stroke-width="1.2" />
        <text x="${xCg - 24}" y="${cy - 31}" text-anchor="end" fill="${cOk}" font-size="10" font-weight="700" font-family="JetBrains Mono, Consolas, monospace">CG</text>
      </g>
      <g class="planform-part" data-part="ac" role="button" tabindex="0" aria-label="Aerodynamic Center">
        <line x1="${xAc}" y1="${cy}" x2="${xAc - 18}" y2="${cy + 30}" stroke="${cInfo}" stroke-width="1" stroke-dasharray="2 2" />
        <circle cx="${xAc}" cy="${cy}" r="4.5" fill="${cInfo}" stroke="${cText}" stroke-width="1" />
        <text x="${xAc - 20}" y="${cy + 36}" text-anchor="end" fill="${cInfo}" font-size="10" font-weight="700" font-family="JetBrains Mono, Consolas, monospace">AC</text>
      </g>
      <g class="planform-part" data-part="np" role="button" tabindex="0" aria-label="Neutral Point">
        <line x1="${xNp}" y1="${cy}" x2="${xNp + 20}" y2="${cy + 30}" stroke="${smPct >= 5 ? cWarn : cDanger}" stroke-width="1" stroke-dasharray="2 2" />
        <polygon points="${xNp},${cy - 5.5} ${xNp + 5},${cy + 4} ${xNp - 5},${cy + 4}" fill="${smPct >= 5 ? cWarn : cDanger}" stroke="${cText}" stroke-width="1" />
        <text x="${xNp + 22}" y="${cy + 36}" text-anchor="start" fill="${smPct >= 5 ? cWarn : cDanger}" font-size="10" font-weight="700" font-family="JetBrains Mono, Consolas, monospace">NP</text>
      </g>
      <text x="16" y="20" fill="${cMuted}" font-size="10" font-family="JetBrains Mono, Consolas, monospace">TOP-DOWN · NOSE ← · SCALE ${scale.toFixed(0)} px/m</text>
    `;

    svg.querySelectorAll(".planform-part").forEach((node) => {
      const show = () => {
        el("planformHud").firstElementChild.innerHTML = partInfo[node.dataset.part] || "";
      };
      node.addEventListener("mouseenter", show);
      node.addEventListener("focus", show);
    });

    const pill = el("smPill");
    pill.textContent = `SM ${smPct >= 0 ? "+" : ""}${smPct.toFixed(1)}%`;
    pill.className = `badge num ${smPct >= 8 ? "ok" : smPct >= 5 ? "warn" : "danger"}`;
    el("planformMetrics").textContent = `S = ${geo.s_w_m2.toFixed(3)} m² · MAC = ${macRaw.toFixed(3)} m · CG = ${(mass.cg_c1_mm || 0).toFixed(1)} mm`;
  }

  function drawVnChart(bundle) {
    const canvas = el("vnChart");
    const pts = (bundle && bundle.loads && bundle.loads.vn_points) || [];
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p || !pts.length) return null;
      const { ctx, w, h } = p;
      const pad = { l: 42, r: 16, t: 18, b: 30 };
      const xs = pts.map((pt) => pt.v_eas_ms);
      const ys = pts.flatMap((pt) => [pt.n_ult_pos, pt.n_ult_neg, pt.n_limit_pos, pt.n_limit_neg]);
      const xMin = 0;
      const xMax = Math.max(...xs) * 1.08;
      const yMin = Math.min(...ys) * 1.15;
      const yMax = Math.max(...ys) * 1.15;
      const ax = drawGridAxes(ctx, w, h, pad, "V_EAS (m/s)", "n (G)", xMin, xMax, yMin, yMax);
      const cInfo = cssVar("--status-info");
      const cWarn = cssVar("--status-warn");
      const cText = cssVar("--text-primary");

      const plot = (key, color, dash) => {
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.setLineDash(dash);
        ctx.beginPath();
        pts.forEach((pt, idx) => {
          const px = ax.mapX(pt.v_eas_ms);
          const py = ax.mapY(pt[key]);
          if (idx === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        });
        ctx.stroke();
        ctx.setLineDash([]);
      };
      plot("n_limit_pos", cInfo, []);
      plot("n_limit_neg", cInfo, []);
      plot("n_ult_pos", cWarn, [5, 4]);
      plot("n_ult_neg", cWarn, [5, 4]);

      const hi = state.highlightThreshold === "vn";
      el("vnHighlightTag").hidden = !hi;
      if (hi) {
        const vs = bundle.aerodynamics.v_stall_ms;
        ctx.strokeStyle = cWarn;
        ctx.lineWidth = 2;
        ctx.setLineDash([6, 3]);
        ctx.beginPath();
        ctx.moveTo(ax.mapX(vs), pad.t);
        ctx.lineTo(ax.mapX(vs), h - pad.b);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {
        const vH = ax.invX(mx);
        let best = pts[0];
        let bd = Infinity;
        pts.forEach((pt) => {
          const d = Math.abs(pt.v_eas_ms - vH);
          if (d < bd) { bd = d; best = pt; }
        });
        ctx.strokeStyle = cText;
        ctx.globalAlpha = 0.35;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(ax.mapX(best.v_eas_ms), pad.t);
        ctx.lineTo(ax.mapX(best.v_eas_ms), h - pad.b);
        ctx.stroke();
        ctx.globalAlpha = 1;
        return `<strong>${escapeHtml(best.label)} · V=${best.v_eas_ms.toFixed(1)} m/s</strong><br/>Limit: +${best.n_limit_pos.toFixed(2)} / ${best.n_limit_neg.toFixed(2)} G<br/>Ult: +${best.n_ult_pos.toFixed(2)} / ${best.n_ult_neg.toFixed(2)} G`;
      }
      return null;
    };
    chartRegistry.vnChart = draw;
    draw(null, null);
    attachChartHover("vnChart");
    el("vnMeta").textContent = `n_lim: +${bundle.loads.n_design_limit_pos.toFixed(2)} / ${bundle.loads.n_design_limit_neg.toFixed(2)} G · V_s: ${bundle.aerodynamics.v_stall_ms.toFixed(2)} m/s`;
  }

  function drawTwWsChart(cd) {
    const canvas = el("twWsChart");
    const xs = (cd && cd.ws_grid_pa) || [];
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p || !xs.length) return null;
      const { ctx, w, h } = p;
      const pad = { l: 42, r: 16, t: 18, b: 30 };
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
      const ax = drawGridAxes(ctx, w, h, pad, "W/S (Pa)", "T/W", xMin, xMax, yMin, yMax);
      const palette = {
        cruise: cssVar("--status-info"),
        climb: cssVar("--status-ok"),
        turn: cssVar("--status-warn"),
        takeoff_roll: cssVar("--accent-primary"),
      };
      for (const [k, arr] of Object.entries(cd.curves)) {
        ctx.strokeStyle = palette[k] || cssVar("--text-primary");
        ctx.lineWidth = 2;
        ctx.beginPath();
        xs.forEach((xv, i) => {
          const px = ax.mapX(xv);
          const py = ax.mapY(Math.min(yMax, arr[i]));
          if (i === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        });
        ctx.stroke();
      }
      if (cd.ws_stall_pa >= xMin && cd.ws_stall_pa <= xMax) {
        const sx = ax.mapX(cd.ws_stall_pa);
        ctx.strokeStyle = cssVar("--status-danger");
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(sx, pad.t);
        ctx.lineTo(sx, h - pad.b);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      const [opWs, opTw] = cd.operating_point;
      const ox = ax.mapX(opWs);
      const oy = ax.mapY(Math.min(yMax, opTw));
      ctx.fillStyle = cssVar("--status-ok");
      ctx.beginPath();
      ctx.arc(ox, oy, 5.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = cssVar("--text-primary");
      ctx.lineWidth = 1.2;
      ctx.stroke();

      const hi = state.highlightThreshold === "tw";
      el("twHighlightTag").hidden = !hi;
      if (hi) {
        ctx.strokeStyle = cssVar("--status-warn");
        ctx.lineWidth = 2;
        ctx.strokeRect(ox - 9, oy - 9, 18, 18);
      }

      if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {
        const wsH = ax.invX(mx);
        let idx = 0;
        let bd = Infinity;
        xs.forEach((xv, i) => {
          const d = Math.abs(xv - wsH);
          if (d < bd) { bd = d; idx = i; }
        });
        ctx.strokeStyle = cssVar("--text-primary");
        ctx.globalAlpha = 0.35;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(ax.mapX(xs[idx]), pad.t);
        ctx.lineTo(ax.mapX(xs[idx]), h - pad.b);
        ctx.stroke();
        ctx.globalAlpha = 1;
        return `<strong>W/S = ${xs[idx].toFixed(1)} Pa</strong><br/>cruise: ${cd.curves.cruise[idx].toFixed(3)} · climb: ${cd.curves.climb[idx].toFixed(3)}<br/>turn: ${cd.curves.turn[idx].toFixed(3)} · TO: ${cd.curves.takeoff_roll[idx].toFixed(3)}`;
      }
      return null;
    };
    chartRegistry.twWsChart = draw;
    draw(null, null);
    attachChartHover("twWsChart");
    el("twMeta").textContent = `Design Point: W/S = ${cd.operating_point[0].toFixed(1)} Pa · T/W = ${cd.operating_point[1].toFixed(3)}`;
  }

  function drawSchrenkChart(bundle) {
    const canvas = el("schrenkChart");
    const sch = bundle && bundle.loads && bundle.loads.schrenk;
    const ys = (sch && sch.y_stations_m) || [];
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p || !ys.length) return null;
      const { ctx, w, h } = p;
      const pad = { l: 44, r: 16, t: 18, b: 30 };
      const xMin = 0;
      const xMax = Math.max(...ys);
      const yMax = Math.max(1, ...sch.shear_n, ...sch.moment_nm) * 1.12;
      const ax = drawGridAxes(ctx, w, h, pad, "y (m)", "V (N) / M (N·m)", xMin, xMax, 0, yMax);
      const cInfo = cssVar("--status-info");
      const cWarn = cssVar("--status-warn");
      const plot = (arr, color) => {
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ys.forEach((yv, i) => {
          const px = ax.mapX(yv);
          const py = ax.mapY(arr[i]);
          if (i === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        });
        ctx.stroke();
      };
      plot(sch.shear_n, cInfo);
      plot(sch.moment_nm, cWarn);

      const hi = state.highlightThreshold === "schrenk";
      el("schrenkHighlightTag").hidden = !hi;
      if (hi) {
        ctx.fillStyle = cWarn;
        ctx.beginPath();
        ctx.arc(ax.mapX(ys[0]), ax.mapY(sch.moment_nm[0]), 6, 0, Math.PI * 2);
        ctx.fill();
      }

      if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {
        const yH = ax.invX(mx);
        let idx = 0;
        let bd = Infinity;
        ys.forEach((yv, i) => {
          const d = Math.abs(yv - yH);
          if (d < bd) { bd = d; idx = i; }
        });
        ctx.strokeStyle = cssVar("--text-primary");
        ctx.globalAlpha = 0.35;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(ax.mapX(ys[idx]), pad.t);
        ctx.lineTo(ax.mapX(ys[idx]), h - pad.b);
        ctx.stroke();
        ctx.globalAlpha = 1;
        return `<strong>y = ${ys[idx].toFixed(3)} m</strong><br/>Shear V: ${sch.shear_n[idx].toFixed(2)} N<br/>Moment M: ${sch.moment_nm[idx].toFixed(2)} N·m`;
      }
      return null;
    };
    chartRegistry.schrenkChart = draw;
    draw(null, null);
    attachChartHover("schrenkChart");
    if (sch) {
      el("schrenkMeta").textContent = `M_root: ${sch.moment_nm[0].toFixed(2)} N·m · V_root: ${sch.shear_n[0].toFixed(1)} N · δ_tip: ${(sch.tip_deflection_m * 1000).toFixed(1)} mm`;
    }
  }

  function drawMcChart(kpi) {
    const canvas = el("mcChart");
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p) return null;
      const { ctx, w, h } = p;
      if (!state.mcData) {
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("notRunYet"), w / 2, h / 2);
        return null;
      }
      const hist = state.mcData.histograms[kpi];
      const stats = state.mcData.summary.kpis[kpi];
      if (!hist || !stats) return null;
      const pad = { l: 42, r: 16, t: 18, b: 30 };
      const edges = hist.edges;
      const counts = hist.counts;
      const xMin = edges[0];
      const xMax = edges[edges.length - 1];
      const yMax = Math.max(1, ...counts) * 1.15;
      const ax = drawGridAxes(ctx, w, h, pad, kpi, "Count", xMin, xMax, 0, yMax);
      const cAccent = cssVar("--accent-primary");
      counts.forEach((c, i) => {
        const x0 = ax.mapX(edges[i]);
        const x1 = ax.mapX(edges[i + 1]);
        const y0 = ax.mapY(c);
        const yb = ax.mapY(0);
        ctx.fillStyle = cAccent;
        ctx.globalAlpha = 0.72;
        ctx.fillRect(x0 + 1, y0, Math.max(1, x1 - x0 - 2), yb - y0);
      });
      ctx.globalAlpha = 1;
      [
        ["P5", stats.p5, cssVar("--status-warn")],
        ["P50", stats.p50, cssVar("--status-ok")],
        ["P95", stats.p95, cssVar("--status-danger")],
      ].forEach(([lbl, v, col]) => {
        if (!Number.isFinite(v)) return;
        const vx = ax.mapX(v);
        ctx.strokeStyle = col;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(vx, pad.t);
        ctx.lineTo(vx, h - pad.b);
        ctx.stroke();
        ctx.fillStyle = col;
        ctx.font = '700 10px "JetBrains Mono", Consolas, monospace';
        ctx.textAlign = "left";
        ctx.fillText(`${lbl}=${v.toFixed(2)}`, vx + 3, pad.t + 11);
      });

      if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {
        const xH = ax.invX(mx);
        const idx = counts.findIndex((_, i) => xH >= edges[i] && xH <= edges[i + 1]);
        if (idx >= 0) {
          return `<strong>[${edges[idx].toFixed(2)}, ${edges[idx + 1].toFixed(2)}]</strong><br/>Count: ${counts[idx]} / ${state.mcData.summary.n_samples}`;
        }
      }
      return null;
    };
    chartRegistry.mcChart = draw;
    draw(null, null);
    attachChartHover("mcChart");
  }

  function renderMonteCarlo(data) {
    state.mcData = data;
    const sum = data.summary;
    const sel = el("mcKpiSelect");
    const keys = Object.keys(data.histograms || {});
    const prev = sel.value;
    sel.innerHTML = keys
      .map((k) => `<option value="${escapeHtml(k)}">${escapeHtml(k)}</option>`)
      .join("");
    if (prev && keys.includes(prev)) sel.value = prev;
    const activeKpi = sel.value || keys[0];
    const p50 = activeKpi && sum.kpis[activeKpi] ? sum.kpis[activeKpi].p50.toFixed(2) : "—";
    el("mcStatsText").textContent = t("mcStats")(
      sum.n_samples,
      p50,
      (sum.redline_pass_rate * 100).toFixed(1),
      sum.elapsed_s.toFixed(3),
      sum.voltage_collapse_count
    );
    if (activeKpi) drawMcChart(activeKpi);
  }

  function drawTornadoChart() {
    const canvas = el("tornadoChart");
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p) return null;
      const { ctx, w, h } = p;
      if (!state.sensData || !state.sensData.tornado || !state.sensData.tornado.bars.length) {
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("notRunYet"), w / 2, h / 2);
        return null;
      }
      const bars = state.sensData.tornado.bars.slice(0, 8);
      const base = state.sensData.tornado.base_val;
      const vals = bars.flatMap((b) => [b.low_val, b.high_val, base]).filter(Number.isFinite);
      const vMin = Math.min(...vals) * 0.985;
      const vMax = Math.max(...vals) * 1.015;
      const pad = { l: 112, r: 16, t: 16, b: 26 };
      const plotW = Math.max(10, w - pad.l - pad.r);
      const mapX = (v) => pad.l + ((v - vMin) / Math.max(1e-9, vMax - vMin)) * plotW;
      const bx = mapX(base);
      const rowH = (h - pad.t - pad.b) / bars.length;

      ctx.strokeStyle = cssVar("--border-strong");
      ctx.beginPath();
      ctx.moveTo(bx, pad.t);
      ctx.lineTo(bx, h - pad.b);
      ctx.stroke();

      bars.forEach((b, i) => {
        const y = pad.t + i * rowH + 4;
        const bh = Math.max(8, rowH - 8);
        const lx = mapX(b.low_val);
        const hx = mapX(b.high_val);
        ctx.fillStyle = cssVar("--status-danger");
        ctx.fillRect(Math.min(lx, bx), y, Math.abs(bx - lx), bh);
        ctx.fillStyle = cssVar("--status-ok");
        ctx.fillRect(Math.min(hx, bx), y, Math.abs(bx - hx), bh);
        ctx.fillStyle = cssVar("--text-primary");
        ctx.font = '10px "JetBrains Mono", Consolas, monospace';
        ctx.textAlign = "right";
        ctx.fillText(b.parameter.slice(0, 15), pad.l - 6, y + bh * 0.72);
      });

      ctx.fillStyle = cssVar("--text-muted");
      ctx.font = '10px "JetBrains Mono", Consolas, monospace';
      ctx.textAlign = "center";
      ctx.fillText(`Base: ${base.toFixed(2)}`, bx, h - 8);

      if (mx !== null && my >= pad.t && my <= h - pad.b) {
        const idx = Math.floor((my - pad.t) / rowH);
        const b = bars[idx];
        if (b) {
          return `<strong>${escapeHtml(b.parameter)}</strong><br/>Low: ${b.low_val.toFixed(2)} · High: ${b.high_val.toFixed(2)}<br/>Base: ${base.toFixed(2)}`;
        }
      }
      return null;
    };
    chartRegistry.tornadoChart = draw;
    draw(null, null);
    attachChartHover("tornadoChart");
  }

  function renderSensitivityAndAdvise(sensData, advData) {
    state.sensData = sensData;
    state.adviseData = advData;
    el("tornadoKpiBadge").textContent = sensData.tornado.target_kpi || "t_real_min";
    el("tornadoMeta").textContent = `Base = ${sensData.tornado.base_val.toFixed(2)} (${sensData.tornado.target_kpi})`;
    drawTornadoChart();

    const items = (advData && advData.items) || [];
    el("adviseList").innerHTML = items.length
      ? items
          .map((it) => {
            const sev = String(it.severity || "INFO").toUpperCase();
            const cls = sev === "CRITICAL" || sev === "FAIL" ? "danger" : sev === "WARN" || sev === "HIGH" ? "warn" : "info";
            return `<div class="advise-item">
              <div class="advise-item-top">
                <span class="advise-item-title">${escapeHtml(it.id)} · ${escapeHtml(it.kpi_symbol)}</span>
                <span class="badge ${cls}">${escapeHtml(sev)}</span>
              </div>
              <p class="advise-item-desc">${escapeHtml(it.message)}</p>
            </div>`;
          })
          .join("")
      : `<div class="panel-sub">${escapeHtml(t("adviseEmpty"))}</div>`;
  }

  function drawParetoChart() {
    const canvas = el("paretoChart");
    let coords = [];
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p) return null;
      const { ctx, w, h } = p;
      if (!state.paretoData || !(state.paretoData.frontier || []).length) {
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("notRunYet"), w / 2, h / 2);
        return null;
      }
      const pts = state.paretoData.frontier.filter((pt) => Number.isFinite(pt.kpis.t_real_min));
      if (!pts.length) return null;
      const xs = pts.map((pt) => pt.kpis.oew_kg);
      const ys = pts.map((pt) => pt.kpis.t_real_min);
      const xMin = Math.min(...xs) * 0.97;
      const xMax = Math.max(...xs) * 1.03;
      const yMin = Math.min(...ys) * 0.97;
      const yMax = Math.max(...ys) * 1.03;
      const pad = { l: 44, r: 16, t: 18, b: 30 };
      const ax = drawGridAxes(ctx, w, h, pad, "OEW (kg)", "t_real (min)", xMin, xMax, yMin, yMax);
      const cOk = cssVar("--status-ok");
      const cWarn = cssVar("--status-warn");
      const cAccent = cssVar("--accent-primary");
      const cText = cssVar("--text-primary");

      coords = pts.map((pt, i) => {
        const px = ax.mapX(pt.kpis.oew_kg);
        const py = ax.mapY(pt.kpis.t_real_min);
        const isSel = state.selectedParetoPt && state.selectedParetoPt._idx === i;
        ctx.fillStyle = pt.feasible ? cOk : cWarn;
        ctx.beginPath();
        ctx.arc(px, py, isSel ? 7 : 5, 0, Math.PI * 2);
        ctx.fill();
        if (isSel) {
          ctx.strokeStyle = cAccent;
          ctx.lineWidth = 2.5;
          ctx.stroke();
        } else {
          ctx.strokeStyle = cText;
          ctx.globalAlpha = 0.35;
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.globalAlpha = 1;
        }
        return { ...pt, _idx: i, px, py };
      });

      if (mx !== null) {
        let best = null;
        let bd = 14;
        coords.forEach((pt) => {
          const d = Math.hypot(mx - pt.px, my - pt.py);
          if (d < bd) { bd = d; best = pt; }
        });
        if (best) {
          return `<strong>OEW ${best.kpis.oew_kg.toFixed(2)} kg · t_real ${best.kpis.t_real_min.toFixed(1)} min</strong><br/>${best.feasible ? "FEASIBLE" : "MIN-VIOLATION"} (viol=${best.total_violation.toFixed(3)})`;
        }
      }
      return null;
    };
    chartRegistry.paretoChart = draw;
    draw(null, null);
    attachChartHover("paretoChart", (ev) => {
      const rect = canvas.getBoundingClientRect();
      const mx = ev.clientX - rect.left;
      const my = ev.clientY - rect.top;
      let best = null;
      let bd = 16;
      coords.forEach((pt) => {
        const d = Math.hypot(mx - pt.px, my - pt.py);
        if (d < bd) { bd = d; best = pt; }
      });
      if (best) {
        state.selectedParetoPt = best;
        const dvText = Object.entries(best.design_vars || {})
          .slice(0, 4)
          .map(([k, v]) => `${k}=${Number(v).toFixed(3)}`)
          .join(" · ");
        el("paretoPreviewText").textContent = `OEW ${best.kpis.oew_kg.toFixed(2)}kg · t_real ${best.kpis.t_real_min.toFixed(1)}min | ${dvText}`;
        el("paretoPreviewBar").hidden = false;
        drawParetoChart();
      }
    });
  }

  function renderPareto(par) {
    state.paretoData = par;
    state.selectedParetoPt = null;
    el("paretoPreviewBar").hidden = true;
    const badge = el("paretoStatusText");
    badge.textContent = t("paretoStats")(par.status, par.feasible_count, par.pop_size);
    badge.className = `badge ${par.status === "FEASIBLE" ? "ok" : "warn"}`;
    drawParetoChart();
  }

  function renderMatrixAndRedteam(data) {
    state.matrixData = data;
    const rows = (data && data.matrix && data.matrix.rows) || [];
    el("matrixCountBadge").textContent = `${rows.length} Configs`;
    el("matrixBody").innerHTML = rows
      .map((r, i) => `<tr>
        <td class="mono">${escapeHtml(r.config_name)}${i === 0 ? ' <span class="badge info">LIVE</span>' : ""}</td>
        <td class="mono">${r.span_m.toFixed(2)}</td>
        <td class="mono">${r.aspect_ratio.toFixed(2)}</td>
        <td class="mono">${r.oew_kg.toFixed(3)}</td>
        <td class="mono">${r.w_act_kg.toFixed(3)}</td>
        <td class="mono">${r.v_stall_ms.toFixed(2)}</td>
        <td class="mono">${r.l_over_d.toFixed(2)}</td>
        <td class="mono">${(r.sm_c1 * 100).toFixed(1)}%</td>
        <td class="mono">${r.t_real_min.toFixed(1)}</td>
        <td class="mono">${r.sf_spar.toFixed(2)}</td>
        <td class="mono">${r.taint_pct != null ? `${r.taint_pct.toFixed(1)}%` : "N/A"}</td>
        <td><span class="badge ${r.hard_passed ? "ok" : "warn"}">${r.hard_passed ? "PASS" : "WARN/FAIL"}</span></td>
      </tr>`)
      .join("");

    const scenarios =
      (data && data.redteam && data.redteam[0] && data.redteam[0].scenarios) || [];
    el("redteamBody").innerHTML = scenarios
      .map((s) => `<tr>
        <td class="mono"><strong>${escapeHtml(s.scenario_id)}</strong></td>
        <td>${escapeHtml(s.description)}</td>
        <td class="mono">${s.temperature_c.toFixed(0)}°C</td>
        <td class="mono">${s.v_cruise_ms.toFixed(1)}</td>
        <td class="mono">${s.t_real_min.toFixed(1)}</td>
        <td class="mono">${s.roc_s0_ms.toFixed(2)}</td>
        <td class="mono">${s.sf_spar.toFixed(2)}</td>
        <td class="mono">${s.sf_skin_80.toFixed(2)}</td>
        <td><span class="badge ${s.hard_passed ? "ok" : "warn"}">${s.hard_passed ? "PASS" : "WARN/FAIL"}</span></td>
      </tr>`)
      .join("");
  }

  function mapRedlineToChart(symbol) {
    const s = String(symbol || "").toLowerCase();
    if (s.includes("v_s") || s.includes("stall") || s.includes("n_lim")) return "vn";
    if (s.includes("sf_") || s.includes("spar") || s.includes("skin") || s.includes("boom") || s.includes("theta")) return "schrenk";
    return "tw";
  }

  function renderAudit(bundle) {
    if (!bundle || !state.spec) return;

    // 1. Per-Subsystem Fidelity Switcher
    const subs = ["aerodynamics", "stability", "propulsion", "structures", "cardboard", "joints"];
    const fidBox = el("fidelityList");
    fidBox.innerHTML = "";
    const curMode = getModePayload();
    subs.forEach((sub) => {
      const activeLvl = curMode || (state.spec.fidelity && state.spec.fidelity[sub]) || "L1";
      const row = document.createElement("div");
      row.className = "fidelity-row";
      const name = document.createElement("span");
      name.className = "fidelity-name mono";
      name.textContent = sub;
      const seg = document.createElement("div");
      seg.className = "segmented";
      ["L0", "L1", "L2", "L3"].forEach((lvl) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = lvl;
        if (activeLvl === lvl) b.className = "active";
        b.addEventListener("click", async () => {
          const prevLvl = state.spec.fidelity[sub];
          const prevMode = el("inMode").value;
          state.spec.fidelity[sub] = lvl;
          el("inMode").value = "";
          try {
            await runSolve();
            el("fidelityWarnBadge").hidden = true;
            toast(`已切換 ${sub} → ${lvl}（Per-Subsystem）`, "ok");
          } catch (err) {
            state.spec.fidelity[sub] = prevLvl;
            el("inMode").value = prevMode;
            el("fidelityWarnBadge").hidden = false;
            toast(`${err.message}`, "warn");
            renderAudit(getActiveBundle(state.solveData));
          }
        });
        seg.appendChild(b);
      });
      row.appendChild(name);
      row.appendChild(seg);
      fidBox.appendChild(row);
    });

    // 2. Taint Tracking %
    const bomSum = computeBomSummary(state.spec);
    const tb = bundle.taint_breakdown || {};
    const totalB = Object.values(tb).reduce((a, b) => a + (Number(b) || 0), 0);
    let segs;
    if (totalB > 0) {
      segs = Object.entries(tb).map(([k, v]) => {
        const pct = ((Number(v) || 0) / totalB) * 100;
        const col = k.includes("meas") ? cssVar("--status-ok") : k.includes("sim") ? cssVar("--status-info") : k.includes("lit") ? cssVar("--status-warn") : cssVar("--status-danger");
        return { label: k, pct, color: col };
      });
    } else {
      const tot = Math.max(0.01, bomSum.effTotal);
      segs = [
        { label: "Measured (0.0)", pct: (bomSum.weights.measured / tot) * 100, color: cssVar("--status-ok") },
        { label: "Simulated (0.5)", pct: (bomSum.weights.simulated / tot) * 100, color: cssVar("--status-info") },
        { label: "Literature (0.8)", pct: (bomSum.weights.literature / tot) * 100, color: cssVar("--status-warn") },
        { label: "Assumed (1.0)", pct: (bomSum.weights.assumed / tot) * 100, color: cssVar("--status-danger") },
      ];
    }
    el("taintBar").innerHTML = segs
      .map((s) => `<div class="taint-seg" style="width:${s.pct.toFixed(1)}%; background:${s.color};" title="${escapeHtml(s.label)}: ${s.pct.toFixed(1)}%"></div>`)
      .join("");
    el("taintLegend").innerHTML = segs
      .map((s) => `<span><span class="taint-dot" style="background:${s.color};"></span>${escapeHtml(s.label)} <strong class="mono">${s.pct.toFixed(1)}%</strong></span>`)
      .join("");
    const tp = bundle.taint_pct != null ? bundle.taint_pct : 0;
    const tpBadge = el("taintPctBadge");
    tpBadge.textContent = bundle.taint_pct != null ? `Taint ${tp.toFixed(1)}%` : "Taint N/A";
    tpBadge.className = `badge num ${tp < 35 ? "ok" : tp < 65 ? "warn" : "danger"}`;

    // 3. Warnings
    const warns = bundle.warnings || [];
    const oob = el("oobBadge");
    if (warns.length > 0) {
      oob.hidden = false;
      oob.textContent = `${warns[0].code}${warns.length > 1 ? ` (+${warns.length - 1})` : ""}`;
    } else {
      oob.hidden = true;
    }
    el("warningsBox").innerHTML = warns
      .map((w) => `<div class="warn-item"><strong class="mono">${escapeHtml(w.code)}</strong>: ${escapeHtml(w.message)}</div>`)
      .join("");

    // 4. Live RAG Provenance table
    const prov = bundle.provenance || [];
    el("bibList").innerHTML = state.bibExpanded
      ? `<table>
          <thead><tr><th>Subsystem</th><th>Fidelity</th><th>BibKeys</th><th>Eq IDs</th></tr></thead>
          <tbody>
            ${prov
              .map((pr) => `<tr>
                <td class="mono">${escapeHtml(pr.subsystem)}</td>
                <td><span class="badge info">${escapeHtml(pr.fidelity)}</span></td>
                <td class="mono">${escapeHtml((pr.bibkeys || []).join(", ") || "—")}</td>
                <td class="mono">${escapeHtml((pr.eq_ids || []).join(", ") || "—")}</td>
              </tr>`)
              .join("")}
          </tbody>
        </table>`
      : `<div class="panel-sub">已收合 — 點擊「展開/收合」查看 ${prov.length} 個子系統溯源紀錄。</div>`;

    // 5. Hard Redlines & Diagnostic Checks (clickable)
    const allChecks = [...(bundle.redlines.hard_checks || []), ...(bundle.redlines.diagnostic_checks || [])];
    const body = el("redlinesBody");
    body.innerHTML = "";
    allChecks.forEach((c) => {
      const cls = c.status === "PASS" ? "pass" : c.status === "WARN" ? "warn" : "fail";
      const linked = mapRedlineToChart(c.symbol);
      const tr = document.createElement("tr");
      tr.className = "clickable-row" + (state.highlightThreshold === linked ? " active-highlight" : "");
      tr.tabIndex = 0;
      tr.innerHTML = `
        <td>${escapeHtml(c.tier)}</td>
        <td class="mono">${escapeHtml(c.symbol)}</td>
        <td>${escapeHtml(c.name)}</td>
        <td class="mono">${c.value.toFixed(4)} ${escapeHtml(c.unit)}</td>
        <td class="mono">${escapeHtml(c.threshold)}</td>
        <td class="mono">${c.margin.toFixed(4)}</td>
        <td class="mono">${escapeHtml(linked)}</td>
        <td><span class="badge ${cls}">${escapeHtml(c.status)}</span></td>
      `;
      const jump = () => {
        state.highlightThreshold = linked;
        setMode("solve");
        toast(`已高亮 ${c.symbol} 關聯圖表門檻 (${linked})`, "info");
      };
      tr.addEventListener("click", jump);
      tr.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); jump(); }
      });
      body.appendChild(tr);
    });
  }

  function renderSolve(data) {
    state.prevBundle = getActiveBundle(state.solveData);
    state.solveData = data;
    const bundle = getActiveBundle(data);
    renderKpis(data, state.prevBundle);
    renderPlanformSvg(bundle);
    drawVnChart(bundle);
    drawSchrenkChart(bundle);
    if (data.constraints) drawTwWsChart(data.constraints);
    renderAudit(bundle);
  }

  /* ---------------------------------------------------------------
     7. Full 12-Subsystem & BOM Visual Editor Modal (Zero JSON)
     --------------------------------------------------------------- */
  function openFullSpecModal() {
    if (!state.spec) return;
    state.draftSpec = cloneDeep(state.spec);
    renderModalTabs();
    renderModalBody();
    el("fullSpecModal").classList.add("open");
  }

  function closeFullSpecModal() {
    el("fullSpecModal").classList.remove("open");
    state.draftSpec = null;
  }

  function renderModalTabs() {
    const tabs = el("modalTabs");
    tabs.innerHTML = "";
    SPEC_SCHEMA.forEach((sec) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.role = "tab";
      btn.textContent = state.lang === "en" ? sec.labelEn : sec.labelZh;
      if (state.activeModalTab === sec.id) btn.className = "active";
      btn.addEventListener("click", () => {
        state.activeModalTab = sec.id;
        renderModalTabs();
        renderModalBody();
      });
      tabs.appendChild(btn);
    });
  }

  function updateBomFooter() {
    if (!state.draftSpec) return;
    const sum = computeBomSummary(state.draftSpec);
    el("bomSummaryFooter").textContent = `BOM 合計：${sum.effTotal.toFixed(3)} kg (est ${sum.estTotal.toFixed(3)} kg) · 合成重心 CG_x：${sum.cgX.toFixed(3)} m`;
  }

  function renderModalBody() {
    const body = el("modalBody");
    const sec = SPEC_SCHEMA.find((s) => s.id === state.activeModalTab) || SPEC_SCHEMA[0];
    if (sec.isBom) {
      const rows = state.draftSpec.bom_items || [];
      body.innerHTML = `
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; gap:8px; flex-wrap:wrap;">
          <span class="panel-sub">逐列增刪或填入實測值，送出後由後端重算質量與 Taint %</span>
          <button id="addBomRowBtn" type="button" class="primary">+ 新增 BOM 列</button>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>ID</th><th>分類</th><th>名稱</th><th>估算 (kg)</th><th>實測 (kg)</th><th>力臂 x (m)</th><th>來源 Tier</th><th></th></tr></thead>
            <tbody id="bomEditBody"></tbody>
          </table>
        </div>`;
      const tbody = el("bomEditBody");
      rows.forEach((it, idx) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td><input type="text" class="mono" style="width:72px;" value="${escapeHtml(it.item_id)}" data-f="item_id" /></td>
          <td><input type="text" style="width:94px;" value="${escapeHtml(it.category)}" data-f="category" /></td>
          <td><input type="text" style="min-width:150px;" value="${escapeHtml(it.name)}" data-f="name" /></td>
          <td><input type="number" step="0.01" style="width:78px;" value="${escapeHtml(it.est_mass_kg)}" data-f="est_mass_kg" /></td>
          <td><input type="number" step="0.01" style="width:78px;" placeholder="—" value="${escapeHtml(it.measured_mass_kg ?? "")}" data-f="measured_mass_kg" /></td>
          <td><input type="number" step="0.01" style="width:78px;" value="${escapeHtml(it.x_arm_m)}" data-f="x_arm_m" /></td>
          <td><select style="width:105px;" data-f="provenance">
            ${["measured", "simulated", "literature", "assumed"].map((pv) => `<option value="${pv}" ${it.provenance === pv ? "selected" : ""}>${pv}</option>`).join("")}
          </select></td>
          <td><button type="button" class="ghost" data-del="${idx}" title="Delete">✕</button></td>
        `;
        tr.querySelectorAll("input, select").forEach((inp) => {
          inp.addEventListener("input", () => {
            const f = inp.dataset.f;
            if (f === "measured_mass_kg") {
              it[f] = inp.value === "" ? null : parseFloat(inp.value);
              if (it[f] !== null) it.provenance = "measured";
            } else if (f === "est_mass_kg" || f === "x_arm_m") {
              const v = parseFloat(inp.value);
              if (Number.isFinite(v)) it[f] = v;
            } else {
              it[f] = inp.value;
            }
            updateBomFooter();
          });
        });
        tr.querySelector("[data-del]").addEventListener("click", () => {
          state.draftSpec.bom_items.splice(idx, 1);
          renderModalBody();
        });
        tbody.appendChild(tr);
      });
      el("addBomRowBtn").addEventListener("click", () => {
        state.draftSpec.bom_items.push({
          item_id: `B-${String(state.draftSpec.bom_items.length + 1).padStart(2, "0")}`,
          category: "misc",
          name: "New Component",
          est_mass_kg: 0.05,
          measured_mass_kg: null,
          x_arm_m: 0.35,
          formula_rule: "fixed",
          provenance: "assumed",
        });
        renderModalBody();
      });
    } else {
      const grid = document.createElement("div");
      grid.className = "modal-form-grid";
      sec.fields.forEach(([key, label, unit, scale, step, type]) => {
        const curObj = state.draftSpec[sec.id] || {};
        const raw = curObj[key];
        const wrap = document.createElement("div");
        wrap.className = "field";
        wrap.innerHTML = `<label>${escapeHtml(label)}<span class="field-unit">${escapeHtml(unit)}</span></label>`;
        const inp = document.createElement("input");
        inp.type = type === "text" ? "text" : "number";
        if (type !== "text") {
          inp.step = String(step);
          inp.value = raw != null && Number.isFinite(Number(raw)) ? Number((Number(raw) * scale).toFixed(4)) : "";
        } else {
          inp.className = "mono";
          inp.value = raw ?? "";
        }
        inp.addEventListener("input", () => {
          if (type === "text") state.draftSpec[sec.id][key] = inp.value;
          else {
            const v = parseFloat(inp.value);
            if (Number.isFinite(v)) state.draftSpec[sec.id][key] = v / scale;
          }
        });
        wrap.appendChild(inp);
        grid.appendChild(wrap);
      });
      body.innerHTML = "";
      body.appendChild(grid);
    }
    updateBomFooter();
  }

  /* ---------------------------------------------------------------
     8. Sidebar Sync & Backend API Actions
     --------------------------------------------------------------- */
  function syncSidebarFromSpec() {
    if (!state.spec) return;
    document.querySelectorAll("[data-bind]").forEach((inp) => {
      if (document.activeElement === inp) return;
      const path = inp.dataset.bind;
      const scale = Number(inp.dataset.scale || 1);
      const raw = getPath(state.spec, path);
      if (raw === undefined || raw === null) return;
      inp.value = inp.type === "text" ? raw : Number((Number(raw) * scale).toFixed(4));
      inp.classList.toggle("input-oob", path === "mission.relative_humidity_pct" && Number(raw) > 90);
    });
  }

  async function refreshGate3() {
    const data = await apiJson("/api/gate3");
    const entries = data.entries || [];
    el("gate3Body").innerHTML = entries
      .map((e) => {
        const kCal = e.k_cal != null ? e.k_cal : 1.0;
        const drift = Math.abs(kCal - 1.0) > 0.15;
        const stCls = e.status === "GREEN" ? "ok" : e.status === "YELLOW" ? "warn" : "danger";
        return `<tr>
          <td class="mono">${escapeHtml(e.id)}</td>
          <td class="mono">${escapeHtml(e.config_id)}</td>
          <td class="mono">${escapeHtml(e.kpi || "-")}</td>
          <td class="mono">${e.predicted.toFixed(4)}</td>
          <td class="mono">${e.measured.toFixed(4)}</td>
          <td class="mono">${kCal.toFixed(4)}${drift ? ' <span class="badge warn">DRIFT</span>' : ""}</td>
          <td><span class="badge ${stCls}">${escapeHtml(e.status)}</span></td>
          <td>${escapeHtml(e.notes || "-")}</td>
        </tr>`;
      })
      .join("");
  }

  async function runSolve() {
    if (!state.spec) return;
    const mode = getModePayload();
    setStatus(t("statusRunningSolve"), false);
    const data = await apiJson("/api/solve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ spec: state.spec, mode, caliber: state.caliber }),
    });
    state.dirty = false;
    el("dirtyBadge").hidden = true;
    renderSolve(data);
    setStatus(t("statusSolveDone")(mode || "per-subsystem", state.caliber, state.spec.name), false);
  }

  async function runMc() {
    if (!state.spec) return;
    const btn = el("mcRunBtn");
    btn.disabled = true;
    try {
      const mode = getModePayload();
      const mcMode = mode === "L0" ? "L0" : "L1";
      setStatus(t("statusRunningMc"), false);
      const data = await apiJson("/api/montecarlo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ spec: state.spec, n_samples: 5000, seed: 42, mode: mcMode, caliber: getSingleCaliber() }),
      });
      renderMonteCarlo(data);
      setStatus(t("statusMcDone")(data.summary.n_samples, data.summary.elapsed_s.toFixed(3)), false);
    } catch (err) {
      setStatus(t("statusMcFail")(err.message), true);
      toast(err.message, "danger");
    } finally {
      btn.disabled = false;
    }
  }

  async function runSensitivityAndAdvise() {
    if (!state.spec) return;
    const mode = getModePayload();
    const analMode = mode === "L0" ? "L0" : "L1";
    const cal = getSingleCaliber();
    setStatus(t("statusRunningSens"), false);
    const [sensData, advData] = await Promise.all([
      apiJson("/api/sensitivity", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ spec: state.spec, kpi: "t_real_min", mode: analMode, caliber: cal }),
      }),
      apiJson("/api/advise", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ spec: state.spec, mode, caliber: cal, with_tornado: true }),
      }),
    ]);
    renderSensitivityAndAdvise(sensData, advData);
    setStatus(t("statusSensDone"), false);
  }

  async function runPareto() {
    if (!state.spec) return;
    const mode = getModePayload();
    const analMode = mode === "L0" ? "L0" : "L1";
    setStatus(t("statusRunningPareto"), false);
    const par = await apiJson("/api/pareto", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ spec: state.spec, pop_size: 28, n_generations: 12, seed: 42, mode: analMode, caliber: getSingleCaliber() }),
    });
    renderPareto(par);
    setStatus(t("statusParetoDone")(par.status, (par.frontier || []).length), false);
  }

  async function runMatrix() {
    if (!state.spec) return;
    const specs = [state.spec];
    const others = state.availableConfigs
      .filter((c) => c.filename !== el("configSelect").value)
      .slice(0, 2);
    for (const cfg of others) {
      try {
        const res = await apiJson(`/api/configs/${encodeURIComponent(cfg.filename)}`);
        if (res && res.spec) specs.push(res.spec);
      } catch (_e) {
        // Skip unreadable extra config while preserving primary matrix
      }
    }
    const mode = getModePayload();
    const data = await apiJson("/api/matrix", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        specs,
        mode: mode || "L1",
        caliber: getSingleCaliber(),
        include_redteam: true,
        include_constraints: false,
      }),
    });
    renderMatrixAndRedteam(data);
  }

  async function triggerExport(fmt) {
    if (!state.spec) return;
    const mode = getModePayload();
    const cal = getSingleCaliber();
    setStatus(t("statusExporting")(fmt), false);
    const reqBody = fmt === "html" ? { spec: state.spec, mode, caliber: cal, lang: state.lang } : { spec: state.spec, mode, caliber: cal };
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
    a.download = `${state.spec.name || "vortra_uav"}.${fmt}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(objUrl);
    el("exportStatus").textContent = t("exportDownloaded")(a.download, blob.size);
    setStatus(t("statusExported")(fmt, blob.size), false);
  }

  async function importYamlFile(file) {
    if (!file) return;
    try {
      const text = await file.text();
      const res = await apiJson("/api/spec/parse-yaml", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ yaml: text }),
      });
      state.spec = res.spec;
      syncSidebarFromSpec();
      await runSolve();
      toast(`已透過後端 Pydantic 驗證匯入 ${file.name}`, "ok");
    } catch (err) {
      toast(`YAML 匯入失敗：${err.message}`, "danger");
    }
  }

  async function exportYamlFile() {
    if (!state.spec) return;
    try {
      const resp = await fetch("/api/spec/to-yaml", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ spec: state.spec }),
      });
      if (!resp.ok) throw new Error(await resp.text());
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${state.spec.name || "vortra_uav"}.yaml`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast(`已下載 SI float64 YAML：${a.download}`, "ok");
    } catch (err) {
      toast(`YAML 下載失敗：${err.message}`, "danger");
    }
  }

  async function loadSample() {
    const data = await apiJson("/api/sample-spec");
    state.spec = data.spec;
    syncSidebarFromSpec();
    el("configSelect").value = "__sample__";
  }

  async function loadSelectedConfig(filename) {
    if (!filename || filename === "__sample__") {
      await loadSample();
      return;
    }
    const data = await apiJson(`/api/configs/${encodeURIComponent(filename)}`);
    state.spec = data.spec;
    syncSidebarFromSpec();
    setStatus(t("statusConfigLoaded")(data.filename), false);
  }

  function setMode(mode) {
    state.mode = mode;
    document.documentElement.setAttribute("data-mode", mode);
    document.querySelectorAll("[data-mode-btn]").forEach((b) => {
      const act = b.dataset.modeBtn === mode;
      b.classList.toggle("active", act);
      b.setAttribute("aria-selected", act ? "true" : "false");
    });
    requestAnimationFrame(() => {
      const bundle = getActiveBundle(state.solveData);
      if (mode === "solve" && bundle) {
        drawVnChart(bundle);
        drawSchrenkChart(bundle);
        if (state.solveData.constraints) drawTwWsChart(state.solveData.constraints);
      } else if (mode === "explore") {
        drawMcChart(el("mcKpiSelect").value);
        drawTornadoChart();
        drawParetoChart();
        if (!state.matrixData) runMatrix().catch(() => {});
      } else if (mode === "audit" && bundle) {
        renderAudit(bundle);
      }
    });
  }

  function applyLanguage(lang) {
    state.lang = lang === "en" ? "en" : "zh-TW";
    document.documentElement.lang = state.lang === "en" ? "en" : "zh-Hant";
    document.documentElement.setAttribute("data-lang", state.lang);
    document.title = t("pageTitle");
    document.querySelectorAll("[data-i18n]").forEach((node) => {
      const val = I18N[state.lang][node.dataset.i18n];
      if (typeof val === "string") node.textContent = val;
    });
    const search = el("paramSearch");
    if (search) search.placeholder = t("searchPlaceholder");
    const sampleOpt = el("configSelect").querySelector('option[value="__sample__"]');
    if (sampleOpt) sampleOpt.textContent = t("sampleLabel");

    const bundle = getActiveBundle(state.solveData);
    if (bundle) {
      setStatus(t("statusSolveDone")(getModePayload() || "per-subsystem", state.caliber, state.spec.name), false);
      renderKpis(state.solveData, state.prevBundle);
      renderPlanformSvg(bundle);
      renderAudit(bundle);
    }
    if (state.mcData) renderMonteCarlo(state.mcData);
    if (state.sensData && state.adviseData) renderSensitivityAndAdvise(state.sensData, state.adviseData);
    if (state.paretoData) el("paretoStatusText").textContent = t("paretoStats")(state.paretoData.status, state.paretoData.feasible_count, state.paretoData.pop_size);
  }

  /* ---------------------------------------------------------------
     9. Init & Event Wiring
     --------------------------------------------------------------- */
  let debounceTimer = null;

  async function init() {
    if (window.innerWidth <= 1024) {
      el("workspaceBody").classList.add("sidebar-collapsed");
    }

    el("sidebarToggleBtn").addEventListener("click", () => {
      el("workspaceBody").classList.toggle("sidebar-collapsed");
      setTimeout(() => setMode(state.mode), 60);
    });

    document.querySelectorAll("[data-mode-btn]").forEach((b) => {
      b.addEventListener("click", () => setMode(b.dataset.modeBtn));
    });

    document.querySelectorAll("[data-caliber-btn]").forEach((b) => {
      b.addEventListener("click", () => {
        state.caliber = b.dataset.caliberBtn;
        document.querySelectorAll("[data-caliber-btn]").forEach((x) => x.classList.toggle("active", x === b));
        runSolve().catch((err) => setStatus(t("statusSolveFail")(err.message), true));
      });
    });

    el("inMode").addEventListener("change", () => {
      runSolve().catch((err) => {
        setStatus(t("statusSolveFail")(err.message), true);
        toast(err.message, "warn");
      });
    });

    el("autoSolveBtn").addEventListener("click", () => {
      state.autoSolve = true;
      el("autoSolveBtn").classList.add("active");
      el("manualSolveBtn").classList.remove("active");
      if (state.dirty) runSolve().catch((err) => setStatus(t("statusSolveFail")(err.message), true));
    });

    el("manualSolveBtn").addEventListener("click", () => {
      state.autoSolve = false;
      el("manualSolveBtn").classList.add("active");
      el("autoSolveBtn").classList.remove("active");
    });

    el("solveBtn").addEventListener("click", () => {
      runSolve().catch((err) => {
        setStatus(t("statusSolveFail")(err.message), true);
        toast(err.message, "danger");
      });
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
        setStatus(t("statusSolveFail")(err.message), true);
      }
    });

    el("themeToggleBtn").addEventListener("click", () => {
      state.theme = state.theme === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", state.theme);
      const bundle = getActiveBundle(state.solveData);
      if (bundle) {
        renderPlanformSvg(bundle);
        drawVnChart(bundle);
        drawSchrenkChart(bundle);
        if (state.solveData.constraints) drawTwWsChart(state.solveData.constraints);
        renderAudit(bundle);
      }
      if (state.mcData) drawMcChart(el("mcKpiSelect").value);
      if (state.sensData) drawTornadoChart();
      if (state.paretoData) drawParetoChart();
    });

    el("langToggleBtn").addEventListener("click", () => {
      applyLanguage(state.lang === "zh-TW" ? "en" : "zh-TW");
    });

    // Export Popover (buttons stay active even when popover is closed)
    const expBtn = el("exportMenuBtn");
    const expPop = el("exportPopover");
    expBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = expPop.classList.toggle("open");
      expBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.addEventListener("click", () => {
      expPop.classList.remove("open");
      expBtn.setAttribute("aria-expanded", "false");
    });
    expPop.addEventListener("click", (e) => e.stopPropagation());
    document.querySelectorAll("[data-export-fmt]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const fmt = btn.getAttribute("data-export-fmt");
        expPop.classList.remove("open");
        try {
          await triggerExport(fmt);
        } catch (err) {
          setStatus(t("statusExportFail")(fmt, err.message), true);
          toast(err.message, "danger");
        }
      });
    });

    // Sidebar Accordions & Search
    document.querySelectorAll(".accordion-trigger").forEach((tr) => {
      tr.addEventListener("click", () => tr.parentElement.classList.toggle("closed"));
    });
    el("paramSearch").addEventListener("input", () => {
      const q = el("paramSearch").value.trim().toLowerCase();
      document.querySelectorAll("#sidebarFields .accordion").forEach((acc) => {
        let matches = 0;
        acc.querySelectorAll(".field").forEach((f) => {
          const hit = !q || (f.dataset.search || "").toLowerCase().includes(q) || f.textContent.toLowerCase().includes(q);
          f.classList.toggle("hidden-by-filter", !hit);
          if (hit) matches++;
        });
        acc.style.display = matches > 0 ? "" : "none";
        if (q && matches > 0) acc.classList.remove("closed");
      });
    });

    document.querySelectorAll("[data-bind]").forEach((inp) => {
      inp.addEventListener("input", () => {
        if (!state.spec) return;
        const path = inp.dataset.bind;
        const scale = Number(inp.dataset.scale || 1);
        if (inp.type === "text") {
          setPath(state.spec, path, inp.value);
        } else {
          const v = parseFloat(inp.value);
          if (!Number.isFinite(v)) return;
          setPath(state.spec, path, v / scale);
          inp.classList.toggle("input-oob", path === "mission.relative_humidity_pct" && v / scale > 90);
        }
        if (state.autoSolve) {
          clearTimeout(debounceTimer);
          debounceTimer = setTimeout(() => {
            runSolve().catch((err) => setStatus(t("statusSolveFail")(err.message), true));
          }, 250);
        } else {
          state.dirty = true;
          el("dirtyBadge").hidden = false;
        }
      });
    });

    // YAML Import / Export
    const dz = el("yamlDropzone");
    const fi = el("yamlFileInput");
    el("yamlImportBtn").addEventListener("click", () => fi.click());
    fi.addEventListener("change", () => importYamlFile(fi.files && fi.files[0]));
    ["dragover", "dragenter"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("dragover"); }));
    ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, () => dz.classList.remove("dragover")));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      importYamlFile(e.dataTransfer && e.dataTransfer.files[0]);
    });
    el("yamlExportBtn").addEventListener("click", exportYamlFile);

    // Full Spec Modal
    el("openFullSpecBtn").addEventListener("click", openFullSpecModal);
    el("closeFullSpecBtn").addEventListener("click", closeFullSpecModal);
    el("modalCancelBtn").addEventListener("click", closeFullSpecModal);
    el("modalApplyBtn").addEventListener("click", async () => {
      state.spec = cloneDeep(state.draftSpec);
      closeFullSpecModal();
      syncSidebarFromSpec();
      try {
        await runSolve();
        toast("已套用完整 12 子系統與 BOM 設定", "ok");
      } catch (err) {
        setStatus(t("statusSolveFail")(err.message), true);
        toast(err.message, "danger");
      }
    });
    el("fullSpecModal").addEventListener("click", (e) => {
      if (e.target === el("fullSpecModal")) closeFullSpecModal();
    });

    // Explore & Matrix actions
    el("quickSensBtn").addEventListener("click", () => {
      setMode("explore");
      runSensitivityAndAdvise().catch((err) => setStatus(t("statusSensFail")(err.message), true));
    });
    el("mcRunBtn").addEventListener("click", runMc);
    el("mcKpiSelect").addEventListener("change", () => {
      const kpi = el("mcKpiSelect").value;
      if (state.mcData && state.mcData.summary.kpis[kpi]) {
        const s = state.mcData.summary;
        el("mcStatsText").textContent = t("mcStats")(
          s.n_samples,
          s.kpis[kpi].p50.toFixed(2),
          (s.redline_pass_rate * 100).toFixed(1),
          s.elapsed_s.toFixed(3),
          s.voltage_collapse_count
        );
      }
      drawMcChart(kpi);
    });
    el("sensBtn").addEventListener("click", () => {
      runSensitivityAndAdvise().catch((err) => setStatus(t("statusSensFail")(err.message), true));
    });
    el("paretoBtn").addEventListener("click", () => {
      runPareto().catch((err) => setStatus(t("statusParetoFail")(err.message), true));
    });
    el("matrixRunBtn").addEventListener("click", () => {
      runMatrix()
        .then(() => toast("已更新多構型比較矩陣與紅隊 S0–S6b", "ok"))
        .catch((err) => toast(`Matrix 失敗：${err.message}`, "danger"));
    });
    el("applyParetoBtn").addEventListener("click", async () => {
      const pt = state.selectedParetoPt;
      if (!pt || !pt.design_vars) return;
      Object.entries(pt.design_vars).forEach(([k, v]) => {
        const target = PARETO_VAR_MAP[k];
        if (target && Number.isFinite(Number(v))) setPath(state.spec, target, Number(v));
      });
      syncSidebarFromSpec();
      try {
        await runSolve();
        toast("已套用 Pareto 最佳化設計變數並重新求解", "ok");
      } catch (err) {
        setStatus(t("statusSolveFail")(err.message), true);
      }
    });

    // Audit & Gate 3
    el("toggleBibDrawerBtn").addEventListener("click", () => {
      state.bibExpanded = !state.bibExpanded;
      renderAudit(getActiveBundle(state.solveData));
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
        const res = await apiJson("/api/gate3", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        await refreshGate3();
        if (res.drift_warning) {
          setStatus(t("statusGate3Drift")(payload.id, res.drift_warning), true);
          toast(res.drift_warning, "warn");
        } else {
          setStatus(t("statusGate3Appended")(payload.id), false);
          toast(t("statusGate3Appended")(payload.id), "ok");
        }
      } catch (err) {
        setStatus(t("statusGate3Fail")(err.message), true);
        toast(err.message, "danger");
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        expPop.classList.remove("open");
        if (el("fullSpecModal").classList.contains("open")) closeFullSpecModal();
      } else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        runSolve().catch((err) => setStatus(t("statusSolveFail")(err.message), true));
      }
    });

    window.addEventListener("resize", () => setMode(state.mode));

    // Boot sequence
    try {
      const health = await apiJson("/api/health");
      state.version = health.version || "0.1.0";
      const hb = el("healthBadge");
      hb.textContent = `OFFLINE v${state.version}`;
      hb.className = "badge ok";
      applyLanguage(health.default_lang || "zh-TW");
    } catch (err) {
      el("healthBadge").textContent = "ERROR";
      el("healthBadge").className = "badge danger";
      setStatus(err.message, true);
      return;
    }

    try {
      const cfgList = await apiJson("/api/configs");
      state.availableConfigs = cfgList.configs || [];
      const sel = el("configSelect");
      const opts = [`<option value="__sample__">${escapeHtml(t("sampleLabel"))}</option>`];
      state.availableConfigs.forEach((c) => {
        opts.push(`<option value="${escapeHtml(c.filename)}">${escapeHtml(c.stem)}</option>`);
      });
      sel.innerHTML = opts.join("");
      if (cfgList.default_config) {
        sel.value = cfgList.default_config;
        await loadSelectedConfig(cfgList.default_config);
      } else {
        await loadSample();
      }
      await runSolve();
      await refreshGate3();
    } catch (err) {
      setStatus(t("statusSolveFail")(err.message), true);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
