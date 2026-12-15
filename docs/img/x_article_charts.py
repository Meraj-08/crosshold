"""Generate the four original SVG visuals for docs/x_article.md.

All numbers come from committed results in:
- results/finmultihopqa/analysis_v2.md
- results/finmultihopqa/latency_v2.json
- results/finmultihopqa/README.md
- README.md, docs/GTM.md, and SEC EDGAR filings for Chevron/Southern/ConocoPhillips/Disney.
"""
from __future__ import annotations

from html import escape
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"

BG = "#ffffff"
BORDER = "#d1d9e0"
INK = "#1f2328"
MUTED = "#59636e"
GRID = "#e5e9ef"

C_VECTOR = "#8c959f"
C_FILTERED = "#6cb6ff"
C_HYBRID = "#1f6feb"
C_NOWALK = "#0969da"
C_STOCK = "#cf222e"
C_ACCENT_SOFT = "#ddf4ff"
C_WARN_BG = "#fff8c5"
C_WARN_BORDER = "#d4a72c"
C_WARN_TEXT = "#6e4e00"


def svg_open(w: int, h: int) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        f'width="{w}" height="{h}" font-family="{FONT}">',
        f'<rect width="{w}" height="{h}" fill="{BG}" rx="8"/>',
        f'<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" fill="none" stroke="{BORDER}" rx="8"/>',
    ]


def text(
    x: float,
    y: float,
    s: str,
    size: int = 16,
    weight: str = "400",
    fill: str = INK,
    anchor: str = "start",
    mono: bool = False,
) -> str:
    ff = f' font-family="{MONO}"' if mono else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}"{ff}>{escape(s)}</text>'
    )


