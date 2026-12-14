# Hand-written SVG bar chart from the README's numbers (FinMultiHopQA, 1,948 questions).
arms = ["vector", "selfgraph_stock", "hybrid", "hybrid_no_walk", "vector_filtered"]
recall = [0.430, 0.353, 0.584, 0.584, 0.588]
chain = [0.221, 0.134, 0.338, 0.336, 0.344]
W, H = 1000, 640
L, R, T, B = 70, 20, 120, 120
pw, ph = W - L - R, H - T - B
ymax = 0.7
y = lambda v: T + ph - v / ymax * ph
C1, C2 = "#1f6feb", "#8bb9fe"
o = []
o.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Helvetica, Arial, sans-serif">')
o.append(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')
o.append(f'<text x="{L}" y="44" font-size="30" font-weight="600" fill="#1f2328">FinMultiHopQA official test · 1,948 questions</text>')
o.append(f'<text x="{L}" y="76" font-size="22" fill="#59636e">Hybrid beats vector by +36% recall; the filtered baseline ties it.</text>')
for i in range(8):
    v = i * 0.1
    yy = y(v)
    o.append(f'<line x1="{L}" x2="{W-R}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="#d1d9e0" stroke-width="1"/>')
    o.append(f'<text x="{L-12}" y="{yy+6:.1f}" font-size="19" fill="#59636e" text-anchor="end">{v:.1f}</text>')
gw = pw / len(arms); bw = gw * 0.36; gap = gw * 0.04
for i, a in enumerate(arms):
    cx = L + gw * i + gw / 2
    for j, (vals, col) in enumerate(((recall, C1), (chain, C2))):
        v = vals[i]
        x = cx - bw - gap / 2 if j == 0 else cx + gap / 2
        o.append(f'<rect x="{x:.1f}" y="{y(v):.1f}" width="{bw:.1f}" height="{y(0)-y(v):.1f}" fill="{col}" rx="3"/>')
        o.append(f'<text x="{x+bw/2:.1f}" y="{y(v)-8:.1f}" font-size="22" font-weight="700" fill="#1f2328" text-anchor="middle">{v:.3f}</text>')
    weight = "700" if a == "hybrid" else "400"
    o.append(f'<text x="{cx:.1f}" y="{y(0)+34:.1f}" font-size="21" font-weight="{weight}" fill="#1f2328" text-anchor="middle" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" textLength="{min(gw-10, len(a)*12.6):.0f}" lengthAdjust="spacingAndGlyphs">{a}</text>')
o.append(f'<line x1="{L}" x2="{W-R}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="#59636e" stroke-width="1.5"/>')
lx, ly = L, H - 32
o.append(f'<rect x="{lx}" y="{ly-18}" width="22" height="22" fill="{C1}" rx="3"/><text x="{lx+32}" y="{ly}" font-size="22" fill="#1f2328">Recall@10</text>')
o.append(f'<rect x="{lx+190}" y="{ly-18}" width="22" height="22" fill="{C2}" rx="3"/><text x="{lx+222}" y="{ly}" font-size="22" fill="#1f2328">Complete chain@10 (all evidence in top 10)</text>')
o.append('</svg>')
open("results-chart.svg", "w").write("\n".join(o) + "\n")
print("wrote results-chart.svg")
