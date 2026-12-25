# DESIGN.md — vortra-core Offline Engineering Workbench

> **Scope & Public Repository Isolation**：本文件定義 `vortra-core`（MIT License、`import vortra_core`、CLI `vcore`）的離線前端設計系統與 UX 規範，作為本地工作台（`src/vortra_core/web/static/`）與單檔稽核報告（`src/vortra_core/bridges/export_html.py`）的單一視覺真相來源（SSOT）。所有範例機型一律使用去識別化公開合成資料（如 `generic_trainer_180`、`generic_endurance_220`、`generic_compact_140`），嚴禁寫入任何私有機型、BOM 或實測日誌。

---

## 1. Visual Direction, Surface Mode & Design Dials

- **Surface Mode**：`Operate`（2D 數值 CAE 求解、不確定性分析與適航稽核工作台——強調高可讀性、零干擾、精確對齊與嚴格可追溯性）。
- **Aesthetic Anchor**：**Cool Blue-Slate Industrial（2D 實面低噪版）** — 承襲 Vortra 家族色溫與單一鈷藍強調色（`#101319` + `#2563EB`，白字按鈕對比 `5.17:1` 通過 WCAG AA），針對長時間閱讀表格、紅線門檻與 2D 工程圖表移除毛玻璃模糊與陰影，改用層次清晰的實面背景與 `1px` 結構細線。
- **Default State Attributes**：
  - `data-theme="dark"`（可一鍵切換 `"light"`）
  - `data-density="compact"`（`8px–12px` 控制間距；稽核報告匯出保留 `@media print` 輕紙列印模式）
  - `data-mode="solve"`（`solve` | `explore` | `audit`）
  - `data-lang="zh-TW"`（`zh-TW` | `en`）
- **Design Dials（1–10）**：
  - `DESIGN_VARIANCE`: `3`（嚴謹工程網格對齊，不做裝飾性不對稱）
  - `MOTION_INTENSITY`: `3`（`150ms ease-out` 克制微互動，嚴格服從 `prefers-reduced-motion`；禁止無止盡 `@keyframes` 脈動動畫）
  - `VISUAL_DENSITY`: `6`（`Solve`: `6`、`Explore & Matrix`: `7`、`Audit & Gate 3`: `6`）
- **Design POV & Anti-AI-Slop Guardrails**：
  - **Zero-JSON Configuration**：淘汰常駐原始 JSON `<textarea>`，改為友善單位（`mm` / `MPa` / `GPa` / `deg` / `%`）雙層視覺化編輯與 `.yaml` 拖放匯入／下載。
  - **Anti-Box-Nesting**：禁止卡片套卡片（card-in-card）與重陰影（`shadow-lg` / `shadow-xl`）；表頭、清單與分組內一律採 `1px` 分隔線（`border-bottom` / `border-top`）。
  - **Zero Emoji Icons & Zero External Assets**：圖示一律內嵌簡潔 `16px` SVG stroke icon；零外部 CDN、零 Google Fonts、零遙測請求。

---

## 2. Canonical Semantic Color Tokens (14 Variables)

所有 UI 元件與 Canvas/SVG 繪圖色必須透過下列 14 個語意 CSS 變數取值（Canvas 繪圖函式透過 `getComputedStyle(document.documentElement)` 讀取），嚴禁在元件內硬編碼 Raw Hex 或混用暖／冷灰溫：

```css
:root,
[data-theme="dark"] {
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
}

[data-theme="light"] {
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
}

@media print {
  :root,
  [data-theme="dark"],
  [data-theme="light"] {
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
  }
}
```

### 對比度與語意配對契約
- `--text-muted`（暗色 `#8895A8` 於 `#151A23`；亮色 `#526071` 於 `#FFFFFF`）維持 WCAG AA `>= 4.5:1`。
- 狀態色一律「顏色＋文字或 SVG 圖示」雙編碼（例如 `PASS` / `WARN` / `FAIL` / `OOB`），嚴禁純色塊表達語意。
- `@media print` 強制重設全部 14 變數（包含 4 個 `--status-*`），隱藏互動工具列、側欄與彈窗，並將 `.planform-svg` 設為 `min-width: 0` 防止 A4 裁切。

---

## 3. Typography & Windows 11 ZH-TW Rules

- **Sans Stack**（`"Segoe UI"` 優先於 `"Microsoft JhengHei"`；離線環境不依賴外部 `Inter` 字型）：
  `"Segoe UI", -apple-system, BlinkMacSystemFont, "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif`
