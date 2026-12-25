"""LaTeX engineering audit manual (.tex) exporter with BibKey citations and delta_audit."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Literal

from vortra_core.analysis.matrix import ComparisonMatrix, compare_configs
from vortra_core.analysis.montecarlo import MonteCarloSummary, run_monte_carlo
from vortra_core.physics.solver import delta_audit, solve_single
from vortra_core.rag.registry import get_registry
from vortra_core.schema.aircraft import AircraftSpec, FidelityLevel
from vortra_core.schema.results import SolveBundle

_ASCII_TERM_MAP: tuple[tuple[str, str], ...] = (
    ("待實測", "Pending Measurement"),
    ("經驗公式估算", "Empirical Estimation"),
    ("數值模擬", "Numerical Simulation"),
    ("實測", "Measured"),
    ("°", " deg"),
    ("–", "-"),
    ("—", "--"),
)


def _ascii_transliterate(text: str) -> str:
    """Downgrade non-ASCII text cleanly for pure pdflatex compilation."""
    out = text
    for src, dst in _ASCII_TERM_MAP:
        out = out.replace(src, dst)
    chars: list[str] = []
    for ch in out:
        chars.append(ch if ord(ch) < 128 else f"[U+{ord(ch):04X}]")
    return "".join(chars)


def _tex_escape(text: str, *, cjk: bool = True) -> str:
    if not cjk:
        text = _ascii_transliterate(text)
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    out: list[str] = []
    for ch in text:
        out.append(replacements.get(ch, ch))
    return "".join(out)


def _fmt_num(val: float, fmt: str = ".4g") -> str:
    if not math.isfinite(val):
        return "NaN"
    return format(val, fmt)


def export_tex(
    spec: AircraftSpec,
    out_path: str | Path | None = None,
    *,
    bundle: SolveBundle | None = None,
    matrix: ComparisonMatrix | None = None,
    mc_summary: MonteCarloSummary | None = None,
    mode: FidelityLevel | None = None,
    caliber: Literal["limit", "bom"] = "limit",
    cjk: bool = True,
) -> str:
    """Generate a LaTeX audit manual (.tex) with RAG BibKey provenance, delta_audit, and MC."""
    esc = lambda s: _tex_escape(s, cjk=cjk)  # noqa: E731
    solved = bundle or solve_single(spec, mode=mode, caliber=caliber)
    mat_mode: FidelityLevel | None = mode or "L1"
    mat = matrix or compare_configs([spec], mode=mat_mode, caliber=caliber)
    mc_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"
    mc = mc_summary
    if mc is None:
        mc_res = run_monte_carlo(spec, n_samples=500, seed=42, mode=mc_mode, caliber=caliber)
        assert isinstance(mc_res, MonteCarloSummary)
        mc = mc_res

    audit = delta_audit(spec, caliber=caliber)
    reg = get_registry()
    metas = reg.list_all()

    # Collect unique individual bibkeys (split composite "A / B" keys cleanly for \cite)
    cite_keys: list[str] = []
    seen_cite: set[str] = set()
    for m in metas:
        for raw_k in m.bibkey.split("/"):
            k = raw_k.strip()
            if k and k not in seen_cite:
                seen_cite.add(k)
                cite_keys.append(k)

    preamble_encoding = (
        [
            r"\ifdefined\XeTeXversion",
            r"  \usepackage{xeCJK}",
            r"\else\ifdefined\directlua",
            r"  \usepackage{luatexja}",
            r"\else",
            r"  \usepackage[utf8]{inputenc}",
            r"  \usepackage[T1]{fontenc}",
            r"\fi\fi",
        ]
        if cjk
        else [
            r"\usepackage[utf8]{inputenc}",
            r"\usepackage[T1]{fontenc}",
        ]
    )

    boom_desc = (
        f"{spec.structure.boom_layout} (N/A under tailless)"
        if spec.tail.tail_type == "tailless" and spec.structure.boom_layout == "twin_boom"
        else spec.structure.boom_layout
    )
    oei_desc = (
        f", OEI_margin={_fmt_num(float(solved.propulsion.oei_thrust_margin or 0.0), '.2f')}"
        if spec.propulsion.n_motors >= 2
        else ""
    )
    topo_summary = (
        f"tail_type={spec.tail.tail_type}, boom_layout={boom_desc}, "
        f"skin_mode={spec.structure.skin_mode}, n_motors={spec.propulsion.n_motors}{oei_desc}"
    )

    lines: list[str] = [
        r"\documentclass[11pt,a4paper]{article}",
        *preamble_encoding,
        r"\usepackage{booktabs}",
        r"\usepackage{longtable}",
        r"\usepackage{geometry}",
        r"\usepackage{amsmath}",
        r"\geometry{margin=20mm}",
        "",
        rf"\title{{Vortra-Core Engineering Audit Manual: \texttt{{{esc(spec.name)}}}}}",
        r"\author{vortra-core Multi-Fidelity Physics Engine}",
        r"\date{\today}",
        "",
        r"\begin{document}",
        r"\maketitle",
        "",
        r"\section{Executive Summary}",
        r"\begin{itemize}",
        rf"  \item \textbf{{Configuration}}: \texttt{{{esc(spec.name)}}} ({esc(spec.description or 'Fixed-wing UAV')})",
        rf"  \item \textbf{{Topology}}: \texttt{{{esc(topo_summary)}}}",
        rf"  \item \textbf{{Weight Caliber}}: \texttt{{{esc(solved.caliber)}}} ($W_{{\text{{act}}}} = {solved.mass.w_act_kg:.4f}\text{{ kg}}$, $\text{{OEW}} = {solved.mass.oew_kg:.4f}\text{{ kg}}$, $\text{{MTOW}}_{{\text{{des}}}} = {solved.mass.mtow_des_kg:.4f}\text{{ kg}}$)",
        rf"  \item \textbf{{Flight Condition}}: $T = {spec.mission.temperature_c:.1f}^\circ\text{{C}}$, $\text{{alt}} = {spec.mission.altitude_m:.1f}\text{{ m}}$, $\text{{RH}} = {spec.mission.relative_humidity_pct:.1f}\%$, $V_{{\text{{cr}}}} = {spec.mission.v_cruise_ms:.2f}\text{{ m/s}}$",
        rf"  \item \textbf{{Taint Tracking}}: {solved.taint_pct:.2f}\%" if solved.taint_pct is not None else r"  \item \textbf{Taint Tracking}: N/A",
        rf"  \item \textbf{{Hard Redlines}}: {'PASS' if solved.redlines.hard_passed else 'OPEN WARNS / FAILS'}",
        r"\end{itemize}",
        "",
        r"\section{Equation Provenance \& Literature Registry}",
        r"All Level-1 physics upgrades are registered with validity bounds and literature provenance.",
        r"\begin{longtable}{llll}",
        r"\toprule",
        r"Equation ID & Subsystem & Reference & Citation \\",
        r"\midrule",
    ]
    for m in metas:
        keys = [k.strip() for k in m.bibkey.split("/") if k.strip()]
        cite_str = r"\cite{" + ",".join(keys) + "}" if keys else "-"
        lines.append(
            rf"\texttt{{{esc(m.eq_id)}}} & {esc(m.subsystem)} & {esc(m.eq_ref)} & {cite_str} \\"
        )
    lines.extend(
        [
            r"\bottomrule",
            r"\end{longtable}",
            "",
            r"\section{L0 vs L1 Delta Audit}",
            r"\begin{longtable}{llrrrl}",
            r"\toprule",
            r"KPI & Unit & L0 & L1 & $\Delta$ (\%) & Attribution \\",
            r"\midrule",
        ]
    )
    for it in audit["items"]:
        lines.append(
            rf"\texttt{{{esc(str(it['symbol']))}}} & {esc(str(it['unit']))} & "
            rf"{_fmt_num(float(it['l0']))} & {_fmt_num(float(it['l1']))} & "
            rf"{float(it['delta_pct']):+.2f}\% & {esc(str(it['attribution']))} \\"
        )
    lines.extend(
        [
            r"\bottomrule",
            r"\end{longtable}",
            "",
            r"\section{Redlines, Open WARNs, and Boundary Advisories}",
            r"\begin{longtable}{lllrrl}",
            r"\toprule",
            r"Tier & Symbol & Name & Value & Threshold & Status \\",
            r"\midrule",
        ]
    )
    for chk in [*solved.redlines.hard_checks, *solved.redlines.diagnostic_checks]:
        val_str = "N/A" if chk.status == "N/A" else f"{_fmt_num(chk.value)} {esc(chk.unit)}"
        lines.append(
            rf"{esc(chk.tier)} & \texttt{{{esc(chk.symbol)}}} & {esc(chk.name)} & "
            rf"{val_str} & {esc(chk.threshold)} & {esc(chk.status)} \\"
        )
    lines.extend([r"\bottomrule", r"\end{longtable}"])

    if solved.redlines.open_warns or solved.redlines.open_fails or solved.warnings:
        lines.append(r"\subsection*{Open Warnings and Boundary Advisories}")
        lines.append(r"\begin{itemize}")
        for w in solved.redlines.open_warns:
            lines.append(rf"  \item \textbf{{WARN}}: {esc(w)}")
        for f in solved.redlines.open_fails:
            lines.append(rf"  \item \textbf{{FAIL}}: {esc(f)}")
        for pw in solved.warnings:
            lines.append(rf"  \item \texttt{{{esc(pw.code)}}}: {esc(pw.message)}")
        lines.append(r"\end{itemize}")

    lines.extend(
        [
            "",
            r"\section{Multi-Configuration Comparison Matrix}",
            r"\begin{longtable}{lrrrrrrrr}",
            r"\toprule",
            r"Config & OEW & $W_{\text{act}}$ & AR & $V_s$ & $L/D$ & $t_{\text{real}}$ & $\text{SF}_{\text{spar}}$ & Pass \\",
            r"\midrule",
        ]
    )
    for r in mat.rows:
        lines.append(
            rf"\texttt{{{esc(r.config_name)}}} & {r.oew_kg:.3f} & {r.w_act_kg:.3f} & {r.aspect_ratio:.2f} & "
            rf"{r.v_stall_ms:.2f} & {r.l_over_d:.2f} & {r.t_real_min:.2f} & {r.sf_spar:.2f} & "
            rf"{'PASS' if r.hard_passed else 'WARN/FAIL'} \\"
        )
    lines.extend(
        [
            r"\bottomrule",
            r"\end{longtable}",
            "",
            r"\section{Monte Carlo Robustness Summary}",
            rf"Executed $N={mc.n_samples}$ deterministic realizations (seed={mc.seed}) in {mc.elapsed_s:.3f} s. "
            rf"Hard redline pass rate: {mc.redline_pass_rate * 100:.2f}\% "
            rf"(P95 gate: {'PASS' if mc.p95_redline_passed else 'FAIL'}); "
            rf"voltage collapse rate: {mc.voltage_collapse_rate * 100:.2f}\%.",
            r"\begin{longtable}{lrrrrr}",
            r"\toprule",
            r"KPI & P5 & P50 & P95 & Mean & Std \\",
            r"\midrule",
        ]
    )
    is_rigid_skin = spec.structure.skin_mode == "composite_or_rigid"
    for kpi_name in ("v_stall_ms", "l_over_d", "sm_c1", "t_real_min", "sf_spar", "sf_skin_80", "sf_skin_90", "i_sag_pk_a"):
        if kpi_name in mc.kpis:
            if is_rigid_skin and kpi_name == "sf_skin_90":
                lines.append(r"\texttt{sf\_skin\_90} & N/A & N/A & N/A & N/A & N/A \\")
                continue
            disp_name = "sf_skin_rigid" if (is_rigid_skin and kpi_name == "sf_skin_80") else kpi_name
            st = mc.kpis[kpi_name]
            lines.append(
                rf"\texttt{{{esc(disp_name)}}} & {_fmt_num(st.p5)} & {_fmt_num(st.p50)} & "
                rf"{_fmt_num(st.p95)} & {_fmt_num(st.mean)} & {_fmt_num(st.std)} \\"
            )
    lines.extend([r"\bottomrule", r"\end{longtable}", "", r"\begin{thebibliography}{99}"])
    for key in cite_keys:
        matching = [m for m in metas if key in m.bibkey]
        desc = matching[0].eq_ref if matching else "Engineering reference"
        lines.append(rf"\bibitem{{{esc(key)}}} \texttt{{{esc(key)}}}: {esc(desc)}.")
    lines.extend([r"\end{thebibliography}", "", r"\end{document}"])

    tex = "\n".join(lines) + "\n"
    if out_path is not None:
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(tex, encoding="utf-8")
    return tex