def chart_by_type() -> None:
    """Recall@10 (n=1,948) and Fully correct % (n=360) by topology."""
    w, h = 1120, 620
    o = svg_open(w, h)
    o.append(text(40, 44, "FinMultiHopQA by topology: filtering drives the gain; cross-company stays hard", 22, "700", INK))
    o.append(text(40, 70, "Left: Recall@10 (n = 1,948 retrieval questions)  |  Right: Fully correct answers, 10/10 (n = 360 judged subset)", 15, "400", MUTED))

    groups = [
        ("Cross-company", "n = 502 / 120", 0.276, 0.401, 0.405, 3.3, 4.2, 3.3),
        ("Cross-year", "n = 826 / 120", 0.486, 0.647, 0.641, 7.5, 14.2, 15.0),
        ("Within filing", "n = 620 / 120", 0.480, 0.660, 0.654, 15.0, 24.2, 25.0),
        ("All questions", "n = 1,948 / 360", 0.430, 0.588, 0.584, 8.6, 14.2, 14.4),
    ]
    arms = [
        ("vector (plain)", C_VECTOR),
        ("vector_filtered", C_FILTERED),
        ("hybrid (Crosshold)", C_HYBRID),
    ]

    # Left panel: Recall@10 (0 to 0.8)
    lx0, lx1 = 75, 520
    ty, by = 140, 480
    ph = by - ty
    ymax_l = 0.8
    yl = lambda v: by - (v / ymax_l) * ph

    o.append(text(lx0, 116, "Recall@10 (n = 1,948)", 16, "700", INK))
    for i in range(5):
        v = i * 0.2
        yy = yl(v)
        o.append(f'<line x1="{lx0}" x2="{lx1}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="{GRID}" stroke-width="1"/>')
        o.append(text(lx0 - 10, yy + 5, f"{v:.1f}", 14, "400", MUTED, "end"))
    o.append(f'<line x1="{lx0}" x2="{lx1}" y1="{by}" y2="{by}" stroke="{MUTED}" stroke-width="1.5"/>')

    gw = (lx1 - lx0) / len(groups)
    bw = 25
    gap = 5
    for gi, (label, sub, rv, rf, rh, _, _, _) in enumerate(groups):
        cx = lx0 + gw * gi + gw / 2
        vals = [rv, rf, rh]
        start_x = cx - (3 * bw + 2 * gap) / 2
        for ai, val in enumerate(vals):
            bx = start_x + ai * (bw + gap)
            bar_y = yl(val)
            o.append(f'<rect x="{bx:.1f}" y="{bar_y:.1f}" width="{bw}" height="{by - bar_y:.1f}" fill="{arms[ai][1]}" rx="3"/>')
            o.append(text(bx + bw / 2, bar_y - 6, f".{int(round(val * 1000)):03d}", 12, "700" if ai == 2 else "600", INK, "middle"))
        o.append(text(cx, by + 24, label, 14, "600", INK, "middle"))
        o.append(text(cx, by + 42, sub, 12, "400", MUTED, "middle"))

    # Right panel: Fully correct % (0 to 30%)
    rx0, rx1 = 620, 1075
    ymax_r = 30.0
    yr = lambda v: by - (v / ymax_r) * ph

    o.append(text(rx0, 116, "Fully correct answers, 10/10 (n = 360)", 16, "700", INK))
    for v in (0, 5, 10, 15, 20, 25, 30):
        yy = yr(v)
        o.append(f'<line x1="{rx0}" x2="{rx1}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="{GRID}" stroke-width="1"/>')
        o.append(text(rx0 - 10, yy + 5, f"{v}%", 14, "400", MUTED, "end"))
    o.append(f'<line x1="{rx0}" x2="{rx1}" y1="{by}" y2="{by}" stroke="{MUTED}" stroke-width="1.5"/>')

    gw_r = (rx1 - rx0) / len(groups)
    bw_r = 25
    gap_r = 8
    for gi, (label, sub, _, _, _, av, af, ah) in enumerate(groups):
        cx = rx0 + gw_r * gi + gw_r / 2
        vals = [av, af, ah]
        start_x = cx - (3 * bw_r + 2 * gap_r) / 2
        for ai, val in enumerate(vals):
            bx = start_x + ai * (bw_r + gap_r)
            bar_y = yr(val)
            o.append(f'<rect x="{bx:.1f}" y="{bar_y:.1f}" width="{bw_r}" height="{by - bar_y:.1f}" fill="{arms[ai][1]}" rx="3"/>')
            o.append(text(bx + bw_r / 2, bar_y - 6, f"{val:.1f}%", 10.5, "700" if ai == 2 else "600", INK, "middle"))
        o.append(text(cx, by + 24, label, 14, "600", INK, "middle"))
        o.append(text(cx, by + 42, sub, 12, "400", MUTED, "middle"))

    # Legend & source
    lx = 40
    ly = 562
    for name, col in arms:
        o.append(f'<rect x="{lx}" y="{ly - 14}" width="16" height="16" fill="{col}" rx="3"/>')
        o.append(text(lx + 24, ly, name, 15, "500", INK))
        lx += 205
    o.append(text(40, 598, "Source: results/finmultihopqa/analysis_v2.md (freeze-fmqa-v2). Answers by claude-sonnet-5-5; judged by gpt-5.6-luna (unofficial single judge).", 13, "400", MUTED))
    o.append("</svg>")
    (OUT_DIR / "x-article-by-type.svg").write_text("\n".join(o) + "\n")