- **Mono Stack**：
  `"JetBrains Mono", "Cascadia Code", Consolas, "SFMono-Regular", Menlo, monospace`
- **Weight Hard Floor**：繁體中文標題、`thead th`、`strong`、按鈕與標籤一律鎖定原生 `400` / `700` 字重，**禁止使用 `500` 或 `600`** 以避免 Win11 Microsoft JhengHei 字重坍塌。
- **Line-Height & Letter-Spacing**：正文 `line-height: 1.6`、標題 `line-height: 1.25`；中文嚴禁 `tracking-wider` 以上字距。
- **Numeric Discipline**：所有 KPI、圖表座標與 Tooltip、表格數值、百分比與公差一律套用 `font-variant-numeric: tabular-nums`。

| 層級 | 尺寸 | 字重 | 行高 | 用途 |
| :--- | :--- | :--- | :--- | :--- |
| App Title | `16px` | `700` | `1.25` | Topbar 品牌名稱 |
| Section Heading | `14px`–`15px` | `700` | `1.25` | 面板標題、Modal 標題 |
| Body / Control | `13px` | `400` | `1.6` | 按鈕、表單輸入、表格、說明文字 |
| Dense Label / Meta | `11px`–`12px` | `400` / `700` | `1.4` | 欄位標籤、狀態徽章、圖表座標軸 |
| KPI Value | `20px` | `700` | `1.2` | 主要效能指標（Mono + `tabular-nums`） |

---

## 4. Information Architecture: 3-Mode Workbench & Collapsible Sidebar

工作台採用「單一頂部控制列 ＋ 次級狀態／求解條 ＋ 可收合左側參數欄 ＋ 三段模式主舞台」，以 `data-mode="solve|explore|audit"` 切換核心視圖（所有必要 DOM ID 常駐於 DOM 中，以視覺隱藏切換模式，確保自動化測試隨時可查詢）：

### 4.1 頂部控制列（Top Bar, `52px`）
- **左區**：側欄收合鈕（桌面收合 / 窄螢幕抽屜）＋ `vortra-core` 品牌標誌 ＋ **三段模式切換器**（`Solve 求解` / `Explore & Matrix 探索矩陣` / `Audit & Gate 3 稽核實測`）。
- **右區**：構型選單（`#configSelect`）＋ `載入範例機`（`#loadSampleBtn`）＋ **匯出選單 Popover**（內含 `.xlsx` / `.html` / `.tex` / `.param` / `.vspscript` 五個按鈕，保留原 ID）＋ Dark/Light 切換 ＋ `繁中 / EN`（`#langToggleBtn`）＋ 離線狀態徽章（`#healthBadge`）。

### 4.2 次級狀態與求解條（Sub-Status Strip）
- **左區**：`#statusBanner`（狀態訊息、越界 `EXTRAPOLATION_WARN` 徽章）＋ `#exportStatus`。
- **右區**：口徑切換分段按鈕（`limit` / `bom` / `both 雙口徑並列`）＋ 求解模式切換（`Auto 250ms` 防抖自動重算 / `Manual` 手動鎖定）＋ 主求解按鈕（`#solveBtn`，手動模式顯示「有未套用異動」提示並支援 `Ctrl+Enter`）。

### 4.3 可收合左側參數欄（`320px` 桌面 / `<=1024px` 滑出抽屜）
- **參數即時搜尋框**：輸入關鍵字即時篩選左側欄位並自動展開符合的子系統手風琴。
- **置頂常用調參（Quick Tune）**：`inName`（構型名稱）、翼展 `inSpan (m)`、展弦比 `inAr`、尖削比 `inTaper`、後掠角 `inSweep (deg)`、巡航速度 `inVcr (m/s)`、酬載 `inPayload (kg)`、溫度 `inTemp (°C)`、濕度 `inRh (%)`、電池容量 `inCapAh (Ah)`、大樑外徑 `inSparOdMm (mm)`。
- **折疊子系統手風琴**：任務與環境、機翼與翼型、機身與尾翼、推進與電池（含多馬達 `n_motors` 與單顆靜推力）、結構與接頭（含 `tail_type` / `boom_layout` / nullable `y_boom_m` / `skin_mode`、`RIGID_SKIN_PRESETS` Before→After 確認套用，以及 `tailless + twin_boom` 顯式 `N/A` 提示徽章，絕不靜默改寫 `boom_layout`）。
- **雙層組態與 YAML 操作底欄**：
  - 主按鈕：「**開啟完整 13 子系統與 BOM 編輯器**」（開啟視覺化 Modal/Sheet，**零原始 JSON**）。
  - `.yaml` 拖放匯入區（Dropzone / 選檔）＋ `.yaml` 下載匯出鈕（序列化回精確 SI `float64`）。

