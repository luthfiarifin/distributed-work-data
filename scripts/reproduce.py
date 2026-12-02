"""reproduce.py - recompute the paper's printed numbers from the released tables and compare them with expected_numbers.json.

Usage (from the repository root):  python scripts/reproduce.py [--data data] [--expected expected_numbers.json] [--dump FILE]
Reads only data/*.csv and data/ocel/*.csv. Prints one line per expected key: PASS|FAIL <key> <expected> <got>, then a summary
line; exit status 0 only if every key passes. --dump writes every computed key (not only the printed ones) to FILE as JSON.
`import reproduce` (as scripts/export_floats.py does) computes the same values with the default paths and skips the comparison.

Conventions shared with the paper:
- Times are hours from the start of the 20-day study window [0, 480); the window halves are [0, 240) and [240, 480).
- A request chain holds the runs that trace back to one root run through parent_run (the triggering run, else the run it
  retries); a rerun roots its own chain. RQ1 reads the object-centric subset (data/ocel/), RQ2 and RQ3 the relational tables,
  and the RQ1 per-chain measures are cross-checked between the two.
- Codes sort in creation order (runs: enqueue order). Every seeded procedure follows code order: the cluster bootstrap over
  request chains (2,000 resamples, seed 7), the size-matched permutation null (500 permutations, seed 11, one random stream
  shared in a fixed sequence by the main null and the robustness nulls), the squad- and function-family-conditioned nulls
  (500 permutations within blocks, seeds 12 and 13), the bootstrap over linked-chain clusters (seed 17) and the agent draws of
  the two-way chain x agent bootstrap (seed 18; its chain draws are the shared chain resamples of seed 7).
- The pm4py comparator (cmp_pm4py_*) runs pm4py's handover-of-work miner on data/ocel/ flattened by task; within a task, events
  are ordered by time, then by event code (codes follow the export order of the event log, which orders events with equal times).
- Stored values: floats rounded to 4 decimals, p-values to 4 significant digits; every key must equal the expected value exactly.
"""
import argparse, json, math, os, sys
os.environ.setdefault("OMP_NUM_THREADS", "1")
import warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
from scipy import stats

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("--data", default=os.path.join(ROOT, "data"))
ap.add_argument("--expected", default=os.path.join(ROOT, "expected_numbers.json"))
ap.add_argument("--dump", default=None, help="write every computed key to this JSON file")
args = ap.parse_args() if __name__ == "__main__" else ap.parse_args([])

WINDOW_H, HALF_H = 480.0, 240.0
B_BOOT, SEED_BOOT = 2000, 7          # cluster bootstrap over request chains
K_NULL, SEED_NULL = 500, 11          # RQ1 permutation null
STRATA = [(1, 1, "1"), (2, 3, "2-3"), (4, 11, "4-11"), (12, 10**9, ">=12")]
STRATA_ALT = [(1, 1, "1"), (2, 4, "2-4"), (5, 19, "5-19"), (20, 10**9, ">=20")]
SK_OF = {"1": "s1", "2-3": "s2_3", "4-11": "s4_11", ">=12": "s12p"}

# ---------------- stored values ----------------
N = {}
def put(k, v, u=""):
    """floats rounded to 4 decimals; p-values keep 4 significant digits"""
    assert k not in N, f"duplicate key {k}"
    if isinstance(v, np.integer): v = int(v)
    if isinstance(v, np.floating): v = float(v)
    if isinstance(v, np.bool_): v = bool(v)
    if isinstance(v, float) and u == "p" and np.isfinite(v): N[k] = float(f"{v:.4g}")
    else: N[k] = round(v, 4) if isinstance(v, float) else v
def wilson(k, n, a=0.05):
    if n == 0: return (np.nan, np.nan, np.nan)
    z = stats.norm.ppf(1 - a / 2); p = k / n
    d = 1 + z**2 / n; c = (p + z**2 / (2 * n)) / d; h = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / d
    return (p, max(0, c - h), min(1, c + h))
def put_p(k, kk, n):
    """share with Wilson 95% CI (chain-level proportions): _n, _k, _pct, _ci_lo, _ci_hi"""
    p, l, u = wilson(kk, n)
    put(k + "_n", int(n)); put(k + "_k", int(kk)); put(k + "_pct", 100 * p); put(k + "_ci_lo", 100 * l); put(k + "_ci_hi", 100 * u)
def put_kn(k, kk, n):
    """share without a Wilson interval"""
    put(k + "_k", int(kk)); put(k + "_n", int(n)); put(k + "_pct", 100 * kk / n if n else float("nan"))

# ---------------- data ----------------
def rd(n):
    return pd.read_csv(os.path.join(args.data, n + ".csv"), keep_default_na=False, na_values=[""], low_memory=False)
ag, sq, sm, ta, ru, asg, hov, hp = [rd(n) for n in ["agents", "squads", "squad_members", "tasks", "runs", "assignments", "handovers", "human_pool"]]
OBJ, O2O, EV, E2O = [rd(f"ocel/{n}") for n in ["objects", "o2o", "events", "e2o"]]
for df_, c_ in [(ag, "agent_code"), (sq, "squad_code"), (ta, "task_code"), (ru, "run_code")]:
    assert df_[c_].is_unique and (df_[c_].values == np.sort(df_[c_].values)).all(), c_
assert ((ru.created_h >= 0) & (ru.created_h < WINDOW_H)).all() and ((ta.created_h >= 0) & (ta.created_h < WINDOW_H)).all()
# request chains: follow parent_run (the triggering run, else the run it retries) to the root
_up = dict(zip(ru.run_code, ru.parent_run))
def _root(x):
    seen = {x}
    while isinstance(_up.get(x), str) and _up[x] not in seen: x = _up[x]; seen.add(x)
    return x
ru["root_run"] = ru.run_code.map(_root)
ru["triggering_run"] = ru.parent_run.where(ru.parent_link == "triggering_run")
RUN = ru.set_index("run_code")
rw, tw, aw, hw = ru, ta, asg, hov                                       # every released row lies in the window
st = rw[rw.started_h.notna()].copy()                                    # execution: started runs
ISLDR = dict(zip(ag.agent_code, ag.is_squad_leader)); PSQ = dict(zip(ag.agent_code, ag.primary_squad))
SQLEAD = dict(zip(sq.squad_code, sq.leader_agent)); FAM = dict(zip(sq.squad_code, sq.function_family))
fam = lambda s: FAM[s]