def chart_latency_tradeoff() -> None:
    """Retrieval latency (p50 with p95 whisker) vs Recall@10 across all 5 arms."""
    w, h = 1120, 580
    o = svg_open(w, h)
    o.append(text(40, 44, "Retrieval latency vs. Recall@10: the graph walk adds ~0.6 s at p50 without extra recall", 21, "700", INK))
    o.append(text(40, 70, "Seeded single-arm retrieval pass under a 4-thread cap (dot = p50, whisker = p95) vs. Recall@10 on 1,948 questions", 15, "400", MUTED))

    x0, x1 = 95, 1060
    y0, y1 = 118, 470
    xmax = 12.0  # seconds
    ymin, ymax = 0.28, 0.66
    px = lambda s: x0 + (s / xmax) * (x1 - x0)
    py = lambda r: y1 - ((r - ymin) / (ymax - ymin)) * (y1 - y0)

    # Grid
    for s in range(0, 13, 2):
        xx = px(s)
        o.append(f'<line x1="{xx:.1f}" x2="{xx:.1f}" y1="{y0}" y2="{y1}" stroke="{GRID}" stroke-width="1"/>')
        o.append(text(xx, y1 + 24, f"{s} s", 14, "400", MUTED, "middle"))
    for r in (0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65):
        yy = py(r)
        o.append(f'<line x1="{x0}" x2="{x1}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="{GRID}" stroke-width="1"/>')
        o.append(text(x0 - 12, yy + 5, f"{r:.2f}", 14, "400", MUTED, "end"))

    o.append(f'<line x1="{x0}" x2="{x1}" y1="{y1}" y2="{y1}" stroke="{MUTED}" stroke-width="1.5"/>')
    o.append(f'<line x1="{x0}" x2="{x0}" y1="{y0}" y2="{y1}" stroke="{MUTED}" stroke-width="1.5"/>')
    o.append(text((x0 + x1) / 2, y1 + 52, "Retrieval latency in seconds (dot = p50, whisker = p95)", 15, "600", INK, "middle"))
    o.append(
        f'<text x="30" y="{(y0 + y1) / 2:.1f}" font-size="15" font-weight="600" fill="{INK}" '
        f'text-anchor="middle" transform="rotate(-90 30 {(y0 + y1) / 2:.1f})">Recall@10 (n = 1,948)</text>'
    )

    # Callout box placed cleanly in top-right open area (x = 6.75s..11.65s, y = 0.644..0.588)
    box_x0, box_x1 = px(6.75), px(11.65)
    box_y0, box_y1 = py(0.644), py(0.588)
    o.append(f'<rect x="{box_x0:.1f}" y="{box_y0:.1f}" width="{box_x1 - box_x0:.1f}" height="{box_y1 - box_y0:.1f}" fill="{C_ACCENT_SOFT}" stroke="#54aeff" rx="6"/>')
    o.append(text((box_x0 + box_x1) / 2, box_y0 + 21, "Graph walk overhead: +0.60 s p50 (+1.22 s p95)", 13, "700", "#0550ae", "middle"))
    o.append(text((box_x0 + box_x1) / 2, box_y0 + 40, "Recall@10 delta (hybrid − hybrid_no_walk): +0.001 (p = 0.69, tie)", 12, "500", "#0550ae", "middle"))
    # Pointer line from hybrid dot (4.591, 0.584) to callout box
    o.append(f'<line x1="{px(4.591):.1f}" y1="{py(0.584) - 8:.1f}" x2="{box_x0:.1f}" y2="{(box_y0 + box_y1) / 2:.1f}" stroke="#54aeff" stroke-width="1.5" stroke-dasharray="4,3"/>')

    points = [
        ("vector", 0.029, 0.038, 0.430, C_VECTOR, px(0.029) + 14, py(0.430) - 8, "start", "vector · 29 ms (p95 38 ms) · R@10 0.430"),
        ("vector_filtered", 1.859, 2.447, 0.588, C_FILTERED, px(0.35), py(0.588) - 24, "start", "vector_filtered · 1.86 s (p95 2.45 s) · R@10 0.588"),
        ("hybrid_no_walk", 3.987, 5.232, 0.584, C_NOWALK, px(0.25), py(0.584) + 32, "start", "hybrid_no_walk · 3.99 s (p95 5.23 s) · R@10 0.584"),
        ("hybrid", 4.591, 6.453, 0.584, C_HYBRID, px(4.591) + 14, py(0.584) + 32, "start", "hybrid · 4.59 s (p95 6.45 s) · R@10 0.584"),
        ("selfgraph_stock", 9.176, 11.320, 0.353, C_STOCK, px(11.320), py(0.353) - 20, "end", "selfgraph_stock · 9.18 s (p95 11.32 s) · R@10 0.353"),
    ]

    y_nudge = {"hybrid_no_walk": 5, "hybrid": -5}

    for name, p50, p95, rec, col, lx, ly, anchor, lbl in points:
        cx = px(p50)
        cx95 = px(p95)
        cy = py(rec) + y_nudge.get(name, 0)
        o.append(f'<line x1="{cx:.1f}" x2="{cx95:.1f}" y1="{cy:.1f}" y2="{cy:.1f}" stroke="{col}" stroke-width="3.5" stroke-linecap="round"/>')
        o.append(f'<line x1="{cx95:.1f}" x2="{cx95:.1f}" y1="{cy - 6:.1f}" y2="{cy + 6:.1f}" stroke="{col}" stroke-width="2.5"/>')
        r_dot = 8 if name == "hybrid" else 7
        o.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r_dot}" fill="{col}" stroke="#ffffff" stroke-width="2"/>')
        o.append(text(lx, ly, lbl, 13, "700" if name in ("hybrid", "vector_filtered") else "600", INK, anchor))

    o.append(text(40, 558, "Source: results/finmultihopqa/latency_v2.json (retrieval pass: n=150 vector/filtered, n=100 hybrid/no_walk, n=50 stock) & scores_v2_retrieval.json.", 13, "400", MUTED))
    o.append("</svg>")
    (OUT_DIR / "x-article-latency-tradeoff.svg").write_text("\n".join(o) + "\n")