### 4.4 三大核心模式（Main Stage）

| 模式 | 核心功能與區塊 |
| :--- | :--- |
| **`Solve`（求解）** | 1. **雙口徑 KPI 列（`#kpiGrid`）**：支援 `limit` / `bom` 單口徑或 `both` 並列對照，顯示相較前次求解的 `Δ` 數值箭頭與來源 Confidence Chip。<br>2. **2D 參數化平面幾何 SVG 草圖**：即時連動翼展、AR、尖削比、後掠角、機身長度、尾臂與 `CG / AC / NP` 標記；Hover/Focus 任一元件顯示幾何尺寸與靜穩定裕度 SM%。<br>3. **三大物理主圖**：ASTM F3116-24 V-n（`#vnChart`）、T/W–W/S 約束圖（`#twWsChart`）、Schrenk 10 站位剪力與彎矩（`#schrenkChart`）。<br>4. **診斷建議卡（`#adviseList`）**：唯讀槓桿建議，附一鍵套用試算提示。 |
| **`Explore & Matrix`（探索與矩陣）** | 1. **操作列**：`#mcRunBtn`（5,000 次蒙地卡羅）、`#sensBtn`（敏感度分析）、`#paretoBtn`（NSGA-II Pareto）、`執行矩陣`。支援切換 Pareto 示範模式（`FEASIBLE` vs `INFEASIBLE` 最小違反前沿）。<br>2. **三大探索圖表**：蒙地卡羅分佈（`#mcChart` + `#mcKpiSelect` + `#mcStatsText`）、Tornado 敏感度（`#tornadoChart`）、Pareto 前沿（`#paretoChart` + `#paretoStatusText`，**點擊任一散點開啟候選預覽條並支援一鍵套用組態**）。<br>3. **多構型比較矩陣 ＋ 紅隊極端情境表**：對照 `/api/matrix` 契約（即時編輯中機型 vs `generic_endurance_220` vs `generic_compact_140`＋ `95% RH Hot-Wet` / `Headwind +12 m/s` / `Cell Sag -15%`）。 |
| **`Audit & Gate 3`（稽核與實測）** | 1. **子系統獨立保真度切換器**：`aerodynamics`、`stability`、`propulsion`、`structures`、`cardboard`、`joints` 六子系統各自切換 `L0 / L1 / L2 / L3`；缺少外部實測資料時明確標示 `MissingFidelityData`。<br>2. **Taint Tracking % 汙染權重分解條 ＋ RAG BibKey 溯源抽屜**：呈現 `measured (0.0)` / `simulated (0.5)` / `literature (0.8)` / `assumed (1.0)` 佔比與關鍵公式出處（BibKey、方程式編號、適用邊界、4 級信心標籤、`EXTRAPOLATION_WARN`）。<br>3. **硬紅線與診斷目標雙表（`#redlinesBody`）**：點擊任一紅線列，自動切回 `Solve` 並於對應圖表高亮該門檻線。<br>4. **Gate 3 Append-Only 實測日誌（`#gate3Body` + `#gate3SubmitBtn`）**：自動計算 `k_cal = measured / predicted`，`|k_cal - 1| > 15%` 亮琥珀色 `CALIBRATION_DRIFT_WARN`；重複 `entry_id` 明確拋出 `AppendOnlyViolationError` 提示。 |

---

## 5. Zero-JSON Dual-Layer Configuration & Unit Conversion Spec

### 5.1 完整 13 子系統分頁（Full Spec Visual Editor Modal）
全案取消原始 JSON 文字框；所有 `AircraftSpec` 欄位依下列 13 個子系統＋`BOM` 清單完整視覺化呈現（含 `select` 下拉、`int` 整數與 `nullable` 欄位）：

