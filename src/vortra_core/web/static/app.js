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

  function numOr(v, fallback) {
    if (v === null || v === undefined || v === "") return fallback;
    const n = typeof v === "number" ? v : Number(v);
    return Number.isFinite(n) ? n : fallback;
  }

  function fmtNum(v, digits = 2, fallback = "N/A") {
    if (v === null || v === undefined || v === "") return fallback;
    const n = typeof v === "number" ? v : Number(v);
    return Number.isFinite(n) ? n.toFixed(digits) : fallback;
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
      btnAutoTrim: "Auto-Trim",
      btnSolve: "執行求解",
      autoTrimModalTitle: "L2 Auto-Trim 變更預覽（Before → After）",
      autoTrimMeasuredWarn: "注意：本次結果覆寫了標記為 measured 的實測參數。",
      thAutoTrimField: "設計變數",
      thAutoTrimDelta: "變化量 Δ%",
      thAutoTrimProv: "來源",
      autoTrimFooterHint: "按「取消」不異動任何規格；按「確認套用」僅更新記憶體規格並重算。",
      autoTrimEmptyDiff: "無須調整設計變數（已滿足紅線或未能產生有效修正）。",
      autoTrimBottleneckTitle: "INFEASIBLE 瓶頸歸因與解鎖建議 (Top-3)",
      autoTrimRunning: "執行 L2 Auto-Trim 最佳化中...",
      autoTrimApplied: "已套用 Auto-Trim 規格並完成求解",
      autoTrimFail: (err) => `Auto-Trim 失敗：${err}`,
      autoTrimControlsTitle: "槓桿鎖定與實測保護（重新配平條件）",
      autoTrimLockedHint: "勾選即鎖定；未允許覆寫時 measured 欄位自動受保護",
      autoTrimAllowMeasured: "允許覆寫 measured 實測欄位",
      btnAutoTrimRerun: "以新條件重新配平",
      autoTrimAutoLocked: "自動鎖定",
      autoTrimTaillessNa: "N/A (無尾)",
      sidebarTitle: "參數快速編輯",
      grpQuick: "常用調參 Quick Tune",
      grpAirfoil: "翼型與氣動係數 Airfoil",
      grpEnv: "任務與環境 Environment",
      grpProp: "推進與電池 Powertrain",
      grpStruct: "結構與尾翼 Airframe",
      lblName: "構型名稱",
      lblAirfoilPreset: "翼型預設庫",
      lblAirfoilName: "翼型名稱",
      lblAirfoilTc: "厚度比 t/c",
      lblAirfoilXc: "最大厚位置 x/c",
      lblAirfoilClMax: "2D Cl_max",
      lblAirfoilCm0: "零升力矩 Cm0",
      lblAirfoilAlpha0l: "零升攻角 α_0L",
      lblBatteryPreset: "電池串數預設（僅更新電壓）",
      presetDiffTitle: "套用前變更預覽（Before → After）",
      btnCancel: "取消",
      btnConfirmApply: "確認套用",
      airfoilSelectPlaceholder: "-- 選擇標準翼型預設 --",
      batterySelectPlaceholder: "-- 選擇電池串數預設 (3S–12S) --",
      airfoilCustomHint: "僅為名稱標籤 — 請自行更新下方氣動係數 (t/c, Cl_max, Cm0, α_0L) 或匯入 L2 .polar",
      noFinitePareto: "無有限前沿解 / No finite frontier points",
      noFiniteTornado: "無有限敏感度資料 / No finite sensitivity data",
      noFiniteData: "無有限數值資料 / No finite data",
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
      lblNMotors: "馬達數 n_motors",
      lblThrust: "靜推力 (單顆)",
      lblEtaP: "螺旋槳效率",
      lblTailType: "尾翼構型",
      lblBoomLayout: "尾管配置",
      lblVTailDihedral: "V尾上反角",
      lblWingletArea: "小翼面積",
      lblYBoom: "雙尾撐間距 y_boom",
      lblSkinMode: "蒙皮模式",
      lblRigidSkinPreset: "剛性/複材蒙皮預設庫",
      rigidSkinSelectPlaceholder: "-- 選擇剛性/複材蒙皮預設 --",
      taillessTwinBoomMsg: "無尾構型 (tailless) 略過雙尾撐計算（質量／阻力／扭轉皆為 0，不覆寫 boom_layout）",
      lblSparOd: "大樑外徑 OD",
      lblSparT: "大樑壁厚 t",
      lblArmH: "平尾力臂 l_h",
      lblFuseLen: "機身長度",
      btnFullSpec: "完整 13 子系統與 BOM 編輯器",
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
      btnApplyPareto: "確認套用",
      paretoHint: "點擊任一前沿散點以預覽 Before → After (Δ) 並套用設計變數",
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
      modalTitle: "完整 13 子系統與 BOM 視覺化編輯器（零原始 JSON）",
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
      btnAutoTrim: "Auto-Trim",
      btnSolve: "Run Solve",
      autoTrimModalTitle: "L2 Auto-Trim Diff Preview (Before → After)",
      autoTrimMeasuredWarn: "Warning: this result overrides field(s) marked as measured.",
      thAutoTrimField: "Design Lever",
      thAutoTrimDelta: "Delta %",
      thAutoTrimProv: "Provenance",
      autoTrimFooterHint: "Cancel leaves spec and YAML untouched; Apply updates in-memory spec and re-solves.",
      autoTrimEmptyDiff: "No lever changes proposed (already feasible or no valid improvement found).",
      autoTrimBottleneckTitle: "INFEASIBLE Bottleneck Attribution & Unlock Guidance (Top-3)",
      autoTrimRunning: "Running L2 Auto-Trim...",
      autoTrimApplied: "Applied Auto-Trim spec and re-solved",
      autoTrimFail: (err) => `Auto-Trim failed: ${err}`,
      autoTrimControlsTitle: "Lever Locks & Measured Protection (Re-Trim Options)",
      autoTrimLockedHint: "Checked levers stay fixed; measured fields stay auto-locked unless overridden",
      autoTrimAllowMeasured: "Allow overriding measured fields",
      btnAutoTrimRerun: "Re-Trim with Options",
      autoTrimAutoLocked: "auto-locked",
      autoTrimTaillessNa: "N/A (tailless)",
      sidebarTitle: "Quick Parameters",
      grpQuick: "Quick Tune",
      grpAirfoil: "Airfoil & Aero Coeffs",
      grpEnv: "Mission & Environment",
      grpProp: "Propulsion & Battery",
      grpStruct: "Structure & Tail",
      lblName: "Config Name",
      lblAirfoilPreset: "Airfoil Preset",
      lblAirfoilName: "Airfoil Name",
      lblAirfoilTc: "Thickness t/c",
      lblAirfoilXc: "Max Thick x/c",
      lblAirfoilClMax: "2D Cl_max",
      lblAirfoilCm0: "Zero-Lift Cm0",
      lblAirfoilAlpha0l: "Zero-Lift α_0L",
      lblBatteryPreset: "Battery Pack Preset (Voltage-Only)",
      presetDiffTitle: "Preview Changes Before Apply (Before → After)",
      btnCancel: "Cancel",
      btnConfirmApply: "Confirm Apply",
      airfoilSelectPlaceholder: "-- Select standard airfoil preset --",
      batterySelectPlaceholder: "-- Select battery preset (3S–12S) --",
      airfoilCustomHint: "Label only — update aerodynamic coefficients below or import L2 .polar",
      noFinitePareto: "無有限前沿解 / No finite frontier points",
      noFiniteTornado: "No finite sensitivity data",
      noFiniteData: "No finite data",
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
      lblNMotors: "Motors n_motors",
      lblThrust: "Static Thrust (Each)",
      lblEtaP: "Prop Eff. η_p",
      lblTailType: "Tail Type",
      lblBoomLayout: "Boom Layout",
      lblVTailDihedral: "V-Tail Dihedral",
      lblWingletArea: "Winglet Area",
      lblYBoom: "Twin-Boom y_boom",
      lblSkinMode: "Skin Mode",
      lblRigidSkinPreset: "Rigid Skin Preset",
      rigidSkinSelectPlaceholder: "-- Select rigid skin preset --",
      taillessTwinBoomMsg: "Tailless ignores twin-boom mass/drag/torsion (N/A; boom_layout preserved)",
      lblSparOd: "Spar OD",
      lblSparT: "Spar Wall t",
      lblArmH: "Tail Arm l_h",
      lblFuseLen: "Fuselage Len",
      btnFullSpec: "Full 13-Subsystem & BOM Editor",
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
      btnApplyPareto: "Confirm Apply",
      paretoHint: "Click a Pareto scatter dot to inspect Before → After (Δ) & apply",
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
      modalTitle: "Full 13-Subsystem & BOM Visual Editor (Zero Raw JSON)",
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
      ["tail_type", "尾翼構型 tail_type", "-", 1, 0, "select", { options: ["conventional", "v_tail", "tailless"] }],
      ["v_tail_dihedral_deg", "V尾上反角 Γ_v", "deg", 1, 1],
      ["winglet_area_m2", "小翼面積 S_winglet", "m²", 1, 0.005],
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
      ["n_motors", "馬達數 n_motors", "ea", 1, 1, "int", { min: 1 }],
      ["prop_name", "螺旋槳型號", "-", 1, 0, "text"],
      ["diameter_m", "螺旋槳直徑", "mm", 1000, 5],
      ["pitch_m", "螺旋槳螺距", "mm", 1000, 5],
      ["eta_p", "槳效 η_p", "-", 1, 0.02],
      ["eta_em", "馬達電變效率", "-", 1, 0.02],
      ["static_thrust_n", "單顆靜推力", "N", 1, 1],
      ["rpm_nominal", "額定轉速", "RPM", 1, 200],
      ["avionics_power_w", "航電耗功", "W", 1, 1],
      ["servo_stall_power_w", "舵機堵轉耗功", "W", 1, 2],
    ]},
    { id: "battery", labelZh: "battery 電池", labelEn: "battery", fields: [
      ["name", "電池組名稱", "-", 1, 0, "text"],
      ["capacity_ah", "標稱容量", "Ah", 1, 0.5],
      ["nominal_voltage_v", "標稱電壓", "V", 1, 0.1],
      ["V_0_v", "開路初始電壓 V_0", "V", 1, 0.1],
      ["V_cutoff_v", "截止保護電壓 V_cutoff", "V", 1, 0.1],
      ["mass_kg", "電池質量", "kg", 1, 0.05],
      ["i_max_a", "最大電流", "A", 1, 5],
      ["dcir_ohm", "直流內阻 DCIR", "mΩ", 1000, 2],
      ["peukert_n", "Peukert 指數 n", "-", 1, 0.01],
      ["dod", "放電深度 DOD", "%", 100, 2],
      ["go_around_ocv_v", "重飛開路電壓", "V", 1, 0.2],
    ]},
    { id: "structure", labelZh: "structure 結構", labelEn: "structure", fields: [
      ["boom_layout", "尾管配置 boom_layout", "-", 1, 0, "select", { options: ["single_boom", "twin_boom"] }],
      ["y_boom_m", "雙尾撐間距 y_boom", "m", 1, 0.02, "number", { nullable: true, placeholder: "auto (0.25·b)" }],
      ["skin_mode", "蒙皮模式 skin_mode", "-", 1, 0, "select", { options: ["corrugated_cardboard", "composite_or_rigid"] }],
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
    { id: "rigid_skin", labelZh: "rigid_skin 剛性蒙皮", labelEn: "rigid_skin", fields: [
      ["t_skin_m", "蒙皮厚度 t_skin", "mm", 1000, 0.05],
      ["tau_allow_pa", "許用剪應力 τ_allow", "MPa", 1e-6, 1],
      ["E_skin_pa", "彈性模數 E_skin", "GPa", 1e-9, 0.5],
      ["nu_skin", "蒲松比 ν_skin", "-", 1, 0.01],
      ["dbox_area_factor", "D-box 面積係數", "-", 1, 0.005],
      ["confidence_tier", "信心等級", "-", 1, 0, "select", { options: ["經驗公式估算", "數值模擬", "實測", "待實測"] }],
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
    span_m: { path: "wing.span_m", scale: 1, unit: "m" },
    "wing.span_m": { path: "wing.span_m", scale: 1, unit: "m" },
    aspect_ratio: { path: "wing.aspect_ratio", scale: 1, unit: "-" },
    "wing.aspect_ratio": { path: "wing.aspect_ratio", scale: 1, unit: "-" },
    taper_ratio: { path: "wing.taper_ratio", scale: 1, unit: "-" },
    "wing.taper_ratio": { path: "wing.taper_ratio", scale: 1, unit: "-" },
    rib_spacing_m: { path: "wing.rib_spacing_m", scale: 1, unit: "m" },
    "wing.rib_spacing_m": { path: "wing.rib_spacing_m", scale: 1, unit: "m" },
    v_cruise_ms: { path: "mission.v_cruise_ms", scale: 1, unit: "m/s" },
    "mission.v_cruise_ms": { path: "mission.v_cruise_ms", scale: 1, unit: "m/s" },
    spar_od_m: { path: "structure.spar_od_m", scale: 1, unit: "m" },
    spar_od_mm: { path: "structure.spar_od_m", scale: 1000, unit: "mm" },
    "structure.spar_od_m": { path: "structure.spar_od_m", scale: 1, unit: "m" },
    spar_thickness_m: { path: "structure.spar_thickness_m", scale: 1, unit: "m" },
    "structure.spar_thickness_m": { path: "structure.spar_thickness_m", scale: 1, unit: "m" },
    boom_od_m: { path: "structure.boom_od_m", scale: 1, unit: "m" },
    boom_od_mm: { path: "structure.boom_od_m", scale: 1000, unit: "mm" },
    "structure.boom_od_m": { path: "structure.boom_od_m", scale: 1, unit: "m" },
    volume_h: { path: "tail.volume_h", scale: 1, unit: "-" },
    "tail.volume_h": { path: "tail.volume_h", scale: 1, unit: "-" },
    capacity_ah: { path: "battery.capacity_ah", scale: 1, unit: "Ah" },
    "battery.capacity_ah": { path: "battery.capacity_ah", scale: 1, unit: "Ah" },
    f_rough: { path: "airfoil.f_rough", scale: 1, unit: "-" },
    "airfoil.f_rough": { path: "airfoil.f_rough", scale: 1, unit: "-" },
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
    paretoCoords: [],
    selectedParetoPt: null,
    matrixData: null,
    highlightThreshold: null,
    bibExpanded: true,
    version: "1.2.0",
    presets: { airfoils: [], batteries: [], rigid_skins: [] },
    pendingAirfoilPresetId: null,
    pendingBatteryPresetId: null,
    pendingRigidSkinPresetId: null,
    pendingModalAirfoilPresetId: null,
    pendingModalBatteryPresetId: null,
    pendingModalRigidSkinPresetId: null,
    pendingAutoTrimResult: null,
    autoTrimInFlight: false,
    autoTrimLockedVars: [],
    autoTrimAllowMeasured: false,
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
    const weights = { measured: 0, simulated: 0, "auto-sized": 0, literature: 0, assumed: 0 };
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
     4b. Offline Airfoil & Battery Preset Helpers (Zero Silent Overwrite)
     --------------------------------------------------------------- */
  const AIRFOIL_FIELD_META = [
    ["name", "翼型名稱", "-", 1, "text"],
    ["thickness_ratio", "t/c", "%", 100, 2],
    ["max_thickness_xc", "x/c", "-", 1, 2],
    ["cl_max_2d", "Cl_max", "-", 1, 2],
    ["cm0", "Cm0", "-", 1, 3],
    ["alpha_0l_deg", "α_0L", "deg", 1, 1],
  ];

  const BATTERY_FIELD_META = [
    ["nominal_voltage_v", "標稱 V_nom", "V", 1, 2],
    ["V_0_v", "初始 V_0", "V", 1, 2],
    ["V_cutoff_v", "截止 V_cutoff", "V", 1, 2],
    ["go_around_ocv_v", "重飛 OCV", "V", 1, 2],
  ];

  const RIGID_SKIN_FIELD_META = [
    ["t_skin_m", "t_skin", "mm", 1000, 2],
    ["tau_allow_pa", "τ_allow", "MPa", 1e-6, 1],
    ["E_skin_pa", "E_skin", "GPa", 1e-9, 1],
    ["nu_skin", "ν_skin", "-", 1, 2],
    ["dbox_area_factor", "D-box factor", "-", 1, 3],
    ["confidence_tier", "信心等級", "-", 1, "text"],
  ];

  function updateTaillessTwinBoomNotice() {
    const notice = el("taillessTwinBoomNotice");
    if (!notice || !state.spec) return;
    const isNa =
      state.spec.tail?.tail_type === "tailless" &&
      state.spec.structure?.boom_layout === "twin_boom";
    notice.hidden = !isNa;
  }

  function findMatchingAirfoilPreset(airfoilObj) {
    if (!airfoilObj || !airfoilObj.name) return null;
    const needle = String(airfoilObj.name).trim().toLowerCase();
    return (state.presets.airfoils || []).find((p) => p.name.trim().toLowerCase() === needle) || null;
  }

  function isAirfoilCustomOrDivergent(airfoilObj) {
    if (!airfoilObj) return false;
    const match = findMatchingAirfoilPreset(airfoilObj);
    if (!match) return true;
    const numKeys = ["thickness_ratio", "max_thickness_xc", "cl_max_2d", "cm0", "alpha_0l_deg"];
    return numKeys.some((k) => {
      const a = Number(airfoilObj[k]);
      const b = Number(match.fields[k]);
      return !Number.isFinite(a) || Math.abs(a - b) > 1e-4;
    });
  }

  function updateAirfoilHintEl(hintEl, airfoilObj) {
    if (!hintEl) return;
    if (isAirfoilCustomOrDivergent(airfoilObj)) {
      hintEl.textContent = t("airfoilCustomHint");
      hintEl.hidden = false;
    } else {
      hintEl.textContent = "";
      hintEl.hidden = true;
    }
  }

  function populatePresetSelectEl(selectEl, items, placeholderKey, selectedId) {
    if (!selectEl) return;
    const opts = [`<option value="">${escapeHtml(t(placeholderKey))}</option>`];
    (items || []).forEach((item) => {
      opts.push(`<option value="${escapeHtml(item.id)}">${escapeHtml(item.name)}</option>`);
    });
    selectEl.innerHTML = opts.join("");
    selectEl.value = selectedId || "";
  }

  function populatePresetSelects() {
    populatePresetSelectEl(el("airfoilPresetSelect"), state.presets.airfoils, "airfoilSelectPlaceholder", state.pendingAirfoilPresetId);
    populatePresetSelectEl(el("batteryPresetSelect"), state.presets.batteries, "batterySelectPlaceholder", state.pendingBatteryPresetId);
    populatePresetSelectEl(el("rigidSkinPresetSelect"), state.presets.rigid_skins, "rigidSkinSelectPlaceholder", state.pendingRigidSkinPresetId);
  }

  function buildPresetDiffHtml(beforeObj, afterFields, metaList) {
    const rows = metaList.map(([key, label, unit, scale, dec]) => {
      const bRaw = beforeObj ? beforeObj[key] : undefined;
      const aRaw = afterFields ? afterFields[key] : undefined;
      let bTxt = "—";
      let aTxt = "—";
      let changed = false;
      if (dec === "text") {
        bTxt = bRaw != null ? String(bRaw) : "—";
        aTxt = aRaw != null ? String(aRaw) : "—";
        changed = bTxt !== aTxt;
      } else {
        const bVal = bRaw != null && Number.isFinite(Number(bRaw)) ? Number(bRaw) * scale : NaN;
        const aVal = aRaw != null && Number.isFinite(Number(aRaw)) ? Number(aRaw) * scale : NaN;
        bTxt = fmtNum(bVal, dec);
        aTxt = fmtNum(aVal, dec);
        changed = !Number.isFinite(bVal) || !Number.isFinite(aVal) || Math.abs(aVal - bVal) > 1e-6;
      }
      const unitTxt = unit && unit !== "-" ? ` ${unit}` : "";
      return `<tr>
        <td class="mono">${escapeHtml(label)}</td>
        <td class="mono">${escapeHtml(bTxt)}${escapeHtml(unitTxt)}</td>
        <td class="mono ${changed ? "diff-changed" : ""}">${escapeHtml(aTxt)}${escapeHtml(unitTxt)}</td>
      </tr>`;
    });
    return `<table class="diff-table">
      <thead><tr><th>欄位</th><th>Before</th><th>After</th></tr></thead>
      <tbody>${rows.join("")}</tbody>
    </table>`;
  }

  function _presetMeta(kind, scope) {
    const isModal = scope === "modal";
    if (kind === "airfoil") {
      return {
        pendingKey: isModal ? "pendingModalAirfoilPresetId" : "pendingAirfoilPresetId",
        diffBoxId: isModal ? "modalAirfoilPresetDiff" : "airfoilPresetDiff",
        diffBodyId: isModal ? "modalAirfoilPresetDiffBody" : "airfoilPresetDiffBody",
        selId: isModal ? "modalAirfoilPresetSelect" : "airfoilPresetSelect",
        pool: state.presets.airfoils || [],
        sectionKey: "airfoil",
        metaList: AIRFOIL_FIELD_META,
      };
    }
    if (kind === "rigid_skin") {
      return {
        pendingKey: isModal ? "pendingModalRigidSkinPresetId" : "pendingRigidSkinPresetId",
        diffBoxId: isModal ? "modalRigidSkinPresetDiff" : "rigidSkinPresetDiff",
        diffBodyId: isModal ? "modalRigidSkinPresetDiffBody" : "rigidSkinPresetDiffBody",
        selId: isModal ? "modalRigidSkinPresetSelect" : "rigidSkinPresetSelect",
        pool: state.presets.rigid_skins || [],
        sectionKey: "rigid_skin",
        metaList: RIGID_SKIN_FIELD_META,
      };
    }
    return {
      pendingKey: isModal ? "pendingModalBatteryPresetId" : "pendingBatteryPresetId",
      diffBoxId: isModal ? "modalBatteryPresetDiff" : "batteryPresetDiff",
      diffBodyId: isModal ? "modalBatteryPresetDiffBody" : "batteryPresetDiffBody",
      selId: isModal ? "modalBatteryPresetSelect" : "batteryPresetSelect",
      pool: state.presets.batteries || [],
      sectionKey: "battery",
      metaList: BATTERY_FIELD_META,
    };
  }

  function refreshPresetDiffPreview(kind, scope) {
    const isModal = scope === "modal";
    const targetSpec = isModal ? state.draftSpec : state.spec;
    const cfg = _presetMeta(kind, scope);
    const diffBox = el(cfg.diffBoxId);
    const diffBody = el(cfg.diffBodyId);
    if (!diffBox || !diffBody) return;
    const presetId = state[cfg.pendingKey];
    if (!presetId || !targetSpec) {
      diffBox.hidden = true;
      diffBody.innerHTML = "";
      return;
    }
    const preset = cfg.pool.find((p) => p.id === presetId);
    if (!preset) {
      diffBox.hidden = true;
      diffBody.innerHTML = "";
      return;
    }
    const beforeObj = targetSpec[cfg.sectionKey] || {};
    diffBody.innerHTML = buildPresetDiffHtml(beforeObj, preset.fields, cfg.metaList);
    diffBox.hidden = false;
  }

  async function applyPresetSelection(kind, scope) {
    const isModal = scope === "modal";
    const targetSpec = isModal ? state.draftSpec : state.spec;
    const cfg = _presetMeta(kind, scope);
    const presetId = state[cfg.pendingKey];
    if (!presetId || !targetSpec) return;
    const preset = cfg.pool.find((p) => p.id === presetId);
    if (!preset) return;

    if (!targetSpec[cfg.sectionKey]) targetSpec[cfg.sectionKey] = {};
    const dest = targetSpec[cfg.sectionKey];
    Object.entries(preset.fields || {}).forEach(([k, v]) => {
      dest[k] = v;
    });

    state[cfg.pendingKey] = null;
    const selEl = el(cfg.selId);
    if (selEl) selEl.value = "";
    refreshPresetDiffPreview(kind, scope);

    if (isModal) {
      renderModalBody();
      toast(`已在草稿套用 ${preset.name}（尚未重算主視窗，請點擊「套用並重算」）`, "ok");
    } else {
      syncSidebarFromSpec();
      try {
        await runSolve();
        toast(`已套用預設：${preset.name}`, "ok");
      } catch (err) {
        setStatus(t("statusSolveFail")(err.message), true);
        toast(err.message, "danger");
      }
    }
  }

  function cancelPresetSelection(kind, scope) {
    const cfg = _presetMeta(kind, scope);
    state[cfg.pendingKey] = null;
    const selEl = el(cfg.selId);
    if (selEl) selEl.value = "";
    refreshPresetDiffPreview(kind, scope);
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

  function drawGridAxes(ctx, w, h, pad, xLabel, yLabel, xMinIn, xMaxIn, yMinIn, yMaxIn) {
    const cBorder = cssVar("--border-subtle");
    const cAxis = cssVar("--border-strong");
    const cMuted = cssVar("--text-muted");
    const plotW = Math.max(10, w - pad.l - pad.r);
    const plotH = Math.max(10, h - pad.t - pad.b);

    let xMin = Number.isFinite(xMinIn) ? xMinIn : 0;
    let xMax = Number.isFinite(xMaxIn) ? xMaxIn : xMin + 1;
    if (xMax <= xMin) xMax = xMin + 1;
    let yMin = Number.isFinite(yMinIn) ? yMinIn : 0;
    let yMax = Number.isFinite(yMaxIn) ? yMaxIn : yMin + 1;
    if (yMax <= yMin) yMax = yMin + 1;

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
      ctx.fillText(fmtNum(xMin + (xMax - xMin) * frac, 1, "0.0"), x, h - pad.b + 13);
      ctx.textAlign = "right";
      ctx.fillText(fmtNum(yMin + (yMax - yMin) * frac, 1, "0.0"), pad.l - 5, y + 3);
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
    const tailType = state.spec?.tail?.tail_type || "conventional";
    const skinMode = state.spec?.structure?.skin_mode || "corrugated_cardboard";
    const nMotors = Math.max(1, Math.round(numOr(state.spec?.propulsion?.n_motors ?? bundle.propulsion?.n_motors, 1)));
    const isTailless = tailType === "tailless";
    const isRigidSkin = skinMode === "composite_or_rigid";
    const smPct = Number.isFinite(Number(bundle.stability?.sm_c1)) ? Number(bundle.stability.sm_c1) * 100 : NaN;
    const prevSmPct = prevBundle && Number.isFinite(Number(prevBundle.stability?.sm_c1)) ? Number(prevBundle.stability.sm_c1) * 100 : undefined;
    const smSt = !Number.isFinite(smPct)
      ? "danger"
      : isTailless
        ? (smPct >= 5 && smPct <= 12 ? "ok" : smPct >= 3 && smPct <= 15 ? "warn" : "danger")
        : (smPct >= 8 && smPct <= 15 ? "ok" : smPct >= 5 && smPct <= 18 ? "warn" : "danger");

    const skinVal = isRigidSkin
      ? (bundle.structures?.sf_skin_rigid ?? bundle.structures?.sf_skin_80)
      : bundle.structures?.sf_skin_90;
    const skinLv = isRigidSkin
      ? (lim.structures?.sf_skin_rigid ?? lim.structures?.sf_skin_80)
      : lim.structures?.sf_skin_90;
    const skinBv = isRigidSkin
      ? (bom.structures?.sf_skin_rigid ?? bom.structures?.sf_skin_80)
      : bom.structures?.sf_skin_90;
    const skinPv = isRigidSkin
      ? (prevBundle?.structures?.sf_skin_rigid ?? prevBundle?.structures?.sf_skin_80)
      : prevBundle?.structures?.sf_skin_90;
    const skinSt = isRigidSkin
      ? (Number.isFinite(skinVal) && skinVal >= 2.0 ? "ok" : Number.isFinite(skinVal) && skinVal >= 1.5 ? "warn" : "danger")
      : (Number.isFinite(bundle.structures?.sf_skin_90) && bundle.structures.sf_skin_90 >= 1.5 ? "ok" : Number.isFinite(bundle.structures?.sf_skin_90) && bundle.structures.sf_skin_90 >= 1.0 ? "warn" : "danger");
    const skinTier = isRigidSkin
      ? (state.spec?.rigid_skin?.confidence_tier || "待實測")
      : (bundle.fidelity_map?.cardboard || "L1");

    const defs = [
      { label: "V_stall", val: bundle.aerodynamics?.v_stall_ms, lv: lim.aerodynamics?.v_stall_ms, bv: bom.aerodynamics?.v_stall_ms, pv: prevBundle?.aerodynamics?.v_stall_ms, unit: "m/s", fmt: (v) => fmtNum(v, 2), st: Number.isFinite(bundle.aerodynamics?.v_stall_ms) && bundle.aerodynamics.v_stall_ms <= (mission.v_stall_req_ms || 12) ? "ok" : "danger", goodDown: true, tier: bundle.fidelity_map?.aerodynamics || "L1" },
      { label: "t_real", val: bundle.propulsion?.t_real_min, lv: lim.propulsion?.t_real_min, bv: bom.propulsion?.t_real_min, pv: prevBundle?.propulsion?.t_real_min, unit: "min", fmt: (v) => fmtNum(v, 1), st: Number.isFinite(bundle.propulsion?.t_real_min) && bundle.propulsion.t_real_min >= (mission.endurance_req_min || 30) ? "ok" : "warn", goodDown: false, tier: bundle.fidelity_map?.propulsion || "L1" },
      { label: "L/D (cruise)", val: bundle.aerodynamics?.l_over_d, lv: lim.aerodynamics?.l_over_d, bv: bom.aerodynamics?.l_over_d, pv: prevBundle?.aerodynamics?.l_over_d, unit: "", fmt: (v) => fmtNum(v, 2), st: Number.isFinite(bundle.aerodynamics?.l_over_d) && bundle.aerodynamics.l_over_d >= 10 ? "ok" : "warn", goodDown: false, tier: bundle.fidelity_map?.aerodynamics || "L1" },
      { label: "RoC", val: bundle.propulsion?.roc_s0_ms, lv: lim.propulsion?.roc_s0_ms, bv: bom.propulsion?.roc_s0_ms, pv: prevBundle?.propulsion?.roc_s0_ms, unit: "m/s", fmt: (v) => fmtNum(v, 2), st: Number.isFinite(bundle.propulsion?.roc_s0_ms) && bundle.propulsion.roc_s0_ms >= (mission.roc_target_ms || 3) ? "ok" : "warn", goodDown: false, tier: bundle.fidelity_map?.propulsion || "L1" },
      { label: "SF_spar", val: bundle.structures?.sf_spar, lv: lim.structures?.sf_spar, bv: bom.structures?.sf_spar, pv: prevBundle?.structures?.sf_spar, unit: "", fmt: (v) => fmtNum(v, 2), st: Number.isFinite(bundle.structures?.sf_spar) && bundle.structures.sf_spar >= 1.5 ? "ok" : Number.isFinite(bundle.structures?.sf_spar) && bundle.structures.sf_spar >= 1.0 ? "warn" : "danger", goodDown: false, tier: bundle.fidelity_map?.structures || "L1" },
      { label: isRigidSkin ? "SF_skin,rigid" : "SF_skin,90", val: skinVal, lv: skinLv, bv: skinBv, pv: skinPv, unit: "", fmt: (v) => fmtNum(v, 2), st: skinSt, goodDown: false, tier: skinTier },
      { label: "SM_C1", val: smPct, lv: Number.isFinite(lim.stability?.sm_c1) ? lim.stability.sm_c1 * 100 : NaN, bv: Number.isFinite(bom.stability?.sm_c1) ? bom.stability.sm_c1 * 100 : NaN, pv: prevSmPct, unit: "%", fmt: (v) => Number.isFinite(v) ? `${v >= 0 ? "+" : ""}${v.toFixed(1)}` : "N/A", st: smSt, goodDown: false, tier: bundle.fidelity_map?.stability || "L1" },
      { label: "OEW / W_act", val: bundle.mass?.oew_kg, lv: lim.mass?.w_act_kg, bv: bom.mass?.w_act_kg, pv: prevBundle?.mass?.oew_kg, unit: "kg", fmt: (v) => fmtNum(v, 2), st: Number.isFinite(bundle.mass?.oew_kg) && bundle.mass.oew_kg <= (mission.oew_max_kg || 99) ? "ok" : "warn", goodDown: true, tier: "BOM" },
    ];
    if (nMotors >= 2) {
      const oeiVal = bundle.propulsion?.oei_thrust_margin;
      defs.push({
        label: `OEI (${nMotors}M)`,
        val: oeiVal,
        lv: lim.propulsion?.oei_thrust_margin,
        bv: bom.propulsion?.oei_thrust_margin,
        pv: prevBundle?.propulsion?.oei_thrust_margin,
        unit: "x",
        fmt: (v) => fmtNum(v, 2),
        st: Number.isFinite(Number(oeiVal)) && Number(oeiVal) >= 1.0 ? "ok" : "warn",
        goodDown: false,
        tier: "DIAG",
      });
    }

    el("kpiGrid").innerHTML = defs
      .map((d) => {
        let deltaHtml = `<span class="kpi-delta flat">—</span>`;
        if (d.pv !== undefined && Number.isFinite(d.pv) && Number.isFinite(d.val) && Math.abs(d.val - d.pv) > 0.005) {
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
    const geo = bundle.geometry || {};
    const stab = bundle.stability || {};
    const mass = bundle.mass || {};

    const cAccent = cssVar("--accent-primary");
    const cInfo = cssVar("--status-info");
    const cOk = cssVar("--status-ok");
    const cWarn = cssVar("--status-warn");
    const cDanger = cssVar("--status-danger");
    const cText = cssVar("--text-primary");
    const cMuted = cssVar("--text-muted");
    const cElev = cssVar("--bg-elevated");
    const cBorder = cssVar("--border-strong");

    const tailType = spec.tail?.tail_type || "conventional";
    const isTailless = tailType === "tailless";
    const isVTail = tailType === "v_tail";
    const vDihedralDeg = Math.max(1, Math.min(84, numOr(spec.tail?.v_tail_dihedral_deg, 35)));
    const wingletAreaM2 = Math.max(0, numOr(spec.tail?.winglet_area_m2, 0));
    const boomLayout = spec.structure?.boom_layout || "single_boom";
    const isTwinBoom = !isTailless && boomLayout === "twin_boom";
    const nMotors = Math.max(1, Math.round(numOr(spec.propulsion?.n_motors ?? bundle.propulsion?.n_motors, 1)));

    const b = Math.max(0.2, numOr(spec.wing?.span_m, 1.8));
    const yBoomRaw = Math.max(0.02, Math.min(b * 0.48, numOr(spec.structure?.y_boom_m, 0.25 * b)));
    const arWing = Math.max(1.0, numOr(spec.wing?.aspect_ratio, 6.0));
    const taper = Math.max(0.1, Math.min(1.0, numOr(spec.wing?.taper_ratio, 0.7)));
    const sweepDeg = Math.max(-60, Math.min(60, numOr(spec.wing?.sweep_qc_deg, 0)));
    const sweepRad = (sweepDeg * Math.PI) / 180;
    const fLenRaw = Math.max(0.3, numOr(spec.fuselage?.length_m, 1.1));
    const fWidRaw = Math.max(0.04, numOr(spec.fuselage?.width_m, 0.14));
    const lH = Math.max(0.1, numOr(spec.tail?.arm_h_m, 0.65));
    const arH = Math.max(1.0, numOr(spec.tail?.ar_h, 4.0));
    const cRootRaw = Math.max(0.05, numOr(geo.c_r_m, 0.3));
    const cTipRaw = Math.max(0.02, numOr(geo.c_t_m, cRootRaw * taper));
    const macRaw = Math.max(0.05, numOr(geo.mac_m, 0.3));
    const sW = Math.max(0.01, numOr(geo.s_w_m2, (b * b) / arWing));
    const sH = isTailless ? 0.0 : Math.max(0.005, numOr(geo.s_h_m2, 0.12));
    const sV = Math.max(0.0, numOr(geo.s_v_m2, isTailless ? wingletAreaM2 : 0.04));
    const sVtailTot = Math.max(0.005, numOr(geo.s_vtail_tot_m2, sH + sV));
    const bHRaw = isVTail
      ? Math.sqrt(Math.max(0.01, sVtailTot * arH)) * Math.cos((vDihedralDeg * Math.PI) / 180)
      : Math.sqrt(Math.max(0.01, sH * arH));
    const cHRaw = isVTail
      ? sVtailTot / Math.max(0.1, Math.sqrt(Math.max(0.01, sVtailTot * arH)))
      : sH / Math.max(0.1, bHRaw);
    const xRootQcRaw = numOr(spec.fuselage?.x_w_root_qc_m, fLenRaw * 0.32);
    const xRootTeRaw = xRootQcRaw + 0.75 * cRootRaw;
    const xTipTeRaw = xRootQcRaw + (b * 0.5) * Math.tan(sweepRad) + 0.75 * cTipRaw;

    const maxExtentX = isTailless
      ? Math.max(0.4, fLenRaw, xRootTeRaw, xTipTeRaw)
      : Math.max(0.4, fLenRaw, xRootTeRaw, xTipTeRaw, xRootQcRaw + lH + cHRaw * 0.75);
    const scale = Math.max(1e-3, Math.min(440 / Math.max(0.8, maxExtentX), 92 / Math.max(0.5, b * 0.5)));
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
    const yBoomPx = Math.max(8, Math.min(halfB * 0.92, yBoomRaw * scale));
    const bH = isTwinBoom ? Math.max(bHRaw * scale, yBoomPx * 2.15) : bHRaw * scale;
    const cH = Math.max(8, cHRaw * scale);
    const xSpar = cx0 + numOr(spec.wing?.x_spar_m, xRootQcRaw) * scale;

    const cgC1Mm = numOr(mass.cg_c1_mm, fLenRaw * 350);
    const smC1 = numOr(stab.sm_c1, 0.0);
    const smC3 = numOr(stab.sm_c3, 0.0);
    const xNpMac = numOr(stab.x_np_mac, 0.35);
    const cnBeta = numOr(stab.c_n_beta, 0.0);
    const xCgRaw = cgC1Mm / 1000.0;
    const xAcRaw = xRootQcRaw + (b / 6) * Math.tan(sweepRad);
    const xNpRaw = xLeRoot / scale - cx0 / scale + xNpMac * macRaw;
    const xCg = Math.max(cx0 + 12, Math.min(cx0 + fLen - 12, cx0 + xCgRaw * scale));
    const xAc = Math.max(cx0 + 12, Math.min(cx0 + fLen - 12, cx0 + xAcRaw * scale));
    const xNp = Math.max(cx0 + 12, Math.min(cx0 + fLen - 12, xCg + smC1 * macRaw * scale));

    const wingPath = `M ${xLeRoot} ${cy - fWid * 0.35} L ${xLeTip} ${cy - halfB} L ${xTeTip} ${cy - halfB} L ${xTeRoot} ${cy - fWid * 0.35} L ${xTeRoot} ${cy + fWid * 0.35} L ${xTeTip} ${cy + halfB} L ${xLeTip} ${cy + halfB} L ${xLeRoot} ${cy + fWid * 0.35} Z`;
    const fusePath = `M ${cx0} ${cy - fWid * 0.35} Q ${cx0 - 16} ${cy} ${cx0} ${cy + fWid * 0.35} L ${cx0 + fLen * 0.55} ${cy + fWid * 0.5} L ${cx0 + fLen} ${cy + fWid * 0.16} L ${cx0 + fLen} ${cy - fWid * 0.16} L ${cx0 + fLen * 0.55} ${cy - fWid * 0.5} Z`;

    let tailSvg = "";
    if (!isTailless) {
      if (isVTail) {
        const vHalf = Math.max(12, bH * 0.5);
        const vSweepShift = cH * 0.35;
        const vTailUpper = `M ${xTailQc - cH * 0.25} ${cy - 3} L ${xTailQc - cH * 0.25 + vSweepShift} ${cy - vHalf} L ${xTailQc + cH * 0.65 + vSweepShift} ${cy - vHalf} L ${xTailQc + cH * 0.65} ${cy - 3} Z`;
        const vTailLower = `M ${xTailQc - cH * 0.25} ${cy + 3} L ${xTailQc - cH * 0.25 + vSweepShift} ${cy + vHalf} L ${xTailQc + cH * 0.65 + vSweepShift} ${cy + vHalf} L ${xTailQc + cH * 0.65} ${cy + 3} Z`;
        tailSvg = `
          <path class="planform-part" data-part="htail" role="button" tabindex="0" aria-label="V-Tail" d="${vTailUpper}" fill="${cInfo}" fill-opacity="0.22" stroke="${cInfo}" stroke-width="1.3" />
          <path class="planform-part" data-part="htail" role="button" tabindex="0" aria-label="V-Tail" d="${vTailLower}" fill="${cInfo}" fill-opacity="0.22" stroke="${cInfo}" stroke-width="1.3" />
          <rect class="planform-part" data-part="vtail" role="button" tabindex="0" aria-label="V-Tail Root" x="${xTailQc - 4}" y="${cy - 3}" width="${Math.max(16, cH * 0.68)}" height="6" rx="2" fill="${cAccent}" />
        `;
      } else {
        const hTailPath = `M ${xTailQc - cH * 0.3} ${cy - fWid * 0.16} L ${xTailQc - cH * 0.15} ${cy - bH * 0.5} L ${xTailQc + cH * 0.55} ${cy - bH * 0.5} L ${xTailQc + cH * 0.65} ${cy + bH * 0.5} L ${xTailQc - cH * 0.15} ${cy + bH * 0.5} L ${xTailQc - cH * 0.3} ${cy + fWid * 0.16} Z`;
        tailSvg = `
          <path class="planform-part" data-part="htail" role="button" tabindex="0" aria-label="Horizontal Tail" d="${hTailPath}" fill="${cInfo}" fill-opacity="0.18" stroke="${cInfo}" stroke-width="1.3" />
          <rect class="planform-part" data-part="vtail" role="button" tabindex="0" aria-label="Vertical Tail" x="${xTailQc - 4}" y="${cy - 3.5}" width="${Math.max(18, cH * 0.72)}" height="7" rx="2" fill="${cAccent}" />
        `;
      }
    } else if (wingletAreaM2 > 0) {
      const wlLen = Math.max(10, (xTeTip - xLeTip) * 0.85);
      const wlX = xLeTip + (xTeTip - xLeTip) * 0.15;
      tailSvg = `
        <rect class="planform-part" data-part="vtail" role="button" tabindex="0" aria-label="Winglet Port" x="${wlX}" y="${cy - halfB - 5}" width="${wlLen}" height="5" rx="1.5" fill="${cInfo}" stroke="${cAccent}" stroke-width="1" />
        <rect class="planform-part" data-part="vtail" role="button" tabindex="0" aria-label="Winglet Starboard" x="${wlX}" y="${cy + halfB}" width="${wlLen}" height="5" rx="1.5" fill="${cInfo}" stroke="${cAccent}" stroke-width="1" />
      `;
    }

    let boomSvg = "";
    if (isTwinBoom) {
      const boomFrac = Math.min(0.95, yBoomPx / Math.max(1, halfB));
      const xBoomStart = xRootQc + boomFrac * halfB * Math.tan(sweepRad);
      const xBoomEnd = xTailQc + cH * 0.4;
      boomSvg = `
        <line class="planform-part" data-part="boom" role="button" tabindex="0" aria-label="Twin Boom Port" x1="${xBoomStart}" y1="${cy - yBoomPx}" x2="${xBoomEnd}" y2="${cy - yBoomPx}" stroke="${cBorder}" stroke-width="3.2" stroke-linecap="round" />
        <line class="planform-part" data-part="boom" role="button" tabindex="0" aria-label="Twin Boom Starboard" x1="${xBoomStart}" y1="${cy + yBoomPx}" x2="${xBoomEnd}" y2="${cy + yBoomPx}" stroke="${cBorder}" stroke-width="3.2" stroke-linecap="round" />
      `;
    }

    const motorCoords = [];
    if (nMotors === 1) {
      motorCoords.push({ x: cx0, y: cy });
    } else {
      if (nMotors % 2 === 1) motorCoords.push({ x: cx0, y: cy });
      const pairs = Math.floor(nMotors / 2);
      for (let i = 0; i < pairs; i++) {
        const frac = pairs === 1 ? 0.34 : 0.24 + (i / Math.max(1, pairs - 1)) * 0.46;
        const dy = frac * halfB;
        const xLe = xLeRoot + frac * (xLeTip - xLeRoot);
        motorCoords.push({ x: xLe, y: cy - dy }, { x: xLe, y: cy + dy });
      }
    }
    const propR = Math.max(6, Math.min(16, numOr(spec.propulsion?.diameter_m, 0.35) * 0.42 * scale));
    const motorsSvg = motorCoords
      .map(
        (m, idx) => `
      <g class="planform-part" data-part="propulsion" role="button" tabindex="0" aria-label="Motor ${idx + 1}">
        <rect x="${m.x - 4}" y="${m.y - 4}" width="12" height="8" rx="2" fill="${cElev}" stroke="${cAccent}" stroke-width="1.2" />
        <line x1="${m.x - 6}" y1="${m.y - propR}" x2="${m.x - 6}" y2="${m.y + propR}" stroke="${cWarn}" stroke-width="2" stroke-linecap="round" />
      </g>`
      )
      .join("");

    const smPct = smC1 * 100;
    const smOk = isTailless ? smPct >= 5 && smPct <= 12 : smPct >= 8 && smPct <= 15;
    const smWarn = isTailless ? smPct >= 3 && smPct <= 15 : smPct >= 5 && smPct <= 18;

    const partInfo = {
      wing: `<strong>Main Wing</strong> — Span ${fmtNum(b, 2)} m · AR ${fmtNum(arWing, 2)} · S ${fmtNum(sW, 3)} m² · c_r ${fmtNum(cRootRaw * 1000, 0)} mm`,
      fuselage: `<strong>Fuselage</strong> — L ${fmtNum(fLenRaw, 2)} m · W ${fmtNum(fWidRaw * 1000, 0)} mm · S_wet ${fmtNum(bundle.aerodynamics?.swet_f_m2, 3)} m²`,
      htail: isVTail
        ? `<strong>V-Tail</strong> — Γ_v ${fmtNum(vDihedralDeg, 1)}° · S_tot ${fmtNum(sVtailTot, 3)} m² · l_h ${fmtNum(lH, 2)} m`
        : `<strong>H-Tail</strong> — l_h ${fmtNum(lH, 2)} m · S_h ${fmtNum(sH, 3)} m² · V_H ${fmtNum(spec.tail?.volume_h, 2)}`,
      vtail: isTailless
        ? `<strong>Winglets</strong> — S_winglet ${fmtNum(wingletAreaM2, 3)} m² · C_nβ ${fmtNum(cnBeta, 3)}`
        : `<strong>V-Tail</strong> — S_v ${fmtNum(sV, 3)} m² · C_nβ ${fmtNum(cnBeta, 3)}`,
      boom: `<strong>Twin Boom</strong> — ±y_boom ${fmtNum(yBoomRaw, 3)} m · SF_boom ${fmtNum(bundle.structures?.sf_boom, 2)} · θ ${fmtNum(bundle.structures?.theta_boom_deg, 2)}°`,
      propulsion: `<strong>Propulsion (${nMotors}x)</strong> — T_0 total ${fmtNum(nMotors * numOr(spec.propulsion?.static_thrust_n, 0), 1)} N · OEI ${bundle.propulsion?.oei_thrust_margin != null ? fmtNum(bundle.propulsion.oei_thrust_margin, 2) + "x" : "N/A"}`,
      spar: `<strong>Main Spar</strong> — OD ${fmtNum(numOr(spec.structure?.spar_od_m, 0) * 1000, 1)} mm · SF_spar ${fmtNum(bundle.structures?.sf_spar, 2)}`,
      cg: `<strong>CG (C1)</strong> — ${fmtNum(mass.cg_c1_mm, 1)} mm · SM_C1 ${smPct >= 0 ? "+" : ""}${fmtNum(smPct, 1)}% MAC`,
      ac: `<strong>AC</strong> — x_ac ${fmtNum(xAcRaw, 3)} m · MAC ${fmtNum(macRaw, 3)} m`,
      np: `<strong>NP</strong> — x_np/MAC ${fmtNum(stab.x_np_mac, 3)} · SM_C3 ${fmtNum(smC3 * 100, 1)}%`,
    };
    void xNpRaw;

    svg.innerHTML = `
      <line x1="20" y1="${cy}" x2="620" y2="${cy}" stroke="${cBorder}" stroke-dasharray="4 4" stroke-width="1" />
      ${boomSvg}
      <path class="planform-part" data-part="wing" role="button" tabindex="0" aria-label="Main Wing" d="${wingPath}" fill="${cAccent}" fill-opacity="0.20" stroke="${cAccent}" stroke-width="1.4" />
      <line class="planform-part" data-part="spar" role="button" tabindex="0" aria-label="Main Spar" x1="${xSpar}" y1="${cy - halfB * 0.94}" x2="${xSpar}" y2="${cy + halfB * 0.94}" stroke="${cInfo}" stroke-width="2.4" stroke-linecap="round" />
      ${tailSvg}
      <path class="planform-part" data-part="fuselage" role="button" tabindex="0" aria-label="Fuselage" d="${fusePath}" fill="${cElev}" stroke="${cBorder}" stroke-width="1.3" />
      ${motorsSvg}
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
        <line x1="${xNp}" y1="${cy}" x2="${xNp + 20}" y2="${cy + 30}" stroke="${smOk ? cWarn : cDanger}" stroke-width="1" stroke-dasharray="2 2" />
        <polygon points="${xNp},${cy - 5.5} ${xNp + 5},${cy + 4} ${xNp - 5},${cy + 4}" fill="${smOk ? cWarn : cDanger}" stroke="${cText}" stroke-width="1" />
        <text x="${xNp + 22}" y="${cy + 36}" text-anchor="start" fill="${smOk ? cWarn : cDanger}" font-size="10" font-weight="700" font-family="JetBrains Mono, Consolas, monospace">NP</text>
      </g>
      <text x="16" y="20" fill="${cMuted}" font-size="10" font-family="JetBrains Mono, Consolas, monospace">TOP-DOWN · ${escapeHtml(tailType.toUpperCase())} · ${nMotors}M · SCALE ${scale.toFixed(0)} px/m</text>
    `;

    svg.querySelectorAll(".planform-part").forEach((node) => {
      const show = () => {
        el("planformHud").firstElementChild.innerHTML = partInfo[node.dataset.part] || "";
      };
      node.addEventListener("mouseenter", show);
      node.addEventListener("focus", show);
    });

    const pill = el("smPill");
    pill.textContent = Number.isFinite(Number(stab.sm_c1)) ? `SM ${smPct >= 0 ? "+" : ""}${smPct.toFixed(1)}%` : "SM N/A";
    pill.className = `badge num ${Number.isFinite(Number(stab.sm_c1)) && smOk ? "ok" : Number.isFinite(Number(stab.sm_c1)) && smWarn ? "warn" : "danger"}`;
    el("planformMetrics").textContent = `S = ${fmtNum(geo.s_w_m2, 3)} m² · MAC = ${fmtNum(geo.mac_m, 3)} m · CG = ${fmtNum(mass.cg_c1_mm, 1)} mm`;
  }

  function drawVnChart(bundle) {
    const canvas = el("vnChart");
    const pts = ((bundle && bundle.loads && bundle.loads.vn_points) || []).filter(
      (pt) =>
        pt &&
        Number.isFinite(pt.v_eas_ms) &&
        Number.isFinite(pt.n_limit_pos) &&
        Number.isFinite(pt.n_limit_neg) &&
        Number.isFinite(pt.n_ult_pos) &&
        Number.isFinite(pt.n_ult_neg)
    );
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p) return null;
      const { ctx, w, h } = p;
      if (!pts.length) {
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("noFiniteData"), w / 2, h / 2);
        return null;
      }
      const pad = { l: 42, r: 16, t: 18, b: 30 };
      const xs = pts.map((pt) => pt.v_eas_ms);
      const ys = pts.flatMap((pt) => [pt.n_ult_pos, pt.n_ult_neg, pt.n_limit_pos, pt.n_limit_neg]);
      const xMin = 0;
      const xMax = Math.max(1, ...xs) * 1.08;
      const yMin = Math.min(-1, ...ys) * 1.15;
      const yMax = Math.max(1, ...ys) * 1.15;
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
      if (hi && Number.isFinite(bundle.aerodynamics?.v_stall_ms)) {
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
        return `<strong>${escapeHtml(best.label)} · V=${fmtNum(best.v_eas_ms, 1)} m/s</strong><br/>Limit: +${fmtNum(best.n_limit_pos, 2)} / ${fmtNum(best.n_limit_neg, 2)} G<br/>Ult: +${fmtNum(best.n_ult_pos, 2)} / ${fmtNum(best.n_ult_neg, 2)} G`;
      }
      return null;
    };
    chartRegistry.vnChart = draw;
    draw(null, null);
    attachChartHover("vnChart");
    el("vnMeta").textContent = `n_lim: +${fmtNum(bundle?.loads?.n_design_limit_pos, 2)} / ${fmtNum(bundle?.loads?.n_design_limit_neg, 2)} G · V_s: ${fmtNum(bundle?.aerodynamics?.v_stall_ms, 2)} m/s`;
  }

  function drawTwWsChart(cd) {
    const canvas = el("twWsChart");
    const xsRaw = (cd && cd.ws_grid_pa) || [];
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p) return null;
      const { ctx, w, h } = p;
      const xs = xsRaw.filter(Number.isFinite);
      if (!xs.length || !cd || !cd.curves) {
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("noFiniteData"), w / 2, h / 2);
        return null;
      }
      const pad = { l: 42, r: 16, t: 18, b: 30 };
      const allY = [
        ...(cd.curves.cruise || []),
        ...(cd.curves.climb || []),
        ...(cd.curves.turn || []),
        ...(cd.curves.takeoff_roll || []),
        cd.operating_point ? cd.operating_point[1] : NaN,
      ].filter(Number.isFinite);
      const xMin = Math.min(...xs);
      const xMax = Math.max(...xs);
      const yMin = 0;
      const yMax = Math.min(1.5, Math.max(0.2, ...allY) * 1.15);
      const ax = drawGridAxes(ctx, w, h, pad, "W/S (Pa)", "T/W", xMin, xMax, yMin, yMax);
      const palette = {
        cruise: cssVar("--status-info"),
        climb: cssVar("--status-ok"),
        turn: cssVar("--status-warn"),
        takeoff_roll: cssVar("--accent-primary"),
      };
      for (const [k, arr] of Object.entries(cd.curves)) {
        if (!Array.isArray(arr)) continue;
        ctx.strokeStyle = palette[k] || cssVar("--text-primary");
        ctx.lineWidth = 2;
        ctx.beginPath();
        let started = false;
        xsRaw.forEach((xv, i) => {
          const yv = arr[i];
          if (!Number.isFinite(xv) || !Number.isFinite(yv)) {
            started = false;
            return;
          }
          const px = ax.mapX(xv);
          const py = ax.mapY(Math.min(yMax, Math.max(yMin, yv)));
          if (!started) { ctx.moveTo(px, py); started = true; }
          else ctx.lineTo(px, py);
        });
        ctx.stroke();
      }
      if (Number.isFinite(cd.ws_stall_pa) && cd.ws_stall_pa >= xMin && cd.ws_stall_pa <= xMax) {
        const sx = ax.mapX(cd.ws_stall_pa);
        ctx.strokeStyle = cssVar("--status-danger");
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(sx, pad.t);
        ctx.lineTo(sx, h - pad.b);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      const opWs = cd.operating_point ? cd.operating_point[0] : NaN;
      const opTw = cd.operating_point ? cd.operating_point[1] : NaN;
      if (Number.isFinite(opWs) && Number.isFinite(opTw)) {
        const ox = ax.mapX(opWs);
        const oy = ax.mapY(Math.min(yMax, Math.max(yMin, opTw)));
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
      } else {
        el("twHighlightTag").hidden = true;
      }

      if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {
        const wsH = ax.invX(mx);
        let idx = 0;
        let bd = Infinity;
        xsRaw.forEach((xv, i) => {
          if (!Number.isFinite(xv)) return;
          const d = Math.abs(xv - wsH);
          if (d < bd) { bd = d; idx = i; }
        });
        ctx.strokeStyle = cssVar("--text-primary");
        ctx.globalAlpha = 0.35;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(ax.mapX(xsRaw[idx]), pad.t);
        ctx.lineTo(ax.mapX(xsRaw[idx]), h - pad.b);
        ctx.stroke();
        ctx.globalAlpha = 1;
        return `<strong>W/S = ${fmtNum(xsRaw[idx], 1)} Pa</strong><br/>cruise: ${fmtNum(cd.curves.cruise?.[idx], 3)} · climb: ${fmtNum(cd.curves.climb?.[idx], 3)}<br/>turn: ${fmtNum(cd.curves.turn?.[idx], 3)} · TO: ${fmtNum(cd.curves.takeoff_roll?.[idx], 3)}`;
      }
      return null;
    };
    chartRegistry.twWsChart = draw;
    draw(null, null);
    attachChartHover("twWsChart");
    el("twMeta").textContent = `Design Point: W/S = ${fmtNum(cd?.operating_point?.[0], 1)} Pa · T/W = ${fmtNum(cd?.operating_point?.[1], 3)}`;
  }

  function drawSchrenkChart(bundle) {
    const canvas = el("schrenkChart");
    const sch = bundle && bundle.loads && bundle.loads.schrenk;
    const ysRaw = (sch && sch.y_stations_m) || [];
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p) return null;
      const { ctx, w, h } = p;
      const ys = ysRaw.filter(Number.isFinite);
      const finiteVals = [...((sch && sch.shear_n) || []), ...((sch && sch.moment_nm) || [])].filter(Number.isFinite);
      if (!ys.length || !finiteVals.length) {
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("noFiniteData"), w / 2, h / 2);
        return null;
      }
      const pad = { l: 44, r: 16, t: 18, b: 30 };
      const xMin = 0;
      const xMax = Math.max(0.1, ...ys);
      const yMin = Math.min(0, ...finiteVals);
      const yMax = Math.max(1, ...finiteVals) * 1.12;
      const ax = drawGridAxes(ctx, w, h, pad, "y (m)", "V (N) / M (N·m)", xMin, xMax, yMin, yMax);
      const cInfo = cssVar("--status-info");
      const cWarn = cssVar("--status-warn");
      const plot = (arr, color) => {
        if (!Array.isArray(arr)) return;
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        let started = false;
        ysRaw.forEach((yv, i) => {
          const val = arr[i];
          if (!Number.isFinite(yv) || !Number.isFinite(val)) {
            started = false;
            return;
          }
          const px = ax.mapX(yv);
          const py = ax.mapY(val);
          if (!started) { ctx.moveTo(px, py); started = true; }
          else ctx.lineTo(px, py);
        });
        ctx.stroke();
      };
      plot(sch.shear_n, cInfo);
      plot(sch.moment_nm, cWarn);

      const hi = state.highlightThreshold === "schrenk";
      el("schrenkHighlightTag").hidden = !hi;
      if (hi && Number.isFinite(ysRaw[0]) && Number.isFinite(sch.moment_nm?.[0])) {
        ctx.fillStyle = cWarn;
        ctx.beginPath();
        ctx.arc(ax.mapX(ysRaw[0]), ax.mapY(sch.moment_nm[0]), 6, 0, Math.PI * 2);
        ctx.fill();
      }

      if (mx !== null && mx >= pad.l && mx <= w - pad.r && my >= pad.t && my <= h - pad.b) {
        const yH = ax.invX(mx);
        let idx = 0;
        let bd = Infinity;
        ysRaw.forEach((yv, i) => {
          if (!Number.isFinite(yv)) return;
          const d = Math.abs(yv - yH);
          if (d < bd) { bd = d; idx = i; }
        });
        ctx.strokeStyle = cssVar("--text-primary");
        ctx.globalAlpha = 0.35;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(ax.mapX(ysRaw[idx]), pad.t);
        ctx.lineTo(ax.mapX(ysRaw[idx]), h - pad.b);
        ctx.stroke();
        ctx.globalAlpha = 1;
        return `<strong>y = ${fmtNum(ysRaw[idx], 3)} m</strong><br/>Shear V: ${fmtNum(sch.shear_n?.[idx], 2)} N<br/>Moment M: ${fmtNum(sch.moment_nm?.[idx], 2)} N·m`;
      }
      return null;
    };
    chartRegistry.schrenkChart = draw;
    draw(null, null);
    attachChartHover("schrenkChart");
    if (sch) {
      const tipMm = Number.isFinite(Number(sch.tip_deflection_m)) ? Number(sch.tip_deflection_m) * 1000 : NaN;
      el("schrenkMeta").textContent = `M_root: ${fmtNum(sch.moment_nm?.[0], 2)} N·m · V_root: ${fmtNum(sch.shear_n?.[0], 1)} N · δ_tip: ${fmtNum(tipMm, 1)} mm`;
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
      const hist = state.mcData.histograms?.[kpi];
      const stats = state.mcData.summary?.kpis?.[kpi];
      const edges = (hist && hist.edges) || [];
      const counts = (hist && hist.counts) || [];
      if (!hist || !stats || edges.length < 2 || !counts.length || !edges.every(Number.isFinite)) {
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("noFiniteData"), w / 2, h / 2);
        return null;
      }
      const pad = { l: 42, r: 16, t: 18, b: 30 };
      const xMin = edges[0];
      const xMax = edges[edges.length - 1];
      const yMax = Math.max(1, ...counts.filter(Number.isFinite)) * 1.15;
      const ax = drawGridAxes(ctx, w, h, pad, kpi, "Count", xMin, xMax, 0, yMax);
      const cAccent = cssVar("--accent-primary");
      counts.forEach((c, i) => {
        if (!Number.isFinite(c)) return;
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
          return `<strong>[${fmtNum(edges[idx], 2)}, ${fmtNum(edges[idx + 1], 2)}]</strong><br/>Count: ${counts[idx]} / ${state.mcData.summary.n_samples}`;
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
    const sum = data.summary || {};
    const sel = el("mcKpiSelect");
    const keys = Object.keys(data.histograms || {});
    const prev = sel.value;
    sel.innerHTML = keys
      .map((k) => `<option value="${escapeHtml(k)}">${escapeHtml(k)}</option>`)
      .join("");
    if (prev && keys.includes(prev)) sel.value = prev;
    const activeKpi = sel.value || keys[0];
    const kpiStats = activeKpi && sum.kpis ? sum.kpis[activeKpi] : null;
    const p50 = kpiStats && Number.isFinite(kpiStats.p50) ? kpiStats.p50.toFixed(2) : "N/A";
    const passPct = Number.isFinite(sum.redline_pass_rate) ? (sum.redline_pass_rate * 100).toFixed(1) : "N/A";
    el("mcStatsText").textContent = t("mcStats")(
      sum.n_samples || 0,
      p50,
      passPct,
      fmtNum(sum.elapsed_s, 3),
      sum.voltage_collapse_count ?? 0
    );
    if (activeKpi) drawMcChart(activeKpi);
  }

  function drawTornadoChart() {
    const canvas = el("tornadoChart");
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p) return null;
      const { ctx, w, h } = p;
      if (!state.sensData || !state.sensData.tornado || !state.sensData.tornado.bars?.length) {
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("notRunYet"), w / 2, h / 2);
        return null;
      }
      const bars = state.sensData.tornado.bars.slice(0, 8);
      const base = state.sensData.tornado.base_val;
      const vals = bars.flatMap((b) => [b.low_val, b.high_val, base]).filter(Number.isFinite);
      if (vals.length === 0 || !Number.isFinite(base)) {
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("noFiniteTornado"), w / 2, h / 2);
        return null;
      }
      const rawMin = Math.min(...vals);
      const rawMax = Math.max(...vals);
      const padV = Math.max(1e-6, (rawMax - rawMin) * 0.05);
      const vMin = rawMin - padV;
      const vMax = rawMax + padV;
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
        if (Number.isFinite(b.low_val)) {
          const lx = mapX(b.low_val);
          ctx.fillStyle = cssVar("--status-danger");
          ctx.fillRect(Math.min(lx, bx), y, Math.abs(bx - lx), bh);
        }
        if (Number.isFinite(b.high_val)) {
          const hx = mapX(b.high_val);
          ctx.fillStyle = cssVar("--status-ok");
          ctx.fillRect(Math.min(hx, bx), y, Math.abs(bx - hx), bh);
        }
        ctx.fillStyle = cssVar("--text-primary");
        ctx.font = '10px "JetBrains Mono", Consolas, monospace';
        ctx.textAlign = "right";
        ctx.fillText(String(b.parameter || "").slice(0, 15), pad.l - 6, y + bh * 0.72);
      });

      ctx.fillStyle = cssVar("--text-muted");
      ctx.font = '10px "JetBrains Mono", Consolas, monospace';
      ctx.textAlign = "center";
      ctx.fillText(`Base: ${fmtNum(base, 2)}`, bx, h - 8);

      if (mx !== null && my >= pad.t && my <= h - pad.b) {
        const idx = Math.floor((my - pad.t) / rowH);
        const b = bars[idx];
        if (b) {
          return `<strong>${escapeHtml(b.parameter)}</strong><br/>Low: ${fmtNum(b.low_val, 2)} · High: ${fmtNum(b.high_val, 2)}<br/>Base: ${fmtNum(base, 2)}`;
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
    el("tornadoKpiBadge").textContent = sensData?.tornado?.target_kpi || "t_real_min";
    el("tornadoMeta").textContent = `Base = ${fmtNum(sensData?.tornado?.base_val, 2)} (${sensData?.tornado?.target_kpi || "t_real_min"})`;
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

  function renderParetoPreviewDiff(pt) {
    const diffEl = el("paretoPreviewDiff");
    if (!diffEl || !pt || !state.spec) return;
    const rows = Object.entries(pt.design_vars || {}).map(([k, v]) => {
      const map = PARETO_VAR_MAP[k];
      const afterVal = Number(v);
      if (!map) {
        return `<tr>
          <td class="mono">${escapeHtml(k)}</td>
          <td class="mono">—</td>
          <td class="mono">${escapeHtml(fmtNum(afterVal, 3))}</td>
          <td class="mono">—</td>
          <td class="mono">—</td>
        </tr>`;
      }
      const rawBefore = getPath(state.spec, map.path);
      const beforeVal = rawBefore != null && Number.isFinite(Number(rawBefore)) ? Number(rawBefore) * map.scale : NaN;
      const delta = Number.isFinite(beforeVal) && Number.isFinite(afterVal) ? afterVal - beforeVal : NaN;
      const deltaStr = Number.isFinite(delta) ? `${delta >= 0 ? "+" : ""}${delta.toFixed(3)}` : "N/A";
      const changed = Number.isFinite(delta) && Math.abs(delta) > 1e-6;
      return `<tr>
        <td class="mono">${escapeHtml(k)}</td>
        <td class="mono">${escapeHtml(fmtNum(beforeVal, 3))} → <span class="${changed ? "diff-changed" : ""}">${escapeHtml(fmtNum(afterVal, 3))}</span></td>
        <td class="mono ${changed ? "diff-changed" : ""}">${escapeHtml(deltaStr)}</td>
        <td class="mono">${escapeHtml(map.unit || "-")}</td>
      </tr>`;
    });
    diffEl.innerHTML = `<table class="diff-table">
      <thead><tr><th>變數</th><th>Before → After</th><th>Δ</th><th>單位</th></tr></thead>
      <tbody>${rows.join("")}</tbody>
    </table>`;
  }

  function drawParetoChart() {
    const canvas = el("paretoChart");
    const draw = (mx, my) => {
      const p = prepareCanvas(canvas);
      if (!p) return null;
      const { ctx, w, h } = p;
      if (!state.paretoData || !(state.paretoData.frontier || []).length) {
        state.paretoCoords = [];
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("notRunYet"), w / 2, h / 2);
        return null;
      }
      const pts = state.paretoData.frontier.filter(
        (pt) => pt && pt.kpis && Number.isFinite(pt.kpis.t_real_min) && Number.isFinite(pt.kpis.oew_kg)
      );
      if (!pts.length) {
        state.paretoCoords = [];
        ctx.fillStyle = cssVar("--text-muted");
        ctx.font = '12px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(t("noFinitePareto"), w / 2, h / 2);
        return null;
      }
      const xs = pts.map((pt) => pt.kpis.oew_kg);
      const ys = pts.map((pt) => pt.kpis.t_real_min);
      const xMinRaw = Math.min(...xs);
      const xMaxRaw = Math.max(...xs);
      const yMinRaw = Math.min(...ys);
      const yMaxRaw = Math.max(...ys);
      const xPad = Math.max(0.05, (xMaxRaw - xMinRaw) * 0.05);
      const yPad = Math.max(0.5, (yMaxRaw - yMinRaw) * 0.05);
      const xMin = xMinRaw - xPad;
      const xMax = xMaxRaw + xPad;
      const yMin = yMinRaw - yPad;
      const yMax = yMaxRaw + yPad;
      const pad = { l: 44, r: 16, t: 18, b: 30 };
      const ax = drawGridAxes(ctx, w, h, pad, "OEW (kg)", "t_real (min)", xMin, xMax, yMin, yMax);
      const cOk = cssVar("--status-ok");
      const cWarn = cssVar("--status-warn");
      const cAccent = cssVar("--accent-primary");
      const cText = cssVar("--text-primary");

      const coords = pts.map((pt, i) => {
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
      state.paretoCoords = coords;

      if (mx !== null) {
        let best = null;
        let bd = 14;
        coords.forEach((pt) => {
          const d = Math.hypot(mx - pt.px, my - pt.py);
          if (d < bd) { bd = d; best = pt; }
        });
        if (best) {
          return `<strong>OEW ${fmtNum(best.kpis.oew_kg, 2)} kg · t_real ${fmtNum(best.kpis.t_real_min, 1)} min</strong><br/>${best.feasible ? "FEASIBLE" : "MIN-VIOLATION"} (viol=${fmtNum(best.total_violation, 3)})`;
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
      (state.paretoCoords || []).forEach((pt) => {
        const d = Math.hypot(mx - pt.px, my - pt.py);
        if (d < bd) { bd = d; best = pt; }
      });
      if (best) {
        state.selectedParetoPt = best;
        el("paretoPreviewText").textContent = `OEW ${fmtNum(best.kpis.oew_kg, 2)} kg · t_real ${fmtNum(best.kpis.t_real_min, 1)} min · ${best.feasible ? "FEASIBLE" : "MIN-VIOLATION"}`;
        renderParetoPreviewDiff(best);
        el("paretoPreviewBar").hidden = false;
        drawParetoChart();
      }
    });
  }

  function renderPareto(par) {
    state.paretoData = par;
    state.selectedParetoPt = null;
    el("paretoPreviewBar").hidden = true;
    const diffEl = el("paretoPreviewDiff");
    if (diffEl) diffEl.innerHTML = "";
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
        <td class="mono">${fmtNum(r.span_m, 2)}</td>
        <td class="mono">${fmtNum(r.aspect_ratio, 2)}</td>
        <td class="mono">${fmtNum(r.oew_kg, 3)}</td>
        <td class="mono">${fmtNum(r.w_act_kg, 3)}</td>
        <td class="mono">${fmtNum(r.v_stall_ms, 2)}</td>
        <td class="mono">${fmtNum(r.l_over_d, 2)}</td>
        <td class="mono">${Number.isFinite(Number(r.sm_c1)) && r.sm_c1 !== null ? `${(Number(r.sm_c1) * 100).toFixed(1)}%` : "N/A"}</td>
        <td class="mono">${fmtNum(r.t_real_min, 1)}</td>
        <td class="mono">${fmtNum(r.sf_spar, 2)}</td>
        <td class="mono">${r.taint_pct != null && Number.isFinite(Number(r.taint_pct)) ? `${Number(r.taint_pct).toFixed(1)}%` : "N/A"}</td>
        <td><span class="badge ${r.hard_passed ? "ok" : "warn"}">${r.hard_passed ? "PASS" : "WARN/FAIL"}</span></td>
      </tr>`)
      .join("");

    const scenarios =
      (data && data.redteam && data.redteam[0] && data.redteam[0].scenarios) || [];
    el("redteamBody").innerHTML = scenarios
      .map((s) => `<tr>
        <td class="mono"><strong>${escapeHtml(s.scenario_id)}</strong></td>
        <td>${escapeHtml(s.description)}</td>
        <td class="mono">${fmtNum(s.temperature_c, 0)}°C</td>
        <td class="mono">${fmtNum(s.v_cruise_ms, 1)}</td>
        <td class="mono">${fmtNum(s.t_real_min, 1)}</td>
        <td class="mono">${fmtNum(s.roc_s0_ms, 2)}</td>
        <td class="mono">${fmtNum(s.sf_spar, 2)}</td>
        <td class="mono">${fmtNum(s.sf_skin_80, 2)}</td>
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
    const provMap = (state.spec && state.spec.provenance) || {};
    if (totalB > 0) {
      segs = Object.entries(tb).map(([k, v]) => {
        const pct = ((Number(v) || 0) / totalB) * 100;
        const fieldPath = k.startsWith("input.")
          ? k.slice(6)
          : k.startsWith("sensitivity.")
            ? k.slice(12)
            : null;
        const tier = fieldPath ? provMap[fieldPath] : null;
        const col =
          tier === "measured"
            ? cssVar("--status-ok")
            : tier === "simulated"
              ? cssVar("--status-info")
              : tier === "auto-sized"
                ? cssVar("--accent-primary")
                : tier === "literature"
                  ? cssVar("--status-warn")
                  : tier === "assumed"
                    ? cssVar("--status-danger")
                    : k.includes("meas")
                      ? cssVar("--status-ok")
                      : k.includes("sim")
                        ? cssVar("--status-info")
                        : k.includes("auto")
                          ? cssVar("--accent-primary")
                          : k.includes("lit")
                            ? cssVar("--status-warn")
                            : cssVar("--status-danger");
        return { label: k, pct, color: col };
      });
    } else {
      const tot = Math.max(0.01, bomSum.effTotal);
      segs = [
        { label: "Measured (0.0)", pct: (bomSum.weights.measured / tot) * 100, color: cssVar("--status-ok") },
        { label: "Simulated (0.5)", pct: (bomSum.weights.simulated / tot) * 100, color: cssVar("--status-info") },
        { label: "Auto-Sized (0.75)", pct: ((bomSum.weights["auto-sized"] || 0) / tot) * 100, color: cssVar("--accent-primary") },
        { label: "Literature (0.8)", pct: (bomSum.weights.literature / tot) * 100, color: cssVar("--status-warn") },
        { label: "Assumed (1.0)", pct: (bomSum.weights.assumed / tot) * 100, color: cssVar("--status-danger") },
      ];
    }
    el("taintBar").innerHTML = segs
      .map((s) => `<div class="taint-seg" style="width:${fmtNum(s.pct, 1, "0.0")}%; background:${s.color};" title="${escapeHtml(s.label)}: ${fmtNum(s.pct, 1)}%"></div>`)
      .join("");
    el("taintLegend").innerHTML = segs
      .map((s) => `<span><span class="taint-dot" style="background:${s.color};"></span>${escapeHtml(s.label)} <strong class="mono">${fmtNum(s.pct, 1)}%</strong></span>`)
      .join("");
    const tp = bundle.taint_pct != null && Number.isFinite(Number(bundle.taint_pct)) ? Number(bundle.taint_pct) : 0;
    const hasTp = bundle.taint_pct != null && Number.isFinite(Number(bundle.taint_pct));
    const tpBadge = el("taintPctBadge");
    tpBadge.textContent = hasTp ? `Taint ${tp.toFixed(1)}%` : "Taint N/A";
    tpBadge.className = `badge num ${!hasTp ? "warn" : tp < 35 ? "ok" : tp < 65 ? "warn" : "danger"}`;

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
      const cls =
        c.status === "PASS"
          ? "pass"
          : c.status === "WARN"
            ? "warn"
            : c.status === "N/A"
              ? "info na"
              : "fail";
      const linked = mapRedlineToChart(c.symbol);
      const tr = document.createElement("tr");
      tr.className = "clickable-row" + (state.highlightThreshold === linked ? " active-highlight" : "");
      tr.tabIndex = 0;
      tr.innerHTML = `
        <td>${escapeHtml(c.tier)}</td>
        <td class="mono">${escapeHtml(c.symbol)}</td>
        <td>${escapeHtml(c.name)}</td>
        <td class="mono">${fmtNum(c.value, 4)} ${escapeHtml(c.unit)}</td>
        <td class="mono">${escapeHtml(c.threshold)}</td>
        <td class="mono">${fmtNum(c.margin, 4)}</td>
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
     7. Full 13-Subsystem & BOM Visual Editor Modal (Zero JSON)
     --------------------------------------------------------------- */
  function openFullSpecModal() {
    if (!state.spec) return;
    state.draftSpec = cloneDeep(state.spec);
    state.pendingModalAirfoilPresetId = null;
    state.pendingModalBatteryPresetId = null;
    state.pendingModalRigidSkinPresetId = null;
    renderModalTabs();
    renderModalBody();
    el("fullSpecModal").classList.add("open");
  }

  function closeFullSpecModal() {
    el("fullSpecModal").classList.remove("open");
    state.draftSpec = null;
    state.pendingModalAirfoilPresetId = null;
    state.pendingModalBatteryPresetId = null;
    state.pendingModalRigidSkinPresetId = null;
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
            ${["measured", "simulated", "auto-sized", "literature", "assumed"].map((pv) => `<option value="${pv}" ${it.provenance === pv ? "selected" : ""}>${pv}</option>`).join("")}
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
      body.innerHTML = "";
      if (sec.id === "airfoil") {
        const panel = document.createElement("div");
        panel.className = "modal-preset-panel";
        panel.innerHTML = `
          <div class="modal-preset-row">
            <label for="modalAirfoilPresetSelect">${escapeHtml(t("lblAirfoilPreset"))}</label>
            <select id="modalAirfoilPresetSelect" aria-label="Modal Airfoil Preset"></select>
          </div>
          <div id="modalAirfoilLabelHint" class="preset-hint" hidden></div>
          <div id="modalAirfoilPresetDiff" class="preset-diff" hidden>
            <div class="preset-diff-title">${escapeHtml(t("presetDiffTitle"))}</div>
            <div id="modalAirfoilPresetDiffBody" class="table-wrap"></div>
            <div class="preset-diff-actions">
              <button id="modalCancelAirfoilPresetBtn" type="button" class="ghost">${escapeHtml(t("btnCancel"))}</button>
              <button id="modalApplyAirfoilPresetBtn" type="button" class="primary">${escapeHtml(t("btnConfirmApply"))}</button>
            </div>
          </div>
        `;
        body.appendChild(panel);
        const selEl = el("modalAirfoilPresetSelect");
        populatePresetSelectEl(selEl, state.presets.airfoils, "airfoilSelectPlaceholder", state.pendingModalAirfoilPresetId);
        selEl.addEventListener("change", () => {
          state.pendingModalAirfoilPresetId = selEl.value || null;
          refreshPresetDiffPreview("airfoil", "modal");
        });
        el("modalApplyAirfoilPresetBtn").addEventListener("click", () => applyPresetSelection("airfoil", "modal"));
        el("modalCancelAirfoilPresetBtn").addEventListener("click", () => cancelPresetSelection("airfoil", "modal"));
        updateAirfoilHintEl(el("modalAirfoilLabelHint"), state.draftSpec.airfoil);
        refreshPresetDiffPreview("airfoil", "modal");
      } else if (sec.id === "battery") {
        const panel = document.createElement("div");
        panel.className = "modal-preset-panel";
        panel.innerHTML = `
          <div class="modal-preset-row">
            <label for="modalBatteryPresetSelect">${escapeHtml(t("lblBatteryPreset"))}</label>
            <select id="modalBatteryPresetSelect" aria-label="Modal Battery Preset"></select>
          </div>
          <div id="modalBatteryPresetDiff" class="preset-diff" hidden>
            <div class="preset-diff-title">${escapeHtml(t("presetDiffTitle"))}</div>
            <div id="modalBatteryPresetDiffBody" class="table-wrap"></div>
            <div class="preset-diff-actions">
              <button id="modalCancelBatteryPresetBtn" type="button" class="ghost">${escapeHtml(t("btnCancel"))}</button>
              <button id="modalApplyBatteryPresetBtn" type="button" class="primary">${escapeHtml(t("btnConfirmApply"))}</button>
            </div>
          </div>
        `;
        body.appendChild(panel);
        const selEl = el("modalBatteryPresetSelect");
        populatePresetSelectEl(selEl, state.presets.batteries, "batterySelectPlaceholder", state.pendingModalBatteryPresetId);
        selEl.addEventListener("change", () => {
          state.pendingModalBatteryPresetId = selEl.value || null;
          refreshPresetDiffPreview("battery", "modal");
        });
        el("modalApplyBatteryPresetBtn").addEventListener("click", () => applyPresetSelection("battery", "modal"));
        el("modalCancelBatteryPresetBtn").addEventListener("click", () => cancelPresetSelection("battery", "modal"));
        refreshPresetDiffPreview("battery", "modal");
      } else if (sec.id === "rigid_skin") {
        const panel = document.createElement("div");
        panel.className = "modal-preset-panel";
        panel.innerHTML = `
          <div class="modal-preset-row">
            <label for="modalRigidSkinPresetSelect">${escapeHtml(t("lblRigidSkinPreset"))}</label>
            <select id="modalRigidSkinPresetSelect" aria-label="Modal Rigid Skin Preset"></select>
          </div>
          <div id="modalRigidSkinPresetDiff" class="preset-diff" hidden>
            <div class="preset-diff-title">${escapeHtml(t("presetDiffTitle"))}</div>
            <div id="modalRigidSkinPresetDiffBody" class="table-wrap"></div>
            <div class="preset-diff-actions">
              <button id="modalCancelRigidSkinPresetBtn" type="button" class="ghost">${escapeHtml(t("btnCancel"))}</button>
              <button id="modalApplyRigidSkinPresetBtn" type="button" class="primary">${escapeHtml(t("btnConfirmApply"))}</button>
            </div>
          </div>
        `;
        body.appendChild(panel);
        const selEl = el("modalRigidSkinPresetSelect");
        populatePresetSelectEl(selEl, state.presets.rigid_skins, "rigidSkinSelectPlaceholder", state.pendingModalRigidSkinPresetId);
        selEl.addEventListener("change", () => {
          state.pendingModalRigidSkinPresetId = selEl.value || null;
          refreshPresetDiffPreview("rigid_skin", "modal");
        });
        el("modalApplyRigidSkinPresetBtn").addEventListener("click", () => applyPresetSelection("rigid_skin", "modal"));
        el("modalCancelRigidSkinPresetBtn").addEventListener("click", () => cancelPresetSelection("rigid_skin", "modal"));
        refreshPresetDiffPreview("rigid_skin", "modal");
      }

      let modalNaNotice = null;
      if (sec.id === "tail" || sec.id === "structure") {
        modalNaNotice = document.createElement("div");
        modalNaNotice.className = "na-notice";
        modalNaNotice.style.marginBottom = "10px";
        modalNaNotice.innerHTML = `<span class="badge info na">N/A</span><span>${escapeHtml(t("taillessTwinBoomMsg"))}</span>`;
        modalNaNotice.hidden = !(
          state.draftSpec.tail?.tail_type === "tailless" &&
          state.draftSpec.structure?.boom_layout === "twin_boom"
        );
        body.appendChild(modalNaNotice);
      }

      if (!state.draftSpec[sec.id]) state.draftSpec[sec.id] = {};
      const grid = document.createElement("div");
      grid.className = "modal-form-grid";
      sec.fields.forEach(([key, label, unit, scale, step, type, extra]) => {
        const curObj = state.draftSpec[sec.id] || {};
        const raw = curObj[key];
        const wrap = document.createElement("div");
        wrap.className = "field";
        wrap.innerHTML = `<label>${escapeHtml(label)}<span class="field-unit">${escapeHtml(unit)}</span></label>`;
        let inp;
        if (type === "select") {
          inp = document.createElement("select");
          inp.dataset.modalPath = `${sec.id}.${key}`;
          const opts = (extra && extra.options) || [];
          inp.innerHTML = opts.map((o) => `<option value="${escapeHtml(o)}">${escapeHtml(o)}</option>`).join("");
          if (raw !== undefined && raw !== null) inp.value = String(raw);
          inp.addEventListener("change", () => {
            state.draftSpec[sec.id][key] = inp.value;
            if (modalNaNotice) {
              modalNaNotice.hidden = !(
                state.draftSpec.tail?.tail_type === "tailless" &&
                state.draftSpec.structure?.boom_layout === "twin_boom"
              );
            }
          });
        } else {
          inp = document.createElement("input");
          inp.type = type === "text" ? "text" : "number";
          inp.dataset.modalPath = `${sec.id}.${key}`;
          const isNullable = Boolean(extra && extra.nullable);
          const isInt = type === "int";
          if (type !== "text") {
            inp.step = String(step);
            if (isInt) inp.min = String((extra && extra.min) ?? 1);
            if (extra && extra.placeholder) inp.placeholder = extra.placeholder;
            inp.value = raw != null && Number.isFinite(Number(raw))
              ? (isInt ? String(Math.round(Number(raw))) : Number((Number(raw) * scale).toFixed(4)))
              : "";
          } else {
            inp.className = "mono";
            inp.value = raw ?? "";
          }
          const onModalInput = () => {
            if (type === "text") {
              state.draftSpec[sec.id][key] = inp.value;
            } else if (isNullable && inp.value.trim() === "") {
              state.draftSpec[sec.id][key] = null;
            } else if (isInt) {
              const v = parseInt(inp.value, 10);
              if (Number.isFinite(v) && v >= 1) state.draftSpec[sec.id][key] = v;
            } else {
              const v = parseFloat(inp.value);
              if (Number.isFinite(v)) state.draftSpec[sec.id][key] = v / scale;
            }
            if (sec.id === "airfoil") {
              updateAirfoilHintEl(el("modalAirfoilLabelHint"), state.draftSpec.airfoil);
              refreshPresetDiffPreview("airfoil", "modal");
            } else if (sec.id === "battery") {
              refreshPresetDiffPreview("battery", "modal");
            } else if (sec.id === "rigid_skin") {
              refreshPresetDiffPreview("rigid_skin", "modal");
            }
          };
          inp.addEventListener("input", onModalInput);
          if (isNullable || isInt) inp.addEventListener("change", onModalInput);
        }
        wrap.appendChild(inp);
        grid.appendChild(wrap);
      });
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
      const isSelect = inp.tagName === "SELECT" || inp.type === "select-one";
      const isNullable = inp.dataset.nullable === "true";
      const isInt = inp.dataset.int === "true";
      if (raw === undefined || raw === null) {
        if (isNullable || isSelect) {
          inp.value = "";
        }
        inp.classList.remove("input-oob");
        return;
      }
      if (inp.type === "text" || isSelect) {
        inp.value = String(raw);
      } else if (isInt) {
        inp.value = String(Math.round(Number(raw)));
      } else {
        inp.value = Number((Number(raw) * scale).toFixed(4));
      }
      inp.classList.toggle("input-oob", path === "mission.relative_humidity_pct" && Number(raw) > 90);
    });
    updateTaillessTwinBoomNotice();
    updateAirfoilHintEl(el("airfoilLabelHint"), state.spec.airfoil);
    refreshPresetDiffPreview("airfoil", "sidebar");
    refreshPresetDiffPreview("battery", "sidebar");
    refreshPresetDiffPreview("rigid_skin", "sidebar");

    const prov = (state.spec && state.spec.provenance) || {};
    document.querySelectorAll("[data-autosized-for]").forEach((badge) => {
      const p = badge.dataset.autosizedFor;
      badge.hidden = prov[p] !== "auto-sized";
    });
    const autoSizedFields = Object.entries(prov)
      .filter(([, tier]) => tier === "auto-sized")
      .map(([p]) => p);
    const summaryBadge = el("autoSizedBadge");
    if (summaryBadge) {
      if (autoSizedFields.length > 0) {
        summaryBadge.textContent = `auto-sized: ${autoSizedFields.join(", ")}`;
        summaryBadge.hidden = false;
      } else {
        summaryBadge.textContent = "";
        summaryBadge.hidden = true;
      }
    }
  }

  const AUTOTRIM_LEVERS = [
    "wing.span_m",
    "wing.aspect_ratio",
    "wing.x_spar_m",
    "tail.volume_h",
    "structure.spar_od_m",
    "structure.spar_thickness_m",
  ];

  function resetAutoTrimControls() {
    state.autoTrimLockedVars = [];
    state.autoTrimAllowMeasured = false;
    const allowEl = el("autoTrimAllowMeasured");
    if (allowEl) allowEl.checked = false;
  }

  function updateAutoTrimMeasuredBadges(spec) {
    const prov = (spec && spec.provenance) || {};
    const allowMeasured = Boolean(state.autoTrimAllowMeasured);
    document.querySelectorAll("[data-autotrim-meas-badge]").forEach((badge) => {
      const field = badge.dataset.autotrimMeasBadge;
      const isMeasured = prov[field] === "measured";
      if (!isMeasured) {
        badge.hidden = true;
        return;
      }
      badge.hidden = false;
      badge.className = allowMeasured ? "badge info" : "badge warn";
      badge.textContent = allowMeasured ? "measured" : `measured · ${t("autoTrimAutoLocked")}`;
    });
  }

  function renderAutoTrimControls(spec) {
    const box = el("autoTrimLeverLocks");
    if (!box) return;
    const allowEl = el("autoTrimAllowMeasured");
    if (allowEl) allowEl.checked = Boolean(state.autoTrimAllowMeasured);

    const isTailless = spec && spec.tail && spec.tail.tail_type === "tailless";
    const lockedSet = new Set(state.autoTrimLockedVars || []);
    const prov = (spec && spec.provenance) || {};

    box.innerHTML = AUTOTRIM_LEVERS.map((field) => {
      const isNa = isTailless && field === "tail.volume_h";
      const isMeasured = prov[field] === "measured";
      const checked = !isNa && lockedSet.has(field) ? " checked" : "";
      const disabled = isNa ? " disabled" : "";
      const naPill = isNa
        ? `<span class="badge info">${escapeHtml(t("autoTrimTaillessNa"))}</span>`
        : "";
      const measText = state.autoTrimAllowMeasured
        ? "measured"
        : `measured · ${t("autoTrimAutoLocked")}`;
      const measCls = state.autoTrimAllowMeasured ? "info" : "warn";
      const measPill = isMeasured
        ? `<span class="badge ${measCls}" data-autotrim-meas-badge="${escapeHtml(field)}">${escapeHtml(measText)}</span>`
        : `<span class="badge warn" data-autotrim-meas-badge="${escapeHtml(field)}" hidden></span>`;
      return `<label class="autotrim-lock-item${isNa ? " is-disabled" : ""}">
        <input type="checkbox" data-autotrim-lock="${escapeHtml(field)}"${checked}${disabled} />
        <span class="mono autotrim-lock-label">${escapeHtml(field)}</span>
        ${naPill}${measPill}
      </label>`;
    }).join("");

    box.querySelectorAll("[data-autotrim-lock]").forEach((cb) => {
      cb.addEventListener("change", () => {
        const nextLocked = [];
        box.querySelectorAll("[data-autotrim-lock]").forEach((inp) => {
          if (!inp.disabled && inp.checked) nextLocked.push(inp.dataset.autotrimLock);
        });
        state.autoTrimLockedVars = nextLocked;
      });
    });
  }

  function closeAutoTrimModal() {
    const dlg = el("autoTrimModal");
    state.pendingAutoTrimResult = null;
    resetAutoTrimControls();
    if (dlg && dlg.open) {
      dlg.close("cancel");
    }
    if (dlg) dlg.returnValue = "";
  }

  function openAutoTrimModal(res) {
    const dlg = el("autoTrimModal");
    if (!dlg) return;
    state.pendingAutoTrimResult = res;
    renderAutoTrimControls(state.spec);

    const statusBadge = el("autoTrimStatusBadge");
    const statusCls =
      res.status === "exact" ? "ok" : res.status === "approximate" ? "warn" : "danger";
    statusBadge.className = `badge ${statusCls}`;
    statusBadge.textContent = `${res.status} · ${res.reason_code}`;

    const evalsTxt = Number.isFinite(Number(res.evals_used)) ? String(res.evals_used) : "0";
    const elapsedTxt = fmtNum(res.elapsed_s, 3, "0.000");
    el("autoTrimMetaText").textContent =
      `evals=${evalsTxt} · elapsed=${elapsedTxt} s · ${res.message || ""}`;

    const diffs = Array.isArray(res.diffs) ? res.diffs : [];
    const anyMeasured = diffs.some((d) => Boolean(d.overrode_measured));
    el("autoTrimMeasuredWarn").hidden = !anyMeasured;

    const tbody = el("autoTrimDiffBody");
    if (diffs.length > 0) {
      tbody.innerHTML = diffs
        .map((d) => {
          const unitTxt = d.unit && d.unit !== "-" ? ` ${escapeHtml(d.unit)}` : "";
          const dp = Number(d.delta_pct);
          const dpTxt = Number.isFinite(dp) ? `${dp >= 0 ? "+" : ""}${dp.toFixed(2)}%` : "0.00%";
          const measTag = d.overrode_measured
            ? ' <span class="badge warn">measured override</span>'
            : "";
          return `<tr>
            <td class="mono">${escapeHtml(d.field)}${measTag}</td>
            <td class="mono num">${escapeHtml(fmtNum(d.before, 5))}${unitTxt}</td>
            <td class="mono num diff-changed">${escapeHtml(fmtNum(d.after, 5))}${unitTxt}</td>
            <td class="mono num ${Math.abs(dp) > 1e-6 ? "diff-changed" : ""}">${escapeHtml(dpTxt)}</td>
            <td><span class="badge info autosized-pill">auto-sized</span></td>
          </tr>`;
        })
        .join("");
    } else {
      tbody.innerHTML = `<tr><td colspan="5" class="panel-sub">${escapeHtml(t("autoTrimEmptyDiff"))}</td></tr>`;
    }

    const bnBox = el("autoTrimBottlenecks");
    const bottlenecks = Array.isArray(res.bottlenecks) ? res.bottlenecks : [];
    if (bottlenecks.length > 0) {
      bnBox.innerHTML =
        `<div class="autotrim-bottlenecks-title">${escapeHtml(t("autoTrimBottleneckTitle"))}</div>` +
        bottlenecks
          .slice(0, 3)
          .map((bn) => {
            const pair = bn.redline_b
              ? `${escapeHtml(bn.redline_a)} ↔ ${escapeHtml(bn.redline_b)}`
              : escapeHtml(bn.redline_a);
            const levers = (bn.conflicting_levers || []).join(", ") || "—";
            return `<div class="autotrim-bottleneck-item">
              <div class="autotrim-bottleneck-head">
                <strong class="mono">${pair}</strong>
                <span class="badge warn num">severity ${escapeHtml(fmtNum(bn.severity, 3))}</span>
              </div>
              <div class="mono autotrim-bottleneck-levers">levers: ${escapeHtml(levers)}</div>
              <p class="autotrim-bottleneck-guidance">${escapeHtml(bn.unlock_guidance)}</p>
            </div>`;
          })
          .join("");
      bnBox.hidden = false;
    } else {
      bnBox.innerHTML = "";
      bnBox.hidden = true;
    }

    const applyBtn = el("autoTrimApplyBtn");
    applyBtn.disabled = res.status === "solver_diverged" || diffs.length === 0;
    if (!dlg.open) {
      dlg.showModal();
    }
  }

  async function runAutoTrim(options = {}) {
    if (!state.spec || state.autoTrimInFlight) return;
    if (options.resetControls) {
      resetAutoTrimControls();
    }
    const lockedVars = Array.isArray(options.locked_vars)
      ? options.locked_vars
      : [];
    const allowOverrideMeasured = Boolean(options.allow_override_measured);

    const btn = el("autoTrimBtn");
    const rerunBtn = el("autoTrimRerunBtn");
    const applyBtn = el("autoTrimApplyBtn");
    state.autoTrimInFlight = true;
    if (btn) {
      btn.disabled = true;
      btn.setAttribute("aria-busy", "true");
    }
    if (rerunBtn) {
      rerunBtn.disabled = true;
      rerunBtn.setAttribute("aria-busy", "true");
    }
    if (applyBtn && options.fromModal) {
      applyBtn.disabled = true;
    }
    setStatus(t("autoTrimRunning"), false);
    try {
      const res = await apiJson("/api/autotrim", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          spec: state.spec,
          caliber: getSingleCaliber(),
          locked_vars: lockedVars,
          allow_override_measured: allowOverrideMeasured,
        }),
      });
      openAutoTrimModal(res);
      setStatus(`${res.status} (${res.reason_code}) — ${res.message || ""}`, false);
    } catch (err) {
      setStatus(t("autoTrimFail")(err.message), true);
      toast(t("autoTrimFail")(err.message), "danger");
      if (options.fromModal && applyBtn && state.pendingAutoTrimResult) {
        const prevDiffs = Array.isArray(state.pendingAutoTrimResult.diffs)
          ? state.pendingAutoTrimResult.diffs
          : [];
        applyBtn.disabled =
          state.pendingAutoTrimResult.status === "solver_diverged" || prevDiffs.length === 0;
      }
    } finally {
      state.autoTrimInFlight = false;
      if (btn) {
        btn.disabled = false;
        btn.removeAttribute("aria-busy");
      }
      if (rerunBtn) {
        rerunBtn.disabled = false;
        rerunBtn.removeAttribute("aria-busy");
      }
    }
  }

  async function applyAutoTrimResult() {
    const res = state.pendingAutoTrimResult;
    if (
      !res ||
      !res.spec ||
      res.status === "solver_diverged" ||
      !Array.isArray(res.diffs) ||
      res.diffs.length === 0
    ) {
      return;
    }
    const prevSchemaVersion = state.spec?.schema_version;
    const prevExtensions = state.spec?.extensions ? cloneDeep(state.spec.extensions) : undefined;
    const nextSpec = cloneDeep(res.spec);
    if (!nextSpec.schema_version && prevSchemaVersion) {
      nextSpec.schema_version = prevSchemaVersion;
    }
    if (
      prevExtensions &&
      Object.keys(prevExtensions).length > 0 &&
      (!nextSpec.extensions || Object.keys(nextSpec.extensions).length === 0)
    ) {
      nextSpec.extensions = prevExtensions;
    }

    state.spec = nextSpec;
    state.pendingAutoTrimResult = null;
    resetAutoTrimControls();
    const dlg = el("autoTrimModal");
    if (dlg && dlg.open) {
      dlg.close("apply");
    }
    if (dlg) dlg.returnValue = "";

    syncSidebarFromSpec();
    try {
      await runSolve();
      toast(t("autoTrimApplied"), "ok");
    } catch (err) {
      setStatus(t("statusSolveFail")(err.message), true);
      toast(err.message, "danger");
    }
  }

  async function refreshGate3() {
    const data = await apiJson("/api/gate3");
    const entries = data.entries || [];
    el("gate3Body").innerHTML = entries
      .map((e) => {
        const kCal = e.k_cal != null && Number.isFinite(Number(e.k_cal)) ? Number(e.k_cal) : 1.0;
        const drift = Math.abs(kCal - 1.0) > 0.15;
        const stCls = e.status === "GREEN" ? "ok" : e.status === "YELLOW" ? "warn" : "danger";
        return `<tr>
          <td class="mono">${escapeHtml(e.id)}</td>
          <td class="mono">${escapeHtml(e.config_id)}</td>
          <td class="mono">${escapeHtml(e.kpi || "-")}</td>
          <td class="mono">${fmtNum(e.predicted, 4)}</td>
          <td class="mono">${fmtNum(e.measured, 4)}</td>
          <td class="mono">${fmtNum(kCal, 4)}${drift ? ' <span class="badge warn">DRIFT</span>' : ""}</td>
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
    state.pendingAirfoilPresetId = null;
    state.pendingBatteryPresetId = null;
    state.pendingRigidSkinPresetId = null;
    resetAutoTrimControls();
    if (el("airfoilPresetSelect")) el("airfoilPresetSelect").value = "";
    if (el("batteryPresetSelect")) el("batteryPresetSelect").value = "";
    if (el("rigidSkinPresetSelect")) el("rigidSkinPresetSelect").value = "";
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
    state.pendingAirfoilPresetId = null;
    state.pendingBatteryPresetId = null;
    state.pendingRigidSkinPresetId = null;
    resetAutoTrimControls();
    if (el("airfoilPresetSelect")) el("airfoilPresetSelect").value = "";
    if (el("batteryPresetSelect")) el("batteryPresetSelect").value = "";
    if (el("rigidSkinPresetSelect")) el("rigidSkinPresetSelect").value = "";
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
    populatePresetSelects();
    if (state.spec) updateAirfoilHintEl(el("airfoilLabelHint"), state.spec.airfoil);
    if (el("fullSpecModal")?.classList.contains("open")) {
      renderModalTabs();
      renderModalBody();
    }
    if (el("autoTrimModal")?.open) {
      renderAutoTrimControls(state.spec);
    }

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

    el("autoTrimBtn")?.addEventListener("click", () => {
      runAutoTrim({ locked_vars: [], allow_override_measured: false, resetControls: true });
    });

    el("autoTrimAllowMeasured")?.addEventListener("change", (ev) => {
      state.autoTrimAllowMeasured = Boolean(ev.target.checked);
      updateAutoTrimMeasuredBadges(state.spec);
    });

    el("autoTrimRerunBtn")?.addEventListener("click", () => {
      const box = el("autoTrimLeverLocks");
      const lockedVars = [];
      if (box) {
        box.querySelectorAll("[data-autotrim-lock]").forEach((inp) => {
          if (!inp.disabled && inp.checked) lockedVars.push(inp.dataset.autotrimLock);
        });
      }
      state.autoTrimLockedVars = lockedVars;
      const allowMeasured = Boolean(el("autoTrimAllowMeasured")?.checked);
      state.autoTrimAllowMeasured = allowMeasured;
      runAutoTrim({
        locked_vars: lockedVars,
        allow_override_measured: allowMeasured,
        fromModal: true,
      });
    });

    const autoTrimDlg = el("autoTrimModal");
    if (autoTrimDlg) {
      autoTrimDlg.addEventListener("cancel", () => {
        state.pendingAutoTrimResult = null;
        resetAutoTrimControls();
        autoTrimDlg.returnValue = "";
      });
      autoTrimDlg.addEventListener("close", () => {
        state.pendingAutoTrimResult = null;
        resetAutoTrimControls();
        autoTrimDlg.returnValue = "";
      });
    }
    el("closeAutoTrimModalBtn")?.addEventListener("click", closeAutoTrimModal);
    el("autoTrimCancelBtn")?.addEventListener("click", closeAutoTrimModal);
    el("autoTrimApplyBtn")?.addEventListener("click", () => {
      applyAutoTrimResult();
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
      const onUpdate = () => {
        if (!state.spec) return;
        const path = inp.dataset.bind;
        const scale = Number(inp.dataset.scale || 1);
        const isSelect = inp.tagName === "SELECT" || inp.type === "select-one";
        const isNullable = inp.dataset.nullable === "true";
        const isInt = inp.dataset.int === "true";
        if (inp.type === "text" || isSelect) {
          setPath(state.spec, path, inp.value);
        } else if (isNullable && inp.value.trim() === "") {
          setPath(state.spec, path, null);
        } else if (isInt) {
          const v = parseInt(inp.value, 10);
          if (!Number.isFinite(v) || v < 1) return;
          setPath(state.spec, path, v);
        } else {
          const v = parseFloat(inp.value);
          if (!Number.isFinite(v)) return;
          setPath(state.spec, path, v / scale);
          inp.classList.toggle("input-oob", path === "mission.relative_humidity_pct" && v / scale > 90);
        }
        updateTaillessTwinBoomNotice();
        if (path.startsWith("airfoil.")) {
          updateAirfoilHintEl(el("airfoilLabelHint"), state.spec.airfoil);
          refreshPresetDiffPreview("airfoil", "sidebar");
        } else if (path.startsWith("battery.")) {
          refreshPresetDiffPreview("battery", "sidebar");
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
      };
      inp.addEventListener("input", onUpdate);
      inp.addEventListener("change", onUpdate);
    });

    // Sidebar Offline Presets (Zero Silent Overwrite)
    el("airfoilPresetSelect")?.addEventListener("change", (e) => {
      state.pendingAirfoilPresetId = e.target.value || null;
      refreshPresetDiffPreview("airfoil", "sidebar");
    });
    el("applyAirfoilPresetBtn")?.addEventListener("click", () => applyPresetSelection("airfoil", "sidebar"));
    el("cancelAirfoilPresetBtn")?.addEventListener("click", () => cancelPresetSelection("airfoil", "sidebar"));

    el("batteryPresetSelect")?.addEventListener("change", (e) => {
      state.pendingBatteryPresetId = e.target.value || null;
      refreshPresetDiffPreview("battery", "sidebar");
    });
    el("applyBatteryPresetBtn")?.addEventListener("click", () => applyPresetSelection("battery", "sidebar"));
    el("cancelBatteryPresetBtn")?.addEventListener("click", () => cancelPresetSelection("battery", "sidebar"));

    el("rigidSkinPresetSelect")?.addEventListener("change", (e) => {
      state.pendingRigidSkinPresetId = e.target.value || null;
      refreshPresetDiffPreview("rigid_skin", "sidebar");
    });
    el("applyRigidSkinPresetBtn")?.addEventListener("click", () => applyPresetSelection("rigid_skin", "sidebar"));
    el("cancelRigidSkinPresetBtn")?.addEventListener("click", () => cancelPresetSelection("rigid_skin", "sidebar"));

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
        toast("已套用完整 13 子系統與 BOM 設定", "ok");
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
        const p50 = Number.isFinite(s.kpis[kpi].p50) ? s.kpis[kpi].p50.toFixed(2) : "N/A";
        const passPct = Number.isFinite(s.redline_pass_rate) ? (s.redline_pass_rate * 100).toFixed(1) : "N/A";
        el("mcStatsText").textContent = t("mcStats")(
          s.n_samples,
          p50,
          passPct,
          fmtNum(s.elapsed_s, 3),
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
    el("cancelParetoBtn")?.addEventListener("click", () => {
      state.selectedParetoPt = null;
      el("paretoPreviewBar").hidden = true;
      const diffEl = el("paretoPreviewDiff");
      if (diffEl) diffEl.innerHTML = "";
      drawParetoChart();
    });
    el("applyParetoBtn").addEventListener("click", async () => {
      const pt = state.selectedParetoPt;
      if (!pt || !pt.design_vars) return;
      Object.entries(pt.design_vars).forEach(([k, v]) => {
        const map = PARETO_VAR_MAP[k];
        if (map && Number.isFinite(Number(v))) {
          setPath(state.spec, map.path, Number(v) / map.scale);
        }
      });
      state.selectedParetoPt = null;
      el("paretoPreviewBar").hidden = true;
      const diffEl = el("paretoPreviewDiff");
      if (diffEl) diffEl.innerHTML = "";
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
      state.version = health.version || "1.2.0";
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
      const [cfgList, presetsData] = await Promise.all([
        apiJson("/api/configs"),
        apiJson("/api/presets").catch(() => ({ airfoils: [], batteries: [], rigid_skins: [] })),
      ]);
      state.presets = presetsData || { airfoils: [], batteries: [], rigid_skins: [] };
      populatePresetSelects();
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