def chart_chevron_paths() -> None:
    """Worked example: Cross-company evidence paths around Chevron with exact citations."""
    w, h = 1120, 575
    o = svg_open(w, h)
    o.append(text(40, 44, "What the graph gives you: explicit cross-company paths anchored in 10-K filings", 22, "700", INK))
    o.append(text(40, 70, "Two verified links to Chevron from peer 10-Ks in the frozen slice—relationships keyword screens miss", 15, "400", MUTED))

    # Left Card: Customer Contract (SO -> MS Power -> Chevron)
    o.append(f'<rect x="40" y="96" width="505" height="352" fill="#f6f8fa" stroke="{BORDER}" rx="8"/>')
    o.append(text(62, 126, "1. Customer contract: Southern Company → Chevron", 17, "700", C_HYBRID))
    o.append(text(62, 149, "Southern 10-K (FY2023, filed 2024-02-15 · acc. 0000092122-24-000009)", 13, "500", MUTED))

    # Node 1: Southern / Mississippi Power
    o.append(f'<rect x="64" y="172" width="224" height="56" fill="#ffffff" stroke="{C_HYBRID}" stroke-width="2" rx="6"/>')
    o.append(text(176, 196, "Southern Company", 15, "700", INK, "middle"))
    o.append(text(176, 216, "Mississippi Power (subsidiary)", 12, "400", MUTED, "middle"))

    # Arrow down
    o.append(f'<line x1="176" y1="228" x2="176" y2="282" stroke="{C_HYBRID}" stroke-width="2.5"/>')
    o.append(f'<polygon points="176,290 170,278 182,278" fill="{C_HYBRID}"/>')
    o.append(f'<rect x="192" y="242" width="330" height="38" fill="{C_ACCENT_SOFT}" stroke="#54aeff" rx="4"/>')
    o.append(text(202, 258, "retail electric service through at least 2038", 12, "700", "#0550ae"))
    o.append(text(202, 274, "Chevron is Mississippi Power's largest retail customer", 12, "400", "#0550ae"))

    # Node 2: Chevron Pascagoula refinery (two lines for citations so zero overflow)
    o.append(f'<rect x="64" y="290" width="458" height="82" fill="#ffffff" stroke="{INK}" stroke-width="1.5" rx="6"/>')
    o.append(text(80, 314, "Chevron Products Company — Pascagoula, MS refinery", 14, "700", INK))
    o.append(text(80, 336, "SO_10k_2023.pdf|page_115|chunk_3  (contract)", 12, "600", C_HYBRID, mono=True))
    o.append(text(80, 356, "CVX_10k_2024.pdf|page_18|chunk_1   (refinery)", 12, "500", MUTED, mono=True))

    o.append(text(62, 404, "\"...provides retail service to the Chevron refinery in Pascagoula,", 13, "400", INK))
    o.append(text(62, 424, "Mississippi through at least 2038.\" (security interest in co-gen assets)", 13, "400", INK))

    # Right Card: Joint Venture (COP <-> CVX at Alba)
    o.append(f'<rect x="575" y="96" width="505" height="352" fill="#f6f8fa" stroke="{BORDER}" rx="8"/>')
    o.append(text(597, 126, "2. Joint venture: ConocoPhillips ↔ Chevron", 17, "700", C_HYBRID))
    o.append(text(597, 149, "ConocoPhillips FY2024 10-K (filed 2025-02-18 · acc. 0001163165-25-000012)", 13, "500", MUTED))

    partners = [
        ("ConocoPhillips", "52.2% (operator)", 597, C_HYBRID),
        ("Chevron Corp.", "27.8% (28% in CVX)", 758, INK),
        ("SONAGAS", "20.0%", 919, MUTED),
    ]
    for pname, pshare, px0, pcol in partners:
        o.append(f'<rect x="{px0}" y="172" width="142" height="56" fill="#ffffff" stroke="{pcol}" stroke-width="2" rx="6"/>')
        o.append(text(px0 + 71, 196, pname, 14, "700", INK, "middle"))
        o.append(text(px0 + 71, 216, pshare, 12, "600", pcol, "middle"))
        mx = px0 + 71
        o.append(f'<line x1="{mx}" y1="228" x2="{mx}" y2="262" stroke="{pcol}" stroke-width="2"/>')
        o.append(f'<polygon points="{mx},270 {mx - 5},260 {mx + 5},260" fill="{pcol}"/>')

    # Alba Plant LLC hub (two lines for citations so zero overflow)
    o.append(f'<rect x="597" y="270" width="464" height="102" fill="#ffffff" stroke="{C_HYBRID}" stroke-width="2" rx="6"/>')
    o.append(text(613, 294, "Alba Plant LLC (LPG processing, Bioko Island, Equatorial Guinea)", 14, "700", INK))
    o.append(text(613, 316, "Also AMPCO methanol JV: COP 45.0% · CVX 45.0% · SONAGAS 10.0%", 13, "400", MUTED))
    o.append(text(613, 338, "COP_10k_2024.pdf|page_12|chunk_5  (Alba & AMPCO)", 12, "600", C_HYBRID, mono=True))
    o.append(text(613, 358, "CVX_10k_2024.pdf|page_14|chunk_1  (32% field, 28% plant)", 12, "500", MUTED, mono=True))

    o.append(text(597, 404, "Corroborated across both issuers: Chevron separately reports a 32%", 13, "400", INK))
    o.append(text(597, 424, "nonoperated Alba field stake, 28% in Alba LPG Plant, and 45% in AMPCO.", 13, "400", INK))

    # Bottom contrast bar
    o.append(f'<rect x="40" y="468" width="1040" height="54" fill="{C_WARN_BG}" stroke="{C_WARN_BORDER}" rx="6"/>')
    o.append(text(62, 491, "Why keyword screens miss this: \"Refinery\" and \"natural gas\" match every oil major, while naive name matching hits false", 14, "600", C_WARN_TEXT))
    o.append(text(62, 511, "friends—Exxon's \"COP 21\" is the Paris climate accord (XOM_10k_2022.pdf|page_56|chunk_1), not ConocoPhillips (COP).", 13, "400", C_WARN_TEXT))

    o.append(text(40, 552, "Source: Frozen corpus passages cited above; SEC EDGAR accessions 0000092122-24-000009 (SO) and 0001163165-25-000012 (COP); README.md & docs/GTM.md.", 13, "400", MUTED))
    o.append("</svg>")
    (OUT_DIR / "x-article-chevron-paths.svg").write_text("\n".join(o) + "\n")