1. `mission`（任務與環境）
2. `wing`（主翼幾何與肋距）
3. `airfoil`（翼型氣動參數）
4. `flap`（襟翼增升設定）
5. `fuselage`（機身外形與阻力）
6. `tail`（尾翼構型 `tail_type`、V 尾上反角、小翼面積、容積比與尾臂）
7. `gear`（起落架與摩擦係數）
8. `propulsion`（馬達數 `n_motors`、螺旋槳與動力系統）
9. `battery`（電池容量、內阻與 Peukert）
10. `structure`（尾管配置 `boom_layout`、nullable `y_boom_m`、蒙皮模式 `skin_mode`、大樑與載荷因數；`tailless + twin_boom` 顯示顯式 `N/A` 提示徽章）
11. `cardboard`（瓦楞蒙皮與濕熱係數）
12. `rigid_skin`（剛性/複材蒙皮厚度、許用剪應力、彈性模數與 `RIGID_SKIN_PRESETS` Before→After 確認套用）
13. `joints`（螺栓與列印接頭）
14. `bom`（可增刪編輯之 `bom_items` 表格：`item_id`, `category`, `name`, `est_mass_kg`, `measured_mass_kg`, `x_arm_m`, `provenance`，底部即時彙總總重與合成重心 CG）

### 5.2 友善顯示單位 ↔ SI `float64` 轉換邊界
- 前端顯示友善工程單位，送往 API 或匯出 `.yaml` 時一律轉為精確 IEEE 754 `float64` SI 單位，**嚴禁靜默夾限（Zero Silent Clamp）**：
  - 厚度／直徑／邊距：`mm` ↔ `m`（`× 1e-3`）
  - 彈性模數 `E` / `G`：`GPa` ↔ `Pa`（`× 1e9`）
  - 應力／強度：`MPa` ↔ `Pa`（`× 1e6`）
  - 壓潰強度 `ECT`：`kN/m` ↔ `N/m`（`× 1e3`）
  - 質量（BOM 細節可並示）：`g` ↔ `kg`（`× 1e-3`）
- 越界數值（如 `RH > 90%`、`AR > 18`）照常保留並送出計算，僅於頂部與欄位旁掛載琥珀色 `OOB` / `EXTRAPOLATION_WARN` 提示；非正幾何或 `NaN` 則阻擋求解並顯示顯式驗證錯誤。

---

## 6. Zero-Dependency High-DPI Charts & 2D Planform SVG

- **零外部依賴繪圖層**：純原生 Canvas 2D + SVG，完全離線且可直接複製至單檔 `export_html.py`。
- **高 DPI 清晰度**：所有 `<canvas>` 依 `window.devicePixelRatio` 縮放 backing store（只在尺寸變更時重設 `width/height`，絕不在 `rAF` 內無條件重設）。
- **互動契約**：
  1. **Hover 十字線與數值 Tooltip**：6 張圖表均支援游標追蹤十字線、高對比浮動讀值卡（使用 `tabular-nums` 與語意 Token 色）。
  2. **Pareto 點選預覽與套用**：滑鼠移過 `#paretoChart` 散點顯示 `OEW` / `t_real` / `span` / `AR` / 可行狀態；點擊後展開候選摘要條，按「套用此組態」即同步更新左側表單並重新求解。
  3. **紅線 ↔ 圖表雙向高亮**：點擊 `#redlinesBody` 任一列，記錄 `state.highlightThreshold`，切至 `Solve` 並以脈衝以外之靜態高對比虛線＋標籤高亮對應圖表門檻線。
  4. **2D 平面幾何 SVG 無障礙規範**：**禁止**在互動 `<svg>` 上使用 `role="img"`；改用 `role="group"` + `aria-label`，每個可檢視元件（`wing`、`fuselage`、`htail`、`vtail`、`spar`、`cg`、`ac`、`np`）皆設 `role="button" tabindex="0"`，支援滑鼠懸停與鍵盤 Focus/Enter 反查。

---

## 7. Component States, Accessibility & Responsive Layout

- **強制狀態覆蓋**：
  - **Empty**：尚未執行 Monte Carlo / Tornado / Pareto 或無 Gate 3 紀錄時，顯示精簡說明與操作引導按鈕，避免空白框。
  - **Loading**：非同步運算時禁用觸發按鈕、顯示明確進度文案，禁止假動畫。
  - **Error**：顯式顯示 `PhysicsValidationError` / `AppendOnlyViolationError` / `MissingFidelityDataError`，使用 `--status-danger` + 文字前綴。
  - **Disabled**：禁用元素降低對比並設定 `cursor: not-allowed`。
  - **Out-of-Envelope / `INFEASIBLE`**：使用 `--status-warn` 琥珀框＋`EXTRAPOLATION_WARN` 或 `INFEASIBLE` 徽章，保留完整數值供除錯。
