"""Uncertainty, attribution and sensitivity analyses for the decision model.

Three kinds of uncertainty are reported for each policy:
  mcse        Monte Carlo standard error of the mean over replicates (simulation noise only)
  course_95   2.5-97.5 percentiles of the per-course value over replicates (what one course of N students may see)
  pool_95     2.5-97.5 percentiles of the mean over B bootstrap resamples of the measured outcome pools
              (honest corpus rows, the 30 LLM submissions, contract and copy pools), each with R replicates;
              this propagates the finite size of the measured pools (notably n = 30 LLM submissions).
Attribution decomposes the change in corr(mark, tau) into the binding/similarity layer (L3) and the oral defence,
including a defence-only arm with L3 switched off. Sensitivity analyses vary one assumption at a time.
Inputs: results/analysis_state.pkl (pools built from the measured layer outcomes). Output: results/decision_uncertainty.json
"""
import copy, json, os, pickle, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import decision as DC

METRICS = ["det_rate", "false_ref_rate", "r_policy", "r_auto", "acc_policy", "rmse_policy", "staff_min",
           "found_rate", "wrongful_sanction_rate"]


def summarise_reps(res):
    out = {}
    for m in METRICS:
        v = np.array(res["reps"][m], dtype=float); v = v[~np.isnan(v)]
        out[m] = {"mean": float(v.mean()), "mcse": float(v.std(ddof=1) / np.sqrt(len(v))),
                  "course_95": [float(np.quantile(v, 0.025)), float(np.quantile(v, 0.975))]}
    return out


def resample_pools(P, rng):
    Q = {}
    for k, pool in P.items():
        n = len(next(iter(pool.values())))
        ix = rng.integers(n, size=n)
        Q[k] = {kk: np.asarray(vv)[ix] for kk, vv in pool.items()}
    return Q


def no_l3(P):
    Q = copy.deepcopy(P)
    for k in Q:
        if "prov_ok" in Q[k]:
            Q[k]["prov_ok"] = np.ones_like(Q[k]["prov_ok"], dtype=bool)
        if "simflag" in Q[k]:
            Q[k]["simflag"] = np.zeros_like(Q[k]["simflag"], dtype=float)
    return Q


def pool_interval(P, B=200, R=50, seed=7, **kw):
    rng = np.random.default_rng(seed)
    vals = {m: [] for m in METRICS}
    for b in range(B):
        Q = resample_pools(P, rng)
        r = DC.simulate(Q, reps=R, seed=int(rng.integers(1e9)), **kw)
        for m in METRICS:
            vals[m].append(r[m])
    return {m: [float(np.nanquantile(v, 0.025)), float(np.nanquantile(v, 0.975))] for m, v in vals.items()}


def main(B=200, R=50):
    t0 = time.time()
    S = pickle.load(open("results/analysis_state.pkl", "rb"))
    P = S["P"]; P_best = dict(P, sub_ai=S["P_ai_best"])  # AI pool = best live score over rounds
    out = {"policies": {}, "attribution": {}, "sensitivity": {}, "deterrence_sensitivity": []}
    policies = {"no_defence": dict(s=0.0, target="random"), "random_10": dict(s=0.1, target="random"),
                "random_20": dict(s=0.2, target="random"), "risk_10": dict(s=0.1, target="risk"),
                "risk_20": dict(s=0.2, target="risk"), "risk_50": dict(s=0.5, target="risk"),
                "universal": dict(s=1.0, target="random")}
    seeds = {"random": 101, "risk": 101}
    for name, kw in policies.items():
        r = DC.simulate(P, reps=400, seed=seeds[kw["target"]], return_reps=True, **kw)
        d = summarise_reps(r)
        pi = pool_interval(P, B=B, R=R, **kw)
        for m in METRICS:
            d[m]["pool_95"] = pi[m]
        out["policies"][name] = d
    # attribution: automated live mark only -> + L3 -> + defence; and defence without L3
    P0 = no_l3(P)
    att = {}
    for name, (PP, kw) in {"automated_only": (P0, dict(s=0.0)), "plus_L3": (P, dict(s=0.0)),
                           "plus_L3_risk20": (P, dict(s=0.2, target="risk")), "plus_L3_random20": (P, dict(s=0.2, target="random")),
                           "defence_only_risk20": (P0, dict(s=0.2, target="risk")), "defence_only_random20": (P0, dict(s=0.2, target="random"))}.items():
        r = DC.simulate(PP, reps=400, seed=101, return_reps=True, **kw)
        att[name] = summarise_reps(r)
    out["attribution"] = att
    # one-way sensitivity at 20% risk-targeted and 20% random sampling
    base = dict(s=0.2, prev=0.25, rho=0.6, delta=1.0, fr=0.05, selection_slope=0.8, quiz_rel=0.7, N=300)
    grid = {"process_q": [1.0, 0.8, 0.6], "process_fs": [0.0, 0.02, 0.05], "fr": [0.025, 0.05, 0.10],
            "selection_slope": [0.0, 0.8, 1.6], "quiz_rel": [0.5, 0.7, 0.9], "N": [100, 300, 700],
            "prev": [0.10, 0.25, 0.40], "rho": [0.5, 0.6, 0.8], "delta": [0.5, 1.0, 1.5]}
    mixes = {"ai30": {"ai": 0.3, "contract": 0.2, "copy_adapted": 0.3, "copy_naive": 0.2},
             "ai60": None, "ai90": {"ai": 0.9, "contract": 0.05, "copy_adapted": 0.03, "copy_naive": 0.02}}
    for target in ("risk", "random"):
        sens = {}
        for par, vals in grid.items():
            for v in vals:
                kw = dict(base); kw[par] = v
                r = DC.simulate(P, reps=400, seed=202, target=target, **kw)
                sens[f"{par}={v}"] = {m: r[m] for m in METRICS}
        for nm, mx in mixes.items():
            r = DC.simulate(P, reps=400, seed=202, target=target, mix=mx, **base)
            sens[f"mix={nm}"] = {m: r[m] for m in METRICS}
        r = DC.simulate(P_best, reps=400, seed=202, target=target, **base)
        sens["ai_pool=best_of_rounds"] = {m: r[m] for m in METRICS}
        out["sensitivity"][target] = sens
    for bp in (0.10, 0.25, 0.40):
        for F in (0.5, 1.0, 2.0):
            for s in (0.0, 0.2, 0.5, 1.0):
                pv, pdet, _ = DC.equilibrium_prevalence(P, s, 0.6, 1.0, F=F, base_prev=bp)
                out["deterrence_sensitivity"].append({"base_prev": bp, "F": F, "s": s, "prev": pv, "p_detect": pdet})
    for rho, delta in ((0.5, 0.5), (0.8, 1.5)):
        for s in (0.2, 0.5):
            pv, pdet, _ = DC.equilibrium_prevalence(P, s, rho, delta, F=1.0, base_prev=0.25)
            out["deterrence_sensitivity"].append({"base_prev": 0.25, "F": 1.0, "s": s, "rho": rho, "delta": delta, "prev": pv, "p_detect": pdet})
    out["meta"] = {"reps": 400, "pool_bootstrap_B": B, "pool_bootstrap_R": R, "seconds": time.time() - t0}
    json.dump(out, open("results/decision_uncertainty.json", "w"), indent=1)
    return out


if __name__ == "__main__":
    main()
    print("written results/decision_uncertainty.json")