def chart_disney_timeline() -> None:
    """Disney segment split timeline and the FinMultiHopQA filename-vs-fiscal-year trap."""
    w, h = 1120, 495
    o = svg_open(w, h)
    o.append(text(40, 44, "Why filing dates matter: Disney's segment split and the benchmark's filename trap", 21, "700", INK))
    o.append(text(40, 70, "Successive 10-Ks recast prior years on new segment grids, and FinMultiHopQA labels files by filing year, not fiscal year", 15, "400", MUTED))

    ax_y = 142
    x_left, x_right = 190, 920
    o.append(f'<line x1="{x_left}" x2="{x_right}" y1="{ax_y}" y2="{ax_y}" stroke="{MUTED}" stroke-width="3"/>')

    events = [
        (195, "2022-11-29", "FY2022 10-K", "DIS_10k_2022.pdf", C_HYBRID,
         "Two segments: DMED & DPEP",
         "Acc. 0001744489-22-000213",
         "Fiscal year ended 2022-10-01",
         "page_5|chunk_1"),
        (560, "2023-11-21", "FY2023 10-K (absent from slice)", "Not in frozen slice", C_WARN_BORDER,
         "First 10-K: \"three segments: Entertainment\"",
         "Acc. 0001744489-23-000216",
         "Fiscal year ended 2023-09-30",
         "Verified on SEC EDGAR CIK 0001744489"),
        (925, "2024-11-14", "FY2024 10-K", "DIS_10k_2024.pdf & DIS_10k_2023.pdf", C_HYBRID,
         "Three: Entertainment, Sports, Experiences",
         "Acc. 0001744489-24-000276",
         "Period ended 2024-09-28 (recasts FY2022)",
         "FY2022 Americas Entertainment: $30,841M"),
    ]

    for cx, dt, title, fname, col, desc1, line2, line3, line4 in events:
        o.append(f'<circle cx="{cx}" cy="{ax_y}" r="10" fill="{col}" stroke="#ffffff" stroke-width="3"/>')
        o.append(text(cx, ax_y - 20, dt, 15, "700", INK, "middle"))
        cw = 318
        rx = cx - cw / 2
        if rx < 40:
            rx = 40
        if rx + cw > w - 40:
            rx = w - 40 - cw
        card_bg = C_WARN_BG if col == C_WARN_BORDER else "#f6f8fa"
        o.append(f'<rect x="{rx:.1f}" y="{ax_y + 22}" width="{cw}" height="164" fill="{card_bg}" stroke="{col}" stroke-width="1.5" rx="6"/>')
        o.append(text(rx + 14, ax_y + 48, title, 15, "700", INK))
        o.append(text(rx + 14, ax_y + 70, fname, 12, "700", C_STOCK if "DIS_10k_2023" in fname else col, mono=True))
        o.append(text(rx + 14, ax_y + 98, desc1, 13, "600", INK))
        o.append(text(rx + 14, ax_y + 122, line2, 12, "400", MUTED))
        o.append(text(rx + 14, ax_y + 142, line3, 12, "400", MUTED))
        o.append(text(rx + 14, ax_y + 164, line4, 12, "500", MUTED))

    # Bottom callout summarizing corpus-wide audit
    o.append(f'<rect x="40" y="356" width="1040" height="82" fill="#f6f8fa" stroke="{BORDER}" rx="6"/>')
    o.append(text(62, 382, "Why Crosshold targets {Y-1, Y, Y+1} and displays filing dates:", 15, "700", INK))
    o.append(text(62, 404, "• 64 of 83 *_10k_2022.pdf files in FinMultiHopQA's full test Parquet (including all 7 Dec-end slice tickers) are actually FY2021 10-Ks.", 13, "400", INK))
    o.append(text(62, 424, "• 16 companies in the full Parquet (including DIS) ship the same FY2024 filing under both *_10k_2023.pdf and *_10k_2024.pdf.", 13, "400", INK))

    o.append(text(40, 470, "Source: SEC EDGAR CIK 0001744489 submissions, docs/GTM.md, docs/DESIGN.md (§Post-freeze review fixes), and verification audit of test.parquet.", 13, "400", MUTED))
    o.append("</svg>")
    (OUT_DIR / "x-article-disney-timeline.svg").write_text("\n".join(o) + "\n")


if __name__ == "__main__":
    chart_by_type()
    chart_latency_tradeoff()
    chart_chevron_paths()
    chart_disney_timeline()
    print("Generated 4 SVGs in", OUT_DIR)