- **Grid 溢出防護**：凡含 `<canvas>`、`<svg>` 或寬表格的 Grid 軌道一律使用 `minmax(0, 1fr)` 與子項目 `min-width: 0`；表格外包 `overflow-x: auto`。
- **響應式斷點**：
  - **Desktop（`>=1200px`）**：左側固定 `320px` 側欄 ＋ 主區 2 欄圖表網格。
  - **Tablet（`641px–1024px`）**：側欄轉為可開關覆蓋抽屜，主區維持 1–2 欄自適應（於 `960x800` 無水平溢出與裁切）。
  - **Mobile（`<=640px`）**：單欄堆疊，Topbar 優雅換行，控制按鈕 `flex-shrink: 0` 不裁切。
- **Keyboard Safety**：全域快捷鍵（如 `Ctrl+Enter` 手動求解、`Escape` 關閉 Modal/Drawer/Popover）需判斷焦點位置，避免干擾原生文字輸入。

---

## 8. Compatibility Contracts (`test_web_offline.py` & `export_html.py`)

### 8.1 既有自動化測試 DOM ID 保留清單
未來將本規範實作至 `src/vortra_core/web/static/` 時，必須保留以下 DOM ID 與狀態文字契約以通過 `tests/test_web_offline.py`：

| 類別 | 必保留 DOM ID | 備註 / 狀態斷言 |
| :--- | :--- | :--- |
| Topbar / 狀態 | `#healthBadge`, `#langToggleBtn`, `#statusBanner`, `#exportStatus` | `#healthBadge` 須含 `OFFLINE`；求解完成文案含 `求解完成` 或 `Solve complete` |
| 控制與分析 | `#configSelect`, `#loadSampleBtn`, `#solveBtn`, `#mcRunBtn`, `#sensBtn`, `#paretoBtn` | 即使位於 Popover 或不同 Mode 中，仍須保留於 DOM 且可觸發 |
| 匯出按鈕 | `#exportXlsxBtn`, `#exportHtmlBtn`, `#exportTexBtn`, `#exportParamBtn`, `#exportVspBtn` | 具 `data-export-fmt` 屬性 |
| KPI 與圖表 | `#kpiGrid`, `#vnChart`, `#twWsChart`, `#schrenkChart`, `#mcKpiSelect`, `#mcStatsText`, `#mcChart`, `#tornadoChart`, `#paretoChart`, `#paretoStatusText` | MC 完成後 `#mcStatsText` 須含 `5000`/`5,000` 或 `p50` |
| 稽核表格 | `#redlinesBody`, `#gate3Body`, `#gate3SubmitBtn` | Append-Only 寫入契約不變 |

### 8.2 `export_html.py` 單檔稽核報告對齊規則
- 共用第 2 節 14 Canonical Semantic Tokens 與 `@media print` 重設區塊。
- 共用第 3 節 Win11 ZH-TW 字體堆疊與 `400/700` 字重、`tabular-nums`。
- 共用第 6 節高 DPI Canvas 繪圖函式、十字線 Tooltip 與 2D Planform SVG 樣板，確保工作台畫面與匯出稽核報告視覺完全一致。

---

## 9. P0–P3 Audit Checklist & Verification Gate

- **P0（Blocking）**：窄寬度（`390x844` / `960x800`）無截斷或水平溢出；Empty/Error 狀態齊全；鍵盤導覽與 Focus Ring 清晰；互動 SVG 不使用 `role="img"`；零外部網路請求。
- **P1（Functional / A11y）**：零純色塊語意（必搭文字／圖示）；零硬編碼破壞 Dark/Light/Print；全部數值套用 `tabular-nums`；WCAG AA 對比度通過；ZH-TW 字重僅 `400/700`。
- **P2（System Drift）**：符合 Cool Blue-Slate Industrial 實面語彙；無卡片套卡片與重陰影；無 Emoji 充當圖示；無原始 JSON 編輯器回歸。
- **P3（Polish）**：圖表十字線流暢、留白節奏一致、長中文換行均衡、微互動 `150ms ease-out` 且支援 `prefers-reduced-motion`。
- **Bounded Verification Cap**：完成後執行 1 輪 `impeccable detect` ＋ `impeccable shot`（`1280x800,960x800,390x844` 輸出至 `$env:TEMP`）＋ P0–P3 實圖檢視；若有問題最多執行 1 輪批次修正並複檢 1 次即收尾。