# =====================================================================================================================
# 0. POPULATIONS AND EXCLUSIONS
# =====================================================================================================================
put("window_days", int(WINDOW_H // 24))
put("pop_runs_window", len(rw))
put("pop_runs_started", len(st))
put("pop_runs_started_after_end", int((st.started_h >= WINDOW_H).sum()))
put("pop_runs_not_started", len(rw) - len(st))
put("pop_runs_started_no_task", int(st.task_code.isna().sum()))
put("pop_runs_started_on_task", int(st.task_code.notna().sum()))
put("pop_runs_started_no_squad", int((st.squad_source == "none").sum()))
put("pop_runs_started_run_context", int((st.squad_source == "run_context").sum()))
put("pop_runs_started_fallback", int((st.squad_source == "primary_squad_fallback").sum()))
assert ((st.squad_source == "run_context") == st.leader_role).all(), "run context exists exactly on leader-role runs"
CH = pd.DataFrame({"root": sorted(rw.root_run.unique())})
half = lambda t: np.where(t < HALF_H, "h1", "h2")                       # first and second ten days of the window
CH["kind"] = CH.root.map(RUN.trigger_actor_kind); CH["t0"] = CH.root.map(RUN.created_h); CH["half"] = half(CH.t0)
CIDX = {r: i for i, r in enumerate(CH.root)}; NC = len(CH)
put("pop_chains", NC)
for k_ in ["human", "system", "agent"]:
    put(f"pop_chains_{k_}", int((CH.kind == k_).sum()))
_nst = st.groupby("root_run").size()
CH["n"] = CH.root.map(_nst).fillna(0).astype(int)
put("pop_chains_no_started", int((CH.n == 0).sum()))
put("pop_chains_human_no_started", int(((CH.n == 0) & (CH.kind == "human")).sum()))
put("pop_chains_rerun_root", int(CH.root.map(RUN.rerun_of).notna().sum()))
AGSET = sorted(st.agent_code.unique()); AIDX = {a: i for i, a in enumerate(AGSET)}; NA = len(AGSET)
LMASK = np.array([bool(ISLDR[a]) for a in AGSET])
put("pop_agents_started", NA)
put("pop_agents_started_leaders", int(LMASK.sum()))
put("pop_leaders_configured", int(ag.is_squad_leader.sum()))
put("pop_agents_configured", len(ag))
assert len(hp) == 1 and hp.actor_code.iloc[0] == "HUMAN"
put("pop_humans", int(hp.members.iloc[0]))                              # the pooled actor's head count (one aggregate)
put("pop_squads_active", int((~sq.archived).sum()))
put("pop_squads_with_started_runs", int(st[st.squad_source != "none"].squad_code.nunique()))
put("pop_tasks_window", len(tw))
put("pop_leader_role_runs_started", int(st.leader_role.sum()))
put("pop_leader_role_runs_window", int(rw.leader_role.sum()))
_lr = st[st.leader_role]
assert _lr.agent_code.map(ISLDR).all() and (_lr.agent_code.values == _lr.squad_code.map(SQLEAD).values).all()
assert (_lr.squad_code.values == _lr.agent_code.map(PSQ).values).all(), "leader-role context squad = leader's primary squad"
put("pop_human_triggered_runs_started", int((st.trigger_actor_kind == "human").sum()))
put("pop_human_assignment_acts", int(((aw.from_kind == "human") & aw.kind.isin(["create_assign", "reassign"])).sum()))
put("pop_system_triggered_runs_started", int((st.trigger_actor_kind == "system").sum()))

# shared cluster-bootstrap weights: B resamples of the request chains (all chains), seed 7
_rng = np.random.default_rng(SEED_BOOT)
WB = np.empty((B_BOOT, NC), dtype=np.float64)
for b_ in range(B_BOOT):
    WB[b_] = np.bincount(_rng.integers(0, NC, NC), minlength=NC)
def cb_ratio(num, den):
    v = (WB @ num) / (WB @ den)
    return float(np.nanpercentile(v, 2.5)), float(np.nanpercentile(v, 97.5)), v
def per_chain(chains, w=None):
    return np.bincount([CIDX[c] for c in chains], weights=w, minlength=NC).astype(float)
def put_cb(k, chains_num, chains_den, scale=100):
    lo, hi, _ = cb_ratio(per_chain(chains_num), per_chain(chains_den))
    put(k + "_cb_lo", scale * lo); put(k + "_cb_hi", scale * hi)
def p_boot(v):
    v = v[np.isfinite(v)]
    return float(min(1.0, max(1.0 / B_BOOT, 2 * min((v <= 0).mean(), (v >= 0).mean()))))
def holm(ps):
    ps = np.asarray(ps, float); o = np.argsort(ps, kind="stable"); m = len(ps); adj = np.empty(m); run = 0.0
    for i, j in enumerate(o):
        run = max(run, min(1.0, (m - i) * ps[j])); adj[j] = run
    return adj

# =====================================================================================================================
# 1. RQ1 SPREAD, from the object-centric subset (data/ocel/); cross-checked against the relational tables
# =====================================================================================================================
def o2o_map(q):
    x = O2O[O2O.qualifier == q]; assert x.source_id.is_unique, q
    return dict(zip(x.source_id, x.target_id))
RUN_REQ = o2o_map("belongs to request"); RUN_TASK = o2o_map("executes"); TASK_CRUN = o2o_map("created by run"); AG_SQ = o2o_map("member of")
REQ_KIND = OBJ[OBJ.object_type == "request"].set_index("object_id").root_trigger_kind.to_dict()
_ev_ok = set(EV[EV.activity == "run started"].event_id)
_rs = E2O[E2O.event_id.isin(_ev_ok)]
_of = _rs[_rs.qualifier == "of"].set_index("event_id")["object_id"]; _by = _rs[_rs.qualifier == "by"].set_index("event_id")["object_id"]
assert _of.index.is_unique and _by.index.is_unique and set(_of.index) == set(_by.index)
OST = pd.DataFrame({"run": _of, "agent": _by.reindex(_of.index)}).sort_values("run").reset_index(drop=True)
OST["req"] = OST.run.map(RUN_REQ); OST["task"] = OST.run.map(RUN_TASK); OST["squad"] = OST.agent.map(AG_SQ)
OST["chain"] = "R" + OST.req.str[1:]                                    # Q##### -> root run R#####
assert OST.run.is_unique and OST.req.notna().all()
OCR = pd.DataFrame({"task": list(TASK_CRUN), "crun": list(TASK_CRUN.values())}); OCR["chain"] = "R" + OCR.crun.map(RUN_REQ).str[1:]
put("ocel_runs_started", len(OST))
put("ocel_requests", int((OBJ.object_type == "request").sum()))
# relational counterparts (same rules)
DST = pd.DataFrame({"run": st.run_code.values, "agent": st.agent_code.values, "task": st.task_code.values, "chain": st.root_run.values,
                    "squad": st.squad_code.where(st.squad_source != "none").values})
DCR = tw[tw.creating_run.notna()][["task_code", "creating_run"]].rename(columns={"task_code": "task", "creating_run": "crun"})
DCR["chain"] = DCR.crun.map(RUN.root_run)

def chain_metrics(S, CR):
    """per request chain with >= 1 started run: n, distinct worked tasks / agents / squads, created tasks, piling, effective numbers"""
    g = S.groupby("chain")
    M = pd.DataFrame({"n": g.size(), "n_agents": g.agent.nunique(), "n_tasks": g.task.nunique(), "n_squads": g.squad.nunique(),
                      "n_task_runs": g.task.count(), "n_squad_runs": g.squad.count()})
    M["n_created"] = M.index.map(CR.groupby("chain").size()).fillna(0).astype(int)
    for dim, col in [("tasks", "task"), ("agents", "agent"), ("squads", "squad")]:
        c = S.dropna(subset=[col]).groupby(["chain", col]).size()
        tot = c.groupby(level=0).sum(); hh = (c ** 2).groupby(level=0).sum() / tot ** 2
        M[f"eff_{dim}"] = 1 / hh.reindex(M.index)
        if dim == "tasks":
            M["piling"] = (c.groupby(level=0).max() / tot).reindex(M.index)
    return M.sort_index()
MO = chain_metrics(OST.dropna(subset=["chain"]), OCR); MD = chain_metrics(DST, DCR)
MO["kind"] = MO.index.map(lambda c: REQ_KIND["Q" + c[1:]]); MD["kind"] = MD.index.map(CH.set_index("root").kind)
def stratum(n, S_=STRATA):
    for lo, hi, lab in S_:
        if lo <= n <= hi: return lab
MO["stratum"] = MO.n.map(stratum); MD["stratum"] = MD.n.map(stratum)
H = MO[MO.kind == "human"].copy()                                     # human-started chains with >= 1 started run
put("rq1_chains_n", len(H))
put("rq1_runs_n", int(H.n.sum()))
put("rq1_runs_per_chain_median", float(H.n.median()))
put("rq1_runs_per_chain_p90", float(H.n.quantile(0.9)))
put("rq1_runs_per_chain_max", int(H.n.max()))
_top = H.n.sort_values(ascending=False).head(max(1, len(H) // 10))
put("rq1_top10pct_chains_runs_pct", 100 * _top.sum() / H.n.sum())
# size-matched permutation null
HS = OST[OST.chain.isin(H.index)].sort_values("run").reset_index(drop=True)
hci = HS.chain.map({c: i for i, c in enumerate(H.index)}).values; NH = len(H)
def dim_arrays(col):
    m = HS[col].notna().values; codes = pd.factorize(HS[col][m], sort=True)[0]
    return hci[m], codes
def eff_distinct(ci, lab):
    L = lab.max() + 1; key = ci.astype(np.int64) * L + lab
    u, cnt = np.unique(key, return_counts=True); ch = u // L
    distinct = np.bincount(ch, minlength=NH).astype(float)
    tot = np.bincount(ch, weights=cnt, minlength=NH); ss = np.bincount(ch, weights=cnt.astype(float) ** 2, minlength=NH)
    with np.errstate(divide="ignore", invalid="ignore"):
        eff = tot ** 2 / ss
    return distinct, eff
SMASK = {lab: (H.stratum == lab).values for _, _, lab in STRATA}
rngn = np.random.default_rng(SEED_NULL)
NULL = {}
for dim, col in [("tasks", "task"), ("agents", "agent"), ("squads", "squad")]:
    ci, lab = dim_arrays(col)
    d0, e0 = eff_distinct(ci, lab)
    assert np.allclose(d0[H[f"n_{dim}"].values > 0], H[f"n_{dim}"].values[H[f"n_{dim}"].values > 0])
    nd = np.empty((K_NULL, len(STRATA))); ne = np.empty((K_NULL, len(STRATA)))
    has_ = np.bincount(ci, minlength=NH) > 0
    MASKS_J = [SMASK[sl] & has_ for _, _, sl in STRATA]
    for k_ in range(K_NULL):
        d_, e_ = eff_distinct(ci, rngn.permutation(lab))
        for j, mj in enumerate(MASKS_J):
            nd[k_, j] = d_[mj].mean(); ne[k_, j] = np.nanmean(e_[mj])
    NULL[dim] = (nd, ne, ci)
put("rq1_null_permutations", K_NULL); put("rq1_null_seed", SEED_NULL); put("rq1_boot_resamples", B_BOOT); put("rq1_boot_seed", SEED_BOOT)
WH = WB[:, [CIDX[c] for c in H.index]]
strata_rows, rq1_tests = [], []
for j, (lo_, hi_, sl) in enumerate(STRATA):
    sk = SK_OF[sl]
    m = SMASK[sl]; Hs = H[m]
    put(f"rq1_{sk}_chains_n", int(m.sum())); put(f"rq1_{sk}_runs_n", int(Hs.n.sum()))
    put(f"rq1_{sk}_chains_pct", 100 * m.sum() / len(H)); put(f"rq1_{sk}_runs_pct", 100 * Hs.n.sum() / H.n.sum())
    row = {"stratum": sl, "chains": int(m.sum()), "runs": int(Hs.n.sum())}
    put(f"rq1_{sk}_created_mean", float(Hs.n_created.mean())); row["created"] = N[f"rq1_{sk}_created_mean"]
    pil = Hs.piling.where(Hs.n_task_runs >= 2)
    put(f"rq1_{sk}_piling_chains_n", int(pil.notna().sum()))
    put(f"rq1_{sk}_piling_eligible_mean", float(pil.mean()) if pil.notna().any() else float("nan"))
    put_kn(f"rq1_{sk}_created_ge2", int((Hs.n_created >= 2).sum()), int(m.sum()))
    for dim in ["tasks", "agents", "squads"]:
        nd, ne, ci = NULL[dim]
        has = np.bincount(ci, minlength=NH) > 0
        mm = m & has
        od = H[f"n_{dim}"].values[mm].astype(float); oe = H[f"eff_{dim}"].values[mm].astype(float)
        put(f"rq1_{sk}_{dim}_chains_n", int(mm.sum()))
        put(f"rq1_{sk}_{dim}_distinct_mean", float(od.mean())); put(f"rq1_{sk}_{dim}_eff_mean", float(oe.mean()))
        put(f"rq1_{sk}_{dim}_distinct_null", float(nd[:, j].mean())); put(f"rq1_{sk}_{dim}_eff_null", float(ne[:, j].mean()))
        put(f"rq1_{sk}_{dim}_distinct_ratio", N[f"rq1_{sk}_{dim}_distinct_mean"] / N[f"rq1_{sk}_{dim}_distinct_null"] if N[f"rq1_{sk}_{dim}_distinct_null"] else float("nan"))
        put(f"rq1_{sk}_{dim}_eff_ratio", N[f"rq1_{sk}_{dim}_eff_mean"] / N[f"rq1_{sk}_{dim}_eff_null"])
        w_ = WH[:, mm]
        for meas, ov in [("distinct", od), ("eff", oe)]:
            bv = (w_ @ ov) / w_.sum(1)
            put(f"rq1_{sk}_{dim}_{meas}_mean_cb_lo", float(np.percentile(bv, 2.5))); put(f"rq1_{sk}_{dim}_{meas}_mean_cb_hi", float(np.percentile(bv, 97.5)))
        if sl != "1":
            pv = (1 + (ne[:, j] <= oe.mean()).sum()) / (K_NULL + 1)
            put(f"rq1_{sk}_{dim}_eff_p", float(pv), "p"); rq1_tests.append(f"rq1_{sk}_{dim}_eff_p")
        row.update({f"{dim}_distinct": N[f"rq1_{sk}_{dim}_distinct_mean"], f"{dim}_distinct_null": N[f"rq1_{sk}_{dim}_distinct_null"],
                    f"{dim}_eff": N[f"rq1_{sk}_{dim}_eff_mean"], f"{dim}_eff_lo": N[f"rq1_{sk}_{dim}_eff_mean_cb_lo"],
                    f"{dim}_eff_hi": N[f"rq1_{sk}_{dim}_eff_mean_cb_hi"], f"{dim}_eff_null": N[f"rq1_{sk}_{dim}_eff_null"],
                    f"{dim}_eff_ratio": N[f"rq1_{sk}_{dim}_eff_ratio"], f"{dim}_distinct_ratio": N[f"rq1_{sk}_{dim}_distinct_ratio"]})
    strata_rows.append(row)
_adj = holm([N[k] for k in rq1_tests])
for k, a in zip(rq1_tests, _adj): put(k + "_holm", float(a), "p")
put("rq1_holm_family_size", len(rq1_tests)); put("rq1_holm_n_reject_05", int((_adj < 0.05).sum()))
# chain crossing, main squad basis; chains with >= 2 started runs with a known squad
H["n_sq_runs"] = H.n_squad_runs
elig = H[H.n_sq_runs >= 2]
put_p("rq1_cross_ge2", int((elig.n_squads >= 2).sum()), len(elig))
any_ = H[H.n_sq_runs >= 1]
put_p("rq1_cross_any", int((any_.n_squads >= 2).sum()), len(any_))
for _, _, sl in STRATA[1:]:
    e_ = elig[elig.stratum == sl]
    put_p(f"rq1_cross_{SK_OF[sl]}", int((e_.n_squads >= 2).sum()), len(e_))
put_p("rq1_worked_ge2_s12p", int((H[H.stratum == ">=12"].n_tasks >= 2).sum()), int((H.stratum == ">=12").sum()))
put_p("rq1_agents_ge2_ge2runs", int((H[H.n >= 2].n_agents >= 2).sum()), int((H.n >= 2).sum()))
_tc = OST.dropna(subset=["task"]).groupby("task").chain.nunique()
put_p("rq1_tasks_multichain", int((_tc >= 2).sum()), len(_tc))
put_kn("ctx_chains_human_started", int(sum(v == "human" for v in REQ_KIND.values())), len(REQ_KIND))
# object-centric vs relational cross-check (every RQ1 per-chain measure, chain by chain)
XC = []
for col in ["n", "n_agents", "n_tasks", "n_squads", "n_created", "eff_tasks", "eff_agents", "eff_squads", "piling", "kind"]:
    a_, b_ = MO[col], MD[col].reindex(MO.index)
    eq = np.isclose(a_.astype(float), b_.astype(float), equal_nan=True) if (a_.dtype.kind in "fc" or b_.dtype.kind in "fc") else (a_.values == b_.values)
    XC.append({"measure": col, "chains": len(MO), "equal": int(eq.sum()), "different": int((~eq).sum())})
put("xc_chains_ocel", len(MO)); put("xc_chains_derived", len(MD))
put("xc_measures_checked", len(XC)); put("xc_measures_all_equal", int(sum(r["different"] == 0 for r in XC)))

# =====================================================================================================================
# 2. RQ2 ALLOCATION VERSUS EXECUTION
# =====================================================================================================================
A = aw[aw.kind.isin(["create_assign", "reassign"]) & (aw.from_kind == "agent")].copy().reset_index(drop=True)
put("rq2_asg_all_n", len(A)); put("rq2_asg_to_human_n", int((A.to_kind == "human").sum()))
A = A[A.to_kind.isin(["agent", "squad"])].reset_index(drop=True)
A["issuer_run"] = None
_ca = A.kind == "create_assign"
A.loc[_ca, "issuer_run"] = A.loc[_ca, "task_code"].map(ta.set_index("task_code").creating_run).values
assert A.loc[_ca, "issuer_run"].notna().all() and (A.loc[_ca, "issuer_run"].map(RUN.agent_code).values == A.loc[_ca, "from_code"].values).all()
# a reassignment records its issuer, not the issuing run: the issuer's run in progress on the same task, else its latest-started run in progress
_ra = A[~_ca]
_cand = _ra.reset_index().merge(ru[["run_code", "agent_code", "task_code", "started_h", "completed_h"]], left_on="from_code", right_on="agent_code", suffixes=("", "_r"))
_cand = _cand[(_cand.started_h <= _cand.ts_h) & ((_cand.completed_h >= _cand.ts_h) | _cand.completed_h.isna())]
_cand["same_task"] = _cand.task_code_r == _cand.task_code
_cand = _cand.sort_values(["index", "same_task", "started_h", "run_code"], ascending=[True, False, False, True]).drop_duplicates("index")
assert len(_cand) == len(_ra), "every agent reassignment has a running run of its actor"
A.loc[_cand["index"].values, "issuer_run"] = _cand.run_code.values
put("rq2_reassign_issuer_same_task_n", int(_cand.same_task.sum())); put("rq2_reassign_issuer_other_n", int((~_cand.same_task).sum()))
A["chain"] = A.issuer_run.map(RUN.root_run); A["issuer"] = A.from_code; A["issuer_leader_role"] = A.issuer_run.map(RUN.leader_role).astype(bool)
A["issuer_squad"] = A.issuer_run.map(RUN.squad_code).where(A.issuer_run.map(RUN.squad_source) != "none")
A["ttype"] = A.to_kind; A["target_squad"] = np.where(A.to_kind == "squad", A.to_code, A.to_code.map(PSQ))
A.loc[A.target_squad.isna(), "target_squad"] = None
A["self"] = (A.to_kind == "agent") & (A.from_code == A.to_code); A["t"] = A.ts_h; A["atype"] = "asg"
# trigger acts
T = st[(st.trigger_actor_kind == "agent")].copy()
put("rq2_trig_runs_agent_started_n", len(T)); put("rq2_trig_runs_agent_window_n", int((rw.trigger_actor_kind == "agent").sum()))
T["issuer_run"] = T.triggering_run; T["issuer"] = T.trigger_actor
assert (T.issuer_run.dropna().map(RUN.agent_code).values == T[T.issuer_run.notna()].issuer.values).all()
put("rq2_trig_without_issuer_run_n", int(T.issuer_run.isna().sum()))
T["chain"] = T.root_run; T["issuer_leader_role"] = T.issuer_run.map(RUN.leader_role).fillna(False).astype(bool)
T["issuer_squad"] = T.issuer_run.map(RUN.squad_code).where(T.issuer_run.map(RUN.squad_source) != "none")
T["ttype"] = np.where(T.leader_role, "squad", "agent"); T["target_squad"] = T.squad_code.where(T.squad_source != "none")
T["self"] = T.trigger_actor == T.agent_code; T["t"] = T.created_h; T["atype"] = "trg"; T["to_code"] = T.agent_code
# overlap: an assignment act that triggers the run
_ia = T[(T.trigger_kind == "assignment") & ~T.self][["run_code", "task_code", "agent_code", "trigger_actor", "created_h", "leader_role", "squad_code"]]
_A2 = A[~A.self][["task_code", "to_kind", "to_code", "from_code", "ts_h"]].copy()
_A2["exec_agent"] = np.where(_A2.to_kind == "squad", _A2.to_code.map(SQLEAD), _A2.to_code)
_pm = _ia.merge(_A2, left_on=["task_code", "agent_code", "trigger_actor"], right_on=["task_code", "exec_agent", "from_code"])
_pm = _pm[_pm.ts_h <= _pm.created_h]
PAIRED = set(_pm.run_code)
T["paired"] = T.run_code.isin(PAIRED)
cols = ["atype", "issuer", "issuer_run", "issuer_leader_role", "issuer_squad", "chain", "ttype", "target_squad", "self", "t", "to_code"]
T["paired_flag"] = T.paired; A["paired_flag"] = False
ACT = pd.concat([A[cols + ["paired_flag"]], T[cols + ["paired_flag"]]], ignore_index=True)
ACT["half"] = half(ACT.t)
assert ACT.issuer.isin(AGSET).all(), "every allocator is in the agent set"
put("rq2_asg_n", int((~A.self).sum())); put("rq2_asg_self_n", int(A.self.sum()))
put("rq2_trig_n", int((~T.self).sum())); put("rq2_trig_self_n", int(T.self.sum()))
put("rq2_overlap_n", len(PAIRED)); put("rq2_trig_issue_assignment_n", len(_ia))
put_kn("rq2_overlap_of_trig", len(PAIRED), int((~T.self).sum()))
D = ACT[~ACT.self].copy()                                              # discretionary allocation acts
D["comb"] = ~((D.atype == "trg") & D.paired_flag)                       # combined: overlap counted once
put("rq2_comb_n", int(D.comb.sum()))
put_kn("rq2_comb_trg", int((D.comb & (D.atype == "trg")).sum()), int(D.comb.sum()))
for at_ in ["asg", "trg"]:
    x_ = D[D.atype == at_]
    put_kn(f"rq2_{at_}_to_squad", int((x_.ttype == "squad").sum()), len(x_))
    put_cb(f"rq2_{at_}_to_squad_pct", x_[x_.ttype == "squad"].chain, x_.chain)
    put(f"rq2_{at_}_to_agent_n", int((x_.ttype == "agent").sum())); put(f"rq2_{at_}_in_leader_role_n", int(x_.issuer_leader_role.sum()))
D["known"] = D.issuer_squad.notna() & D.target_squad.notna(); D["cross"] = D.known & (D.issuer_squad != D.target_squad)
for tt_ in ["agent", "squad"]:
    x_ = D[(D.ttype == tt_) & D.known & D.comb]
    put_kn(f"rq2_cross_to_{tt_}", int(x_.cross.sum()), len(x_)); put_cb(f"rq2_cross_to_{tt_}_pct", x_[x_.cross].chain, x_.chain)
x_ = D[D.known & D.comb]
put_kn("rq2_cross_all", int(x_.cross.sum()), len(x_)); put("rq2_comb_unknown_squad_n", int((D.comb & ~D.known).sum()))
# concentration: all runs and acts / without leader-role runs
def mat(df):
    M_ = np.zeros((NC, NA))
    np.add.at(M_, (df.chain.map(CIDX).values, df.issuer.map(AIDX).values if "issuer" in df else df.agent.map(AIDX).values), 1.0)
    return M_
EX_all = st.assign(agent=st.agent_code, chain=st.root_run); EX_nod = EX_all[~EX_all.leader_role]
MATS = {"exec_with": mat(EX_all[["chain", "agent"]]), "exec_without": mat(EX_nod[["chain", "agent"]])}
NOD = lambda df: df[~df.issuer_leader_role & (df.ttype == "agent")]
for at_, sel_ in [("asg", D.atype == "asg"), ("trg", D.atype == "trg"), ("comb", D.comb)]:
    MATS[f"{at_}_with"] = mat(D[sel_]); MATS[f"{at_}_without"] = mat(NOD(D[sel_]))
SELF_INCL = ACT.copy(); SELF_INCL["comb"] = ~((SELF_INCL.atype == "trg") & SELF_INCL.paired_flag)
MATS["comb_with_selfincl"] = mat(SELF_INCL[SELF_INCL.comb])
MATS["asg_with_selfincl"] = mat(SELF_INCL[SELF_INCL.atype == "asg"]); MATS["trg_with_selfincl"] = mat(SELF_INCL[SELF_INCL.atype == "trg"])
KTOP = int(round(0.1 * NA))
put("rq2_topk_k", KTOP)
def conc(X):
    """X: (..., NA) agent counts -> gini, top-k share (%), effective number; rows vectorised"""
    X = np.atleast_2d(X); s = X.sum(1, keepdims=True); Xs = np.sort(X, 1); n = X.shape[1]; i = np.arange(1, n + 1)
    g = (2 * (Xs * i).sum(1)) / (n * s[:, 0]) - (n + 1) / n
    top = 100 * Xs[:, -KTOP:].sum(1) / s[:, 0]; eff = s[:, 0] ** 2 / (X ** 2).sum(1)
    return {"gini": g, "top": top, "eff": eff}
CONC = {k_: (conc(M_.sum(0)), conc(WB @ M_)) for k_, M_ in MATS.items()}
rq2_tests, fig_b = [], []
for var in ["with", "without"]:
    put(f"rq2_exec_{var}_n", int(MATS[f"exec_{var}"].sum()))
    for side in ["exec", "asg", "trg", "comb"]:
        obs, bt = CONC[f"{side}_{var}"]
        if side != "exec": put(f"rq2_{side}_{var}_n", int(MATS[f"{side}_{var}"].sum()))
        for ms in ["gini", "top", "eff"]:
            put(f"rq2_{side}_{var}_{ms}", float(obs[ms][0]))
            put(f"rq2_{side}_{var}_{ms}_cb_lo", float(np.percentile(bt[ms], 2.5))); put(f"rq2_{side}_{var}_{ms}_cb_hi", float(np.percentile(bt[ms], 97.5)))
        fig_b.append({"variant": var, "side": side, "gini": N[f"rq2_{side}_{var}_gini"], "lo": N[f"rq2_{side}_{var}_gini_cb_lo"], "hi": N[f"rq2_{side}_{var}_gini_cb_hi"],
                      "top": N[f"rq2_{side}_{var}_top"], "eff": N[f"rq2_{side}_{var}_eff"]})
        if side == "exec": continue
        eo, eb = CONC[f"exec_{var}"]
        for ms in ["gini", "top", "eff"]:
            dv = bt[ms] - eb[ms]
            put(f"rq2_diff_{side}_{var}_{ms}", float(obs[ms][0] - eo[ms][0]))
            put(f"rq2_diff_{side}_{var}_{ms}_cb_lo", float(np.percentile(dv, 2.5))); put(f"rq2_diff_{side}_{var}_{ms}_cb_hi", float(np.percentile(dv, 97.5)))
            if ms == "gini":
                put(f"rq2_diff_{side}_{var}_gini_p", p_boot(dv), "p"); rq2_tests.append(f"rq2_diff_{side}_{var}_gini_p")
_adj = holm([N[k] for k in rq2_tests])
for k, a in zip(rq2_tests, _adj): put(k + "_holm", float(a), "p")
put("rq2_holm_family_size", len(rq2_tests)); put("rq2_holm_n_reject_05", int((_adj < 0.05).sum()))
for at_ in ["asg", "trg", "comb"]:
    put(f"rq2_{at_}_with_selfincl_gini", float(CONC[f"{at_}_with_selfincl"][0]["gini"][0]))
    put(f"rq2_diff_{at_}_with_selfincl_gini", float(CONC[f"{at_}_with_selfincl"][0]["gini"][0] - CONC["exec_with"][0]["gini"][0]))
    _dv = CONC[f"{at_}_with_selfincl"][1]["gini"] - CONC["exec_with"][1]["gini"]
    put(f"rq2_diff_{at_}_with_selfincl_gini_cb_lo", float(np.percentile(_dv, 2.5))); put(f"rq2_diff_{at_}_with_selfincl_gini_cb_hi", float(np.percentile(_dv, 97.5)))
put("rq2_agents_zero_comb_with", int((MATS["comb_with"].sum(0) == 0).sum())); put("rq2_agents_zero_comb_without", int((MATS["comb_without"].sum(0) == 0).sum()))
for at_ in ["asg", "trg"]:
    for var in ["with", "without"]:
        M_ = MATS[f"{at_}_{var}"]; tot_ = M_.sum(0)
        put(f"rq2_{at_}_{var}_issuers_n", int((tot_ > 0).sum()))
        put(f"rq2_{at_}_{var}_leaders_pct", 100 * tot_[LMASK].sum() / tot_.sum())
        lo_, hi_, _ = cb_ratio(M_[:, LMASK].sum(1), M_.sum(1))
        put(f"rq2_{at_}_{var}_leaders_cb_lo", 100 * lo_); put(f"rq2_{at_}_{var}_leaders_cb_hi", 100 * hi_)
        _tp = np.argsort(-tot_, kind="stable")[:KTOP]
        put(f"rq2_{at_}_{var}_topk_leaders_n", int(LMASK[_tp].sum()))

# =====================================================================================================================
# 3. RQ3 LEADERS
# =====================================================================================================================
rq3_tests = []
def lshare(var):
    Mx = MATS[f"comb_{var}"]; Me = MATS[f"exec_{var}"]
    ao = Mx[:, LMASK].sum() / Mx.sum(); eo = Me[:, LMASK].sum() / Me.sum()
    ab = (WB @ Mx[:, LMASK].sum(1)) / (WB @ Mx.sum(1)); eb = (WB @ Me[:, LMASK].sum(1)) / (WB @ Me.sum(1))
    return ao, eo, ab, eb
for var in ["with", "without"]:
    ao, eo, ab, eb = lshare(var)
    put(f"rq3_leaders_share_acts_{var}_pct", 100 * ao)
    put(f"rq3_leaders_share_acts_{var}_cb_lo", 100 * float(np.percentile(ab, 2.5))); put(f"rq3_leaders_share_acts_{var}_cb_hi", 100 * float(np.percentile(ab, 97.5)))
    put(f"rq3_leaders_share_exec_{var}_pct", 100 * eo)
    put(f"rq3_leaders_share_exec_{var}_cb_lo", 100 * float(np.percentile(eb, 2.5))); put(f"rq3_leaders_share_exec_{var}_cb_hi", 100 * float(np.percentile(eb, 97.5)))
    dv = 100 * (ab - eb)
    put(f"rq3_leaders_share_diff_{var}", 100 * (ao - eo))
    put(f"rq3_leaders_share_diff_{var}_cb_lo", float(np.percentile(dv, 2.5))); put(f"rq3_leaders_share_diff_{var}_cb_hi", float(np.percentile(dv, 97.5)))
    put(f"rq3_leaders_share_diff_{var}_p", p_boot(dv), "p"); rq3_tests.append(f"rq3_leaders_share_diff_{var}_p")
Mx, Me = MATS["comb_with"], MATS["exec_with"]
rl = Mx[:, LMASK].sum() / Me[:, LMASK].sum(); ro = Mx[:, ~LMASK].sum() / Me[:, ~LMASK].sum()
rlb = (WB @ Mx[:, LMASK].sum(1)) / (WB @ Me[:, LMASK].sum(1)); rob = (WB @ Mx[:, ~LMASK].sum(1)) / (WB @ Me[:, ~LMASK].sum(1))
put("rq3_acts_per_run_leaders", rl); put("rq3_acts_per_run_others", ro); put("rq3_acts_per_run_diff", rl - ro)
put("rq3_acts_per_run_diff_cb_lo", float(np.percentile(rlb - rob, 2.5))); put("rq3_acts_per_run_diff_cb_hi", float(np.percentile(rlb - rob, 97.5)))
put("rq3_acts_per_run_ratio", rl / ro)
put("rq3_acts_per_run_diff_p", p_boot(rlb - rob), "p"); rq3_tests.append("rq3_acts_per_run_diff_p")
_adj = holm([N[k] for k in rq3_tests])
for k, a in zip(rq3_tests, _adj): put(k + "_holm", float(a), "p")
put("rq3_holm_family_size", len(rq3_tests))
# leader identity vs leader role
LR = st[st.agent_code.map(ISLDR)]
put_kn("rq3_leader_runs_in_role", int(LR.leader_role.sum()), len(LR))
put_kn("rq3_exec_by_leaders", len(LR), len(st))
put_kn("rq3_exec_in_leader_role", int(st.leader_role.sum()), len(st))
HR = st[st.root_run.map(RUN.trigger_actor_kind) == "human"]
put_kn("rq3_human_chain_runs_by_leaders", int(HR.agent_code.map(ISLDR).sum()), len(HR))
put_kn("rq3_human_chain_runs_in_leader_role", int(HR.leader_role.sum()), len(HR))
DL = D[D.comb & D.issuer.map(ISLDR)]
put_kn("rq3_leader_acts_in_role", int(DL.issuer_leader_role.sum()), len(DL))
# default leader assignment (validity check): squad-assigned tasks whose first started run (by start time) is leader-role
_sqt = tw[tw.initial_assignee_kind == "squad"].task_code
_fr = st[st.task_code.isin(_sqt)].sort_values(["task_code", "started_h", "run_code"]).drop_duplicates("task_code")
put_kn("rq3_dla_first_run_leader", int(_fr.leader_role.sum()), len(_fr))
_sqa = D[(D.ttype == "squad") & D.comb]
put("rq3_acts_to_squad_comb_n", len(_sqa))
# per leader-role run outcome
LRR = st[st.leader_role][["run_code", "squad_code", "root_run", "created_h"]].copy()
_acts = D[D.comb & D.issuer_run.isin(LRR.run_code)]
_g = _acts.assign(w=(_acts.target_squad == _acts.issuer_squad) & _acts.target_squad.notna(),
                  x=(_acts.target_squad != _acts.issuer_squad) & _acts.target_squad.notna(), u=_acts.target_squad.isna()).groupby("issuer_run")[["w", "x", "u"]].sum()
assert (_acts.issuer_squad.values == _acts.issuer_run.map(RUN.squad_code).values).all()
LRR = LRR.join(_g, on="run_code").fillna({"w": 0, "x": 0, "u": 0})
LRR["n_acts"] = LRR.run_code.map(_acts.groupby("issuer_run").size()).fillna(0).astype(int)
LRR["outcome"] = np.select([LRR.n_acts == 0, (LRR.w > 0) & (LRR.x > 0), LRR.w > 0, LRR.x > 0], ["self", "both", "within", "across"], "unknown")
OUTC = ["self", "within", "across", "both", "unknown"]                 # key stem `self` = the run issued no allocation act
nL = len(LRR)
for o_ in OUTC:
    put_p(f"rq3_lrole_{o_}", int((LRR.outcome == o_).sum()), nL)
    put_cb(f"rq3_lrole_{o_}_pct", LRR[LRR.outcome == o_].root_run, LRR.root_run)
put_kn("rq3_lrole_allocates", int((LRR.n_acts > 0).sum()), nL)
_al = LRR[LRR.n_acts > 0]
put_kn("rq3_lrole_alloc_any_across", int((_al.x > 0).sum()), len(_al))
put("rq3_lrole_acts_per_run", LRR.n_acts.mean()); put("rq3_lrole_acts_per_allocating_run", _al.n_acts.mean())
put_kn("rq3_lrole_acts_within", int(_acts.assign(w=(_acts.target_squad == _acts.issuer_squad)).w.sum()), len(_acts))
put_kn("rq3_lrole_acts_to_squad", int((_acts.ttype == "squad").sum()), len(_acts))
LRR["family"] = LRR.squad_code.map(fam)
_fam = LRR.groupby("family").outcome.value_counts().unstack(fill_value=0).reindex(columns=OUTC, fill_value=0)
_fam["runs"] = _fam.sum(1)
for o_ in OUTC: _fam[o_ + "_pct"] = 100 * _fam[o_] / _fam.runs
_fam = _fam.sort_values("runs", ascending=False)
put("rq3_families_n", len(_fam)); put("rq3_family_self_pct_min", float(_fam.self_pct.min())); put("rq3_family_self_pct_max", float(_fam.self_pct.max()))
put("rq3_family_runs_min", int(_fam.runs.min())); put("rq3_lrole_self_equal_family_weight_pct", float(_fam.self_pct.mean()))

# =====================================================================================================================
# 4. COMPARATOR: pooled organizational-mining reading
# =====================================================================================================================
P = aw[(aw.from_kind == "agent") & aw.to_kind.isin(["agent", "squad"])].copy()
P["to_agent"] = np.where(P.to_kind == "squad", P.to_code.map(SQLEAD), P.to_code)
P = P[P.from_code != P.to_agent]
put("cmp_pool_acts_n", len(P))
put_kn("cmp_pool_leaders_out", int(P.from_code.map(ISLDR).sum()), len(P))
put_kn("cmp_pool_leaders_in", int(P.to_agent.map(ISLDR).fillna(False).astype(bool).sum()), len(P))
_os = P.groupby("from_code").size().rename("n").reset_index().sort_values(["n", "from_code"], ascending=[False, True])
put("cmp_pool_top10_out_leaders", int(_os.head(10).from_code.map(ISLDR).sum()))
hw = hw.assign(from_agent=hw.from_run.map(RUN.agent_code), to_agent=hw.to_run.map(RUN.agent_code))
put_kn("cmp_handover_leaders_from", int(hw.from_agent.map(ISLDR).sum()), len(hw))
put_kn("cmp_handover_leaders_to", int(hw.to_agent.map(ISLDR).sum()), len(hw))
# end-of-window squads of both ends (the sender's primary squad; a squad target, else the target agent's primary squad)
_cx = aw[(aw.from_kind == "agent") & aw.to_kind.isin(["agent", "squad"])].copy()
_cx["from_squad"] = _cx.from_code.map(PSQ); _cx["to_squad"] = np.where(_cx.to_kind == "squad", _cx.to_code, _cx.to_code.map(PSQ))
_cx = _cx[_cx.from_squad.notna() & pd.Series(_cx.to_squad, index=_cx.index).notna()]
_cx["cross_squad"] = _cx.from_squad != _cx.to_squad
put_p("cmp_pool_cross_squad", int(_cx.cross_squad.sum()), len(_cx))
for tt_ in ["agent", "squad"]:
    x_ = _cx[_cx.to_kind == tt_]
    put_kn(f"cmp_pool_cross_squad_to_{tt_}", int(x_.cross_squad.sum()), len(x_))
# pm4py's handover-of-work network (the reading the paper contrasts with its decomposition): the object-centric subset as a pm4py
# OCEL, flattened by task (one case per task; an event counts once per task it relates to), resource = the agent related with
# qualifier `by`, events ordered within a task by time, then by event code (export order of the lineage view), and passed to
# pm4py's miner in that order (its pandas variant takes the trace order from the row order); beta = 0 counts every directly
# following pair of events, same-agent pairs included, and weights each ordered agent pair by count / all pairs.
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):   # pm4py prints a banner on import
    import pm4py
    from pm4py.objects.ocel.obj import OCEL
CK, RK, TK = "case:concept:name", "org:resource", "time:timestamp"
_otype = dict(zip(OBJ.object_id, OBJ.object_type))
_ev = pd.DataFrame({"ocel:eid": EV.event_id, "ocel:activity": EV.activity,
                    "ocel:timestamp": pd.Timestamp(0, tz="UTC") + pd.to_timedelta(EV.time_h, unit="h")})   # any origin: only order matters
_rel = E2O.rename(columns={"event_id": "ocel:eid", "object_id": "ocel:oid", "qualifier": "ocel:qualifier"}).merge(_ev, on="ocel:eid")
_rel["ocel:type"] = _rel["ocel:oid"].map(_otype)
OCL = OCEL(events=_ev, objects=pd.DataFrame({"ocel:oid": OBJ.object_id, "ocel:type": OBJ.object_type}), relations=_rel)
FL = pm4py.ocel_flattening(OCL, "task")
_by = E2O[E2O.qualifier == "by"]; assert _by.event_id.is_unique, "one performer per event"
FL[RK] = FL["ocel:eid"].map(dict(zip(_by.event_id, _by.object_id)))
FL = FL[FL[RK].isin(set(ag.agent_code))].copy()                         # agent performers (every released event has one)
FL["_eno"] = FL["ocel:eid"].str[1:].astype(int)
_run_ev = set(E2O.event_id[E2O.qualifier == "of"])
put("cmp_pm4py_events_n", len(FL)); put("cmp_pm4py_events_run_n", int(FL["ocel:eid"].isin(_run_ev).sum()))
put("cmp_pm4py_events_task_n", int((~FL["ocel:eid"].isin(_run_ev)).sum()))
put("cmp_pm4py_cases_n", int(FL[CK].nunique())); put("cmp_pm4py_agents_n", int(FL[RK].nunique()))
put("cmp_pm4py_agents_leaders_n", int(pd.Series(FL[RK].unique()).map(ISLDR).sum()))
put_kn("cmp_pm4py_leaders_events", int(FL[RK].map(ISLDR).sum()), len(FL))
def hw_sorted(F, eid_desc=False):
    """order within a case by time, then event code (descending for the tie sensitivity); stable"""
    return F.assign(_o=-F._eno if eid_desc else F._eno).sort_values([CK, TK, "_o"], kind="mergesort").reset_index(drop=True)
def pm4py_handover(F):
    """pm4py's miner on the ordered frame; integer pair counts from the same frame, asserted against pm4py's weights"""
    sna = pm4py.discover_handover_of_work_network(F[[CK, RK, TK, "concept:name"]], beta=0, resource_key=RK, timestamp_key=TK, case_id_key=CK)
    c, r, t = F[CK].to_numpy(), F[RK].to_numpy(), F[TK].to_numpy(); m = c[1:] == c[:-1]
    P_ = pd.DataFrame({"src": r[:-1][m], "dst": r[1:][m], "tied": (t[1:] == t[:-1])[m]})
    cnt = P_.groupby(["src", "dst"]).size()
    assert set(sna.connections) == set(cnt.index), "pm4py pairs differ from the derived pairs"
    assert all(math.isclose(cnt[k_] / len(P_), w_, rel_tol=1e-12) for k_, w_ in sna.connections.items()), "pm4py weight differs"
    return P_
def put_net(pre, P_):
    X_ = P_[P_.src != P_.dst]
    put_kn(f"{pre}_leaders_from", int(X_.src.map(ISLDR).sum()), len(X_)); put_kn(f"{pre}_leaders_to", int(X_.dst.map(ISLDR).sum()), len(X_))
    return X_
PP = pm4py_handover(hw_sorted(FL))
put("cmp_pm4py_pairs_n", len(PP)); put("cmp_pm4py_pairs_self_n", int((PP.src == PP.dst).sum())); put("cmp_pm4py_pairs_diff_n", int((PP.src != PP.dst).sum()))
put("cmp_pm4py_pairs_tied_n", int(PP.tied.sum()))
PX = put_net("cmp_pm4py", PP)
put("cmp_pm4py_pairs_diff_tied_n", int(PX.tied.sum()))
for side_, col_ in [("out", "src"), ("in", "dst")]:                       # strength = pairs between different agents; ties by agent code
    s_ = PX.groupby(col_).size().rename("n").reset_index().sort_values(["n", col_], ascending=[False, True])
    put(f"cmp_pm4py_top10_{side_}_leaders", int(s_.head(10)[col_].map(ISLDR).sum()))
put_net("cmp_pm4py_tierev", pm4py_handover(hw_sorted(FL, eid_desc=True)))   # tie sensitivity: equal times in descending code order
del OCL, FL, _rel, _ev

# =====================================================================================================================
# 5. ROBUSTNESS AND TIME SPLIT
# =====================================================================================================================
_rc = OST[OST.chain.isin(H.index)].merge(st[["run_code", "leader_role"]], left_on="run", right_on="run_code")
_rcl = _rc[_rc.leader_role].groupby("chain").squad.agg(["size", "nunique"])
_el = _rcl[_rcl["size"] >= 2]
put_p("rob_ctx_cross_ge2", int((_el["nunique"] >= 2).sum()), len(_el))
_kn = _acts[_acts.ttype == "squad"]
put_kn("rob_ctx_lrole_acts_across", int((_kn.target_squad != _kn.issuer_squad).sum()), len(_kn))
put_kn("rob_main_lrole_acts_across", int(((_acts.target_squad != _acts.issuer_squad) & _acts.target_squad.notna()).sum()), int(_acts.target_squad.notna().sum()))
_F = st[st.squad_source == "primary_squad_fallback"]
_j = sm.set_index(["agent_code", "squad_code"]).joined_h
_jt = pd.Series([_j.get((a, s)) for a, s in zip(_F.agent_code, _F.squad_code)], index=_F.index, dtype=float)
put("rob_fallback_before_join_n", int((_F.started_h < _jt).sum())); put("rob_fallback_without_membership_row_n", int(_jt.isna().sum()))
_CHH = CH.set_index("root").half
for hh in ["h1", "h2"]:
    he = EX_all[half(EX_all.created_h) == hh]
    eo_ = conc(mat(he[["chain", "agent"]]).sum(0))
    put(f"rob_{hh}_exec_gini", float(eo_["gini"][0]))
    for at_, sel_ in [("asg", D.atype == "asg"), ("trg", D.atype == "trg"), ("comb", D.comb)]:
        ao_ = conc(mat(D[sel_ & (D.half == hh)]).sum(0))
        put(f"rob_{hh}_{at_}_gini", float(ao_["gini"][0])); put(f"rob_{hh}_diff_{at_}_with_gini", float(ao_["gini"][0] - eo_["gini"][0]))
    hl = LRR[half(LRR.created_h) == hh]
    put_kn(f"rob_{hh}_lrole_self", int((hl.outcome == "self").sum()), len(hl))
    put_kn(f"rob_{hh}_lrole_across_any", int((hl.x > 0).sum()), len(hl))
    he_ = elig[elig.index.map(_CHH) == hh]
    put_p(f"rob_{hh}_cross_ge2", int((he_.n_squads >= 2).sum()), len(he_))
    hs_ = H[(H.stratum == ">=12") & (H.index.map(_CHH) == hh)]
    put(f"rob_{hh}_s12p_agents_eff_mean", float(hs_.eff_agents.mean())); put(f"rob_{hh}_s12p_chains_n", len(hs_))
for hh in ["h1", "h2"]:
    hm = H.index.map(_CHH) == hh
    sel = np.isin(hci, np.where(hm)[0]); ci_ = hci[sel]; lab_ = pd.factorize(HS.agent[sel], sort=True)[0]
    _, e0 = eff_distinct(ci_, lab_); m12 = (H.stratum == ">=12").values & hm
    nn = []
    for k_ in range(K_NULL):
        _, e_ = eff_distinct(ci_, rngn.permutation(lab_)); nn.append(np.nanmean(e_[m12]))
    put(f"rob_{hh}_s12p_agents_eff_ratio", float(np.nanmean(e0[m12]) / np.mean(nn)))
H["stratum_alt"] = H.n.map(lambda n_: stratum(n_, STRATA_ALT))
SK_ALT = {"1": "a1", "2-4": "a2_4", "5-19": "a5_19", ">=20": "a20p"}
for _, _, sl in STRATA_ALT:
    put(f"rob_cut_{SK_ALT[sl]}_chains_n", int((H.stratum_alt == sl).sum()))
m20 = (H.stratum_alt == ">=20").values
for dim, col in [("agents", "agent"), ("squads", "squad"), ("tasks", "task")]:
    ci, lab = dim_arrays(col); _, e0 = eff_distinct(ci, lab); has = np.bincount(ci, minlength=NH) > 0; mm = m20 & has
    nn = [np.nanmean(eff_distinct(ci, rngn.permutation(lab))[1][mm]) for _ in range(K_NULL)]
    put(f"rob_cut_a20p_{dim}_eff_ratio", float(np.nanmean(e0[mm]) / np.mean(nn)))
# chain definition: rerun roots merged into the chain of the run they re-execute
_root = dict(zip(ru.run_code, ru.root_run)); _rer = dict(zip(ru.run_code, ru.rerun_of))
def merged_root(r, depth=0):
    rr = _root[r]; o = _rer.get(rr)
    if isinstance(o, str) and o in _root and depth < 50: return merged_root(o, depth + 1)
    return rr
_mr = {r: merged_root(r) for r in CH.root}
put("rob_rerun_merged_chains", len(set(_mr.values())))
_st2 = st.assign(mchain=st.root_run.map(_mr), squad=st.squad_code.where(st.squad_source != "none"))
_mk = {r: RUN.trigger_actor_kind[r] for r in set(_mr.values())}
_g2 = _st2[_st2.mchain.map(_mk) == "human"].groupby("mchain").squad.agg(["count", "nunique"])
_e2 = _g2[_g2["count"] >= 2]
put_p("rob_rerun_cross_ge2", int((_e2["nunique"] >= 2).sum()), len(_e2))
CIDX2 = {r: i for i, r in enumerate(sorted(set(_mr.values())))}
def mat2(chains, agents):
    M_ = np.zeros((len(CIDX2), NA)); np.add.at(M_, ([CIDX2[_mr[c]] for c in chains], [AIDX[a] for a in agents]), 1.0); return M_
_e = conc(mat2(EX_all.chain, EX_all.agent).sum(0)); _a = conc(mat2(D[D.comb].chain, D[D.comb].issuer).sum(0))
put("rob_rerun_diff_comb_with_gini", float(_a["gini"][0] - _e["gini"][0]))
_hm = _st2[_st2.mchain.map(_mk) == "human"].groupby("mchain").size()
put("rob_rerun_human_chains_n", int(len(_hm))); put("rob_rerun_s12p_chains_n", int((_hm >= 12).sum()))

# post-audit sensitivity: leaders' surplus and Gini differences within the size strata; leave-one-function-family-out
CH["stratum"] = CH.n.map(lambda n_: stratum(n_) if n_ >= 1 else None)
def lshare_pt(Mx, Me):
    return Mx[:, LMASK].sum() / Mx.sum() - Me[:, LMASK].sum() / Me.sum()
for _, _, sl in STRATA:
    sk = SK_OF[sl]; rows_ = np.where((CH.stratum == sl).values)[0]
    rng_s = np.random.default_rng(SEED_BOOT); Ws = np.stack([np.bincount(rng_s.integers(0, len(rows_), len(rows_)), minlength=len(rows_)) for _ in range(B_BOOT)]).astype(float)
    put(f"sens_{sk}_chains_n", len(rows_))
    for var in ["with", "without"]:
        Mx = MATS[f"comb_{var}"][rows_]; Me = MATS[f"exec_{var}"][rows_]
        put(f"sens_{sk}_acts_{var}_n", int(Mx.sum())); put(f"sens_{sk}_exec_{var}_n", int(Me.sum()))
        if Mx.sum() == 0 or Me.sum() == 0:
            for suf in ["", "_cb_lo", "_cb_hi"]: put(f"sens_{sk}_leaders_share_diff_{var}{suf}", float("nan"))
            continue
        pt = 100 * lshare_pt(Mx, Me)
        bx = Ws @ Mx; be = Ws @ Me
        with np.errstate(invalid="ignore", divide="ignore"):
            bv = 100 * (bx[:, LMASK].sum(1) / bx.sum(1) - be[:, LMASK].sum(1) / be.sum(1))
        put(f"sens_{sk}_leaders_share_diff_{var}", pt)
        put(f"sens_{sk}_leaders_share_diff_{var}_cb_lo", float(np.nanpercentile(bv, 2.5))); put(f"sens_{sk}_leaders_share_diff_{var}_cb_hi", float(np.nanpercentile(bv, 97.5)))
    Me = MATS["exec_with"][rows_]
    for at_ in ["asg", "trg"]:
        Mx = MATS[f"{at_}_with"][rows_]
        put(f"sens_{sk}_{at_}_with_n", int(Mx.sum()))
        if Mx.sum() == 0:
            for suf in ["", "_cb_lo", "_cb_hi"]: put(f"sens_{sk}_diff_{at_}_with_gini{suf}", float("nan"))
            continue
        o_ = conc(Mx.sum(0))["gini"][0] - conc(Me.sum(0))["gini"][0]
        with np.errstate(invalid="ignore", divide="ignore"):
            b_ = conc(Ws @ Mx)["gini"] - conc(Ws @ Me)["gini"]
        put(f"sens_{sk}_diff_{at_}_with_gini", float(o_))
        put(f"sens_{sk}_diff_{at_}_with_gini_cb_lo", float(np.nanpercentile(b_, 2.5))); put(f"sens_{sk}_diff_{at_}_with_gini_cb_hi", float(np.nanpercentile(b_, 97.5)))
def _famof(sqc): return None if (sqc is None or (isinstance(sqc, float) and np.isnan(sqc))) else fam(sqc)
EX_fam = EX_all.squad_code.where(EX_all.squad_source != "none").map(_famof)
D_fam = D.issuer_squad.map(_famof)
FAMS = sorted(set(EX_fam.dropna()) | set(D_fam.dropna()))
put("sens_lofo_families_n", len(FAMS))
_lofo = {"with": [], "without": []}
for f_ in FAMS:
    ke, kd = (EX_fam != f_).values, (D_fam != f_).values
    Ex_ = EX_all[ke]; Dk = D[kd]
    for var in ["with", "without"]:
        ex_ = Ex_ if var == "with" else Ex_[~Ex_.leader_role]
        dd_ = Dk[Dk.comb] if var == "with" else NOD(Dk[Dk.comb])
        _lofo[var].append(100 * lshare_pt(mat(dd_), mat(ex_[["chain", "agent"]])))
for var in ["with", "without"]:
    put(f"sens_lofo_leaders_share_diff_{var}_min", float(min(_lofo[var]))); put(f"sens_lofo_leaders_share_diff_{var}_max", float(max(_lofo[var])))

# =====================================================================================================================
# 6. RE-DERIVATIONS ON ALL ENQUEUED RUNS (not printed; the paper prints the started-run keys above)
# =====================================================================================================================
HRW = rw[rw.root_run.map(RUN.trigger_actor_kind) == "human"]
_nall = HRW.groupby("root_run").size()
put("expl_runs_all_median", float(_nall.median())); put("expl_runs_all_p90", float(_nall.quantile(0.9)))
put("expl_top10_all_pct", 100 * _nall.sort_values(ascending=False).head(len(_nall) // 10).sum() / _nall.sum())
_big = _nall[_nall >= 12].index; _hrt = HRW[HRW.root_run.isin(_big)]
put("expl_ge12_all_n", len(_big)); put("expl_ge12_all_multitask_n", int((_hrt.groupby("root_run").task_code.nunique() > 1).sum()))
_crt = tw[tw.creating_run.notna()].assign(ch=lambda x: x.creating_run.map(RUN.root_run)).groupby("ch").size()
put("expl_ge12_all_created_ge2_n", int((_big.map(_crt).fillna(0) >= 2).sum()))
put("expl_ge12_all_multisquad_n", int((_hrt[_hrt.squad_source != "none"].groupby("root_run").squad_code.nunique() > 1).sum()))
_hst = _hrt[_hrt.started_h.notna() & (_hrt.squad_source != "none")]
put("expl_ge12_all_multisquad_started_n", int((_hst.groupby("root_run").squad_code.nunique() > 1).sum()))
_tt = rw.dropna(subset=["task_code"]).groupby("task_code").root_run.nunique()
put_kn("expl_tasks_multichain_all", int((_tt > 1).sum()), len(_tt))
_ct = rw.dropna(subset=["task_code"]).groupby("root_run").task_code.nunique()
put_kn("expl_chains_multitask_all", int((_ct > 1).sum()), len(_ct))
_cth = HRW.dropna(subset=["task_code"]).groupby("root_run").task_code.nunique()
put_kn("expl_chains_multitask_human", int((_cth > 1).sum()), len(_cth))
_cts = st.dropna(subset=["task_code"]).groupby("root_run").task_code.nunique()
put_kn("expl_chains_multitask_started", int((_cts > 1).sum()), len(_cts))

# =====================================================================================================================
# 7. v9 ADDITIONS (printed in IV-B and IV-D); descriptive, no p-value, no new random numbers
# =====================================================================================================================
# who triggers and who executes: Spearman rank correlation, across the agent set (agents with >= 1 started run; zero-act agents
# included; average ranks), of started runs and trigger acts per agent, all runs and acts; the interval reuses the shared chain
# resamples WB (ranks recomputed in every resample)
from scipy.stats import rankdata
def spearman_rows(X, Y):
    rx = rankdata(np.atleast_2d(X), method="average", axis=1); ry = rankdata(np.atleast_2d(Y), method="average", axis=1)
    rx = rx - rx.mean(1, keepdims=True); ry = ry - ry.mean(1, keepdims=True)
    return (rx * ry).sum(1) / np.sqrt((rx ** 2).sum(1) * (ry ** 2).sum(1))
_Me, _Mt = MATS["exec_with"], MATS["trg_with"]
_r0 = float(spearman_rows(_Me.sum(0), _Mt.sum(0))[0])
assert abs(_r0 - stats.spearmanr(_Me.sum(0), _Mt.sum(0))[0]) < 1e-12
_rb = spearman_rows(WB @ _Me, WB @ _Mt)
assert np.isfinite(_rb).all(), "the rank correlation is defined in every resample"
put("v9_rho_trg_exec_with", _r0)
put("v9_rho_trg_exec_with_cb_lo", float(np.percentile(_rb, 2.5))); put("v9_rho_trg_exec_with_cb_hi", float(np.percentile(_rb, 97.5)))
# the pooled count cmp_pool_acts_n split into assignment records and trigger records (the rows of kind agent_triggered_run)
from collections import Counter
_TRK = "agent_triggered_run"
assert set(P.kind) == {"create_assign", "reassign", _TRK}
put("v9_m4_asg_to_own_led_squad_n", int(((~A.self) & (A.to_kind == "squad") & (A.to_code.map(SQLEAD) == A.from_code)).sum()))
put("v9_m4_pool_trg_n", int((P.kind == _TRK).sum()))
assert int((P.kind != _TRK).sum()) == N["rq2_asg_n"] - N["v9_m4_asg_to_own_led_squad_n"], "pooled assignment records = assignment acts - acts to the leader's own squad"
assert N["rq2_asg_n"] - N["v9_m4_asg_to_own_led_squad_n"] + N["v9_m4_pool_trg_n"] == N["cmp_pool_acts_n"]
# kept trigger records whose run never started (so not trigger acts): each record is a run that another agent triggered, matched
# on (enqueue time, sender, executor); the runs left over after matching all started, so the count does not depend on the match
_PT = P[P.kind == _TRK]; assert (_PT.to_kind == "agent").all()
_AR = rw[(rw.trigger_actor_kind == "agent") & (rw.trigger_actor != rw.agent_code)]
_kr = list(zip(_AR.created_h.round(4), _AR.trigger_actor, _AR.agent_code))
_cr, _cp = Counter(_kr), Counter(zip(_PT.ts_h.round(4), _PT.from_code, _PT.to_code))
assert not (_cp - _cr), "every kept trigger record has a triggered run"
_left = set(_cr - _cp)
assert _AR[[k_ in _left for k_ in _kr]].started_h.notna().all(), "runs without a trigger record all started"
put("v9_m4_trg_pool_unstarted_n", int(_AR.started_h.isna().sum()))

# leave-one-squad-out jackknife (main squad basis; point values; min and max over the drops only, never a per-squad value):
# a squad's started runs and the acts issued in its runs are dropped (no-squad runs and acts are never dropped); agent set =
# agents with >= 1 remaining started run
EX_sq = EX_all.squad_code.where(EX_all.squad_source != "none")
D_sq = D.issuer_squad
def loso_recipe(ke, kd):
    """RQ2 Gini differences and RQ3 leaders' surplus on the kept runs (ke) and acts (kd)"""
    ex = EX_all[ke]; dd = D[kd]
    ags = sorted(ex.agent_code.unique()); idx = {a: i for i, a in enumerate(ags)}; lm = np.array([bool(ISLDR[a]) for a in ags])
    assert dd.issuer.isin(idx).all(), "every kept act's issuer has a kept started run"
    cnt = lambda s: np.bincount(s.map(idx).values, minlength=len(ags)).astype(float)
    E_ = {"with": cnt(ex.agent_code), "without": cnt(ex[~ex.leader_role].agent_code)}
    out = {"agents_n": len(ags)}
    for var in ["with", "without"]:
        eg = conc(E_[var])["gini"][0]
        for at_, sel_ in [("asg", dd.atype == "asg"), ("trg", dd.atype == "trg")]:
            x_ = dd[sel_] if var == "with" else NOD(dd[sel_])
            out[f"diff_{at_}_{var}_gini"] = conc(cnt(x_.issuer))["gini"][0] - eg
        c_ = cnt((dd[dd.comb] if var == "with" else NOD(dd[dd.comb])).issuer)
        out[f"leaders_share_diff_{var}"] = 100 * (c_[lm].sum() / c_.sum() - E_[var][lm].sum() / E_[var].sum())
    return out
_full = loso_recipe(np.ones(len(EX_all), bool), np.ones(len(D), bool))
assert _full["agents_n"] == NA
for k_, v_ in _full.items():
    if k_ != "agents_n": assert abs(v_ - N[("rq2_" if k_.startswith("diff") else "rq3_") + k_]) < 1e-4, f"full-data recipe differs: {k_}"
LOSO_SQUADS = sorted(EX_sq.dropna().unique())
assert len(LOSO_SQUADS) == N["pop_squads_with_started_runs"]
put("v9_loso_squads_n", len(LOSO_SQUADS))
_loso = [loso_recipe((EX_sq != s_).values, (D_sq != s_).values) for s_ in LOSO_SQUADS]
for k_ in ["diff_asg_with_gini", "diff_asg_without_gini", "diff_trg_with_gini", "diff_trg_without_gini", "leaders_share_diff_with",
           "leaders_share_diff_without", "agents_n"]:
    vs_ = [r_[k_] for r_ in _loso]
    for mm_, f_ in [("min", min), ("max", max)]:
        v_ = f_(vs_); put(f"v9_loso_{k_}_{mm_}", int(v_) if k_ == "agents_n" else float(v_))

# =====================================================================================================================
# 8. r8 ADDITIONS: non-leader assignment acts, structure-conditioned nulls, dependency-aware resampling
# =====================================================================================================================
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
# (1) assignment acts by agents that are not configured leaders
NLM = ~LMASK
put("r8_d1_nonleaders_n", int(NLM.sum()))
for var in ["with", "without"]:
    tot_ = MATS[f"asg_{var}"].sum(0)
    put(f"r8_d1_asg_nonleader_issuers_{var}_n", int((tot_[NLM] > 0).sum()))
    put_kn(f"r8_d1_asg_nonleader_{var}", int(tot_[NLM].sum()), int(tot_.sum()))
_ex = MATS["exec_with"].sum(0)
put("r8_d1_asg_per100_nonleaders", 100 * MATS["asg_with"].sum(0)[NLM].sum() / _ex[NLM].sum())
_DA = D[(D.atype == "asg") & D.issuer.map(ISLDR)]
_LRS = st[st.agent_code.map(ISLDR)]
put("r8_d1_asg_per100_leaders_outside_role", 100 * int((~_DA.issuer_leader_role).sum()) / int((~_LRS.leader_role).sum()))
put("r8_d1_asg_per100_leaders_in_role", 100 * int(_DA.issuer_leader_role.sum()) / int(_LRS.leader_role.sum()))
put("r8_d1_trg_nonleader_issuers_with_n", int((MATS["trg_with"].sum(0)[NLM] > 0).sum()))
# (2) structure-conditioned nulls: labels permuted within blocks (the run's squad, main basis; or the function family of that
#     squad, small squads pooled; runs without a squad form one block); same population, strata, K and p as the size-matched null.
#     A cell is degenerate (no test) if the null mean is exactly constant and the first permutation reproduces every chain's value.
_blk_sq = HS.squad.fillna("~none").values
_blk_fam = np.array([fam(s_) if isinstance(s_, str) else "~none" for s_ in HS.squad.values], dtype=object)
_obs_e = {}
for dim, col in [("tasks", "task"), ("agents", "agent"), ("squads", "squad")]:
    ci_, lab_ = dim_arrays(col); _obs_e[dim] = eff_distinct(ci_, lab_)[1]
for pre_, blk_all, seed_ in [("r8_nsq", _blk_sq, 12), ("r8_nfam", _blk_fam, 13)]:
    rng_ = np.random.default_rng(seed_); tests_ = []
    put(f"{pre_}_seed", seed_)
    for dim, col in [("tasks", "task"), ("agents", "agent"), ("squads", "squad")]:
        m_ = HS[col].notna().values; ci_, lab_ = dim_arrays(col); blk_ = pd.factorize(blk_all[m_], sort=True)[0]
        _bl = pd.DataFrame({"b": blk_, "l": lab_}); _nl = _bl.groupby("b").l.nunique()
        put(f"{pre_}_{dim}_exch_runs_pct", 100 * float(_bl.b.map(_nl).ge(2).mean()))
        pos_ = np.argsort(blk_, kind="stable"); has_ = np.bincount(ci_, minlength=NH) > 0
        MJ = [SMASK[sl] & has_ for _, _, sl in STRATA]; ne_ = np.empty((K_NULL, len(STRATA))); first_ = None
        for k_ in range(K_NULL):
            lp_ = lab_.copy(); lp_[pos_] = lab_[np.lexsort((rng_.random(len(lab_)), blk_))]
            _, e_ = eff_distinct(ci_, lp_)
            if k_ == 0: first_ = e_
            for j, mj in enumerate(MJ): ne_[k_, j] = np.nanmean(e_[mj])
        for j, (_, _, sl) in enumerate(STRATA):
            if sl == "1": continue
            sk = SK_OF[sl]; mj = MJ[j]; om_ = N[f"rq1_{sk}_{dim}_eff_mean"]
            assert abs(np.nanmean(_obs_e[dim][mj]) - om_) < 1e-3
            deg_ = bool(np.ptp(ne_[:, j]) == 0 and np.allclose(first_[mj], _obs_e[dim][mj], equal_nan=True))
            put(f"{pre_}_{sk}_{dim}_degenerate", int(deg_))
            put(f"{pre_}_{sk}_{dim}_eff_null", float(ne_[:, j].mean()))
            put(f"{pre_}_{sk}_{dim}_eff_ratio", om_ / N[f"{pre_}_{sk}_{dim}_eff_null"])
            if not deg_:
                put(f"{pre_}_{sk}_{dim}_eff_p", float((1 + (ne_[:, j] <= om_).sum()) / (K_NULL + 1)), "p")
                tests_.append(f"{pre_}_{sk}_{dim}_eff_p")
    adj_ = holm([N[k] for k in tests_])
    for k, a in zip(tests_, adj_): put(k + "_holm", float(a), "p")
    put(f"{pre_}_holm_family_size", len(tests_)); put(f"{pre_}_holm_n_reject_05", int((adj_ < 0.05).sum()))
# (3) dependency-aware resampling. Linked-chain clusters: request chains (all chains) linked by a started run on the same task
_ctk = OST.dropna(subset=["task"])[["chain", "task"]].drop_duplicates()
_cci = _ctk.chain.map(CIDX).values; _cti = pd.factorize(_ctk.task)[0]; _cnt = _cti.max() + 1
_cg = coo_matrix((np.ones(len(_cci)), (_cci, NC + _cti)), shape=(NC + _cnt, NC + _cnt))
_, _clab = connected_components(_cg, directed=False)
COMP = pd.factorize(_clab[:NC])[0]; NCOMP = COMP.max() + 1
_csz = np.bincount(COMP, minlength=NCOMP); _crun = np.bincount(COMP, weights=CH.n.values.astype(float), minlength=NCOMP)
_cact = np.bincount(COMP, weights=MATS["comb_with"].sum(1), minlength=NCOMP)
_cbig = int(np.argmax(_crun))
put("r8_dep_comp_n", int(NCOMP)); put("r8_dep_comp_singletons_n", int((_csz == 1).sum())); put("r8_dep_comp_multi_chains_n", int(_csz[_csz >= 2].sum()))
put("r8_dep_comp_largest_chains_pct", 100 * _csz[_cbig] / NC); put("r8_dep_comp_largest_runs_pct", 100 * _crun[_cbig] / _crun.sum())
put("r8_dep_comp_largest_acts_pct", 100 * _cact[_cbig] / _cact.sum()); put("r8_dep_comp_geff", float(_crun.sum() ** 2 / (_crun ** 2).sum()))
DOM = bool(N["r8_dep_comp_largest_runs_pct"] > 20)                     # largest cluster > 20% of started runs: two-way bootstrap of record
put("r8_dep_dominated", int(DOM))
_rc_ = np.random.default_rng(17); WCc = np.stack([np.bincount(_rc_.integers(0, NCOMP, NCOMP), minlength=NCOMP) for _ in range(B_BOOT)]).astype(float)
WCH = WCc[:, COMP]                                                     # chain weights = draw count of the chain's cluster
_hix = np.array([CIDX[c] for c in H.index])
_elig = (H.n_sq_runs >= 2).values; _crossv = (H.n_squads >= 2).values.astype(float)
DEPM = {"gini_asg_with": ("asg_with", "exec_with", "rq2_diff_asg_with_gini"), "gini_trg_with": ("trg_with", "exec_with", "rq2_diff_trg_with_gini"),
        "gini_comb_with": ("comb_with", "exec_with", "rq2_diff_comb_with_gini"), "gini_asg_without": ("asg_without", "exec_without", "rq2_diff_asg_without_gini"),
        "gini_trg_without": ("trg_without", "exec_without", "rq2_diff_trg_without_gini"),
        "surplus_with": ("comb_with", "exec_with", "rq3_leaders_share_diff_with"), "surplus_without": ("comb_without", "exec_without", "rq3_leaders_share_diff_without")}
def dep_agent(W, V=None):
    """agent-level contrasts per resample; W chain weights (B x NC); V agent draw counts (B x NA) or None (agent set fixed)"""
    out = {}
    for m_, (ax_, ex_, _) in DEPM.items():
        Xa, Xe = W @ MATS[ax_], W @ MATS[ex_]
        if V is None:
            if m_.startswith("gini"): out[m_] = conc(Xa)["gini"] - conc(Xe)["gini"]
            else: out[m_] = 100 * (Xa[:, LMASK].sum(1) / Xa.sum(1) - Xe[:, LMASK].sum(1) / Xe.sum(1))
        elif m_.startswith("gini"):                                    # an agent drawn k times enters k times
            Ra = np.stack([np.repeat(Xa[b], V[b]) for b in range(len(V))]); Re = np.stack([np.repeat(Xe[b], V[b]) for b in range(len(V))])
            out[m_] = conc(Ra)["gini"] - conc(Re)["gini"]
        else:
            VL = V * LMASK
            out[m_] = 100 * ((Xa * VL).sum(1) / (Xa * V).sum(1) - (Xe * VL).sum(1) / (Xe * V).sum(1))
    return out
_HPOS = {c: i for i, c in enumerate(H.index)}
def chain_w(W, V, col):
    """weights of the human-started chains (H order): chain draw count, times (two-way) the mean agent draw count over the chain's runs carrying col"""
    w_ = W[:, _hix]
    if V is None: return w_
    R_ = HS[HS[col].notna()] if col else HS
    Cm = np.zeros((NH, NA)); np.add.at(Cm, (R_.chain.map(_HPOS).values, R_.agent.map(AIDX).values), 1.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        mv = (V @ Cm.T) / Cm.sum(1)
    return w_ * np.nan_to_num(mv)
def dep_chain(W, V=None):
    out = {}
    w_ = chain_w(W, V, "squad")[:, _elig]
    out["cross_ge2"] = 100 * (w_ @ _crossv[_elig]) / w_.sum(1)
    for dim, col in [("tasks", "task"), ("agents", None), ("squads", "squad")]:
        mm_ = SMASK[">=12"] & (np.bincount(NULL[dim][2], minlength=NH) > 0)
        oe_ = H[f"eff_{dim}"].values[mm_].astype(float); w2 = chain_w(W, V, col)[:, mm_]
        out[f"ratio_s12p_{dim}"] = ((w2 @ oe_) / w2.sum(1)) / N[f"rq1_s12p_{dim}_eff_null"]
    return out
DEP_POINT = {m_: N[k_] for m_, (_, _, k_) in DEPM.items()} | {"cross_ge2": N["rq1_cross_ge2_pct"]} | {f"ratio_s12p_{d}": N[f"rq1_s12p_{d}_eff_ratio"] for d in ["tasks", "agents", "squads"]}
for m_, v_ in (dep_agent(np.ones((1, NC))) | dep_chain(np.ones((1, NC)))).items():
    assert abs(float(v_[0]) - DEP_POINT[m_]) < 1e-3, f"point value differs: {m_}"
for m_, v_ in (dep_agent(np.ones((1, NC)), np.ones((1, NA), dtype=int)) | dep_chain(np.ones((1, NC)), np.ones((1, NA)))).items():
    assert abs(float(v_[0]) - DEP_POINT[m_]) < 1e-3, f"two-way identity weights differ: {m_}"
def put_lims(pre_, res_):
    for m_, v_ in res_.items():
        put(f"{pre_}_{m_}_lo", float(np.nanpercentile(v_, 2.5))); put(f"{pre_}_{m_}_hi", float(np.nanpercentile(v_, 97.5)))
put_lims("r8_dep_comp", dep_agent(WCH) | dep_chain(WCH))               # bootstrap over linked-chain clusters
put_lims("r8_dep_chain", dep_chain(WB))                                # chain bootstrap (shared resamples)
if DOM:                                                                # two-way chain x agent bootstrap
    _ra_ = np.random.default_rng(18); V2 = np.stack([np.bincount(_ra_.integers(0, NA, NA), minlength=NA) for _ in range(B_BOOT)])
    put_lims("r8_dep_2w", dep_agent(WB, V2) | dep_chain(WB, V2))

# design constants printed with the tables
put("strata_main_lower_bounds", [lo for lo, _, _ in STRATA]); put("strata_main_upper_bounds", [hi for _, hi, _ in STRATA[:-1]])
put("strata_alt_lower_bounds", [lo for lo, _, _ in STRATA_ALT]); put("strata_alt_upper_bounds", [hi for _, hi, _ in STRATA_ALT[:-1]])
put("tab_self_acts_excluded_n", N["rq2_asg_self_n"] + N["rq2_trig_self_n"])
# plotted rows of Fig. 2 (panel a: RQ1 strata; panel b: Gini over agents), for export_floats.py
FIG = {"fig2a": strata_rows, "fig2b": fig_b}

# ---------------- compare ----------------
def same(e, g, tol=0.0):
    if isinstance(e, list) or isinstance(g, list): return isinstance(e, list) and isinstance(g, list) and len(e) == len(g) and all(same(a, b, tol) for a, b in zip(e, g))
    if isinstance(e, str) or isinstance(g, str): return e == g
    if e is None or g is None: return (e is None or (isinstance(e, float) and math.isnan(e))) and (g is None or (isinstance(g, float) and math.isnan(g)))
    if isinstance(e, float) and math.isnan(e): return isinstance(g, float) and math.isnan(g)
    if isinstance(g, float) and math.isnan(g): return False
    return abs(float(e) - float(g)) <= tol + 1e-9
fmt = lambda v: json.dumps(v)
if __name__ == "__main__":
    if args.dump:
        with open(args.dump, "w", encoding="utf-8", newline="\n") as f: json.dump(N, f, indent=1, sort_keys=True, allow_nan=True)
    expected = json.load(open(args.expected, encoding="utf-8"))
    n_fail = 0
    for k, e in expected.items():
        if k not in N: print(f"FAIL {k} {fmt(e)} missing"); n_fail += 1; continue
        ok = same(e, N[k]); n_fail += not ok
        print(f"{'PASS' if ok else 'FAIL'} {k} {fmt(e)} {fmt(N[k])}")
    print(f"SUMMARY {len(expected) - n_fail} PASS, {n_fail} FAIL of {len(expected)} keys")
    sys.exit(1 if n_fail else 0)
