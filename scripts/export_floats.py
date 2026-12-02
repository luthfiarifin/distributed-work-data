"""export_floats.py - redraw the paper's data figure and rebuild its data tables from data/ and check every plotted value and cell.

Usage (from the repository root):  python scripts/export_floats.py [--out output]
Writes to output/ (not part of the repository):
  fig_spread_concentration.pdf, .png   Fig. 2  (a) spread of human-started request chains by size stratum, (b) Gini over agents,
                                       (c) leaders' share of execution, assignment acts and trigger acts
  table_dataset.csv, .tex              Table   dataset and populations (IEEEtran)
  table_leaders.csv, .tex              Table   leader-role runs by outcome and leaders' shares (IEEEtran)
  table_robustness.csv, .tex           Table   robustness checks (IEEEtran)
Every value is computed by reproduce.py, imported, so each statistic has one implementation. Each plotted value and each table
cell is compared with the paper's value: expected_numbers.json for every plotted point and cell, expected_figures.json for the
full plotted rows of Fig. 2. Prints PASS|FAIL lines and a summary line; exit status 0 only if nothing fails. The dataset table's
month label is a fixed text, as the paper's analysis script prints it, not a data value. Fig. 1 (schematic with placeholder agents
and squads) and the related-work table are not data-derived.
Figure: IEEE double-column width (7.16 in) at print size, every text 8 pt in Times New Roman (or a free serif with the same
metrics when it is not installed; the script prints the family used), PDF metadata removed.
"""
import argparse, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("--out", default=os.path.join(ROOT, "output"))
args = ap.parse_args()
sys.path.insert(0, HERE); sys.dont_write_bytecode = True   # no __pycache__ next to the scripts
import reproduce as R                                   # computes R.N and R.FIG from data/
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D

N = R.N
E = json.load(open(os.path.join(ROOT, "expected_numbers.json"), encoding="utf-8"))
F = json.load(open(os.path.join(ROOT, "expected_figures.json"), encoding="utf-8"))
os.makedirs(args.out, exist_ok=True)
MONTH_LABEL = "Oct 2026"                                # fixed text of the dataset table, as the paper's analysis script writes it

# ---------------- checks ----------------
COUNT = {"PASS": 0, "FAIL": 0}
py = lambda v: v.item() if isinstance(v, np.generic) else v
def check(name, got, exp):
    """PASS if the plotted or printed value equals the paper's value (numbers: within 1e-9; text: identical)."""
    got, exp = py(got), py(exp)
    ok = (got == exp) if isinstance(exp, (str, bool)) else R.same(exp, got)
    st = "PASS" if ok else "FAIL"; COUNT[st] += 1
    print(f"{st} {name} expected={json.dumps(exp)} got={json.dumps(got)}")

# ---------------- figure style ----------------
SINGLE, DOUBLE = 3.5, 7.16
# Times New Roman is not redistributable, so the release ships no font file: it is used when installed, else the first installed
# free serif with the same metrics. No value check depends on the font; with none of these installed the script stops before drawing.
SERIFS = ["Times New Roman", "Liberation Serif", "TeX Gyre Termes", "Nimbus Roman", "Nimbus Roman No9 L"]
def installed(family):
    try: return bool(font_manager.findfont(font_manager.FontProperties(family=family), fallback_to_default=False))
    except ValueError: return False
FONT = next((f for f in SERIFS if installed(f)), None)
if FONT is None:
    sys.exit("No Times-metric serif font is installed (" + ", ".join(SERIFS) + "); install one, e.g. Liberation Serif, and rerun. "
             "scripts/reproduce.py checks every value without fonts.")
print(f"FONT {FONT}" + ("" if FONT == SERIFS[0] else " (fallback: Times New Roman is not installed)"))
plt.rcParams.update({"font.family": FONT, "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8, "legend.title_fontsize": 8,
    "figure.titlesize": 8, "legend.fontsize": 8, "xtick.labelsize": 8, "ytick.labelsize": 8, "axes.spines.top": False,
    "axes.spines.right": False, "xtick.direction": "out", "ytick.direction": "out", "legend.frameon": False, "savefig.dpi": 300,
    "figure.dpi": 150, "pdf.fonttype": 42, "ps.fonttype": 42, "axes.linewidth": 0.8, "savefig.bbox": "tight",
    "savefig.pad_inches": 0.02, "axes.formatter.use_mathtext": False, "text.parse_math": False, "svg.hashsalt": "wa", "pdf.compression": 6})
def save(fig, stem):
    """PDF + 300-dpi PNG at the figure size (no cropping, so font sizes are printed sizes); no date, producer or author."""
    kw = {"bbox_inches": fig.bbox_inches}
    fig.savefig(os.path.join(args.out, stem + ".pdf"), metadata={"Author": None, "Creator": None, "Producer": None, "Title": None,
                                                                 "CreationDate": None}, **kw)
    fig.savefig(os.path.join(args.out, stem + ".png"), dpi=300, metadata={"Software": None}, **kw)
    plt.close(fig)
def layout_check(fig, name):
    """no text overlaps another text, every text lies inside the figure, no text below 8 pt"""
    fig.canvas.draw(); r = fig.canvas.get_renderer(); fb = fig.bbox
    T = [t for t in fig.findobj(mpl.text.Text) if t.get_text().strip() and t.get_visible()]
    B = [(t, t.get_window_extent(r)) for t in T]
    bad = [(a.get_text(), b.get_text()) for i, (a, ba) in enumerate(B) for b, bb in B[i + 1:] if ba.overlaps(bb)]
    out = [t.get_text() for t, bb in B if bb.x0 < fb.x0 - 1 or bb.x1 > fb.x1 + 1 or bb.y0 < fb.y0 - 1 or bb.y1 > fb.y1 + 1]
    check(f"{name} layout: overlapping texts", len(bad), 0); check(f"{name} layout: texts outside the figure", len(out), 0)
    check(f"{name} smallest font >= 8 pt", bool(min(t.get_fontsize() for t in T) >= 8), True)

# ================= Fig. 2: spread, concentration and leaders' share (double column, 7.16 x 2.45 in) =================
C = {"tasks": "#E69F00", "agents": "#0072B2", "squads": "#009E73", "exec": "#000000", "asg": "#D55E00", "trg": "#CC79A7"}
DIM_LAB = {"tasks": "Worked tasks", "agents": "Executing agents", "squads": "Squads"}
ROW_LAB = {"exec": "Execution\n(started runs)", "asg": "Assignment acts", "trg": "Trigger acts"}   # rows of (b), shared by (c)
SHARE_KEY = {"exec": "rq3_leaders_share_exec_{v}", "asg": "rq2_asg_{v}_leaders", "trg": "rq2_trg_{v}_leaders"}   # key stems of (c)
REF_LS = {"with": (0, (3, 2)), "without": (0, (1, 1.5))}   # leaders' execution share: dashed = all runs and acts, dotted = without leader-role runs
STRATA = ["1", "2-3", "4-11", ">=12"]; STRATA_LAB = ["1", "2\u20133", "4\u201311", "\u226512"]
SK = {"1": "s1", "2-3": "s2_3", "4-11": "s4_11", ">=12": "s12p"}
# plotted rows of (c): leaders' share per side and variant, taken from reproduce.py's keys (one implementation per statistic)
FIG = dict(R.FIG, fig2c=[{"side": r, "variant": v, "pct": N[k + "_pct"], "lo": N[k + "_cb_lo"], "hi": N[k + "_cb_hi"], "key": k}
                         for r in ["exec", "asg", "trg"] for v in ["with", "without"] for k in [SHARE_KEY[r].format(v=v)]])
# full plotted rows (panel a: one row per stratum; panels b and c: one row per variant and side) against the paper's rows
for p_ in ["fig2a", "fig2b", "fig2c"]:
    check(f"{p_} rows", len(FIG[p_]), len(F[p_]))
    for got_r, exp_r in zip(FIG[p_], F[p_]):
        tag = "/".join(str(exp_r[c]) for c in (["stratum"] if p_ == "fig2a" else ["variant", "side"]))
        for c in exp_r: check(f"{p_} {tag} {c}", got_r.get(c), exp_r[c])
FIG_W, FIG_HT = DOUBLE, 2.45
fig = plt.figure(figsize=(FIG_W, FIG_HT))
axa = fig.add_axes([0.06, 0.34, 0.33, 0.62]); axb = fig.add_axes([0.515, 0.34, 0.215, 0.62]); axc = fig.add_axes([0.765, 0.34, 0.22, 0.62])
x0 = np.arange(len(STRATA)); off = {"tasks": -0.18, "agents": 0.0, "squads": 0.18}
for dim in ["tasks", "agents", "squads"]:                # (a) observed mean effective number (filled) with interval, null (hollow)
    xs = x0 + off[dim]
    ks = {m: [f"rq1_{SK[s]}_{dim}_eff_{m}" for s in STRATA] for m in ["mean", "mean_cb_lo", "mean_cb_hi", "null"]}
    ob, lo, hi, nu = ([N[k] for k in ks[m]] for m in ["mean", "mean_cb_lo", "mean_cb_hi", "null"])
    vl = axa.vlines(xs, lo, hi, color=C[dim], lw=1.0, zorder=2)
    po = axa.plot(xs, ob, "o", color=C[dim], ms=4.5, zorder=4, ls="none")[0]
    pn = axa.plot(xs, nu, "o", mfc="white", mec=C[dim], mew=1.0, ms=4.5, zorder=3, ls="none")[0]
    for i, s in enumerate(STRATA):                      # read back from the drawn artists
        seg = vl.get_segments()[i]
        check(f"fig2a {s} {dim} observed", float(po.get_ydata()[i]), E[ks["mean"][i]])
        check(f"fig2a {s} {dim} interval low", float(seg[0][1]), E[ks["mean_cb_lo"][i]])
        check(f"fig2a {s} {dim} interval high", float(seg[1][1]), E[ks["mean_cb_hi"][i]])
        check(f"fig2a {s} {dim} null", float(pn.get_ydata()[i]), E[ks["null"][i]])
axa.set_yscale("log"); axa.set_ylim(0.8, 60)
axa.set_yticks([1, 2, 5, 10, 20, 50]); axa.yaxis.set_major_formatter(mpl.ticker.FuncFormatter(lambda v, _: f"{v:g}")); axa.yaxis.set_minor_formatter(mpl.ticker.NullFormatter())
axa.set_xticks(x0); axa.set_xticklabels(STRATA_LAB); axa.set_xlim(-0.5, len(STRATA) - 0.5)
axa.set_xlabel("Started runs per human-started request chain", labelpad=2); axa.set_ylabel("Effective number per chain", labelpad=2)
axa.grid(axis="y", color="#E6E6E6", lw=0.5, which="major"); axa.set_axisbelow(True)
rows = ["exec", "asg", "trg"]; ypos = {r: i for i, r in enumerate(rows[::-1])}; voff = {"with": 0.13, "without": -0.13}; mk = {"with": "o", "without": "^"}
for r in rows:                                          # (b) Gini over agents and (c) leaders' share, each with its 95% interval, on shared rows
    for v in ["with", "without"]:
        k = f"rq2_{r}_{v}_gini"
        g, l_, h_ = N[k], N[k + "_cb_lo"], N[k + "_cb_hi"]
        y = ypos[r] + voff[v]
        hl = axb.hlines(y, l_, h_, color=C[r], lw=1.0, zorder=2); pt = axb.plot([g], [y], mk[v], color=C[r], ms=4.5, zorder=3)[0]
        seg = hl.get_segments()[0]
        check(f"fig2b {r}/{v} Gini", float(pt.get_xdata()[0]), E[k])
        check(f"fig2b {r}/{v} interval low", float(seg[0][0]), E[k + "_cb_lo"]); check(f"fig2b {r}/{v} interval high", float(seg[1][0]), E[k + "_cb_hi"])
        k = SHARE_KEY[r].format(v=v)
        p, l_, h_ = N[k + "_pct"], N[k + "_cb_lo"], N[k + "_cb_hi"]
        hl = axc.hlines(y, l_, h_, color=C[r], lw=1.0, zorder=2); pt = axc.plot([p], [y], mk[v], color=C[r], ms=4.5, zorder=3)[0]
        seg = hl.get_segments()[0]
        check(f"fig2c {r}/{v} leaders' share", float(pt.get_xdata()[0]), E[k + "_pct"])
        check(f"fig2c {r}/{v} interval low", float(seg[0][0]), E[k + "_cb_lo"]); check(f"fig2c {r}/{v} interval high", float(seg[1][0]), E[k + "_cb_hi"])
for ax in (axb, axc):
    ax.set_yticks([ypos[r] for r in rows]); ax.tick_params(axis="y", length=0); ax.set_ylim(-0.55, len(rows) - 0.45)
    ax.grid(axis="x", color="#E6E6E6", lw=0.5); ax.set_axisbelow(True)
    for i in range(1, len(rows)): ax.axhline(i - 0.5, color="#D9D9D9", lw=0.5)
axb.set_yticklabels([ROW_LAB[r] for r in rows]); axc.set_yticklabels([])
axb.set_xlim(0.6, 1.0); axb.set_xticks([0.6, 0.7, 0.8, 0.9, 1.0])
axb.set_xlabel("Gini over agents\n(higher = more concentrated)", labelpad=2)
axc.set_xlim(0, 100); axc.set_xticks([0, 25, 50, 75, 100]); axc.set_xlabel("Leaders' share, %", labelpad=2)
for v in ["with", "without"]:                           # (c) reference lines at leaders' execution share, each up to its own execution marker
    k = f"rq3_leaders_share_exec_{v}_pct"
    ln = axc.plot([N[k], N[k]], [-0.55, ypos["exec"] + voff[v]], color=C["exec"], lw=0.6, ls=REF_LS[v], zorder=1)[0]
    check(f"fig2c reference line {v} bottom", float(ln.get_xdata()[0]), E[k]); check(f"fig2c reference line {v} top", float(ln.get_xdata()[1]), E[k])
fig.text(0.003, 0.975, "(a)", fontsize=8, va="top"); fig.text(0.405, 0.975, "(b)", fontsize=8, va="top"); fig.text(0.74, 0.975, "(c)", fontsize=8, va="top")
la = [Line2D([0], [0], marker="o", color=C[d], ls="none", ms=4.5, label=DIM_LAB[d]) for d in ["tasks", "agents", "squads"]] + \
     [Line2D([0], [0], marker="o", color="#333333", ls="none", ms=4.5, label="Observed (95% CI)"),
      Line2D([0], [0], marker="o", mfc="white", mec="#333333", ls="none", ms=4.5, label="Size-matched null")]
fig.legend(handles=la, loc="lower center", bbox_to_anchor=(0.20, 0.0), ncol=2, fontsize=8, frameon=False, handletextpad=0.3, columnspacing=0.9, labelspacing=0.3, borderpad=0.2)
lb = [Line2D([0], [0], marker="o", color="#333333", ls="none", ms=4.5, label="All runs and acts"),
      Line2D([0], [0], marker="^", color="#333333", ls="none", ms=4.5, label="Without leader-role runs"),
      Line2D([0], [0], color=C["exec"], lw=0.6, ls=REF_LS["with"], label="Leaders' execution share, all runs"),
      Line2D([0], [0], color=C["exec"], lw=0.6, ls=REF_LS["without"], label="Leaders' execution share, without leader-role runs")]
fig.legend(handles=lb, loc="lower center", bbox_to_anchor=(0.69, 0.0), ncol=2, fontsize=8, frameon=False, handletextpad=0.3, columnspacing=0.9, labelspacing=0.3, borderpad=0.2)
layout_check(fig, "fig2")
save(fig, "fig_spread_concentration")

# ================= Tables (IEEEtran single-column table environment, caption + label, no notes) =================
fi = lambda v: f"{int(v):,}"
f1 = lambda v: f"{v:.1f}"
f2 = lambda v: f"{(v if abs(v) >= 0.005 else 0.0):.2f}"          # no "-0.00"
ci1 = lambda lo, hi: f"{lo:.1f}--{hi:.1f}"
def tex_escape(s):
    s = s.replace("%", "\\%").replace("&", "\\&").replace(">=", "$\\geq$").replace("<=", "$\\leq$")
    return re.sub(r"(?<![\w\-$])-(?=\d)", "$-$", s)                 # typographic minus for negative values (CSV keeps "-")
def write_table(name, cap, header, rows, colspec):
    pd.DataFrame([dict(zip(header, r)) for r in rows]).to_csv(os.path.join(args.out, f"table_{name}.csv"), index=False, lineterminator="\n")
    L = ["% rebuilt by scripts/export_floats.py from data/; needs booktabs and array", "\\begin{table}[!t]", "\\centering", f"\\caption{{{cap}}}",
         f"\\label{{tab:{name}}}", "\\footnotesize", "\\setlength{\\tabcolsep}{3pt}",
         f"\\begin{{tabular*}}{{\\columnwidth}}{{@{{\\extracolsep{{\\fill}}}}{colspec}@{{}}}}", "\\toprule", " & ".join(header) + " \\\\", "\\midrule"]
    for r in rows: L.append(" & ".join(tex_escape(str(c)) for c in r) + " \\\\")
    L += ["\\bottomrule", "\\end{tabular*}", "\\end{table}"]
    with open(os.path.join(args.out, f"table_{name}.tex"), "w", encoding="utf-8", newline="\n") as f: f.write("\n".join(L) + "\n")
def tables(v):
    """the three data tables as printed, from a value dict (recomputed values or the paper's expected values)"""
    g = lambda k: v.get(k)
    ds = [("Observation window (local time)", f"{g('window_days')} days, {MONTH_LABEL}"),
          ("Human members", fi(g("pop_humans"))),
          ("Agents with a started run (leaders)", f"{fi(g('pop_agents_started'))} ({g('pop_agents_started_leaders')})"),
          ("Squads with a started run", fi(g("pop_squads_with_started_runs"))),
          ("Tasks created", fi(g("pop_tasks_window"))),
          ("Runs enqueued / started", f"{fi(g('pop_runs_window'))} / {fi(g('pop_runs_started'))}"),
          ("Started runs without a task / squad", f"{fi(g('pop_runs_started_no_task'))} / {fi(g('pop_runs_started_no_squad'))}"),
          ("Started runs in the leader role", fi(g("pop_leader_role_runs_started"))),
          ("Request chains (human-started)", f"{fi(g('pop_chains'))} ({fi(g('pop_chains_human'))})"),
          ("Human-started chains by started runs: 1 / 2--3", f"{fi(g('rq1_s1_chains_n'))} / {fi(g('rq1_s2_3_chains_n'))}"),
          ("\\quad 4--11 / >=12", f"{fi(g('rq1_s4_11_chains_n'))} / {fi(g('rq1_s12p_chains_n'))}"),
          ("Assignment acts by agents (to a squad)", f"{fi(g('rq2_asg_n'))} ({fi(g('rq2_asg_to_squad_k'))})"),
          ("Trigger acts by agents (to a squad)", f"{fi(g('rq2_trig_n'))} ({fi(g('rq2_trg_to_squad_k'))})"),
          ("Self-acts excluded", fi(g("tab_self_acts_excluded_n")))]
    cb = lambda stem: ci1(g(stem + "_cb_lo"), g(stem + "_cb_hi"))
    ld = [("Leader-role runs, n", fi(g("pop_leader_role_runs_started")), ""),
          ("\\quad No allocation act, %", f1(g("rq3_lrole_self_pct")), cb("rq3_lrole_self_pct")),
          ("\\quad Allocates within its squad, %", f1(g("rq3_lrole_within_pct")), cb("rq3_lrole_within_pct")),
          ("\\quad Allocates across squads, %", f1(g("rq3_lrole_across_pct")), cb("rq3_lrole_across_pct")),
          ("\\quad Within and across, %", f1(g("rq3_lrole_both_pct")), cb("rq3_lrole_both_pct")),
          ("Leaders' share, %: started runs", f1(g("rq3_leaders_share_exec_with_pct")), cb("rq3_leaders_share_exec_with")),
          ("\\quad assignment acts", f1(g("rq2_asg_with_leaders_pct")), cb("rq2_asg_with_leaders")),
          ("\\quad trigger acts", f1(g("rq2_trg_with_leaders_pct")), cb("rq2_trg_with_leaders")),
          ("Same, without leader-role runs:", "", ""),
          ("\\quad started runs", f1(g("rq3_leaders_share_exec_without_pct")), cb("rq3_leaders_share_exec_without")),
          ("\\quad assignment acts", f1(g("rq2_asg_without_leaders_pct")), cb("rq2_asg_without_leaders")),
          ("\\quad trigger acts", f1(g("rq2_trg_without_leaders_pct")), cb("rq2_trg_without_leaders")),
          ("Acts per started run: leaders / others", f"{f2(g('rq3_acts_per_run_leaders'))} / {f2(g('rq3_acts_per_run_others'))}", "")]
    h12 = lambda a, b: f"{a} / {b}"
    rb = [("Run-context subset", "Chains crossing squads, %", f1(g("rq1_cross_ge2_pct")), f1(g("rob_ctx_cross_ge2_pct"))),
          ("", "Leader acts across squads (acts to a squad), % (n)", f"{f1(g('rob_main_lrole_acts_across_pct'))} ({fi(g('rob_main_lrole_acts_across_n'))})",
           f"{f1(g('rob_ctx_lrole_acts_across_pct'))} ({fi(g('rob_ctx_lrole_acts_across_n'))})"),
          ("1st / 2nd half", "Gini difference, assignment", f2(g("rq2_diff_asg_with_gini")), h12(f2(g("rob_h1_diff_asg_with_gini")), f2(g("rob_h2_diff_asg_with_gini")))),
          ("", "Gini difference, trigger", f2(g("rq2_diff_trg_with_gini")), h12(f2(g("rob_h1_diff_trg_with_gini")), f2(g("rob_h2_diff_trg_with_gini")))),
          ("", "No allocation act, %", f1(g("rq3_lrole_self_pct")), h12(f1(g("rob_h1_lrole_self_pct")), f1(g("rob_h2_lrole_self_pct")))),
          ("", "Chains crossing squads, %", f1(g("rq1_cross_ge2_pct")), h12(f1(g("rob_h1_cross_ge2_pct")), f1(g("rob_h2_cross_ge2_pct")))),
          ("", "Agent spread ratio, >=12 runs", f2(g("rq1_s12p_agents_eff_ratio")), h12(f2(g("rob_h1_s12p_agents_eff_ratio")), f2(g("rob_h2_s12p_agents_eff_ratio")))),
          ("Cut points", "Agent spread ratio, top stratum (cut points " + ", ".join(
              [f"{lo}" if lo == hi else f"{lo}--{hi}" for lo, hi in zip(g("strata_alt_lower_bounds")[:-1], g("strata_alt_upper_bounds"))]
              + [f">={g('strata_alt_lower_bounds')[-1]}"]) + ")", f2(g("rq1_s12p_agents_eff_ratio")), f2(g("rob_cut_a20p_agents_eff_ratio"))),
          ("Rerun merge", "Chains crossing squads, %", f1(g("rq1_cross_ge2_pct")), f1(g("rob_rerun_cross_ge2_pct"))),
          ("With self-acts", "Gini difference, assignment", f2(g("rq2_diff_asg_with_gini")), f2(g("rq2_diff_asg_with_selfincl_gini"))),
          ("", "Gini difference, trigger", f2(g("rq2_diff_trg_with_gini")), f2(g("rq2_diff_trg_with_selfincl_gini")))]
    # within-block nulls (2--3 / >=12 runs), dependency-aware 95% intervals (Main = chain bootstrap; Variant = the interval of record:
    # chain x agent bootstrap if the largest linked-chain cluster holds > 20% of the started runs, else the linked-chain cluster
    # bootstrap) and the leave-one-squad-out range
    dom = bool(g("r8_dep_dominated")); dep = "r8_dep_2w" if dom else "r8_dep_comp"
    sa = lambda pre, d: h12(f2(g(f"{pre}_s2_3_{d}_eff_ratio")), f2(g(f"{pre}_s12p_{d}_eff_ratio")))
    ci2 = lambda lo, hi: f"{f2(lo)}--{f2(hi)}"
    lim = lambda stem, f_: f_(g(stem + "_lo"), g(stem + "_hi"))
    rb += [("Squad null", "Agent spread ratio, 2--3 / >=12", sa("rq1", "agents"), sa("r8_nsq", "agents")),
           ("", "Task spread ratio, 2--3 / >=12", sa("rq1", "tasks"), sa("r8_nsq", "tasks")),
           ("Function null", "Agent spread ratio, 2--3 / >=12", sa("rq1", "agents"), sa("r8_nfam", "agents")),
           ("", "Squad spread ratio, 2--3 / >=12", sa("rq1", "squads"), sa("r8_nfam", "squads")),
           ("Chain $\\times$ agent" if dom else "Linked chains", "95% CI, Gini diff., assignment",
            ci2(g("rq2_diff_asg_with_gini_cb_lo"), g("rq2_diff_asg_with_gini_cb_hi")), lim(f"{dep}_gini_asg_with", ci2)),
           ("", "95% CI, Gini diff., all acts", ci2(g("rq2_diff_comb_with_gini_cb_lo"), g("rq2_diff_comb_with_gini_cb_hi")), lim(f"{dep}_gini_comb_with", ci2)),
           ("", "95% CI, leaders' surplus without leader-role runs, pp",
            ci1(g("rq3_leaders_share_diff_without_cb_lo"), g("rq3_leaders_share_diff_without_cb_hi")), lim(f"{dep}_surplus_without", ci1)),
           ("", "95% CI, chain crossing, %", ci1(g("rq1_cross_ge2_ci_lo"), g("rq1_cross_ge2_ci_hi")), lim(f"{dep}_cross_ge2", ci1)),
           ("One squad out", "Gini diff., assignment (range)", f2(g("rq2_diff_asg_with_gini")),
            ci2(g("v9_loso_diff_asg_with_gini_min"), g("v9_loso_diff_asg_with_gini_max"))),
           ("", "Leaders' surplus without leader-role runs, pp (range)", f1(g("rq3_leaders_share_diff_without")),
            ci1(g("v9_loso_leaders_share_diff_without_min"), g("v9_loso_leaders_share_diff_without_max")))]
    return ds, ld, rb
got_t, exp_t = tables(N), tables(E)
SPEC = [("dataset", "Dataset and populations", ["Item", "Value"], "lr"),
        ("leaders", "Leader-role runs by outcome and leaders' shares", ["Measure", "Value", "95\\% CI"], "lrr"),
        ("robustness", "Robustness checks", ["Check", "Quantity", "Main", "Variant"],
         ">{\\raggedright\\arraybackslash}p{0.19\\columnwidth}>{\\raggedright\\arraybackslash}p{0.41\\columnwidth}rr")]
for (name, cap, header, colspec), got_rows, exp_rows in zip(SPEC, got_t, exp_t):
    for gr, er in zip(got_rows, exp_rows):
        for h, gc, ec in zip(header, gr, er):
            check(f"table_{name} '{er[0] or er[1]}' {h}", gc, ec)
    write_table(name, cap, header, got_rows, colspec)
print(f"SUMMARY {COUNT['PASS']} PASS, {COUNT['FAIL']} FAIL; files in {os.path.relpath(args.out, ROOT)}")
sys.exit(1 if COUNT["FAIL"] else 0)
